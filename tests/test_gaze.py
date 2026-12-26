"""Unit tests for scripts/stage-gaze.py."""

from pathlib import Path
import runpy
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
STAGE = runpy.run_path(str(SCRIPTS / "stage-gaze.py"))


def valid_pkginfo(name, pkgver="0.7.0-1", arch="aarch64", extra_deps=(), drop_deps=()):
    deps = set(STAGE["EXPECTED_DEPENDS"][name])
    deps.update(extra_deps)
    deps.difference_update(drop_deps)
    lines = [f"pkgname = {name}", f"pkgver = {pkgver}", f"arch = {arch}"]
    lines.extend(f"depend = {d}" for d in sorted(deps))
    lines.extend(f"backup = {b}" for b in sorted(STAGE["EXPECTED_BACKUPS"][name]))
    return "\n".join(lines) + "\n"


def valid_listing(name):
    lines = []
    for path in sorted(STAGE["EXPECTED_FILES"][name]):
        size = STAGE["EXPECTED_MIN_SIZES"][name].get(path, 128)
        lines.append(f"-rwxr-xr-x 0 root root {size} Dec 26 00:00 {path}")
    if name == "gaze":
        lines.append("lrwxrwxrwx 0 root root 0 Dec 26 00:00 usr/lib/security/pam_gaze_grosshack.so -> pam_gaze.so")
    return "\n".join(lines) + "\n"


VALID_INSTALL = """function post_install() { :; }
function pre_remove() { :; }
function post_upgrade() { :; }
"""


class GazeTests(unittest.TestCase):
    def test_parse_stable_release(self):
        self.assertEqual(
            STAGE["parse_stable_release"]({"tag_name": "v0.7.0", "draft": False, "prerelease": False}),
            ("v0.7.0", "0.7.0", "0.7.0-1"),
        )
        for bad in (
            {"tag_name": "v0.7.0", "draft": True, "prerelease": False},
            {"tag_name": "v0.7.0", "draft": False, "prerelease": True},
            {"tag_name": "v0.7.0-rc1", "draft": False, "prerelease": False},
            {"tag_name": "0.7.0", "draft": False, "prerelease": False},
        ):
            with self.assertRaises(ValueError):
                STAGE["parse_stable_release"](bad)

    def test_should_skip_and_downgrade_refusal(self):
        def fake_vercmp(new, old):
            to_tuple = lambda v: tuple(int(p) for p in v.replace("-", ".").split("."))
            a, b = to_tuple(new), to_tuple(old)
            return (a > b) - (a < b)

        assets = {
            "gaze-0.7.0-1-aarch64.pkg.tar.zst",
            "gaze-0.7.0-1-aarch64.pkg.tar.zst.sig",
            "gaze-gui-0.7.0-1-aarch64.pkg.tar.zst",
            "gaze-gui-0.7.0-1-aarch64.pkg.tar.zst.sig",
        }
        index = {"gaze": {"%VERSION%": "0.7.0-1"}, "gaze-gui": {"%VERSION%": "0.7.0-1"}}
        self.assertTrue(STAGE["should_skip_build"](index, assets, "0.7.0-1", vercmp=fake_vercmp))
        self.assertFalse(STAGE["should_skip_build"](index, assets, "0.7.0-1", force=True, vercmp=fake_vercmp))
        self.assertFalse(
            STAGE["should_skip_build"]({"gaze": {"%VERSION%": "0.7.0-1"}}, assets, "0.7.0-1", vercmp=fake_vercmp)
        )
        self.assertFalse(
            STAGE["should_skip_build"](index, assets - {"gaze-gui-0.7.0-1-aarch64.pkg.tar.zst.sig"}, "0.7.0-1", vercmp=fake_vercmp)
        )
        with self.assertRaisesRegex(ValueError, "downgrade"):
            STAGE["should_skip_build"](
                {"gaze": {"%VERSION%": "0.8.0-1"}, "gaze-gui": {"%VERSION%": "0.7.0-1"}},
                assets,
                "0.7.0-1",
                vercmp=fake_vercmp,
            )

    def test_verify_workspace_version(self):
        cargo = '[workspace.package]\nversion = "0.7.0"\n'
        STAGE["verify_workspace_version"](cargo, "0.7.0")
        with self.assertRaises(ValueError):
            STAGE["verify_workspace_version"](cargo, "0.7.1")

    def test_parse_tool_versions_and_checksums(self):
        workflow = "env:\n  JUST_VERSION: 1.61.0\n  NFPM_VERSION: v2.50.0\n"
        self.assertEqual(STAGE["parse_tool_versions"](workflow), ("1.61.0", "v2.50.0"))
        self.assertEqual(STAGE["parse_tool_versions"](""), ("1.60.0", "v2.49.2"))
        digest = "a" * 64
        checksums = f"{digest}  nfpm_2.50.0_Linux_arm64.tar.gz\n"
        self.assertEqual(STAGE["parse_checksum_for"](checksums, "nfpm_2.50.0_Linux_arm64.tar.gz"), digest)
        with self.assertRaises(ValueError):
            STAGE["parse_checksum_for"](checksums, "other.tar.gz")

    def test_verify_package_contents(self):
        gaze_entries = STAGE["verify_package_contents"](
            "gaze", "0.7.0-1", valid_pkginfo("gaze"), valid_listing("gaze"), VALID_INSTALL
        )
        gui_entries = STAGE["verify_package_contents"](
            "gaze-gui", "0.7.0-1", valid_pkginfo("gaze-gui"), valid_listing("gaze-gui")
        )
        self.assertFalse(gaze_entries & gui_entries)

        with self.assertRaisesRegex(ValueError, "opencv"):
            STAGE["verify_package_contents"](
                "gaze", "0.7.0-1", valid_pkginfo("gaze", extra_deps=("opencv>=4.14",)), valid_listing("gaze"), VALID_INSTALL
            )
        with self.assertRaisesRegex(ValueError, "dynamically link OpenCV"):
            STAGE["verify_package_contents"](
                "gaze",
                "0.7.0-1",
                valid_pkginfo("gaze"),
                valid_listing("gaze"),
                VALID_INSTALL,
                opencv_sonames=("libopencv_core.so.414",),
            )
        with self.assertRaisesRegex(ValueError, "missing .INSTALL hooks"):
            STAGE["verify_package_contents"](
                "gaze", "0.7.0-1", valid_pkginfo("gaze"), valid_listing("gaze"), "post_install() { :; }\n"
            )
        with self.assertRaisesRegex(ValueError, "unexpected arch"):
            STAGE["verify_package_contents"](
                "gaze-gui", "0.7.0-1", valid_pkginfo("gaze-gui", arch="x86_64"), valid_listing("gaze-gui")
            )
