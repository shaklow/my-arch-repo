"""Conservative, stateful cleanup for the signed public pacman repositories."""
import argparse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from time import time_ns

from preview import (MIN_UNREFERENCED_DAYS, PACKAGE, REPO, RETIRED, TARGETS,
                     active_publication, asset_list, bytes_from, protected_rollback, signed_indexes, utc)
from sync import aws, put

STATE = "_retention/v1.json"
MAX_GAP = timedelta(hours=36)
MIN_AGE = timedelta(days=MIN_UNREFERENCED_DAYS)
MAX_PAIRS = 12


def fresh(url):
    return bytes_from(f"{url}?retention_snapshot={time_ns()}")


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def identity(data):
    return digest(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())


def signed_generation(prefix, home, gh):
    """Pin signed bytes, GitHub asset generations and authoritative R2 metadata."""
    index, blobs = signed_indexes(prefix, home, fetch=fresh)
    _, repo = TARGETS[prefix]
    values = {}
    for ext in (".db", ".files"):
        for suffix in ("", ".sig"):
            payload = blobs[0, ext, suffix]
            expected = digest(payload)
            for form in ("", ".tar.gz"):
                name = repo + ext + form + suffix
                asset = gh[name]
                obj = aws("head-object", "--key", f"{prefix}/{name}")
                if (asset["state"] != "uploaded" or asset.get("digest") != "sha256:" + expected
                        or asset["size"] != len(payload)
                        or obj.get("Metadata", {}).get("sha256") != expected
                        or obj["ContentLength"] != len(payload)):
                    raise ValueError(f"{prefix}: inconsistent authenticated index alias {name}")
                values[name] = [asset["id"], expected, obj["ETag"], obj["LastModified"]]
    return identity(values), {entry["%FILENAME%"] for entry in index.values()}


def r2_assets(prefix):
    base = prefix + "/"
    found = {}
    for obj in aws("list-objects-v2", "--prefix", base).get("Contents", []):
        key = obj["Key"]
        if not key.startswith(base):
            raise ValueError("R2 returned an object outside the requested prefix")
        name = key[len(base):]
        if "/" not in name:
            found[name] = obj
    return found


def search_pairs(prefix, current, gh, r2):
    """A complete pair at any site is deletable only if all existing copies are complete."""
    inventory = {}
    preserve = set(current)
    arch = prefix.rsplit("/", 1)[-1]
    for side, listing in (("github", gh), ("r2", r2)):
        groups = {}
        for filename, obj in listing.items():
            parsed = PACKAGE.fullmatch(filename)
            if not parsed or parsed["arch"] not in (arch, "any") or filename in current:
                continue
            name = parsed["name"]
            if protected_rollback(prefix, name, filename):
                preserve.add(filename)
                continue
            signature = listing.get(filename + ".sig")
            if not signature:
                preserve.add(filename)
                continue
            if side == "github":
                if any(x["state"] != "uploaded" or not x.get("digest") for x in (obj, signature)):
                    preserve.add(filename)
                    continue
                stamp = [utc(x["updated_at"]) for x in (obj, signature)]
                entries = [(x["id"], x["digest"], x["size"]) for x in (obj, signature)]
                bytes_used = sum(x["size"] for x in (obj, signature))
                version_time = utc(obj["created_at"])
            else:
                stamp = [utc(x["LastModified"]) for x in (obj, signature)]
                entries = [(x["ETag"], x["LastModified"], x["Size"]) for x in (obj, signature)]
                bytes_used = sum(x["Size"] for x in (obj, signature))
                version_time = stamp[0]
            inventory.setdefault(filename, {})[side] = {
                "entries": entries, "bytes": bytes_used, "updated": max(stamp).isoformat(),
            }
            # Only these exact main-channel files bypass the two-version floor.
            if prefix != "aarch64" or RETIRED.get(name) != filename:
                groups.setdefault(name, []).append((version_time, filename))
        for versions in groups.values():
            # Union of two most recently uploaded versions per site; aliases for
            # one version count once and are all kept if that version is protected.
            kept = set()
            for _, filename in sorted(versions, reverse=True):
                match = PACKAGE.fullmatch(filename)
                version = (match["ver"].replace("_epoch_", ":"), match["rel"])
                if version not in kept and len(kept) >= 2:
                    continue
                kept.add(version)
                preserve.add(filename)
    # A missing payload with a surviving signature on either site also forces retention.
    for filename in inventory:
        for listing in (gh, r2):
            if (filename in listing) != (filename + ".sig" in listing):
                preserve.add(filename)
    return {f: pair for f, pair in inventory.items() if f not in preserve}


def advance(previous, generation, candidates, now):
    """Keep history across unrelated index changes, only for unchanged candidates.

    scan() excludes every referenced or protected file. Replacing records on
    each scan drops its history if it ceases to be a candidate on either site.
    The generation still protects the pre-delete snapshot check.
    """
    records = {}
    eligible = []
    last = utc(previous["checked_at"]) if previous else None
    continuous = last is not None and timedelta(0) <= now - last <= MAX_GAP
    for filename, pair in sorted(candidates.items()):
        fingerprint = identity(pair)
        key = digest(filename.encode())
        old = previous["records"].get(key) if continuous else None
        same_pair = old is not None and old["fingerprint"] == fingerprint
        first = utc(old["since"]) if same_pair else now
        if not (first <= now and (not same_pair or first <= last)):
            raise ValueError("Observation dates are inconsistent")
        records[key] = {"fingerprint": fingerprint, "since": first.isoformat()}
        updated = max(utc(site["updated"]) for site in pair.values())
        if now - max(first, updated) >= MIN_AGE:
            eligible.append(filename)
    return {"generation": generation, "checked_at": now.isoformat(), "records": records}, eligible


def read_state(path):
    listed = aws("list-objects-v2", "--prefix", STATE).get("Contents", [])
    matches = [obj for obj in listed if obj["Key"] == STATE]
    if not matches:
        return {}
    if len(matches) != 1 or matches[0]["Size"] > 4 * 1024 * 1024:
        raise ValueError("Retention state is ambiguous or oversized")
    response = aws("get-object", "--key", STATE, str(path))
    if digest(path.read_bytes()) != response.get("Metadata", {}).get("sha256"):
        raise ValueError("Retention state does not match stored checksum")
    state = json.loads(path.read_bytes())
    if state["schema"] != 1 or not isinstance(state["channels"], dict):
        raise ValueError("Unrecognized retention state")
    return state["channels"]


def scan(home):
    snapshots, live = {}, set()
    for prefix, (tag, _) in TARGETS.items():
        gh = asset_list(tag)
        generation, referenced = signed_generation(prefix, home, gh)
        snapshots[prefix] = (generation, gh, r2_assets(prefix))
        live.update(referenced)
    return {p: (g, search_pairs(p, live, gh, r2)) for p, (g, gh, r2) in snapshots.items()}


def r2_second(value):
    try:
        stamp = utc(value)
    except ValueError:
        stamp = parsedate_to_datetime(value)
    if stamp.tzinfo is None:
        raise ValueError(f"Expected timezone-aware timestamp: {value}")
    return stamp.astimezone(timezone.utc).replace(microsecond=0)


def purge(prefix, filename, pair):
    if not PACKAGE.fullmatch(filename):
        raise ValueError("Rejected non-package name")
    # Identity is verified again immediately before the first deletion. Never guess at a
    # half-finished pair; such objects are retained by the next run for review.
    if "r2" in pair:
        expected = [(etag, r2_second(stamp), size) for etag, stamp, size in pair["r2"]["entries"]]
        new = []
        for name in (filename, filename + ".sig"):
            obj = aws("head-object", "--key", f"{prefix}/{name}")
            new.append((obj["ETag"], r2_second(obj["LastModified"]), obj["ContentLength"]))
        if new != expected:
            raise ValueError(f"Object changed: {prefix}/{filename}")
    if "github" in pair:
        tag, _ = TARGETS[prefix]
        assets = asset_list(tag)
        new = [(assets[n]["id"], assets[n]["digest"], assets[n]["size"])
               for n in (filename, filename + ".sig")]
        if new != pair["github"]["entries"]:
            raise ValueError(f"Asset changed: {prefix}/{filename}")
    if "r2" in pair:
        for name in (filename, filename + ".sig"):
            aws("delete-object", "--key", f"{prefix}/{name}")
    if "github" in pair:
        for asset_id, _, _ in pair["github"]["entries"]:
            subprocess.run(["gh", "api", "-X", "DELETE", f"repos/{REPO}/releases/assets/{asset_id}"],
                           check=True)
    tag, _ = TARGETS[prefix]
    if {filename, filename + ".sig"} & (set(asset_list(tag)) | set(r2_assets(prefix))):
        raise ValueError(f"Pair still exists after cleanup: {prefix}/{filename}")


def execute(home, path, apply):
    if active_publication():
        return {"result": "skipped_publish_or_sync_active"}
    previous = read_state(path)
    snapshots = scan(home)
    now = datetime.now(timezone.utc)
    channels, counts, ready = {}, {}, []
    for prefix, (generation, candidates) in snapshots.items():
        channels[prefix], eligible = advance(previous.get(prefix), generation, candidates, now)
        counts[prefix] = {"observed_pairs": len(candidates), "eligible_pairs": len(eligible)}
        ready.extend((prefix, file, candidates[file]) for file in eligible)
    summary = {"result": "applied" if apply else "preview_only", "channels": counts,
               "retention_days": MIN_UNREFERENCED_DAYS, "deleted": []}
    if not apply:
        return summary
    if active_publication():
        return {"result": "skipped_publish_or_sync_active"}
    if ready:
        recheck = scan(home)
        if recheck != snapshots or active_publication():
            raise ValueError("Signed indexes, package inventory or publisher state changed before cleanup")
    path.write_text(json.dumps({"schema": 1, "channels": channels}, sort_keys=True), encoding="utf-8")
    put(path, STATE, True)
    for prefix, filename, pair in ready[:MAX_PAIRS]:
        purge(prefix, filename, pair)
        summary["deleted"].append({"prefix": prefix, "file": filename,
                                   "bytes_by_site": {s: p["bytes"] for s, p in pair.items()}})
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Persist observations and prune eligible pairs")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "verify"
        home.mkdir(mode=0o700)
        key = Path(__file__).resolve().parents[2] / "myarchrepo.gpg"
        subprocess.run(["gpg", "--batch", "--no-autostart", "--homedir", home,
                        "--output", home / "repo.gpg", "--dearmor", key], check=True)
        summary = execute(home, Path(tmp) / "retention.json", args.apply)
    output = json.dumps(summary, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    print(output, end="")


if __name__ == "__main__":
    main()
