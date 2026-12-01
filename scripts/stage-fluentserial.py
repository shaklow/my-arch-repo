"""Stage a tested x86_64 Fluent Serial Assistant package for signing."""

import argparse
import hashlib
import json
import re
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path


SOURCE = "shaklow/FluentSerialAssistant"
WORKFLOW = ".github/workflows/archlinux.yml"
NAME = "fluent-serial-assistant"
MAX_PACKAGE_BYTES = 128 * 1024 * 1024
PACKAGE = re.compile(
    r"fluent-serial-assistant-([0-9]+(?:\.[0-9]+){2,3}\.r[0-9]+\.g([0-9a-f]{12,40})"
    r"-[0-9]+(?:\.[0-9]+)*)-x86_64\.pkg\.tar\.zst"
)


def github_json(path, allow_missing=False):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{SOURCE}/{path}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "myarchrepo"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if allow_missing and error.code == 404:
            return None
        raise


def latest_release():
    result = github_json(
        "actions/workflows/archlinux.yml/runs?branch=main&status=success&per_page=10",
        allow_missing=True,
    )
    if result is None:
        return None
    for run in result["workflow_runs"]:
        revision = run["head_sha"]
        if (
            run["conclusion"] != "success"
            or run["head_branch"] != "main"
            or run["event"] not in {"push", "workflow_dispatch"}
            or run["path"] != WORKFLOW
            or (run.get("head_repository") or {}).get("full_name") != SOURCE
            or not re.fullmatch(r"[0-9a-f]{40}", revision)
        ):
            continue
        tag = f"fluentserial-arch-x86_64-{run['id']}-{run['run_attempt']}"
        release = github_json(f"releases/tags/{tag}", allow_missing=True)
        if release is None:
            continue
        if release["tag_name"] != tag or release["draft"] or not release["prerelease"]:
            raise ValueError(f"Unexpected release status for {tag}")
        assets = [item for item in release["assets"] if item["name"].endswith(".pkg.tar.zst")]
        if len(assets) != 1:
            raise ValueError(f"Expected one package in {tag}")
        asset = assets[0]
        filename = asset["name"]
        match = PACKAGE.fullmatch(filename)
        digest = re.fullmatch(r"sha256:([0-9a-f]{64})", asset.get("digest") or "")
        if (
            not match
            or not revision.startswith(match.group(2))
            or not digest
            or asset["state"] != "uploaded"
            or not 0 < asset["size"] <= MAX_PACKAGE_BYTES
        ):
            raise ValueError(f"Unexpected package asset in {tag}: {filename}")
        return tag, filename, match.group(1), digest.group(1), asset["size"]
    return None


def indexed_package(database):
    if not database.is_file():
        return None
    with tarfile.open(database, "r:gz") as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith("/desc"):
                continue
            with archive.extractfile(member) as entry:
                fields = dict(section.split("\n", 1) for section in entry.read().decode().strip().split("\n\n"))
            if fields["%NAME%"] == NAME:
                return fields
    return None


def stage_package(database, release_assets):
    package = latest_release()
    if not package:
        print("No tested Fluent Serial Assistant release is available yet.", flush=True)
        return
    tag, filename, version, digest, size = package
    current = indexed_package(database)
    if current:
        order = int(subprocess.check_output(["vercmp", version, current["%VERSION%"]], text=True))
        if order < 0:
            print(f"{tag}: a newer version is already published.", flush=True)
            return
        if order == 0:
            published = current["%FILENAME%"]
            if {published, f"{published}.sig"} <= release_assets:
                print(f"{tag}: {version} is already published.", flush=True)
                return
            if published != filename or current["%SHA256SUM%"] != digest:
                raise ValueError(f"Cannot restore {version} from different package bytes")

    with tempfile.TemporaryDirectory(dir=database.parent) as directory:
        candidate = Path(directory) / filename
        subprocess.run(
            ["curl", "-fsSL", "--retry", "3", "--max-time", "120",
             "--max-filesize", str(MAX_PACKAGE_BYTES), "--output", candidate,
             f"https://github.com/{SOURCE}/releases/download/{tag}/{filename}"],
            check=True,
        )
        with candidate.open("rb") as download:
            actual = hashlib.file_digest(download, "sha256").hexdigest()
        if candidate.stat().st_size != size or actual != digest:
            raise ValueError(f"Package download failed digest or size verification: {filename}")
        metadata = set(subprocess.check_output(
            ["bsdtar", "-xOf", candidate, ".PKGINFO"], text=True
        ).splitlines())
        if not {f"pkgname = {NAME}", f"pkgver = {version}", "arch = x86_64"} <= metadata:
            raise ValueError(f"Unexpected package metadata in {filename}")
        candidate.replace(database.parent / filename)
    print(f"{tag}: staged {filename}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("release_assets", type=Path)
    args = parser.parse_args()
    stage_package(args.database, set(args.release_assets.read_text().splitlines()))


if __name__ == "__main__":
    main()
