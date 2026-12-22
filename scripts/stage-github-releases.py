"""Stage official Arch Linux packages from configured GitHub releases."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

from repo_index import indexed_packages
import verified_release_input


SOURCES = Path(__file__).resolve().parents[1] / "pkgs/github-releases.json"
MAX_PACKAGE_BYTES = 128 * 1024 * 1024
PACKAGE = re.compile(
    r"(?P<name>[a-z0-9][a-z0-9_.+-]*)"
    r"-(?P<version>[0-9][A-Za-z0-9_.+~]*-[0-9]+(?:\.[0-9]+)*)"
    r"-(?P<arch>x86_64|aarch64|any)\.pkg\.tar\.(?:zst|xz)"
)


def curl(*arguments):
    return subprocess.check_output(
        ["curl", "-fsSL", "--retry", "3", "--max-time", "120", *arguments],
    )


def stage_release(source, database, indexed, published_assets):
    if "policy" in source:
        if source["policy"] != verified_release_input.POLICY:
            raise ValueError(f"Unknown GitHub package policy: {source['policy']}")
        return verified_release_input.stage(source, database, indexed, published_assets, curl)
    repository = source["repository"]
    target_arch = source["arch"]
    names = set(source["packages"])
    release = json.loads(curl(f"https://api.github.com/repos/{repository}/releases/latest"))
    tag = release["tag_name"]
    label = f"{repository} {tag}"
    if release["draft"] or release["prerelease"]:
        raise ValueError(f"Expected a stable GitHub release for {repository}")

    seen = set()
    pending = []
    for asset in release["assets"]:
        filename = asset["name"]
        match = PACKAGE.fullmatch(filename)
        if not match or match["name"] not in names or match["arch"] not in {target_arch, "any"}:
            continue
        name, version, architecture = match.group("name", "version", "arch")
        digest = re.fullmatch(r"sha256:([0-9a-f]{64})", asset.get("digest") or "")
        size = asset["size"]
        if name in seen or not digest or asset["state"] != "uploaded" or not 0 < size <= MAX_PACKAGE_BYTES:
            raise ValueError(f"Unexpected package asset in {label}: {filename}")
        seen.add(name)
        digest = digest.group(1)
        current = indexed.get(name)
        if current:
            order = int(subprocess.check_output(["vercmp", version, current["%VERSION%"]], text=True))
            if order < 0:
                continue
            if order == 0:
                if current["%FILENAME%"] != filename or current["%SHA256SUM%"] != digest:
                    raise ValueError(f"{label} replaced published bytes for {filename}; a new package version is required")
                if {filename, f"{filename}.sig"} <= published_assets:
                    continue
        pending.append((filename, name, version, architecture, digest, size))

    if not seen:
        raise ValueError(f"No configured Arch packages for {target_arch} in {label}")
    if not pending:
        print(f"{label}: no new eligible versions", flush=True)
        return

    with tempfile.TemporaryDirectory(dir=database.parent) as directory:
        stage = Path(directory)
        for filename, name, version, architecture, digest, size in pending:
            package = stage / filename
            curl("--max-filesize", str(MAX_PACKAGE_BYTES), "--output", package,
                 f"https://github.com/{repository}/releases/download/{quote(tag, safe='')}/{quote(filename)}")
            with package.open("rb") as download:
                actual = hashlib.file_digest(download, "sha256").hexdigest()
            if package.stat().st_size != size or actual != digest:
                raise ValueError(f"Download failed SHA-256 or size verification: {filename}")
            metadata = subprocess.check_output(["bsdtar", "-xOf", package, ".PKGINFO"], text=True).splitlines()
            if not {f"pkgname = {name}", f"pkgver = {version}", f"arch = {architecture}"} <= set(metadata):
                raise ValueError(f"Unexpected package metadata: {filename}")
        for filename, *_ in pending:
            (stage / filename).replace(database.parent / filename)
    print(f"{label}: staged {len(pending)} packages", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("x86_64", "aarch64"))
    parser.add_argument("database", type=Path)
    parser.add_argument("release_assets", type=Path)
    args = parser.parse_args()
    sources = [source for source in json.loads(SOURCES.read_text()) if source["arch"] == args.arch]
    assigned = set()
    for source in sources:
        names = source["packages"]
        if assigned.intersection(names):
            raise ValueError(f"Package names are assigned to multiple GitHub releases for {args.arch}")
        assigned.update(names)

    indexed = indexed_packages(args.database)
    published_assets = set(args.release_assets.read_text().splitlines())
    for source in sources:
        stage_release(source, args.database, indexed, published_assets)


if __name__ == "__main__":
    main()
