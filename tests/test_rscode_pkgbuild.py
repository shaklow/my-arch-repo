"""Unit tests for pkgbuilds/rscode-bin-x and its automated GitHub release updater."""

import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/pkgbuilds/update_rscode.py"
RECIPE = ROOT / "pkgbuilds/rscode-bin-x"

SPEC = importlib.util.spec_from_file_location("update_rscode", SCRIPT)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def fake_release(version, sha_x64, sha_arm64, draft=False, prerelease=False, include_arm64=True):
    assets = [
        {
            "name": f"RSCode-{version}-linux-x64.pacman",
            "size": 150_000_000,
            "state": "uploaded",
            "digest": f"sha256:{sha_x64}",
        }
    ]
    if include_arm64:
        assets.append(
            {
                "name": f"RSCode-{version}-linux-arm64.pacman",
                "size": 145_000_000,
                "state": "uploaded",
                "digest": f"sha256:{sha_arm64}",
            }
        )
    return {
        "tag_name": f"v{version}",
        "draft": draft,
        "prerelease": prerelease,
        "assets": assets,
    }


def fake_pkginfo(version, arch, extra_deps=()):
    deps = ["alsa-lib", "glibc", "gtk3", "zstd", *extra_deps]
    dep_lines = "\n".join(f"depend = {d}" for d in deps)
    return (
        "pkgname = rscode\n"
        "pkgbase = rscode\n"
        f"pkgver = {version}-1799999999\n"
        "pkgdesc = Visual Studio Code, rebuilt in Rust\n"
        f"arch = {arch}\n"
        "license = Apache-2.0\n"
        f"{dep_lines}\n"
    )


class RscodePkgbuildTests(unittest.TestCase):
    def test_checked_in_recipe_and_srcinfo_are_consistent(self):
        pkgbuild = (RECIPE / "PKGBUILD").read_text(encoding="utf-8")
        srcinfo = (RECIPE / ".SRCINFO").read_text(encoding="utf-8")
        current = MOD.parse_current_pkgbuild(pkgbuild)
        self.assertIn("pkgname=rscode-bin-x", pkgbuild)
        self.assertIn("provides=('rscode')", pkgbuild)
        self.assertIn("conflicts=('rscode' 'rscode-bin')", pkgbuild)
        self.assertIn('test -L "$pkgdir/usr/bin/rscode" || test -x "$pkgdir/usr/bin/rscode"', pkgbuild)
        self.assertIn('test -x "$pkgdir/usr/share/rscode/bin/rscode"', pkgbuild)
        self.assertIn(f"\tpkgver = {current['pkgver']}\n", srcinfo)
        self.assertIn(f"\tsha256sums_x86_64 = {current['sha256_x86_64']}\n", srcinfo)
        self.assertIn(f"\tsha256sums_aarch64 = {current['sha256_aarch64']}\n", srcinfo)
        self.assertIn("pkgname = rscode-bin-x\n", srcinfo)

    def test_skips_download_when_version_and_digests_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe_dir = Path(tmp) / "rscode-bin-x"
            shutil.copytree(RECIPE, recipe_dir)
            current = MOD.parse_current_pkgbuild((recipe_dir / "PKGBUILD").read_text(encoding="utf-8"))
            release = fake_release(current["pkgver"], current["sha256_x86_64"], current["sha256_aarch64"])

            def fail_download(*_args, **_kwargs):
                raise AssertionError("Should not download when already up to date")

            updated, version, _ = MOD.update_recipe(
                recipe_dir=recipe_dir,
                fetch_release=lambda: release,
                downloader=fail_download,
            )
            self.assertFalse(updated)
            self.assertEqual(version, current["pkgver"])

    def test_rejects_mutated_bytes_for_same_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe_dir = Path(tmp) / "rscode-bin-x"
            shutil.copytree(RECIPE, recipe_dir)
            current = MOD.parse_current_pkgbuild((recipe_dir / "PKGBUILD").read_text(encoding="utf-8"))
            release = fake_release(current["pkgver"], "0" * 64, current["sha256_aarch64"])
            with self.assertRaisesRegex(ValueError, "replaced asset bytes"):
                MOD.update_recipe(recipe_dir=recipe_dir, fetch_release=lambda: release)

    def test_skips_older_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe_dir = Path(tmp) / "rscode-bin-x"
            shutil.copytree(RECIPE, recipe_dir)
            current = MOD.parse_current_pkgbuild((recipe_dir / "PKGBUILD").read_text(encoding="utf-8"))
            release = fake_release("1.150.0.1", "1" * 64, "2" * 64)
            updated, version, _ = MOD.update_recipe(recipe_dir=recipe_dir, fetch_release=lambda: release)
            self.assertFalse(updated)
            self.assertEqual(version, current["pkgver"])

    def test_updates_to_newer_version_and_splits_arch_deps(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe_dir = Path(tmp) / "rscode-bin-x"
            shutil.copytree(RECIPE, recipe_dir)
            sha_x = "a" * 64
            sha_a = "b" * 64
            release = fake_release("1.152.0.1", sha_x, sha_a)
            downloads = []

            def fake_download(url, dest, _size, _sha):
                downloads.append(url)
                dest.write_bytes(MOD.ZSTD_MAGIC + b"placeholder")

            def fake_reader(path):
                if "linux-x64" in path.name:
                    return fake_pkginfo("1.152.0.1", "x86_64", extra_deps=("libxext",))
                return fake_pkginfo("1.152.0.1", "aarch64", extra_deps=("wayland",))

            updated, version, _ = MOD.update_recipe(
                recipe_dir=recipe_dir,
                fetch_release=lambda: release,
                downloader=fake_download,
                pkginfo_reader=fake_reader,
            )
            self.assertTrue(updated)
            self.assertEqual(version, "1.152.0.1")
            self.assertEqual(len(downloads), 2)

            pkgbuild = (recipe_dir / "PKGBUILD").read_text(encoding="utf-8")
            srcinfo = (recipe_dir / ".SRCINFO").read_text(encoding="utf-8")
            self.assertIn("pkgver=1.152.0.1\n", pkgbuild)
            self.assertIn(f"sha256sums_x86_64=('{sha_x}')\n", pkgbuild)
            self.assertIn(f"sha256sums_aarch64=('{sha_a}')\n", pkgbuild)
            self.assertIn("depends_x86_64=('libxext')\n", pkgbuild)
            self.assertIn("depends_aarch64=('wayland')\n", pkgbuild)
            self.assertIn("\tdepends_x86_64 = libxext\n", srcinfo)
            self.assertIn("\tdepends_aarch64 = wayland\n", srcinfo)
            self.assertIn("\tpkgver = 1.152.0.1\n", srcinfo)

    def test_rejects_missing_arch_or_prerelease(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe_dir = Path(tmp) / "rscode-bin-x"
            shutil.copytree(RECIPE, recipe_dir)
            with self.assertRaisesRegex(ValueError, "Missing aarch64 asset"):
                MOD.update_recipe(
                    recipe_dir=recipe_dir,
                    fetch_release=lambda: fake_release("1.152.0.1", "a" * 64, "b" * 64, include_arm64=False),
                )
            with self.assertRaisesRegex(ValueError, "draft or prerelease"):
                MOD.update_recipe(
                    recipe_dir=recipe_dir,
                    fetch_release=lambda: fake_release("1.152.0.1", "a" * 64, "b" * 64, prerelease=True),
                )


if __name__ == "__main__":
    unittest.main()
