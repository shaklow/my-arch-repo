"""Build the latest FluentHMI Studio (with MCP) commit for x86_64 and aarch64 repositories."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from repo_index import indexed_packages


NAME = "fluenthmi-studio"
SOURCE = "https://github.com/shaklow/FluentHMI-Studio.git"
RECIPE = Path(__file__).resolve().parents[1] / "packaging" / NAME
SUPPORTED_ARCHES = ("x86_64", "aarch64")
REQUIRED_ENTRIES = {
    "usr/bin/fluenthmi-studio",
    "usr/bin/fluenthmi-runtime",
    "usr/bin/fluenthmi-mcp",
    f"usr/lib/{NAME}/FluentHMIStudio",
    f"usr/lib/{NAME}/FluentHMIRuntime",
    f"usr/lib/{NAME}/FluentHMIMcp",
    f"usr/lib/{NAME}/libsnap7.so.1",
    "usr/share/applications/io.github.txp666.FluentHMIStudio.desktop",
    "usr/share/icons/hicolor/512x512/apps/io.github.txp666.FluentHMIStudio.png",
    f"usr/share/doc/{NAME}/mcp.md",
    f"usr/share/licenses/{NAME}/LICENSE",
}


def git_output(source, *arguments):
    return subprocess.check_output(["git", "-C", source, *arguments], text=True).strip()


def read_app_version(source):
    cmake_lists = source / "CMakeLists.txt"
    if not cmake_lists.is_file():
        raise ValueError(f"Missing CMakeLists.txt in {source}")
    text = cmake_lists.read_text(encoding="utf-8")
    match = re.search(
        r"project\s*\(\s*FluentHMIStudio\b[^)]*?\bVERSION\s+([0-9]+\.[0-9]+\.[0-9]+)",
        text,
        re.DOTALL,
    )
    if not match:
        raise ValueError(f"Unable to parse FluentHMIStudio VERSION from {cmake_lists}")
    return match.group(1)


def format_pkgver(app_version, commit_count, revision):
    base_version = re.match(r"[0-9]+\.[0-9]+\.[0-9]+", app_version)
    if not base_version:
        raise ValueError(f"Unexpected FluentHMI Studio version: {app_version}")
    return f"{base_version[0]}.r{commit_count}.g{revision[:12]}"


def stage_package(arch, database, release_assets, force=False):
    if arch not in SUPPORTED_ARCHES:
        raise ValueError(f"Unsupported architecture: {arch}")
    current = indexed_packages(database).get(NAME)
    with tempfile.TemporaryDirectory(dir=database.parent) as directory:
        work = Path(directory)
        source = work / NAME
        subprocess.run(
            ["git", "clone", "--quiet", "--single-branch", "--branch", "main", "--no-tags", SOURCE, source],
            check=True,
        )
        revision = git_output(source, "rev-parse", "HEAD")
        commit_count = git_output(source, "rev-list", "--count", "HEAD")
        pkgver = format_pkgver(read_app_version(source), commit_count, revision)

        recipe = work / "recipe"
        shutil.copytree(RECIPE, recipe)
        archive = recipe / f"{NAME}-{revision}.tar.gz"
        # Initialize submodules before checking skip condition? Only if we need to build!
        env_probe = {
            **os.environ,
            "PKGEXT": ".pkg.tar.zst",
            "CARCH": arch,
            "FLUENTHMI_STUDIO_PKGVER": pkgver,
            "FLUENTHMI_STUDIO_REVISION": revision,
            "FLUENTHMI_STUDIO_SHA256": "0" * 64,
        }
        package_path = Path(
            subprocess.check_output(["makepkg", "--packagelist"], cwd=recipe, env=env_probe, text=True).strip()
        )
        match = re.fullmatch(
            rf"{re.escape(NAME)}-({re.escape(pkgver)}-[0-9.]+)-{re.escape(arch)}\.pkg\.tar\.zst",
            package_path.name,
        )
        if not match:
            raise ValueError(f"Unexpected package path: {package_path}")
        version = match[1]

        if not force and current:
            order = int(subprocess.check_output(["vercmp", version, current["%VERSION%"]], text=True))
            if order < 0 or (order == 0 and {package_path.name, f"{package_path.name}.sig"} <= release_assets):
                print(f"{NAME}: {version} ({arch}) is already covered by the repository index.", flush=True)
                return

        subprocess.run(
            ["git", "-C", source, "submodule", "update", "--init", "--recursive", "--depth", "1"],
            check=True,
        )
        subprocess.run(
            ["tar", "-C", str(work), "--exclude-vcs", "-czf", str(archive), NAME],
            check=True,
        )
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        env = {**env_probe, "FLUENTHMI_STUDIO_SHA256": digest}

        subprocess.run(["makepkg", "-sc", "--noconfirm"], cwd=recipe, env=env, check=True)
        metadata = set(subprocess.check_output(["bsdtar", "-xOf", package_path, ".PKGINFO"], text=True).splitlines())
        if not {f"pkgname = {NAME}", f"pkgver = {version}", f"arch = {arch}"} <= metadata:
            raise ValueError(f"Unexpected metadata in {package_path.name}")
        entries = set(subprocess.check_output(["bsdtar", "-tf", package_path], text=True).splitlines())
        missing = sorted(REQUIRED_ENTRIES - entries)
        if missing:
            raise ValueError(f"Missing expected files in {package_path.name}: {', '.join(missing)}")
        package_path.replace(database.parent / package_path.name)
        print(f"{NAME}: staged {package_path.name} from {revision}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", required=True, choices=SUPPORTED_ARCHES)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("database", type=Path)
    parser.add_argument("release_assets", type=Path)
    args = parser.parse_args()
    stage_package(args.arch, args.database.resolve(), set(args.release_assets.read_text().splitlines()), args.force)


if __name__ == "__main__":
    main()
