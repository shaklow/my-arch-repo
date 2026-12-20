"""Read-only inventory of historical pacman package pairs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "r2"))
from sync import KEY, REPO, TARGETS, indexed_packages
from retired_erhai import RETIRED

MIRROR = "https://repo.erenche.one"
PACKAGE = re.compile(
    r"(?P<name>[a-zA-Z0-9@_+.][a-zA-Z0-9@_+.-]*)-"
    r"(?P<ver>[a-zA-Z0-9_+.:~]+)-(?P<rel>[0-9]+(?:\.[0-9]+)*)-"
    r"(?P<arch>aarch64|x86_64|any)\.pkg\.tar\.(?:zst|xz|gz|bz2|lz4|lrz|lzo|Z)"
)
ROLLBACK = re.compile(r"linux-erhai-(?:headers-)?7\.3\.7-perpetua-erhai-[34]")
MIN_UNREFERENCED_DAYS = 14
BUSY = {"requested", "waiting", "pending", "queued", "in_progress"}


def request(url, method="GET", token=None):
    headers = {"User-Agent": "myarchrepo-retention-preview", "Cache-Control": "no-cache"}
    if token:
        # Authentication is used only with the GitHub JSON API.
        if not url.startswith("https://api.github.com/"):
            raise ValueError("Unexpected authenticated URL")
        headers["Authorization"] = "Bearer " + token
    return urlopen(Request(url, headers=headers, method=method), timeout=25)


def api(path):
    with request(f"https://api.github.com/repos/{REPO}/{path}", token=os.getenv("GH_TOKEN")) as response:
        return json.load(response)


def active_publication():
    for workflow in ("build.yml", "r2.yml"):
        # Check each nonterminal state explicitly; completed runs cannot hide an older active run.
        for status in sorted(BUSY):
            if api(f"actions/workflows/{workflow}/runs?status={status}&per_page=1")["total_count"]:
                return True
    return False


def bytes_from(url):
    with request(url) as response:
        return response.read(32 * 1024 * 1024 + 1)


def asset_list(tag):
    release = api(f"releases/tags/{tag}")
    assets = {}
    page = 1
    while True:
        batch = api(f"releases/{release['id']}/assets?per_page=100&page={page}")
        for asset in batch:
            if asset["name"] in assets:
                raise ValueError(f"{tag}: duplicate asset during pagination")
            assets[asset["name"]] = asset
        if len(batch) < 100:
            return assets
        page += 1


def verify(path, home):
    status = subprocess.check_output(
        ["gpg", "--batch", "--no-autostart", "--homedir", home,
         "--no-default-keyring", "--keyring", home / "repo.gpg",
         "--no-auto-key-retrieve", "--status-fd", "1",
         "--verify", str(path) + ".sig", path], text=True,
    )
    if not any(line.startswith("[GNUPG:] VALIDSIG ") and line.split()[-1] == KEY
               for line in status.splitlines()):
        raise ValueError(f"Unexpected signer for {path.name}")


def signed_indexes(prefix, home, fetch=None):
    fetch = bytes_from if fetch is None else fetch
    tag, repo = TARGETS[prefix]
    origins = (f"https://github.com/{REPO}/releases/download/{tag}", f"{MIRROR}/{prefix}")
    tables = {}
    payloads = {}
    with tempfile.TemporaryDirectory() as tmp:
        for index, origin in enumerate(origins):
            for ext in (".db", ".files"):
                name = repo + ext
                path = Path(tmp) / f"{index}-{name}"
                for suffix in ("", ".sig"):
                    payload = fetch(f"{origin}/{name}{suffix}")
                    if len(payload) > 32 * 1024 * 1024:
                        raise ValueError(f"{prefix}: oversized index")
                    Path(str(path) + suffix).write_bytes(payload)
                    payloads[index, ext, suffix] = payload
                verify(path, home)
                tables[index, ext] = indexed_packages(path)
    if not tables[0, ".db"] or any(t != tables[0, ".db"] for t in tables.values()):
        raise ValueError(f"{prefix}: empty or inconsistent signed package indexes")
    if any(payloads[0, ext, suffix] != payloads[1, ext, suffix]
           for ext in (".db", ".files") for suffix in ("", ".sig")):
        raise ValueError(f"{prefix}: GitHub and R2 signed snapshots differ")
    return tables[0, ".db"], payloads


def mirror_size(prefix, asset):
    try:
        with request(f"{MIRROR}/{prefix}/{quote(asset['name'])}", method="HEAD") as response:
            length = response.headers.get("Content-Length")
            return int(length) if length is not None else None
    except HTTPError as error:
        if error.code == 404:
            return 0
        raise


def utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def protected_rollback(prefix, name, filename):
    # Only the exact retired builds in the stable ARM64 channel may age out.
    return ROLLBACK.fullmatch(name) and not (
        prefix == "aarch64" and RETIRED.get(name) == filename
    )


def plan(assets, protected, now, arch, *, prefix=None):
    groups = {}
    for filename, asset in assets.items():
        match = PACKAGE.fullmatch(filename)
        if not match or match["arch"] not in (arch, "any") or filename in protected:
            continue
        signature = assets.get(filename + ".sig")
        if not signature or asset["state"] != "uploaded" or signature["state"] != "uploaded":
            continue
        family = match["name"]
        if protected_rollback(prefix, family, filename):
            continue
        groups.setdefault(family, []).append((asset, signature))

    for family, pairs in sorted(groups.items()):
        # Preserve the last two uploaded historical versions, even for retired package names.
        pairs.sort(key=lambda pair: (utc(pair[0]["created_at"]), pair[0]["id"]), reverse=True)
        kept = set()
        for asset, signature in pairs:
            if prefix != "aarch64" or RETIRED.get(family) != asset["name"]:
                match = PACKAGE.fullmatch(asset["name"])
                version = (match["ver"].replace("_epoch_", ":"), match["rel"])
                if version in kept or len(kept) < 2:
                    kept.add(version)
                    continue
            min_age = (now - max(utc(entry["updated_at"]) for entry in (asset, signature))).days
            yield {
                "file": asset["name"],
                "github_bytes": asset["size"] + signature["size"],
                "github_asset_ids": [asset["id"], signature["id"]],
                "days_since_last_asset_change": min_age,
                "status": "needs_14_day_unreferenced_history" if min_age >= MIN_UNREFERENCED_DAYS else "too_recent",
            }


def inspect(prefix, home, now):
    tag, _ = TARGETS[prefix]
    current, snapshot = signed_indexes(prefix, home)
    assets = asset_list(tag)
    candidates = list(plan(assets, {p["%FILENAME%"] for p in current.values()},
                           now, prefix.rsplit("/", 1)[-1], prefix=prefix))
    for entry in candidates:
        name = entry["file"]
        sizes = [mirror_size(prefix, assets[key]) for key in (name, name + ".sig")]
        expected = [assets[key]["size"] for key in (name, name + ".sig")]
        # Never count an incomplete pair, a size mismatch or an unknown HEAD response.
        if sizes == expected:
            entry.update(r2_bytes=sum(sizes), r2_status="public_pair_size_matches")
        elif sizes == [0, 0]:
            entry.update(r2_bytes=0, r2_status="not_found")
        else:
            entry.update(r2_bytes=None, r2_status="pair_incomplete_or_unverified")
    _, rechecked = signed_indexes(prefix, home)
    if rechecked != snapshot:
        raise ValueError(f"{prefix}: signed indexes changed during inventory; retry later")
    return {"prefix": prefix, "release": tag, "indexed_packages": len(current),
            "index_sha256": {ext: hashlib.sha256(blob).hexdigest()
                             for (origin, ext, suffix), blob in snapshot.items()
                             if origin == 0 and not suffix},
            "candidate_pairs": candidates}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Local JSON report")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    if active_publication():
        report = {"result": "skipped_publish_or_sync_active", "targets": []}
    else:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "gnupg"
            home.mkdir(mode=0o700)
            key = Path(__file__).resolve().parents[2] / "myarchrepo.gpg"
            subprocess.run(["gpg", "--batch", "--no-autostart", "--homedir", home,
                            "--output", home / "repo.gpg", "--dearmor", key], check=True)
            with ThreadPoolExecutor(max_workers=len(TARGETS)) as executor:
                targets = list(executor.map(lambda prefix: inspect(prefix, home, now), TARGETS))
        report = ({"result": "skipped_publish_or_sync_active", "targets": []}
                  if active_publication() else {"result": "preview_only", "targets": targets})
    report["captured_at"] = now.isoformat()
    report["minimum_unreferenced_days"] = MIN_UNREFERENCED_DAYS
    report["eligible_for_deletion"] = 0  # Upload age is not continuous unreferenced history.
    report["r2_coverage"] = "public HEAD for GitHub-listed candidates only"
    for target in report["targets"]:
        older = [x for x in target["candidate_pairs"] if x["status"] != "too_recent"]
        target["potential_bytes_after_history_check"] = {
            "github": sum(x["github_bytes"] for x in older),
            "r2_known": sum(x["r2_bytes"] or 0 for x in older),
        }
    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    print(output, end="")


if __name__ == "__main__":
    main()
