#!/usr/bin/env python3
"""Update pkgbuilds/rscode-bin-x from official rokartur/rscode GitHub releases."""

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
RECIPE_DIR = ROOT / "pkgbuilds/rscode-bin-x"
UPSTREAM_REPO = "rokartur/rscode"
UPSTREAM_PKGNAME = "rscode"
PKGNAME = "rscode-bin-x"
URL = f"https://github.com/{UPSTREAM_REPO}"
MAX_ASSET_BYTES = 350 * 1024 * 1024
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"

TAG_RE = re.compile(r"^v(?P<version>[0-9]+(?:\.[0-9]+)*)$")
SHA256_RE = re.compile(r"^sha256:(?P<hex>[0-9a-f]{64})$")
DEP_RE = re.compile(r"^[a-z0-9@._+-]+(?:[<>=]+[A-Za-z0-9._:+-]+)?$")
SAFE_TEXT_RE = re.compile(r"^[A-Za-z0-9 .,;:_+()/@-]+$")

ARCH_ASSETS = (
    ("x86_64", "x64"),
    ("aarch64", "arm64"),
)


def version_key(version):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version):
        raise ValueError(f"Unsupported version format: {version!r}")
    return tuple(int(part) for part in version.split("."))


def parse_current_pkgbuild(text):
    def extract(pattern, label):
        match = re.search(pattern, text, re.MULTILINE)
        if not match:
            raise ValueError(f"Missing {label} in PKGBUILD")
        return match.group(1)

    return {
        "pkgver": extract(r"^pkgver=([0-9]+(?:\.[0-9]+)*)$", "pkgver"),
        "sha256_x86_64": extract(r"^sha256sums_x86_64=\('([0-9a-f]{64})'\)$", "sha256sums_x86_64"),
        "sha256_aarch64": extract(r"^sha256sums_aarch64=\('([0-9a-f]{64})'\)$", "sha256sums_aarch64"),
    }


def fetch_latest_release(repo=UPSTREAM_REPO, token=None):
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "myarchrepo-rscode-updater",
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

    selected = {}
    for arch, suffix in ARCH_ASSETS:
        filename = f"RSCode-{version}-linux-{suffix}.pacman"
        asset = by_name.get(filename)
        if not asset:
            raise ValueError(f"Missing {arch} asset {filename} in {tag}")
        size = asset.get("size") or 0
        digest_match = SHA256_RE.fullmatch(asset.get("digest") or "")
        if asset.get("state") != "uploaded" or not digest_match or not 0 < size <= MAX_ASSET_BYTES:
            raise ValueError(f"Invalid asset metadata for {filename} in {tag}")
        selected[arch] = {
            "filename": filename,
            "size": size,
            "sha256": digest_match.group("hex"),
            "url": f"https://github.com/{UPSTREAM_REPO}/releases/download/{quote(tag, safe='')}/{quote(filename)}",
        }
    return version, selected


def download_asset(url, dest, expected_size, expected_sha256):
    subprocess.run(
        [
            "curl",
            "-fsSL",
            "--proto",
            "=https",
            "--retry",
            "3",
            "--max-time",
            "300",
            "--max-filesize",
            str(MAX_ASSET_BYTES),
            "-o",
            str(dest),
            url,
        ],
        check=True,
    )
    actual_size = dest.stat().st_size
    if actual_size != expected_size:
        raise ValueError(f"Size mismatch for {dest.name}: got {actual_size}, expected {expected_size}")
    with dest.open("rb") as stream:
        magic = stream.read(4)
        if magic != ZSTD_MAGIC:
            raise ValueError(f"Expected zstd archive for {dest.name}")
        stream.seek(0)
        actual_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual_sha256 != expected_sha256:
        raise ValueError(f"SHA-256 mismatch for {dest.name}: got {actual_sha256}, expected {expected_sha256}")


def extract_pkginfo(archive_path):
    for cmd in (
        ["bsdtar", "-xOf", str(archive_path), ".PKGINFO"],
        ["tar", "--zstd", "-xOf", str(archive_path), ".PKGINFO"],
    ):
        try:
            return subprocess.check_output(cmd, text=True)
        except FileNotFoundError:
            continue
    raise RuntimeError("Neither bsdtar nor tar is available to read .PKGINFO")


def parse_pkginfo(text, expected_version, expected_arch):
    values = {}
    depends = []
    licenses = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if " = " not in line:
            continue
        key, val = line.split(" = ", 1)
        if key == "depend":
            if not DEP_RE.fullmatch(val):
                raise ValueError(f"Unsafe dependency name in .PKGINFO: {val!r}")
            if val not in depends:
                depends.append(val)
        elif key == "license":
            if not SAFE_TEXT_RE.fullmatch(val):
                raise ValueError(f"Unsafe license string in .PKGINFO: {val!r}")
            if val not in licenses:
                licenses.append(val)
        else:
            values[key] = val

    if values.get("pkgname") != UPSTREAM_PKGNAME:
        raise ValueError(f"Unexpected pkgname in .PKGINFO: {values.get('pkgname')!r}")
    if values.get("arch") != expected_arch:
        raise ValueError(f"Unexpected arch in .PKGINFO: {values.get('arch')!r} != {expected_arch!r}")
    pkgver = values.get("pkgver") or ""
    if not pkgver.startswith(f"{expected_version}-"):
        raise ValueError(f"Unexpected pkgver in .PKGINFO: {pkgver!r} for {expected_version!r}")
    pkgdesc = values.get("pkgdesc") or "Visual Studio Code, rebuilt in Rust"
    if not SAFE_TEXT_RE.fullmatch(pkgdesc):
        raise ValueError(f"Unsafe pkgdesc in .PKGINFO: {pkgdesc!r}")
    if not depends:
        raise ValueError("Missing depends entries in .PKGINFO")
    if not licenses:
        licenses = ["Apache-2.0"]
    return {
        "pkgdesc": pkgdesc,
        "licenses": tuple(licenses),
        "depends": tuple(sorted(depends)),
    }


def split_depends(x86_deps, arm_deps):
    x_set = set(x86_deps)
    a_set = set(arm_deps)
    common = tuple(sorted(x_set & a_set))
    only_x86 = tuple(sorted(x_set - a_set))
    only_arm = tuple(sorted(a_set - x_set))
    return common, only_x86, only_arm


def render_pkgbuild(version, sha256_x86, sha256_arm, pkgdesc, licenses, common_deps, x86_deps=(), arm_deps=()):
    def format_array(name, items):
        if len(items) == 1:
            return f"{name}=('{items[0]}')\n"
        body = "".join(f"  '{item}'\n" for item in items)
        return f"{name}=(\n{body})\n"

    lines = [
        f"pkgname={PKGNAME}\n",
        f"pkgver={version}\n",
        "pkgrel=1\n",
        f"pkgdesc='{pkgdesc}'\n",
        "arch=('x86_64' 'aarch64')\n",
        f"url='{URL}'\n",
        format_array("license", licenses),
        format_array("depends", common_deps),
    ]
    if x86_deps:
        lines.append(format_array("depends_x86_64", x86_deps))
    if arm_deps:
        lines.append(format_array("depends_aarch64", arm_deps))
    lines.extend([
        "provides=('rscode')\n",
        "conflicts=('rscode' 'rscode-bin')\n",
        "options=('!strip' '!debug')\n",
        "noextract=(\n",
        '  "RSCode-${pkgver}-linux-x64.pacman"\n',
        '  "RSCode-${pkgver}-linux-arm64.pacman"\n',
        ")\n",
        f'source_x86_64=("https://github.com/{UPSTREAM_REPO}/releases/download/v${{pkgver}}/RSCode-${{pkgver}}-linux-x64.pacman")\n',
        f'source_aarch64=("https://github.com/{UPSTREAM_REPO}/releases/download/v${{pkgver}}/RSCode-${{pkgver}}-linux-arm64.pacman")\n',
        f"sha256sums_x86_64=('{sha256_x86}')\n",
        f"sha256sums_aarch64=('{sha256_arm}')\n",
        "\n",
        "package() {\n",
        "  local archive\n",
        '  case "$CARCH" in\n',
        '    x86_64) archive="RSCode-${pkgver}-linux-x64.pacman" ;;\n',
        '    aarch64) archive="RSCode-${pkgver}-linux-arm64.pacman" ;;\n',
        "    *)\n",
        "      printf 'Unsupported architecture: %s\\n' \"$CARCH\" >&2\n",
        "      return 1\n",
        "      ;;\n",
        "  esac\n",
        '  bsdtar -xf "$srcdir/$archive" -C "$pkgdir" \\\n',
        "    --exclude='.PKGINFO' \\\n",
        "    --exclude='.MTREE' \\\n",
        "    --exclude='.BUILDINFO' \\\n",
        "    --exclude='.INSTALL'\n",
        '  test -L "$pkgdir/usr/bin/rscode" || test -x "$pkgdir/usr/bin/rscode"\n',
        '  test -x "$pkgdir/usr/share/rscode/bin/rscode"\n',
        "}\n",
    ])
    return "".join(lines)


def render_srcinfo(version, sha256_x86, sha256_arm, pkgdesc, licenses, common_deps, x86_deps=(), arm_deps=()):
    lines = [
        f"pkgbase = {PKGNAME}",
        f"\tpkgdesc = {pkgdesc}",
        f"\tpkgver = {version}",
        "\tpkgrel = 1",
        f"\turl = {URL}",
        "\tarch = x86_64",
        "\tarch = aarch64",
    ]
    for lic in licenses:
        lines.append(f"\tlicense = {lic}")
    for dep in common_deps:
        lines.append(f"\tdepends = {dep}")
    lines.extend([
        "\tprovides = rscode",
        "\tconflicts = rscode",
        "\tconflicts = rscode-bin",
        f"\tnoextract = RSCode-{version}-linux-x64.pacman",
        f"\tnoextract = RSCode-{version}-linux-arm64.pacman",
        "\toptions = !strip",
        "\toptions = !debug",
    ])
    for dep in x86_deps:
        lines.append(f"\tdepends_x86_64 = {dep}")
    lines.append(
        f"\tsource_x86_64 = https://github.com/{UPSTREAM_REPO}/releases/download/v{version}/RSCode-{version}-linux-x64.pacman"
    )
    lines.append(f"\tsha256sums_x86_64 = {sha256_x86}")
    for dep in arm_deps:
        lines.append(f"\tdepends_aarch64 = {dep}")
    lines.append(
        f"\tsource_aarch64 = https://github.com/{UPSTREAM_REPO}/releases/download/v{version}/RSCode-{version}-linux-arm64.pacman"
    )
    lines.append(f"\tsha256sums_aarch64 = {sha256_arm}")
    lines.extend(["", f"pkgname = {PKGNAME}", ""])
    return "\n".join(lines)


def update_recipe(
    recipe_dir=RECIPE_DIR,
    dry_run=False,
    fetch_release=None,
    downloader=download_asset,
    pkginfo_reader=extract_pkginfo,
):
    pkgbuild_path = recipe_dir / "PKGBUILD"
    srcinfo_path = recipe_dir / ".SRCINFO"
    current = parse_current_pkgbuild(pkgbuild_path.read_text(encoding="utf-8"))
    if fetch_release is None:
        release = fetch_latest_release(token=os.getenv("GITHUB_TOKEN"))
    else:
        release = fetch_release()
    new_version, assets = select_release_assets(release)

    cur_key = version_key(current["pkgver"])
    new_key = version_key(new_version)
    if new_key < cur_key:
        return False, current["pkgver"], f"skipping older release {new_version} < {current['pkgver']}"
    if new_key == cur_key:
        if (
            assets["x86_64"]["sha256"] == current["sha256_x86_64"]
            and assets["aarch64"]["sha256"] == current["sha256_aarch64"]
        ):
            return False, new_version, f"{PKGNAME} {new_version} is already up to date"
        raise ValueError(
            f"Upstream replaced asset bytes for existing release v{new_version} without bumping version"
        )

    parsed = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for arch in ("x86_64", "aarch64"):
            info = assets[arch]
            dest = tmp_dir / info["filename"]
            downloader(info["url"], dest, info["size"], info["sha256"])
            parsed[arch] = parse_pkginfo(pkginfo_reader(dest), new_version, arch)

    if parsed["x86_64"]["licenses"] != parsed["aarch64"]["licenses"]:
        raise ValueError("Mismatched licenses between x86_64 and aarch64 .PKGINFO")
    pkgdesc = parsed["x86_64"]["pkgdesc"]
    licenses = parsed["x86_64"]["licenses"]
    common_deps, x86_deps, arm_deps = split_depends(parsed["x86_64"]["depends"], parsed["aarch64"]["depends"])

    new_pkgbuild = render_pkgbuild(
        new_version,
        assets["x86_64"]["sha256"],
        assets["aarch64"]["sha256"],
        pkgdesc,
        licenses,
        common_deps,
        x86_deps,
        arm_deps,
    )
    new_srcinfo = render_srcinfo(
        new_version,
        assets["x86_64"]["sha256"],
        assets["aarch64"]["sha256"],
        pkgdesc,
        licenses,
        common_deps,
        x86_deps,
        arm_deps,
    )
    if not dry_run:
        pkgbuild_path.write_text(new_pkgbuild, encoding="utf-8")
        srcinfo_path.write_text(new_srcinfo, encoding="utf-8")
    return True, new_version, f"updated {PKGNAME} {current['pkgver']} -> {new_version}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe-dir", type=Path, default=RECIPE_DIR)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args(argv)

    updated, version, message = update_recipe(recipe_dir=args.recipe_dir, dry_run=args.dry_run)
    print(message, flush=True)
    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as handle:
            handle.write(f"updated={'true' if updated else 'false'}\n")
            handle.write(f"version={version}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
