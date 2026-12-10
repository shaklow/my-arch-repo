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


def git_output(source, *arguments):
    return subprocess.check_output(["git", "-C", source, *arguments], text=True).strip()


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
        app_version = json.loads((source / "package.json").read_text())["version"]
        base_version = re.match(r"[0-9]+\.[0-9]+\.[0-9]+", app_version)
        if not base_version:
            raise ValueError(f"Unexpected GUI version: {app_version}")
        pkgver = f"{base_version[0]}.r{commit_count}.g{revision[:12]}"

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
