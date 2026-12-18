"""One-time OPD2413 retirement, pinned to the owner's approved package list."""
import argparse
import copy
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

import preview
from preview import TARGETS, REPO, indexed_packages, signed_indexes
from sync import aws, download, sync, KEY

PREFIX = "aarch64"
TAG, DB = TARGETS[PREFIX]
RETIRE = frozenset("erhai-audio erhai-sensors erhai-steinerd erhai-device erhai-tuned erhai-zram erhai-sddm".split())
PURGE = (
    "battery-stats-2026.11.04.r2-1-aarch64.pkg.tar.zst",
    "linux-erhai-7.2.15-1-aarch64.pkg.tar.xz",
    "linux-erhai-7.2.15-erhai-dev-arch-erhai-7.2.15-1-aarch64.pkg.tar.xz",
    "linux-erhai-headers-7.2.15-1-aarch64.pkg.tar.xz",
    "linux-erhai-headers-7.2.15-erhai-dev-arch-erhai-7.2.15-1-aarch64.pkg.tar.xz",
    "stylus-link-2026.12.05.r4-1-aarch64.pkg.tar.zst",
    "weatherd-2026.12.10.r1-1-aarch64.pkg.tar.zst",
)


def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)


def rewrite(source, output, remove):
    current = indexed_packages(source)
    if "erhai-overrides" not in current:
        raise ValueError("Missing supported replacement erhai-overrides")
    dirs = set()
    seen = set()
    with tarfile.open(source, "r:gz") as old, tarfile.open(output, "w:gz") as new:
        for member in old.getmembers():
            parts = member.name.rstrip("/").split("/")
            if len(parts) != 2 or parts[1] != "desc" or not member.isfile():
                continue
            with old.extractfile(member) as f:
                match = re.search(rb"^%NAME%\n([^\n]+)$", f.read(), re.M)
            if not match:
                raise ValueError("Index desc does not have a name")
            name = match[1].decode()
            if name in seen:
                raise ValueError(f"Duplicate package in {source}: {name}")
            seen.add(name)
            if name in remove:
                dirs.add(parts[0])
        if seen != set(current):
            raise ValueError("Unrecognized package entries")
        for member in old.getmembers():
            if member.name.rstrip("/").split("/")[0] not in dirs:
                new.addfile(copy.copy(member), old.extractfile(member) if member.isfile() else None)
    if indexed_packages(output) != {k: v for k, v in current.items() if k not in remove}:
        raise ValueError("Package metadata outside the allowlist changed")


def validate_current(current):
    if "erhai-overrides" not in current:
        raise ValueError("Missing supported replacement erhai-overrides")
    for name in set(current) - RETIRE:
        deps = current[name].get("%DEPENDS%", "").splitlines()
        if removed := {re.split("[<>=]", dep, 1)[0] for dep in deps} & RETIRE:
            raise ValueError(f"{name} requires retired packages: {sorted(removed)}")


def indexes(home):
    current, _ = signed_indexes(PREFIX, home)
    validate_current(current)
    return current


def require_purge_unreferenced(home):
    for prefix in TARGETS:
        current, _ = signed_indexes(prefix, home)
        if {fields["%FILENAME%"] for fields in current.values()} & set(PURGE):
            raise ValueError(f"{prefix} still refers to an approved purge asset")
        if prefix == PREFIX:
            validate_current(current)
            if set(current) & RETIRE:
                raise ValueError(f"Retirement incomplete: {sorted(set(current) & RETIRE)}")


def publish(home, temp, dry):
    current = indexes(home)
    remove = set(current) & RETIRE
    print("Index-only retirement:", sorted(remove), flush=True)
    if not remove:
        return
    original = temp / "input"
    original.mkdir()
    outputs = []
    for extension in (".db", ".files"):
        name = DB + extension
        source = download(TAG, name, original)
        download(TAG, name + ".sig", original)
        preview.verify(source, home)
        if indexed_packages(source) != current:
            raise ValueError("Source index changed")
        out = temp / (name + ".tar.gz")
        rewrite(source, out, remove)
        outputs.append(out)
    if dry:
        return
    if indexes(home) != current:
        raise ValueError("Index changed before publication")
    upload = []
    for out in outputs:
        run("gpg", "--batch", "--local-user", KEY, "--detach-sign", out)
        preview.verify(out, home)
        for suffix in ("", ".sig"):
            original = Path(str(out) + suffix)
            alias = temp / (out.name.removesuffix(".tar.gz") + suffix)
            alias.write_bytes(original.read_bytes())
            upload.extend((original, alias))
    run("gh", "release", "upload", TAG, "--repo", REPO, "--clobber", *upload)
    expected = {k: v for k, v in current.items() if k not in remove}
    for path in upload:
        if path.read_bytes() != preview.bytes_from(
                f"https://github.com/{REPO}/releases/download/{TAG}/{path.name}"):
            raise ValueError(f"GitHub read-back differs: {path.name}")
    if indexed_packages(outputs[0]) != expected:
        raise ValueError("Published index not as planned")


def mirror_purge(home, temp, dry):
    # The job uses the same concurrency group as the normal R2 mirror.
    if not dry:
        sync_home = temp / "mirror-keys"
        sync_home.mkdir(mode=0o700)
        key = Path(__file__).resolve().parents[2] / "myarchrepo.gpg"
        run("gpg", "--batch", "--homedir", sync_home, "--import", key)
        sync(PREFIX, sync_home, False)
    require_purge_unreferenced(home)
    exact_names = {name + suffix for name in PURGE for suffix in ("", ".sig")}
    assets = preview.asset_list(TAG)
    r2 = {obj["Key"] for obj in aws("list-objects-v2", "--prefix", PREFIX + "/").get("Contents", [])}
    keys = sorted(r2 & {f"{PREFIX}/{name}" for name in exact_names})
    github = {name: assets[name]["id"] for name in exact_names if name in assets}
    print("Allowlisted GitHub Release assets:", sorted(github), flush=True)
    print("Allowlisted R2 objects:", keys, flush=True)
    if dry:
        return
    for key in keys:
        aws("delete-object", "--key", key)
    remaining = {obj["Key"] for obj in aws("list-objects-v2", "--prefix", PREFIX + "/").get("Contents", [])}
    if remaining & {f"{PREFIX}/{name}" for name in exact_names}:
        raise ValueError("R2 still contains an approved purge key")
    # Verify both signed indexes again before deleting the fallback copy.
    require_purge_unreferenced(home)
    refreshed = preview.asset_list(TAG)
    for name, asset_id in github.items():
        if refreshed.get(name, {}).get("id") != asset_id:
            raise ValueError(f"GitHub release asset changed: {name}")
    for name, asset_id in sorted(github.items()):
        run("gh", "api", "-X", "DELETE", f"repos/{REPO}/releases/assets/{asset_id}")
        print("Deleted GitHub Release asset:", name, flush=True)
    if set(preview.asset_list(TAG)) & exact_names:
        raise ValueError("GitHub still contains an approved purge asset")
    require_purge_unreferenced(home)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("index", "mirror-purge"))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as d:
        temp = Path(d)
        home = temp / "verify"
        home.mkdir(mode=0o700)
        key = Path(__file__).resolve().parents[2] / "myarchrepo.gpg"
        run("gpg", "--batch", "--no-autostart", "--homedir", home,
            "--output", home / "repo.gpg", "--dearmor", key)
        (publish if args.step == "index" else mirror_purge)(home, temp, not args.apply)


if __name__ == "__main__":
    main()
