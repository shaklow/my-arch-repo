"""Stage pad2pro-face-unlock packages from the project's rolling CI release."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

from repo_index import indexed_packages


SOURCE = "shaklow/px13-face-unlock"
WORKFLOW = ".github/workflows/build.yml"
RELEASE_TAG = "ci-latest"
PACKAGES = (
    "gaze-bridge",
    "gaze-overlay",
    "pad2pro-face-unlock",
    "v4l2loopback-erhai",
    "v4l2loopback-erhai-lts",
    "v4l2loopback-erhai-testing",
)
ARCH = "aarch64"
MAX_PACKAGE_BYTES = 128 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
SHA = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"[a-f0-9]{64}")
PACKAGE_FILE = re.compile(
    r"(?P<name>[a-z0-9][a-z0-9_.+-]*)-"
    r"(?P<version>[0-9][A-Za-z0-9_.+]*?-[0-9]+(?:\.[0-9]+)*)-"
    r"aarch64\.pkg\.tar\.(?:xz|zst)"
)
BUILD_LINE = re.compile(
    rf"Build: https://github\.com/{re.escape(SOURCE)}/actions/runs/([1-9][0-9]*)"
)
KERNEL = re.compile(r"[A-Za-z0-9._+~-]+")


def curl(*arguments):
    return subprocess.check_output(
        ["curl", "-fsSL", "--retry", "3", "--max-time", "120", *arguments]
    )


def github_json(path):
    return json.loads(curl(f"https://api.github.com/repos/{SOURCE}/{path}"))


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def parse_notes(release):
    lines = (release.get("body") or "").splitlines()
    sources = [line[len("Source: "):] for line in lines if line.startswith("Source: ")]
    builds = [line for line in lines if line.startswith("Build: ")]
    kernel_lists = [line[len("Kernels: "):] for line in lines if line.startswith("Kernels: ")]
    single = [line[len("Kernel: "):] for line in lines if line.startswith("Kernel: ")]
    if len(sources) != 1 or len(builds) != 1 or len(kernel_lists) + len(single) != 1:
        raise ValueError("pad2pro release notes need one Source, Build and Kernels line")
    commit = sources[0]
    build = BUILD_LINE.fullmatch(builds[0])
    kernels = [part.strip() for part in (kernel_lists[0] if kernel_lists else single[0]).split(",")]
    if (not SHA.fullmatch(commit) or not build or not kernels
            or any(not KERNEL.fullmatch(kernel) for kernel in kernels)
            or len(set(kernels)) != len(kernels)):
        raise ValueError("invalid pad2pro release provenance")
    return commit, int(build[1]), tuple(sorted(kernels))


def manifest_packages(manifest, commit, run_id, kernels):
    if (not isinstance(manifest, dict)
            or manifest.get("source") != commit
            or manifest.get("run") != run_id
            or manifest.get("kernels") != list(kernels)):
        raise ValueError("pad2pro manifest provenance mismatch")
    entries = manifest.get("packages")
    if not isinstance(entries, list):
        raise ValueError("pad2pro manifest has no package list")
    packages = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("invalid pad2pro manifest entry")
        name = entry.get("name")
        version = entry.get("version")
        filename = entry.get("filename")
        digest = entry.get("sha256")
        size = entry.get("size")
        match = PACKAGE_FILE.fullmatch(filename or "")
        if (name not in PACKAGES or name in packages or not match
                or match["name"] != name or match["version"] != version
                or entry.get("arch") != ARCH
                or not DIGEST.fullmatch(digest or "")
                or type(size) is not int or not 0 < size <= MAX_PACKAGE_BYTES):
            raise ValueError(f"invalid pad2pro package entry: {entry!r}")
        packages[name] = {
            "version": version,
            "filename": filename,
            "sha256": digest,
            "size": size,
        }
    if set(packages) != set(PACKAGES):
        raise ValueError(f"pad2pro manifest must list {sorted(PACKAGES)}")
    return packages


def release_assets(release, packages):
    expected = {package["filename"] for package in packages.values()} | {"manifest.json"}
    assets = {}
    for asset in release.get("assets", []):
        name = asset.get("name")
        if name not in expected:
            continue
        match = re.fullmatch(r"sha256:([a-f0-9]{64})", asset.get("digest") or "")
        limit = MAX_MANIFEST_BYTES if name == "manifest.json" else MAX_PACKAGE_BYTES
        size = asset.get("size")
        if (name in assets or not match or asset.get("state") != "uploaded"
                or type(size) is not int or not 0 < size <= limit):
            raise ValueError(f"invalid pad2pro release asset: {name}")
        assets[name] = (size, match[1])
    if set(assets) != expected:
        raise ValueError("pad2pro release assets incomplete")
    for package in packages.values():
        if assets[package["filename"]] != (package["size"], package["sha256"]):
            raise ValueError(
                f"pad2pro release digest differs from manifest: {package['filename']}"
            )
    return assets


def workflow_ready(run, commit, run_id, api=github_json):
    if (run.get("id") != run_id
            or run.get("head_sha") != commit
            or run.get("head_branch") != "main"
            or run.get("path") != WORKFLOW
            or run.get("event") not in ("push", "workflow_dispatch")
            or (run.get("head_repository") or {}).get("full_name") != SOURCE):
        raise ValueError("unexpected pad2pro build run")
    if run.get("status") != "completed":
        print(f"{SOURCE} run {run_id} has not finished; not importing", flush=True)
        return False
    if run.get("conclusion") != "success":
        raise ValueError(f"{SOURCE} run {run_id} did not pass")
    comparison = api(f"compare/{commit}...main?per_page=1")
    if (comparison.get("status") not in ("ahead", "identical")
            or comparison.get("behind_by") != 0
            or (comparison.get("merge_base_commit") or {}).get("sha") != commit):
        raise ValueError("pad2pro source commit is not on main")
    return True


def pending_packages(packages, indexed, published, vercmp=None):
    if vercmp is None:
        def vercmp(new, old):
            return int(subprocess.check_output(["vercmp", new, old], text=True))
    pending = []
    for name in PACKAGES:
        package = packages[name]
        current = indexed.get(name)
        if current:
            order = vercmp(package["version"], current["%VERSION%"])
            if order < 0:
                raise ValueError(
                    f"refusing {name} downgrade from {current['%VERSION%']} "
                    f"to {package['version']}"
                )
            if order == 0:
                if (current["%FILENAME%"] != package["filename"]
                        or current["%SHA256SUM%"] != package["sha256"]):
                    raise ValueError(
                        f"{name} replaced published bytes without a version increase"
                    )
                if {package["filename"], package["filename"] + ".sig"} <= published:
                    continue
        pending.append(name)
    return pending


def verify_package(path, name, version):
    text = subprocess.check_output(
        ["bsdtar", "-xOf", str(path), ".PKGINFO"], text=True
    )
    fields = set(text.splitlines())
    for field in (f"pkgname = {name}", f"pkgver = {version}", f"arch = {ARCH}"):
        if field not in fields:
            raise ValueError(f"unexpected metadata in {path.name}: missing {field}")


def stage(database, published, api=github_json, curl_fn=curl, vercmp=None):
    release = api(f"releases/tags/{RELEASE_TAG}")
    if (release.get("draft") or not release.get("prerelease")
            or release.get("tag_name") != RELEASE_TAG):
        raise ValueError(f"unexpected {RELEASE_TAG} release status")
    commit, run_id, kernels = parse_notes(release)
    manifests = [asset for asset in release.get("assets", [])
                 if asset.get("name") == "manifest.json"]
    if len(manifests) != 1:
        raise ValueError("pad2pro release has no single manifest.json asset")
    manifest_asset = manifests[0]
    digest = re.fullmatch(r"sha256:([a-f0-9]{64})", manifest_asset.get("digest") or "")
    size = manifest_asset.get("size")
    if (not digest or manifest_asset.get("state") != "uploaded"
            or type(size) is not int or not 0 < size <= MAX_MANIFEST_BYTES):
        raise ValueError("invalid pad2pro manifest.json asset")
    manifest_digest = (size, digest[1])

    with tempfile.TemporaryDirectory(dir=database.parent) as directory:
        folder = Path(directory)
        manifest_path = folder / "manifest.json"
        curl_fn(
            "--max-filesize", str(MAX_MANIFEST_BYTES),
            "--output", str(manifest_path),
            f"https://github.com/{SOURCE}/releases/download/{RELEASE_TAG}/manifest.json",
        )
        if (manifest_path.stat().st_size, sha256(manifest_path)) != manifest_digest:
            raise ValueError("pad2pro manifest.json download failed verification")
        packages = manifest_packages(
            json.loads(manifest_path.read_text()), commit, run_id, kernels
        )
        assets = release_assets(release, packages)
        if assets["manifest.json"] != manifest_digest:
            raise ValueError("pad2pro manifest.json asset mismatch")

        indexed = indexed_packages(database)
        pending = pending_packages(packages, indexed, set(published), vercmp)
        if not pending:
            print(f"{RELEASE_TAG}: pad2pro packages already published", flush=True)
            return
        run = api(f"actions/runs/{run_id}")
        if not workflow_ready(run, commit, run_id, api=api):
            return
        for name in pending:
            package = packages[name]
            target = folder / package["filename"]
            curl_fn(
                "--max-filesize", str(package["size"]),
                "--output", str(target),
                f"https://github.com/{SOURCE}/releases/download/{RELEASE_TAG}/"
                f"{quote(package['filename'], safe='')}",
            )
            if (target.stat().st_size, sha256(target)) != (
                package["size"], package["sha256"]
            ):
                raise ValueError(f"download failed verification: {package['filename']}")
            verify_package(target, name, package["version"])
        for name in pending:
            filename = packages[name]["filename"]
            (folder / filename).replace(database.parent / filename)
    print(
        f"{RELEASE_TAG}: staged {len(pending)} pad2pro packages from {commit}, run {run_id}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("release_assets", type=Path)
    args = parser.parse_args()
    published = set(args.release_assets.read_text().splitlines())
    stage(args.database, published)


if __name__ == "__main__":
    main()
