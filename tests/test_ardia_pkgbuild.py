"""Unit tests for pkgbuilds/ardia-arm64 and its signed-manifest GitHub release updater."""

import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/pkgbuilds/update_ardia.py"
RECIPE = ROOT / "pkgbuilds/ardia-arm64"

SPEC = importlib.util.spec_from_file_location("update_ardia", SCRIPT)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def generate_ed25519_keypair(directory):
    priv = Path(directory) / "priv.pem"
    pub = Path(directory) / "pub.pem"
    subprocess.run(
        ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(priv)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["openssl", "pkey", "-in", str(priv), "-pubout", "-out", str(pub)],
        check=True,
        capture_output=True,
    )
    return priv, pub


def sign_manifest(manifest_bytes, priv_key, directory):
    manifest_path = Path(directory) / "manifest.txt"
    sig_path = Path(directory) / "manifest.txt.sig"
    manifest_path.write_bytes(manifest_bytes)
    subprocess.run(
        [
            "openssl",
            "pkeyutl",
            "-sign",
            "-inkey",
            str(priv_key),
            "-rawin",
            "-in",
            str(manifest_path),
            "-out",
            str(sig_path),
        ],
        check=True,
        capture_output=True,
    )
    return sig_path.read_bytes()


def fake_release(version, sha_arm64, size=213_751_224, manifest_bytes=b"", sig_bytes=b"\x00" * 64,
                 draft=False, prerelease=False, include_manifest=True):
    tarball = f"Ardia-{version}-linux-arm64.tar.xz"
    manifest = f"Ardia-{version}-linux-arm64-update.txt"
    if not manifest_bytes:
        manifest_bytes = (
            f"ardia-linux-update 1\n"
            f"version {version}\n"
            f"tarball {tarball} {sha_arm64} {size}\n"
        ).encode("utf-8")
    assets = [
        {
            "name": tarball,
            "size": size,
            "state": "uploaded",
            "digest": f"sha256:{sha_arm64}",
        }
    ]
    if include_manifest:
        assets.extend([
            {
                "name": manifest,
                "size": len(manifest_bytes),
                "state": "uploaded",
                "digest": f"sha256:{hashlib.sha256(manifest_bytes).hexdigest()}",
            },
            {
                "name": f"{manifest}.sig",
                "size": len(sig_bytes),
                "state": "uploaded",
                "digest": f"sha256:{hashlib.sha256(sig_bytes).hexdigest()}",
            },
        ])
    return {
        "tag_name": f"v{version}",
        "draft": draft,
        "prerelease": prerelease,
        "assets": assets,
    }, manifest_bytes, sig_bytes


class ArdiaPkgbuildTests(unittest.TestCase):
    def test_checked_in_recipe_and_srcinfo_are_consistent(self):
        pkgbuild = (RECIPE / "PKGBUILD").read_text(encoding="utf-8")
        srcinfo = (RECIPE / ".SRCINFO").read_text(encoding="utf-8")
        current = MOD.parse_current_pkgbuild(pkgbuild)
        self.assertIn("pkgname=ardia-arm64", pkgbuild)
        self.assertIn("arch=('aarch64')", pkgbuild)
        self.assertIn("provides=('ardia')", pkgbuild)
        self.assertIn("conflicts=('ardia' 'ardia-bin' 'unofficial-ardia-bin')", pkgbuild)
        self.assertIn('chmod 4755 "$pkgdir/usr/lib/ardia/chrome-sandbox"', pkgbuild)
        self.assertIn("dev\\.ardia\\.linux\\.update", pkgbuild)
        self.assertIn("pkgname = ardia-arm64\n", srcinfo)
        self.assertIn("\tarch = aarch64\n", srcinfo)
        self.assertIn(f"\tpkgver = {current['pkgver']}\n", srcinfo)
        self.assertIn(f"\tsha256sums_aarch64 = {current['sha256_aarch64']}\n", srcinfo)
        self.assertTrue(MOD.PUBLIC_KEY.is_file())

    def test_skips_download_when_version_and_digest_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe_dir = Path(tmp) / "ardia-arm64"
            shutil.copytree(RECIPE, recipe_dir)
            current = MOD.parse_current_pkgbuild((recipe_dir / "PKGBUILD").read_text(encoding="utf-8"))
            release, _, _ = fake_release(current["pkgver"], current["sha256_aarch64"])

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
            recipe_dir = Path(tmp) / "ardia-arm64"
            shutil.copytree(RECIPE, recipe_dir)
            current = MOD.parse_current_pkgbuild((recipe_dir / "PKGBUILD").read_text(encoding="utf-8"))
            release, _, _ = fake_release(current["pkgver"], "0" * 64)
            with self.assertRaisesRegex(ValueError, "replaced asset bytes"):
                MOD.update_recipe(recipe_dir=recipe_dir, fetch_release=lambda: release)

    def test_skips_older_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe_dir = Path(tmp) / "ardia-arm64"
            shutil.copytree(RECIPE, recipe_dir)
            current = MOD.parse_current_pkgbuild((recipe_dir / "PKGBUILD").read_text(encoding="utf-8"))
            release, _, _ = fake_release("0.2.52", "1" * 64)
            updated, version, _ = MOD.update_recipe(recipe_dir=recipe_dir, fetch_release=lambda: release)
            self.assertFalse(updated)
            self.assertEqual(version, current["pkgver"])

    def test_rejects_draft_prerelease_and_missing_manifest(self):
        for kwargs, msg in (
            ({"draft": True}, "draft or prerelease"),
            ({"prerelease": True}, "draft or prerelease"),
            ({"include_manifest": False}, "Missing asset"),
        ):
            release, _, _ = fake_release("0.2.54", "a" * 64, **kwargs)
            with self.assertRaisesRegex(ValueError, msg):
                MOD.select_release_assets(release)

    def test_updates_to_newer_version_with_verified_ed25519_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            recipe_dir = tmp_path / "ardia-arm64"
            shutil.copytree(RECIPE, recipe_dir)
            priv, pub = generate_ed25519_keypair(tmp_path)
            sha = "a" * 64
            size = 214_000_000
            version = "0.2.54"
            manifest = (
                f"ardia-linux-update 1\n"
                f"version {version}\n"
                f"tarball Ardia-{version}-linux-arm64.tar.xz {sha} {size}\n"
            ).encode("utf-8")
            sig = sign_manifest(manifest, priv, tmp_path)
            release, _, _ = fake_release(version, sha, size=size, manifest_bytes=manifest, sig_bytes=sig)

            def fake_download(url, _max_bytes):
                return sig if url.endswith(".sig") else manifest

            updated, got_version, got_sha = MOD.update_recipe(
                recipe_dir=recipe_dir,
                fetch_release=lambda: release,
                downloader=fake_download,
                public_key=pub,
            )
            self.assertTrue(updated)
            self.assertEqual(got_version, version)
            self.assertEqual(got_sha, sha)
            new_text = (recipe_dir / "PKGBUILD").read_text(encoding="utf-8")
            self.assertIn(f"pkgver={version}\n", new_text)
            self.assertIn("pkgrel=1\n", new_text)
            self.assertIn(f"sha256sums_aarch64=('{sha}')\n", new_text)

    def test_rejects_bad_manifest_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            recipe_dir = tmp_path / "ardia-arm64"
            shutil.copytree(RECIPE, recipe_dir)
            key1_dir = tmp_path / "key1"
            key2_dir = tmp_path / "key2"
            key1_dir.mkdir()
            key2_dir.mkdir()
            priv, _ = generate_ed25519_keypair(key1_dir)
            _, other_pub = generate_ed25519_keypair(key2_dir)
            sha = "b" * 64
            version = "0.2.54"
            manifest = (
                f"ardia-linux-update 1\n"
                f"version {version}\n"
                f"tarball Ardia-{version}-linux-arm64.tar.xz {sha} 213751224\n"
            ).encode("utf-8")
            sig = sign_manifest(manifest, priv, tmp_path)
            release, _, _ = fake_release(version, sha, manifest_bytes=manifest, sig_bytes=sig)

            def fake_download(url, _max_bytes):
                return sig if url.endswith(".sig") else manifest

            with self.assertRaisesRegex(ValueError, "signature verification failed"):
                MOD.update_recipe(
                    recipe_dir=recipe_dir,
                    fetch_release=lambda: release,
                    downloader=fake_download,
                    public_key=other_pub,
                )

    def test_rejects_manifest_digest_mismatch(self):
        asset = {
            "filename": "Ardia-0.2.54-linux-arm64.tar.xz",
            "size": 1000,
            "sha256": "a" * 64,
        }
        manifest = "ardia-linux-update 1\nversion 0.2.54\ntarball Ardia-0.2.54-linux-arm64.tar.xz " + ("b" * 64) + " 1000\n"
        with self.assertRaisesRegex(ValueError, "sha256"):
            MOD.parse_and_verify_manifest(manifest, "0.2.54", asset)
