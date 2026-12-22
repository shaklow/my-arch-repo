"""The opt-in, native-tested BgPicker release-input contract (never used by stable sources)."""

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

REPO = "shaklow/bgpicker"
BRANCH = "umbriel-arm64"
WORKFLOW = ".github/workflows/arch-package.yml"
PACKAGE = "bgpicker-umbriel"
ARCHES = ("aarch64", "x86_64")
PREFIX = "bgpicker-pacman-v"
POLICY = "bgpicker-native-v1"
VERSION = re.compile(r"[0-9][A-Za-z0-9._+~]*-[0-9]+(?:\.[0-9]+)*")
SHA = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"[a-f0-9]{64}")
MAX_PACKAGE = 128 * 1024 * 1024
MAX_TEXT = 64 * 1024
JOBS = {"Resolve exact source, version and publish eligibility",
        "Stage both tested packages for the signing repository",
        *(f"Arch {arch} pacman" for arch in ARCHES)}


def require(value, reason):
    if not value:
        raise ValueError(f"Invalid BgPicker release input: {reason}")


def newest(api):
    # The source creates immutable rolling inputs in increasing package-version order.
    for page in range(1, 101):
        releases = api(f"releases?per_page=30&page={page}")
        for release in releases:
            if not release["draft"] and release["tag_name"].startswith(PREFIX):
                return release
        if len(releases) < 30:
            return None
    raise ValueError("Too many GitHub release pages to find a BgPicker input")


def identify(release):
    tag = release["tag_name"]
    version = tag.removeprefix(PREFIX)
    commit = release["target_commitish"]
    require(tag.startswith(PREFIX) and VERSION.fullmatch(version) and SHA.fullmatch(commit)
            and release["prerelease"] is True and release["draft"] is False, "tag/commit/status")
    notes = release["body"].splitlines()
    builds = [line for line in notes if line.startswith("Build: ")]
    pattern = r"Build: https://github\.com/shaklow/bgpicker/actions/runs/([1-9][0-9]*)"
    match = re.fullmatch(pattern, builds[0]) if len(builds) == 1 else None
    require(match and notes.count(f"Source: {commit}") == 1, "source/run reference")
    filenames = [f"{PACKAGE}-{version}-{arch}.pkg.tar.zst" for arch in ARCHES]
    expected = set(filenames + ["PKGBUILD", "source.json"])
    assets = {}
    for asset in release["assets"]:
        name = asset["name"]
        limit = MAX_PACKAGE if name in filenames else MAX_TEXT
        require(name in expected and name not in assets and asset["state"] == "uploaded"
                and 0 < asset["size"] <= limit
                and re.fullmatch(r"sha256:[a-f0-9]{64}", asset.get("digest") or ""), "asset: " + name)
        assets[name] = (asset["size"], asset["digest"].split(":")[1])
    require(assets.keys() == expected, "both native packages, source.json and PKGBUILD required")
    return version, commit, int(match[1]), assets


def verify_run(api, release, version, commit, run_id, assets):
    tag = release["tag_name"]
    ref = api(f"git/ref/tags/{tag}")
    require(ref["ref"] == "refs/tags/" + tag and ref["object"]["type"] == "commit"
            and ref["object"]["sha"] == commit, "tag points elsewhere")
    path = f"actions/runs/{run_id}"
    run = api(path)
    require(run["id"] == run_id and run["head_sha"] == commit and run["path"] == WORKFLOW
            and run["head_branch"] == BRANCH and run["event"] in ("push", "workflow_dispatch")
            and run["head_repository"]["full_name"] == run["repository"]["full_name"] == REPO,
            "wrong workflow, event, branch, repository or revision")
    if run["status"] != "completed":
        print(f"{tag}: native workflow has not finished; not importing", flush=True)
        return False
    require(run["conclusion"] == "success", "workflow did not pass")
    # A later push is fine; a run superseded by an unrelated force-push is not.
    comparison = api(f"compare/{commit}...{BRANCH}?per_page=1")
    require(comparison["status"] in ("ahead", "identical") and comparison["behind_by"] == 0
            and comparison["merge_base_commit"]["sha"] == commit, "not on the tracked branch")
    jobs = api(f'{path}/attempts/{int(run["run_attempt"])}/jobs?per_page=100')
    successful = [job["name"] for job in jobs["jobs"] if job["status"] == "completed"
                  and job["conclusion"] == "success" and job["run_id"] == run_id
                  and job["head_sha"] == commit]
    require(jobs["total_count"] == len(jobs["jobs"]) and all(successful.count(j) == 1 for j in JOBS),
            "native build/install or release job missing")
    result = api(path + "/artifacts?per_page=100")
    require(result["total_count"] == len(result["artifacts"]), "incomplete artifact listing")
    for arch in ARCHES:
        checked = [a for a in result["artifacts"] if a["name"].startswith(f"bgpicker-checked-{arch}-")]
        digest = assets[f"{PACKAGE}-{version}-{arch}.pkg.tar.zst"][1]
        require(len(checked) == 1 and checked[0]["name"] == f"bgpicker-checked-{arch}-{digest}"
                and checked[0]["expired"] is False, f"missing or different native-tested bytes ({arch})")
        origin = checked[0]["workflow_run"]
        require(origin["id"] == run_id and origin["head_sha"] == commit and origin["head_branch"] == BRANCH
                and origin["head_repository_id"] == origin["repository_id"] == run["repository"]["id"],
                f"artifact from wrong build ({arch})")
    return True


def verify_manifest(release, version, commit, data, recipe):
    manifest = json.loads(data)
    pkgver, pkgrel = version.rsplit("-", 1)
    digest = manifest["archive_sha256"]
    require(manifest["commit"] == commit and manifest["tag"] == release["tag_name"]
            and manifest["version"] == version and manifest["pkgrel"] == pkgrel
            and DIGEST.fullmatch(digest)
            and release["body"].splitlines().count(f"Source archive SHA-256: {digest}") == 1,
            "source manifest mismatch")
    lines = recipe.decode().splitlines()
    for key, value in (("_commit", commit), ("pkgver", pkgver), ("pkgrel", pkgrel)):
        require([s for s in lines if s.startswith(key + "=")] == [f"{key}={value}"], f"recipe {key}")
    sums = [s for s in lines if s.startswith("sha256sums=")]
    require(len(sums) == 1 and sums[0].startswith(f"sha256sums=('{digest}' "), "recipe source hash")


def verify_package(path, arch, version, recipe_sha):
    def fields(member):
        lines = subprocess.check_output(["bsdtar", "-xOf", path, member], text=True).splitlines()
        result = {}
        for line in lines:
            if " = " in line:
                key, val = line.split(" = ", 1)
                result.setdefault(key, []).append(val)
        return result
    meta = fields(".PKGINFO")
    build = fields(".BUILDINFO")
    require(meta.get("pkgname") == [PACKAGE] and meta.get("pkgver") == [version] and meta.get("arch") == [arch]
            and build.get("pkgname") == [PACKAGE] and build.get("pkgver") == [version]
            and build.get("pkgarch") == [arch] and build.get("pkgbuild_sha256sum") == [recipe_sha],
            "package identity or recipe checksum: " + path.name)
    deps = meta.get("depend", [])
    require("ffmpeg" in deps and "python" in deps and all(
        sum(bool(re.fullmatch(lib + r"\.so=[0-9]+-64", d)) for d in deps) == 1
        for lib in ("libavcodec", "libavformat", "libavutil", "libswscale")), "FFmpeg SONAME dependencies")
    require(not any(re.split(r"[<>=]", d, 1)[0] in {"ffmpeg", "ffmpeg-denial"}
                    for d in meta.get("conflict", []) + meta.get("replaces", [])), "FFmpeg provider conflict")
    elf = subprocess.check_output(["bsdtar", "-xOf", path, "usr/bin/bgpickerctl"])[:20]
    machine = {"x86_64": 62, "aarch64": 183}[arch]
    require(len(elf) == 20 and elf[:6] == b"\x7fELF\x02\x01" and int.from_bytes(elf[18:20], "little") == machine,
            "wrong native ELF binary: " + path.name)


def needs_stage(current, filename, version, digest, published):
    if current:
        order = int(subprocess.check_output(["vercmp", version, current["%VERSION%"]], text=True))
        if order < 0:
            raise ValueError("Refusing to downgrade a signed BgPicker package")
        if order == 0:
            require(current["%FILENAME%"] == filename and current["%SHA256SUM%"] == digest,
                    "published bytes changed without a version increase")
            if {filename, filename + ".sig"} <= published:
                return False
    return True


def stage(source, database, indexed, published, curl):
    require(source["repository"] == REPO and source["packages"] == [PACKAGE] and source["arch"] in ARCHES,
            "this policy is restricted to BgPicker")
    api = lambda path: json.loads(curl(f"https://api.github.com/repos/{REPO}/{path}"))
    release = newest(api)
    if release is None:
        print("No BgPicker native release input yet", flush=True)
        return
    version, commit, run_id, assets = identify(release)
    filename = f"{PACKAGE}-{version}-{source['arch']}.pkg.tar.zst"
    if not needs_stage(indexed.get(PACKAGE), filename, version, assets[filename][1], published):
        # Already authenticated by the existing signed index, even after CI artifacts expire.
        print(f"{filename} already published", flush=True)
        return
    if not verify_run(api, release, version, commit, run_id, assets):
        return
    tag = release["tag_name"]
    with tempfile.TemporaryDirectory(dir=database.parent) as directory:
        folder = Path(directory)
        for name, (size, digest) in assets.items():
            path = folder / name
            curl("--max-filesize", str(size), "--output", path,
                 f"https://github.com/{REPO}/releases/download/{tag}/{name}")
            with path.open("rb") as f:
                actual = hashlib.file_digest(f, "sha256").hexdigest()
            require(path.stat().st_size == size and actual == digest, "asset bytes: " + name)
        verify_manifest(release, version, commit, (folder / "source.json").read_bytes(), (folder / "PKGBUILD").read_bytes())
        for arch in ARCHES:
            verify_package(folder / f"{PACKAGE}-{version}-{arch}.pkg.tar.zst", arch, version, assets["PKGBUILD"][1])
        (folder / filename).replace(database.parent / filename)
    print(f"{filename}: staged native-tested input from {commit}, run {run_id}", flush=True)
