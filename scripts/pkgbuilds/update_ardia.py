#!/usr/bin/env python3
"""Update pkgbuilds/ardia-arm64 from official ardia-browser/ardia GitHub releases."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
RECIPE_DIR = ROOT / "pkgbuilds/ardia-arm64"
PUBLIC_KEY = Path(__file__).resolve().parent / "ardia-linux-update.pem"
UPSTREAM_REPO = "ardia-browser/ardia"
PKGNAME = "ardia-arm64"
MAX_ASSET_BYTES = 512 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024

TAG_RE = re.compile(r"^v(?P<version>[0-9]+\.[0-9]+\.[0-9]+)$")
SHA256_RE = re.compile(r"^sha256:(?P<hex>[0-9a-f]{64})$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def version_key(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError(f"Unsupported version format: {version!r}")
    return tuple(int(part) for part in version.split("."))


def parse_current_pkgbuild(text):
    def extract(pattern, label):
        match = re.search(pattern, text, re.MULTILINE)
        if not match:
            raise ValueError(f"Missing {label} in PKGBUILD")
        return match.group(1)

    return {
        "pkgver": extract(r"^pkgver=([0-9]+\.[0-9]+\.[0-9]+)$", "pkgver"),
        "sha256_aarch64": extract(r"^sha256sums_aarch64=\('([0-9a-f]{64})'\)$", "sha256sums_aarch64"),
    }


def fetch_latest_release(repo=UPSTREAM_REPO, token=None):
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "myarchrepo-ardia-updater",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(url, headers=headers), timeout=30) as response:
        return json.load(response)


def select_release_assets(release):
    if release.get("draft") or release.get("prerelease"):
        raise ValueError("Latest GitHub release is a draft or prerelease")
    tag = release.get("tag_name") or ""
    match = TAG_RE.fullmatch(tag)
    if not match:
        raise ValueError(f"Unexpected release tag: {tag!r}")
    version = match.group("version")

    by_name = {}
    for asset in release.get("assets") or ():
        name = asset.get("name")
        if name in by_name:
            raise ValueError(f"Duplicate release asset: {name!r}")
        by_name[name] = asset

    tarball_name = f"Ardia-{version}-linux-arm64.tar.xz"
    manifest_name = f"Ardia-{version}-linux-arm64-update.txt"
    sig_name = f"{manifest_name}.sig"
    base = f"https://github.com/{UPSTREAM_REPO}/releases/download/{quote(tag, safe='')}"

    selected = {}
    for key, filename, limit in (
        ("tarball", tarball_name, MAX_ASSET_BYTES),
        ("manifest", manifest_name, MAX_MANIFEST_BYTES),
        ("signature", sig_name, 1024),
    ):
        asset = by_name.get(filename)
        if not asset:
            raise ValueError(f"Missing asset {filename} in {tag}")
        size = asset.get("size") or 0
        if asset.get("state") != "uploaded" or not 0 < size <= limit:
            raise ValueError(f"Invalid asset metadata for {filename} in {tag}")
        digest_raw = asset.get("digest") or ""
        digest_match = SHA256_RE.fullmatch(digest_raw)
        if key == "tarball" and not digest_match:
            raise ValueError(f"Missing sha256 digest for {filename} in {tag}")
        selected[key] = {
            "filename": filename,
            "size": size,
            "sha256": digest_match.group("hex") if digest_match else None,
            "url": f"{base}/{quote(filename)}",
        }
    return version, selected


def download_bytes(url, max_bytes):
    data = subprocess.check_output(
        [
            "curl",
            "-fsSL",
            "--proto",
            "=https",
            "--retry",
            "3",
            "--max-time",
            "60",
            "--max-filesize",
            str(max_bytes),
            url,
        ]
    )
    if len(data) > max_bytes:
        raise ValueError(f"Downloaded payload exceeds {max_bytes} bytes")
    return data


def verify_manifest_signature(manifest_bytes, sig_bytes, public_key=PUBLIC_KEY):
    with tempfile.TemporaryDirectory() as tmp:
        manifest_path = Path(tmp) / "manifest.txt"
        sig_path = Path(tmp) / "manifest.txt.sig"
        manifest_path.write_bytes(manifest_bytes)
        sig_path.write_bytes(sig_bytes)
        result = subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-verify",
                "-pubin",
                "-inkey",
                str(public_key),
                "-rawin",
                "-in",
                str(manifest_path),
                "-sigfile",
                str(sig_path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise ValueError(f"Manifest Ed25519 signature verification failed: {result.stderr.strip()}")


def parse_and_verify_manifest(manifest_text, expected_version, tarball_asset):
    lines = manifest_text.splitlines()
    if len(lines) < 3 or lines[0] != "ardia-linux-update 1" or lines[1] != f"version {expected_version}":
        raise ValueError(f"Unexpected Ardia manifest header for {expected_version}")

    tarball_lines = [line.split() for line in lines[2:] if line.startswith("tarball ")]
    if len(tarball_lines) != 1 or len(tarball_lines[0]) != 4:
        raise ValueError(f"Expected one tarball entry in manifest for {expected_version}")
    _, name, digest, size_str = tarball_lines[0]
    if name != tarball_asset["filename"]:
        raise ValueError(f"Manifest tarball name {name!r} != {tarball_asset['filename']!r}")
    if not HEX64_RE.fullmatch(digest):
        raise ValueError(f"Invalid manifest tarball sha256: {digest!r}")
    if not size_str.isdigit():
        raise ValueError(f"Invalid manifest tarball size: {size_str!r}")
    size = int(size_str)
    if size != tarball_asset["size"]:
        raise ValueError(f"Manifest tarball size {size} != release asset size {tarball_asset['size']}")
    if digest != tarball_asset["sha256"]:
        raise ValueError(f"Manifest tarball sha256 {digest} != release asset digest {tarball_asset['sha256']}")
    return digest


def render_pkgbuild(text, version, sha256_aarch64):
    replacements = (
        (r"^pkgver=[0-9]+\.[0-9]+\.[0-9]+$", f"pkgver={version}"),
        (r"^pkgrel=[0-9]+$", "pkgrel=1"),
        (r"^sha256sums_aarch64=\('[0-9a-f]{64}'\)$", f"sha256sums_aarch64=('{sha256_aarch64}')"),
    )
    updated = text
    for pattern, replacement in replacements:
        updated, count = re.subn(pattern, replacement, updated, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(f"Expected 1 match for {pattern}, found {count}")
    return updated


def update_recipe(
    recipe_dir=RECIPE_DIR,
    fetch_release=None,
    downloader=download_bytes,
    public_key=PUBLIC_KEY,
    dry_run=False,
):
    pkgbuild_path = Path(recipe_dir) / "PKGBUILD"
    original_text = pkgbuild_path.read_text(encoding="utf-8")
    current = parse_current_pkgbuild(original_text)

    if fetch_release is None:
        token = os.environ.get("GITHUB_TOKEN") or None
        fetch_release = lambda: fetch_latest_release(token=token)
    release = fetch_release()
    new_version, assets = select_release_assets(release)
    tarball = assets["tarball"]

    current_key = version_key(current["pkgver"])
    new_key = version_key(new_version)
    if new_key < current_key:
        print(
            f"{PKGNAME}: latest release {new_version} is older than {current['pkgver']}; skipping",
            flush=True,
        )
        return False, current["pkgver"], None
    if new_key == current_key:
        if tarball["sha256"] != current["sha256_aarch64"]:
            raise ValueError(
                f"{PKGNAME}: {new_version} replaced asset bytes "
                f"(expected {current['sha256_aarch64']}, got {tarball['sha256']})"
            )
        print(f"{PKGNAME}: {new_version} is already up to date", flush=True)
        return False, new_version, None

    manifest_bytes = downloader(assets["manifest"]["url"], MAX_MANIFEST_BYTES)
    sig_bytes = downloader(assets["signature"]["url"], 1024)
    if len(manifest_bytes) != assets["manifest"]["size"]:
        raise ValueError("Downloaded manifest size does not match release metadata")
    if len(sig_bytes) != assets["signature"]["size"]:
        raise ValueError("Downloaded signature size does not match release metadata")
    if assets["manifest"]["sha256"] and hashlib.sha256(manifest_bytes).hexdigest() != assets["manifest"]["sha256"]:
        raise ValueError("Downloaded manifest digest does not match release metadata")
    if assets["signature"]["sha256"] and hashlib.sha256(sig_bytes).hexdigest() != assets["signature"]["sha256"]:
        raise ValueError("Downloaded signature digest does not match release metadata")

    verify_manifest_signature(manifest_bytes, sig_bytes, public_key=public_key)
    verified_sha256 = parse_and_verify_manifest(
        manifest_bytes.decode("utf-8"), new_version, tarball
    )
    updated_text = render_pkgbuild(original_text, new_version, verified_sha256)

    if dry_run:
        print(f"{PKGNAME}: would update {current['pkgver']} -> {new_version} ({verified_sha256})", flush=True)
        return True, new_version, verified_sha256

    pkgbuild_path.write_text(updated_text, encoding="utf-8")
    print(f"{PKGNAME}: updated {current['pkgver']} -> {new_version} ({verified_sha256})", flush=True)
    return True, new_version, verified_sha256


def write_github_output(path, updated, version):
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(f"updated={'true' if updated else 'false'}\n")
        handle.write(f"version={version}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args(argv)
    updated, version, _ = update_recipe(dry_run=args.dry_run)
    if args.github_output:
        write_github_output(args.github_output, updated, version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
