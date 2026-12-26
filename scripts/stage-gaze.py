"""Build stable GunduLabs/gaze core packages (gaze, gaze-gui) on ARM64."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import urllib.request

from repo_index import indexed_packages


REPO = "GunduLabs/gaze"
SOURCE_URL = f"https://github.com/{REPO}.git"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
PACKAGE_RELEASE = "1"
ARCH = "aarch64"
PACKAGES = ("gaze", "gaze-gui")
DEFAULT_JUST_VERSION = "1.60.0"
DEFAULT_NFPM_VERSION = "v2.49.2"

# Matches upstream .github/actions/setup-package-host/action.yml (archlinux)
# minus KDE/KCM and locale-only packages because only gaze and gaze-gui are built.
ARCH_BUILD_DEPS = (
    "ca-certificates",
    "clang",
    "cmake",
    "curl",
    "gettext",
    "git",
    "gnupg",
    "gst-plugin-pipewire",
    "gst-plugins-base",
    "gst-plugins-good",
    "gstreamer",
    "gtk4",
    "libadwaita",
    "llvm",
    "openmp",
    "openssl",
    "pam",
    "pkgconf",
    "rust",
    "tpm2-tss",
    "unzip",
    "v4l-utils",
    "zlib",
)

EXPECTED_DEPENDS = {
    "gaze": {"zlib", "pam", "tpm2-tss", "gst-plugins-base", "gst-plugins-good", "gst-plugin-pipewire"},
    "gaze-gui": {"zlib", "gtk4", "libadwaita", "gst-plugins-base", "gst-plugins-good", "gst-plugin-pipewire"},
}
EXPECTED_BACKUPS = {
    "gaze": {"etc/gaze/config.toml", "etc/dbus-1/system.d/com.gundulabs.Gaze.conf"},
    "gaze-gui": set(),
}
EXPECTED_SCRIPTS = {
    "gaze": {"post_install", "pre_remove", "post_upgrade"},
    "gaze-gui": set(),
}
EXPECTED_MIN_SIZES = {
    "gaze": {
        "usr/bin/gazed": 100_000,
        "usr/bin/gaze": 100_000,
        "usr/lib/security/pam_gaze.so": 20_000,
        "usr/lib/gaze/libonnxruntime.so": 1_000_000,
    },
    "gaze-gui": {
        "usr/bin/gaze-gui": 100_000,
    },
}
EXPECTED_FILES = {
    "gaze": {
        "usr/bin/gazed",
        "usr/bin/gaze",
        "etc/gaze/config.toml",
        "etc/dbus-1/system.d/com.gundulabs.Gaze.conf",
        "usr/share/polkit-1/actions/com.gundulabs.gaze.policy",
        "usr/lib/systemd/system/gazed.service",
        "usr/lib/dinit.d/gazed",
        "usr/lib/gaze/gazed-dinit",
        "usr/lib/security/pam_gaze.so",
        "usr/lib/gaze/libonnxruntime.so",
        "usr/share/licenses/gaze/onnxruntime/LICENSE",
        "usr/share/licenses/gaze/onnxruntime/ThirdPartyNotices.txt",
        "usr/share/licenses/gaze/opencv/LICENSE",
        "usr/share/licenses/gaze/opencv/SoftFloat-COPYING.txt",
    },
    "gaze-gui": {
        "usr/bin/gaze-gui",
        "usr/share/applications/com.gundulabs.Gaze.desktop",
        "usr/share/icons/hicolor/scalable/apps/com.gundulabs.Gaze.svg",
        "usr/share/metainfo/com.gundulabs.Gaze.metainfo.xml",
        "usr/share/licenses/gaze-gui/opencv/LICENSE",
        "usr/share/licenses/gaze-gui/opencv/SoftFloat-COPYING.txt",
    },
}
OPENCV_CHECK_BINARIES = {
    "gaze": ("usr/bin/gazed", "usr/bin/gaze"),
    "gaze-gui": ("usr/bin/gaze-gui",),
}


def fetch_bytes(url):
    request = urllib.request.Request(url, headers={"User-Agent": "myarchrepo"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def fetch_latest_release():
    return json.loads(fetch_bytes(RELEASES_API).decode("utf-8"))


def parse_stable_release(release):
    tag = release.get("tag_name", "")
    if release.get("draft") or release.get("prerelease") or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError(f"not a stable Gaze release tag: {tag!r}")
    version = tag[1:]
    return tag, version, f"{version}-{PACKAGE_RELEASE}"


def package_filename(name, pkgver):
    return f"{name}-{pkgver}-{ARCH}.pkg.tar.zst"


def should_skip_build(current_index, release_assets, pkgver, force=False, vercmp=None):
    if vercmp is None:
        def vercmp(new, old):
            return int(subprocess.check_output(["vercmp", new, old], text=True))

    all_current = True
    for name in PACKAGES:
        filename = package_filename(name, pkgver)
        current = current_index.get(name)
        if not current:
            all_current = False
            continue
        order = vercmp(pkgver, current["%VERSION%"])
        if order < 0:
            raise ValueError(f"refusing {name} downgrade from {current['%VERSION%']} to {pkgver}")
        if order > 0 or not ({filename, f"{filename}.sig"} <= release_assets):
            all_current = False
    return all_current and not force


def verify_workspace_version(cargo_toml_text, expected_version):
    data = tomllib.loads(cargo_toml_text)
    actual = str(data.get("workspace", {}).get("package", {}).get("version", ""))
    if actual != expected_version:
        raise ValueError(f"Cargo.toml version {actual!r} does not match release {expected_version!r}")


def parse_tool_versions(cd_workflow_text):
    just_match = re.search(r"^\s*JUST_VERSION:\s*([0-9]+\.[0-9]+\.[0-9]+)\s*$", cd_workflow_text, re.M)
    nfpm_match = re.search(r"^\s*NFPM_VERSION:\s*(v[0-9]+\.[0-9]+\.[0-9]+)\s*$", cd_workflow_text, re.M)
    just_version = just_match.group(1) if just_match else DEFAULT_JUST_VERSION
    nfpm_version = nfpm_match.group(1) if nfpm_match else DEFAULT_NFPM_VERSION
    return just_version, nfpm_version


def parse_checksum_for(checksums_text, filename):
    for line in checksums_text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == filename and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    raise ValueError(f"checksum not found for {filename}")


def install_verified_tarball_binary(url, checksums_url, archive_name, binary_name, dest_dir):
    checksums = fetch_bytes(checksums_url).decode("utf-8")
    expected_sha256 = parse_checksum_for(checksums, archive_name)
    data = fetch_bytes(url)
    actual_sha256 = hashlib.sha256(data).hexdigest()
    if actual_sha256 != expected_sha256:
        raise ValueError(f"sha256 mismatch for {archive_name}: expected {expected_sha256}, got {actual_sha256}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive_path = Path(tmp) / archive_name
        archive_path.write_bytes(data)
        with tarfile.open(archive_path, "r:gz") as tar:
            members = [m for m in tar.getmembers() if m.isfile() and Path(m.name).name == binary_name]
            if len(members) != 1:
                raise ValueError(f"expected one {binary_name} in {archive_name}, found {len(members)}")
            extracted = tar.extractfile(members[0])
            if extracted is None:
                raise ValueError(f"could not read {binary_name} from {archive_name}")
            out_path = dest_dir / binary_name
            out_path.write_bytes(extracted.read())
            out_path.chmod(0o755)
            return out_path


def parse_pkginfo(text):
    meta = {}
    multi = {"depend": [], "backup": []}
    for line in text.splitlines():
        if " = " not in line:
            continue
        key, value = line.split(" = ", 1)
        if key in multi:
            multi[key].append(value)
        else:
            meta[key] = value
    meta["depend"] = set(multi["depend"])
    meta["backup"] = set(multi["backup"])
    return meta


def parse_install_hooks(scriptlet_text):
    return set(re.findall(r"^(?:function\s+)?([a-z_]+)\s*\(\)", scriptlet_text, re.M))


def parse_tar_listing(listing_text):
    files = {}
    symlinks = {}
    for line in listing_text.splitlines():
        parts = line.split()
        if len(parts) < 9:
            continue
        mode = parts[0]
        if mode.startswith("l") and " -> " in line:
            left, target = line.split(" -> ", 1)
            path = left.split()[-1].removeprefix("./").removeprefix("/")
            if not path.startswith("."):
                symlinks[path] = target.strip()
        elif mode.startswith("-"):
            try:
                size = int(parts[4])
            except ValueError:
                continue
            path = " ".join(parts[8:]).removeprefix("./").removeprefix("/")
            if not path.startswith("."):
                files[path] = size
    return files, symlinks


def verify_package_contents(name, pkgver, pkginfo_text, listing_text, install_text="", opencv_sonames=()):
    pkginfo = parse_pkginfo(pkginfo_text)
    if pkginfo.get("pkgname") != name:
        raise ValueError(f"{name}: unexpected pkgname {pkginfo.get('pkgname')!r}")
    if pkginfo.get("pkgver") != pkgver:
        raise ValueError(f"{name}: unexpected pkgver {pkginfo.get('pkgver')!r}, expected {pkgver!r}")
    if pkginfo.get("arch") != ARCH:
        raise ValueError(f"{name}: unexpected arch {pkginfo.get('arch')!r}, expected {ARCH!r}")

    depends = pkginfo["depend"]
    missing_deps = sorted(EXPECTED_DEPENDS[name] - depends)
    if missing_deps:
        raise ValueError(f"{name}: missing runtime dependencies: {', '.join(missing_deps)}")
    bad_deps = sorted(d for d in depends if d.startswith("opencv") or re.search(r"-(dev|devel)$", d))
    if bad_deps:
        raise ValueError(f"{name}: unexpected runtime dependencies: {', '.join(bad_deps)}")

    missing_backups = sorted(EXPECTED_BACKUPS[name] - pkginfo["backup"])
    if missing_backups:
        raise ValueError(f"{name}: missing backup entries: {', '.join(missing_backups)}")

    if EXPECTED_SCRIPTS[name]:
        hooks = parse_install_hooks(install_text)
        missing_hooks = sorted(EXPECTED_SCRIPTS[name] - hooks)
        if missing_hooks:
            raise ValueError(f"{name}: missing .INSTALL hooks: {', '.join(missing_hooks)}")

    files, symlinks = parse_tar_listing(listing_text)
    missing_files = sorted(EXPECTED_FILES[name] - set(files))
    if missing_files:
        raise ValueError(f"{name}: missing files: {', '.join(missing_files)}")
    for path, min_size in EXPECTED_MIN_SIZES[name].items():
        if files[path] < min_size:
            raise ValueError(f"{name}: {path} is {files[path]} bytes, expected >= {min_size}")
    if name == "gaze":
        link_target = symlinks.get("usr/lib/security/pam_gaze_grosshack.so")
        if link_target != "pam_gaze.so":
            raise ValueError(f"gaze: pam_gaze_grosshack.so symlink target is {link_target!r}, expected 'pam_gaze.so'")
    if opencv_sonames:
        raise ValueError(f"{name}: binaries still dynamically link OpenCV: {', '.join(sorted(opencv_sonames))}")

    return set(files) | set(symlinks)


def verify_built_packages(package_paths, pkgver):
    owned = {}
    for name, pkg_path in package_paths.items():
        pkginfo_text = subprocess.check_output(["bsdtar", "-xOf", str(pkg_path), ".PKGINFO"], text=True)
        listing_text = subprocess.check_output(["bsdtar", "-tvf", str(pkg_path)], text=True)
        install_text = ""
        if EXPECTED_SCRIPTS[name]:
            install_text = subprocess.check_output(["bsdtar", "-xOf", str(pkg_path), ".INSTALL"], text=True)
        opencv_sonames = set()
        with tempfile.TemporaryDirectory() as tmp:
            for rel_binary in OPENCV_CHECK_BINARIES[name]:
                binary_bytes = subprocess.check_output(["bsdtar", "-xOf", str(pkg_path), rel_binary])
                binary_path = Path(tmp) / Path(rel_binary).name
                binary_path.write_bytes(binary_bytes)
                headers = subprocess.check_output(["objdump", "-p", str(binary_path)], text=True)
                for match in re.finditer(r"NEEDED\s+(libopencv_\S+)", headers):
                    opencv_sonames.add(match.group(1))
        entries = verify_package_contents(name, pkgver, pkginfo_text, listing_text, install_text, opencv_sonames)
        for entry in entries:
            if entry in owned:
                raise ValueError(f"path {entry} is shipped by both {owned[entry]} and {name}")
            owned[entry] = name


def install_build_tools(source, tools_dir):
    cd_text = (source / ".github/workflows/cd.yml").read_text(encoding="utf-8")
    just_version, nfpm_version = parse_tool_versions(cd_text)

    subprocess.run(
        ["sudo", "pacman", "-S", "--needed", "--noconfirm", *ARCH_BUILD_DEPS],
        check=True,
    )

    just_archive = f"just-{just_version}-aarch64-unknown-linux-musl.tar.gz"
    just_base = f"https://github.com/casey/just/releases/download/{just_version}"
    install_verified_tarball_binary(
        f"{just_base}/{just_archive}",
        f"{just_base}/SHA256SUMS",
        just_archive,
        "just",
        tools_dir,
    )

    nfpm_num = nfpm_version.lstrip("v")
    nfpm_archive = f"nfpm_{nfpm_num}_Linux_arm64.tar.gz"
    nfpm_base = f"https://github.com/goreleaser/nfpm/releases/download/{nfpm_version}"
    install_verified_tarball_binary(
        f"{nfpm_base}/{nfpm_archive}",
        f"{nfpm_base}/checksums.txt",
        nfpm_archive,
        "nfpm",
        tools_dir,
    )


def stage_packages(database, release_assets, force=False):
    release = fetch_latest_release()
    tag, version, pkgver = parse_stable_release(release)
    current_index = indexed_packages(database)
    if should_skip_build(current_index, release_assets, pkgver, force=force):
        print(f"gaze: {pkgver} (gaze, gaze-gui) is already covered by the repository index.", flush=True)
        return

    with tempfile.TemporaryDirectory(dir=database.parent) as directory:
        work = Path(directory)
        source = work / "gaze"
        tools_dir = work / "tools"
        subprocess.run(
            ["git", "clone", "--quiet", "--depth", "1", "--branch", tag, "--no-tags", SOURCE_URL, str(source)],
            check=True,
        )
        verify_workspace_version((source / "Cargo.toml").read_text(encoding="utf-8"), version)
        install_build_tools(source, tools_dir)

        env = {
            **os.environ,
            "PATH": f"{tools_dir}:{os.environ.get('PATH', '')}",
            "LLVM_CONFIG_PATH": "/usr/bin/llvm-config",
            "LIBCLANG_PATH": "/usr/lib",
            "CLANG_PATH": "/usr/bin/clang",
            "CC": "/usr/bin/clang",
            "CXX": "/usr/bin/clang++",
            "CARGO_BUILD_JOBS": "2",
            "RUSTFLAGS": "-Cdebuginfo=0",
            "GAZE_OPENCV": "static",
            "ARCH": ARCH,
            "VERSION": version,
            "PACKAGE_RELEASE": PACKAGE_RELEASE,
            "CARGO_HOME": str(work / "cargo"),
            "ORT_CACHE_DIR": str(work / "ort-cache"),
            "OPENCV_CACHE_DIR": str(work / "opencv-cache"),
        }
        subprocess.run(["just", "build-rust"], cwd=source, env=env, check=True)
        (source / "dist/packages").mkdir(parents=True, exist_ok=True)
        subprocess.run(["just", "_nfpm", "packaging/nfpm/gaze.yaml", "archlinux"], cwd=source, env=env, check=True)
        subprocess.run(["just", "_nfpm", "packaging/nfpm/gui.yaml", "archlinux"], cwd=source, env=env, check=True)

        package_paths = {name: source / "dist/packages" / package_filename(name, pkgver) for name in PACKAGES}
        for name, path in package_paths.items():
            if not path.is_file():
                raise ValueError(f"expected built package not found: {path}")
        verify_built_packages(package_paths, pkgver)

        for name, path in package_paths.items():
            target = database.parent / path.name
            path.replace(target)
            print(f"{name}: staged {target.name} from {REPO} {tag}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("release_assets", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    assets = set(args.release_assets.read_text(encoding="utf-8").splitlines())
    stage_packages(args.database.resolve(), assets, force=args.force)


if __name__ == "__main__":
    main()
