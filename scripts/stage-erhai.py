"""Stage the pinned public Arch Erhai packages for repo-add."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path


def indexed_filenames(database):
    if not database.is_file():
        return set()
    with tarfile.open(database, "r:gz") as archive:
        filenames = set()
        for member in archive:
            if member.isfile() and member.name.endswith("/desc"):
                fields = archive.extractfile(member).read().decode().split("\n\n")
                filenames.update(
                    field.splitlines()[1] for field in fields if field.startswith("%FILENAME%\n")
                )
        return filenames


def unpack_packages(archive, artifact, stage):
    packages = set(artifact["packages"])
    with zipfile.ZipFile(archive) as zipped:
        if "container" not in artifact:
            names = zipped.namelist()
            if set(names) != packages or len(names) != len(packages):
                raise ValueError(f"Unexpected ZIP contents in {archive.name}")
            for package in packages:
                with zipped.open(package) as source, (stage / package).open("xb") as target:
                    shutil.copyfileobj(source, target)
            return

        container = artifact["container"]
        if zipped.namelist() != [container]:
            raise ValueError(f"Unexpected ZIP contents in {archive.name}")
        with zipped.open(container) as source, tarfile.open(fileobj=source, mode="r:") as bundle:
            members = bundle.getmembers()
            if (
                {entry.name for entry in members} != packages | {"SHA256SUMS"}
                or not all(entry.isfile() for entry in members)
                or len(members) != len(packages) + 1
            ):
                raise ValueError(f"Unexpected contents in {container}")
            for entry in members:
                with bundle.extractfile(entry) as unpacked, (stage / entry.name).open("xb") as target:
                    shutil.copyfileobj(unpacked, target)
        sums = (stage / "SHA256SUMS").read_text().splitlines()
        if {line.split(maxsplit=1)[1].strip().lstrip("*") for line in sums} != packages:
            raise ValueError(f"Unexpected checksum manifest in {container}")
        subprocess.run(["sha256sum", "--check", "--strict", "SHA256SUMS"], cwd=stage, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel", choices=("main", "testing"))
    parser.add_argument("database", type=Path)
    parser.add_argument("release_assets", type=Path)
    args = parser.parse_args()

    source = Path(__file__).resolve().parents[1] / "pkgs" / "erhai-artifacts.json"
    artifacts = json.loads(source.read_text())[args.channel]
    repo = os.environ["GITHUB_REPOSITORY"]
    upstream = f"https://raw.githubusercontent.com/{repo}/refs/heads/erhai-build-inputs"
    assets = set(args.release_assets.read_text().splitlines())
    indexed = indexed_filenames(args.database)
    for artifact in artifacts:
        # GitHub can normalize punctuation in asset names. The epoch stays in .PKGINFO.
        published = {name: name.replace(":", "_") for name in artifact["packages"]}
        if all(name in indexed and name in assets and f"{name}.sig" in assets
               for name in published.values()):
            print(f"Erhai artifact {artifact['artifact_id']} is already published", flush=True)
            continue
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            artifact_id = artifact["artifact_id"]
            archive = stage / f"{artifact_id}.zip"
            url = f"{upstream}/{archive.name}"
            subprocess.run(
                ["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "3",
                 "--max-time", "120", "--output", archive, url],
                check=True,
            )
            with archive.open("rb") as downloaded:
                actual = hashlib.file_digest(downloaded, "sha256").hexdigest()
            if actual != artifact["sha256"]:
                raise ValueError(f"SHA-256 mismatch for Erhai artifact {artifact_id}")
            unpack_packages(archive, artifact, stage)
            for package, filename in published.items():
                # repo-add reads package metadata from these digest-verified archives.
                shutil.move(stage / package, args.database.parent / filename)
            print(f"Staged {len(published)} packages from Erhai artifact {artifact_id}", flush=True)


if __name__ == "__main__":
    main()
