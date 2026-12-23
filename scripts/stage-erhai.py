"""Stage newer public Arch Erhai packages for repo-add."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

from repo_index import indexed_packages


UPSTREAM = "shaklow/arch-erhai"
SOURCE_WORKFLOWS = {
    "device": {".github/workflows/build-rootfs.yml"},
    "kernel": {".github/workflows/build-kernel.yml", ".github/workflows/package-kernel.yml"},
    "mesa": {".github/workflows/build-mesa.yml"},
}
RELEASE_TAG = re.compile(r"erhai(-unixnu)?-packages-(device|kernel|mesa)-([1-9][0-9]*)-([1-9][0-9]*)")
BOOT_PACKAGES = {"erhai-boot", "erhai-boot-switch"}
PACKAGE = re.compile(
    r"([a-z0-9][a-z0-9_.+-]*)-((?:[0-9]+:)?[A-Za-z0-9_.+~]+-[0-9]+(?:\.[0-9]+)*)"
    r"-(aarch64|any)\.pkg\.tar\.(?:xz|zst)"
)


def github_json(path):
    url = f"https://api.github.com/repos/{UPSTREAM}/{path}"
    return json.loads(subprocess.check_output(
        ["curl", "-fsSL", "--retry", "3", "--max-time", "60", url]
    ))


def release_inputs(groups, channel=None):
    releases = {}
    for page in range(1, 100):
        entries = github_json(f"releases?per_page=100&page={page}")
        for release in entries:
            tag = release["tag_name"]
            match = RELEASE_TAG.fullmatch(tag)
            if not match or release["draft"] or not release["prerelease"]:
                continue
            unixnu, group, run, attempt = match.groups()
            if group not in groups:
                continue
            if group == "kernel" and channel in ("main", "testing"):
                try:
                    pkg_names = json.loads(release["body"]).get("packages", [])
                except (TypeError, ValueError):
                    pkg_names = []
                has_testing = any(p.startswith("linux-erhai-testing-") for p in pkg_names)
                has_main = any(not p.startswith("linux-erhai-testing-") for p in pkg_names)
                if (channel == "testing" and not has_testing) or (channel == "main" and not has_main):
                    continue
            order = (bool(unixnu), int(run), int(attempt))
            if group not in releases or order > releases[group][0]:
                releases[group] = (order, release)
        if len(entries) < 100:
            break
    else:
        raise ValueError("Could not finish listing Arch Erhai releases")

    inputs = {}
    for group, ((unixnu, run_id, _), release) in releases.items():
        tag = release["tag_name"]
        manifest = json.loads(release["body"])
        revision = manifest["revision"]
        build_run = manifest.get("build_run", run_id)
        if type(build_run) is not int or build_run < 1:
            raise ValueError(f"Invalid build run ID for {tag}")
        if unixnu and group == "mesa" and build_run != run_id:
            raise ValueError(f"Mismatched Mesa run ID for {tag}")
        run = github_json(f"actions/runs/{build_run}")
        if (not re.fullmatch(r"[0-9a-f]{40}", revision)
            or run["head_sha"] != revision
            or run["head_branch"] != ("arch-erhai-unixnu" if unixnu else "arch-erhai")
            or (unixnu and run["conclusion"] != "success")
            or run["head_repository"]["full_name"] != UPSTREAM
            or run["event"] not in {"push", "workflow_dispatch"}
            or run["path"] not in SOURCE_WORKFLOWS[group]):
            raise ValueError(f"Unexpected source revision for {tag}")
        asset, = (asset for asset in release["assets"] if asset["name"] == "packages.zip")
        digest = asset.get("digest")
        if asset["state"] != "uploaded" or not digest or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError(f"Missing GitHub asset digest for {tag}")
        inputs[group] = {
            "packages": manifest["packages"],
            "container": manifest.get("container"),
            "sha256": digest.removeprefix("sha256:"),
            "url": f"https://github.com/{UPSTREAM}/releases/download/{tag}/packages.zip",
            "label": tag,
            "unixnu": unixnu,
        }
    return inputs


def package_set(group, artifact):
    packages = {}
    for filename in artifact["packages"]:
        match = PACKAGE.fullmatch(filename)
        if not match:
            raise ValueError(f"Invalid package filename: {filename}")
        name, version, architecture = match.groups()
        # UniXNU artifacts escape the epoch separator for GitHub Actions.
        # Compare and verify against the original version in .PKGINFO.
        if group == "kernel" and name.startswith("linux-erhai"):
            version = re.sub(r"^([0-9]+)_epoch_", r"\1:", version)
        if name in packages or (group != "device" and architecture != "aarch64"):
            raise ValueError(f"Unexpected package in {group}: {filename}")
        packages[name] = (filename, version, architecture)

    names = set(packages)
    if group == "mesa":
        valid = names == {"mesa", "vulkan-freedreno", "vulkan-swrast", "vulkan-mesa-implicit-layers"}
        valid = valid and artifact.get("container") == "erhai-mesa-a8xx-typed-ssbo-test-packages.tar"
        valid = valid and len({version for _, version, _ in packages.values()}) == 1
    elif group == "kernel":
        meta = {"linux-erhai", "linux-erhai-headers"}
        expected = meta | (BOOT_PACKAGES if artifact.get("unixnu") else set())
        # A single verified input may contain both series. Verify the entire
        # archive before publishing both current series in the main database.
        if artifact.get("unixnu"):
            if names == {"linux-erhai-testing", "linux-erhai-testing-headers"}:
                if artifact.get("container") or (
                    packages["linux-erhai-testing"][1] != packages["linux-erhai-testing-headers"][1]
                ):
                    raise ValueError("Invalid kernel/header pair")
                return packages
            for series in ({"linux-erhai"}, {"linux-erhai", "linux-erhai-lts"},
                           {"linux-erhai", "linux-erhai-testing"},
                           {"linux-erhai", "linux-erhai-lts", "linux-erhai-testing"}):
                if names != BOOT_PACKAGES | series | {k + "-headers" for k in series}:
                    continue
                if artifact.get("container") or any(
                    packages[k][1] != packages[k + "-headers"][1] for k in series
                ):
                    raise ValueError("Invalid kernel/header pair")
                return packages
        kernels = {name for name in names - expected
                   if name.startswith("linux-erhai-") and not name.startswith("linux-erhai-headers-")}
        valid = len(kernels) == 1 and names == expected | kernels | {
            name.replace("linux-erhai-", "linux-erhai-headers-", 1) for name in kernels
        }
    else:
        valid = bool(names) and all(name.startswith("erhai-") and not name.endswith("-local")
                                    for name in names)
    if not valid or (group != "mesa" and artifact.get("container")):
        raise ValueError(f"Unexpected set of packages for {group}")
    return packages


def unpack_packages(archive, artifact, stage):
    packages = set(artifact["packages"])
    with zipfile.ZipFile(archive) as zipped:
        if not artifact.get("container"):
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


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def channel_packages(group, artifact, channel):
    packages = package_set(group, artifact)
    if group == "mesa" and channel != "main":
        raise ValueError("Erhai Mesa is restricted to the ARM64 main repository")
    if group != "kernel":
        return packages
    testing = {"linux-erhai-testing", "linux-erhai-testing-headers"}
    return {k: v for k, v in packages.items() if (k in testing) == (channel == "testing")}


def stage_packages(group, artifact, indexed, assets, output, channel):
    label = artifact["label"]
    packages = channel_packages(group, artifact, channel)
    pending = {}
    has_older_version = False
    for name, (filename, version, architecture) in packages.items():
        if group == "device" and name in BOOT_PACKAGES:
            continue
        current = indexed.get(name)
        if current:
            order = int(subprocess.check_output(["vercmp", version, current["%VERSION%"]], text=True))
            if order < 0:
                has_older_version = True
                continue
            if order == 0:
                published = current["%FILENAME%"]
                if published not in assets or f"{published}.sig" not in assets:
                    pending[name] = (published, current["%SHA256SUM%"])
                continue
        # GitHub can normalize punctuation in asset names. Preserve the epoch in .PKGINFO.
        pending[name] = (filename.replace(":", "_"), None)

    if not pending or (group != "device" and has_older_version):
        print(f"{label}: no new eligible versions", flush=True)
        return

    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        archive = stage / "packages.zip"
        subprocess.run(
            ["curl", "-fsSL", "--retry", "3", "--max-time", "120", "--output", archive, artifact["url"]],
            check=True,
        )
        if sha256(archive) != artifact["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {label}")
        unpack_packages(archive, artifact, stage)
        for name, (published, expected_digest) in pending.items():
            filename, version, architecture = packages[name]
            package = stage / filename
            metadata = subprocess.check_output(["bsdtar", "-xOf", package, ".PKGINFO"], text=True)
            for field in (f"pkgname = {name}", f"pkgver = {version}", f"arch = {architecture}"):
                if field not in metadata.splitlines():
                    raise ValueError(f"Unexpected metadata in {filename}: missing {field}")
            if expected_digest and sha256(package) != expected_digest:
                raise ValueError(f"Cannot repair {published} from different bytes with the same version")
        for name, (published, _) in pending.items():
            shutil.move(stage / packages[name][0], output / published)
        print(f"{label}: staged {len(pending)} packages", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel", choices=("main", "testing"))
    parser.add_argument("database", type=Path)
    parser.add_argument("release_assets", type=Path)
    args = parser.parse_args()

    source = Path(__file__).resolve().parents[1] / "pkgs" / "erhai-artifacts.json"
    artifacts = json.loads(source.read_text())[args.channel]
    repo = os.environ["GITHUB_REPOSITORY"]
    assets = set(args.release_assets.read_text().splitlines())
    indexed = indexed_packages(args.database)
    groups = {artifact["group"] for artifact in artifacts} | {"kernel"}
    if args.channel == "main":
        groups.add("mesa")
    automatic_inputs = release_inputs(groups, channel=args.channel)
    if args.channel == "main" and "mesa" in automatic_inputs:
        stage_packages("mesa", automatic_inputs["mesa"], indexed, assets,
                       args.database.parent, args.channel)
    # Testing has no pinned legacy kernel. Only import verified releases.
    if args.channel == "testing" and "kernel" in automatic_inputs:
        stage_packages("kernel", automatic_inputs["kernel"], indexed, assets,
                       args.database.parent, args.channel)
    for pinned in artifacts:
        group = pinned["group"]
        artifact = automatic_inputs.get(group)
        if artifact is None:
            artifact_id = pinned["artifact_id"]
            archive_branch = f"https://raw.githubusercontent.com/{repo}/refs/heads/erhai-build-inputs"
            artifact = {**pinned, "url": f"{archive_branch}/{artifact_id}.zip", "label": str(artifact_id)}
        stage_packages(group, artifact, indexed, assets, args.database.parent, args.channel)


if __name__ == "__main__":
    main()
