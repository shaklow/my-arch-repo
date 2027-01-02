"""Unit tests for fluenthmi-studio multi-arch packaging and version staging."""

from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
RECIPE = ROOT / "packaging/fluenthmi-studio"
sys.path.insert(0, str(SCRIPTS))
STAGE = runpy.run_path(str(SCRIPTS / "stage-fluenthmi-studio.py"))


class FluentHmiStudioTests(unittest.TestCase):
    def test_read_app_version_parses_cmake_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / "CMakeLists.txt").write_text(
                'cmake_minimum_required(VERSION 3.21)\n'
                'project(\n'
                '    FluentHMIStudio\n'
                '    VERSION 1.2.3\n'
                '    LANGUAGES C CXX\n'
                ')\n',
                encoding="utf-8",
            )
            self.assertEqual(STAGE["read_app_version"](source), "1.2.3")

    def test_read_app_version_rejects_missing_or_invalid_cmake(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            with self.assertRaises(ValueError):
                STAGE["read_app_version"](source)
            (source / "CMakeLists.txt").write_text("project(Other VERSION 1.0.0)\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                STAGE["read_app_version"](source)

    def test_format_pkgver(self):
        pkgver = STAGE["format_pkgver"]("1.0.0", "142", "922b904601feabcdef")
        self.assertEqual(pkgver, "1.0.0.r142.g922b904601fe")
        with self.assertRaises(ValueError):
            STAGE["format_pkgver"]("dev", "142", "922b904601fe")

    def test_pkgbuild_supports_both_arches_and_modern_deps(self):
        pkgbuild_path = RECIPE / "PKGBUILD"
        pkgbuild = pkgbuild_path.read_text(encoding="utf-8")
        subprocess.run(["bash", "-n", str(pkgbuild_path)], check=True)
        for expected in (
            "arch=('x86_64' 'aarch64')",
            "'libgcc'",
            "'libstdc++'",
            "'qt6-base'",
            "'qt6-svg'",
            "'qt6-serialport'",
            "'xcb-util-cursor'",
            "'libxkbcommon-x11'",
            "FluentHMIStudio",
            "FluentHMIRuntime",
            "FluentHMIMcp",
            "fluenthmi-mcp",
            "libsnap7.so",
            "io.github.txp666.FluentHMIStudio.desktop",
            "512x512/apps/io.github.txp666.FluentHMIStudio.png",
            "ctest --test-dir",
        ):
            self.assertIn(expected, pkgbuild)
        self.assertNotIn("'gcc-libs'", pkgbuild)

    def test_launchers_prefer_wayland_when_available(self):
        pkgbuild = (RECIPE / "PKGBUILD").read_text(encoding="utf-8")
        for binary in ("FluentHMIStudio", "FluentHMIRuntime"):
            marker = f'exec /usr/lib/fluenthmi-studio/{binary} "$@"\n'
            block = [part for part in pkgbuild.split("<<'EOF'\n")[1:] if marker in part][0]
            script_text = block.split("\nEOF\n", 1)[0]
            with tempfile.TemporaryDirectory() as tmp:
                wrapper = Path(tmp) / "app"
                wrapper.write_text('#!/bin/sh\necho "${QT_QPA_PLATFORM-<unset>}"\n', encoding="utf-8")
                wrapper.chmod(0o755)
                script = Path(tmp) / "launcher"
                script.write_text(script_text.replace(f"/usr/lib/fluenthmi-studio/{binary}", str(wrapper)), encoding="utf-8")
                script.chmod(0o755)

                def platform(env):
                    result = subprocess.run([str(script)], env={"PATH": "/usr/bin:/bin", **env},
                                            capture_output=True, text=True, check=True)
                    return result.stdout.strip()

                self.assertEqual(platform({}), "<unset>")
                self.assertEqual(platform({"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}), "wayland;xcb")
                self.assertEqual(platform({"DISPLAY": ":0"}), "xcb")
                self.assertEqual(platform({"QT_QPA_PLATFORM": "offscreen", "WAYLAND_DISPLAY": "wayland-1"}), "offscreen")
