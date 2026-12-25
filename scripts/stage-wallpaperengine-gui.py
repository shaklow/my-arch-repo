"""Build the latest Linux Wallpaper Engine GUI commit for the x86_64 repository."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from repo_index import indexed_packages


NAME = "linux-wallpaperengine-gui"
SOURCE = f"https://github.com/shaklow/{NAME}.git"
RECIPE = Path(__file__).resolve().parents[1] / "packaging" / NAME
REQUIRED_ENTRIES = {
    f"usr/bin/{NAME}",
    f"usr/lib/{NAME}/{NAME}",
    f"usr/lib/{NAME}/{NAME}-qt",
    f"usr/lib/{NAME}/launch.sh",
    f"usr/lib/{NAME}/deps.tsv",
    f"usr/share/applications/io.github.AzPepoze.{NAME}.desktop",
}


def git_output(source, *arguments):
    return subprocess.check_output(["git", "-C", source, *arguments], text=True).strip()


def read_app_version(source):
    version_file = source / "VERSION"
    if version_file.is_file():
        return version_file.read_text(encoding="utf-8").strip()
    package_json = source / "package.json"
    if package_json.is_file():
        return str(json.loads(package_json.read_text(encoding="utf-8"))["version"]).strip()
    raise ValueError(f"Missing VERSION (and package.json) in {source}")


def format_pkgver(app_version, commit_count, revision):
    base_version = re.match(r"[0-9]+\.[0-9]+\.[0-9]+", app_version)
    if not base_version:
        raise ValueError(f"Unexpected GUI version: {app_version}")
    return f"{base_version[0]}.r{commit_count}.g{revision[:12]}"


def stage_package(database, release_assets):
    current = indexed_packages(database).get(NAME)
    with tempfile.TemporaryDirectory(dir=database.parent) as directory:
        work = Path(directory)
        source = work / "source"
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
        subprocess.run(
            ["git", "-C", source, "archive", "--format=tar.gz", f"--prefix={NAME}/", "-o", archive, revision],
            check=True,
        )
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        env = {
            **os.environ,
            "PKGEXT": ".pkg.tar.zst",
            "WALLPAPERENGINE_GUI_PKGVER": pkgver,
            "WALLPAPERENGINE_GUI_REVISION": revision,
            "WALLPAPERENGINE_GUI_SHA256": digest,
        }
        package_path = Path(subprocess.check_output(
            ["makepkg", "--packagelist"], cwd=recipe, env=env, text=True
        ).strip())
        match = re.fullmatch(rf"{re.escape(NAME)}-({re.escape(pkgver)}-[0-9.]+)-x86_64\.pkg\.tar\.zst", package_path.name)
        if not match:
            raise ValueError(f"Unexpected package path: {package_path}")
        version = match[1]

        if current:
            order = int(subprocess.check_output(["vercmp", version, current["%VERSION%"]], text=True))
            if order < 0 or (order == 0 and {package_path.name, f"{package_path.name}.sig"} <= release_assets):
                print(f"{NAME}: {version} is already covered by the repository index.", flush=True)
                return

        subprocess.run(["makepkg", "-sc", "--noconfirm"], cwd=recipe, env=env, check=True)
        metadata = set(subprocess.check_output(["bsdtar", "-xOf", package_path, ".PKGINFO"], text=True).splitlines())
        if not {f"pkgname = {NAME}", f"pkgver = {version}", "arch = x86_64"} <= metadata:
            raise ValueError(f"Unexpected metadata in {package_path.name}")
        entries = set(subprocess.check_output(["bsdtar", "-tf", package_path], text=True).splitlines())
        missing = sorted(REQUIRED_ENTRIES - entries)
        if missing:
            raise ValueError(f"Missing expected files in {package_path.name}: {', '.join(missing)}")
        package_path.replace(database.parent / package_path.name)
        print(f"{NAME}: staged {package_path.name} from {revision}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("release_assets", type=Path)
    args = parser.parse_args()
    stage_package(args.database.resolve(), set(args.release_assets.read_text().splitlines()))


if __name__ == "__main__":
    main()
