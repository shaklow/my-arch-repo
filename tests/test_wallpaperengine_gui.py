"""Unit tests for linux-wallpaperengine-gui Qt/QML packaging and version staging."""

from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
RECIPE = ROOT / "packaging/linux-wallpaperengine-gui"
sys.path.insert(0, str(SCRIPTS))
STAGE = runpy.run_path(str(SCRIPTS / "stage-wallpaperengine-gui.py"))


class WallpaperEngineGuiTests(unittest.TestCase):
    def test_read_app_version_prefers_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / "VERSION").write_text("0.7.2-dev.2f539dc\n", encoding="utf-8")
            (source / "package.json").write_text('{"version": "0.6.2"}\n', encoding="utf-8")
            self.assertEqual(STAGE["read_app_version"](source), "0.7.2-dev.2f539dc")

    def test_read_app_version_falls_back_to_package_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / "package.json").write_text('{"version": "0.6.2-dev"}\n', encoding="utf-8")
            self.assertEqual(STAGE["read_app_version"](source), "0.6.2-dev")

    def test_read_app_version_rejects_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                STAGE["read_app_version"](Path(tmp))

    def test_format_pkgver(self):
        pkgver = STAGE["format_pkgver"]("0.7.2-dev.2f539dc", "450", "345ab5f123456789")
        self.assertEqual(pkgver, "0.7.2.r450.g345ab5f12345")
        with self.assertRaises(ValueError):
            STAGE["format_pkgver"]("invalid", "450", "345ab5f123456789")

    def test_pkgbuild_uses_qt_qml_steps_and_valid_shell_syntax(self):
        pkgbuild_path = RECIPE / "PKGBUILD"
        pkgbuild = pkgbuild_path.read_text(encoding="utf-8")
        subprocess.run(["bash", "-n", str(pkgbuild_path)], check=True)
        for expected in (
            "'qt6-base'",
            "'qt6-declarative'",
            "'qt6-svg'",
            "'qt6-wayland'",
            "'xmake'",
            "'clang'",
            "'lld'",
            "'wayland-utils:",
            'bash "$srcdir/$pkgname/packaging/arch/steps.sh" build "$srcdir/$pkgname"',
            'bash "$srcdir/$pkgname/packaging/arch/steps.sh" package "$srcdir/$pkgname" "$pkgdir"',
            "go test ./...",
        ):
            self.assertIn(expected, pkgbuild)
        for obsolete in ("bun", "dist/linux-unpacked", "chrome-sandbox", "linux-wallpaperengine-gui.desktop"):
            self.assertNotIn(obsolete, pkgbuild)
        self.assertFalse((RECIPE / "linux-wallpaperengine-gui.desktop").exists())
