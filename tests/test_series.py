import runpy
import sys
import unittest
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(scripts))
stage = runpy.run_path(str(scripts / "stage-erhai.py"))["channel_packages"]


from retired_erhai import PROMOTED_MESA, TESTING, retirement_names


class SeriesTests(unittest.TestCase):
    def setUp(self):
        self.main = {"linux-erhai", "linux-erhai-headers", "erhai-boot", "erhai-boot-switch"}
        self.testing = {"linux-erhai-testing", "linux-erhai-testing-headers"}

    def archive(self, names):
        return dict(unixnu=True, packages=[name + "-1_epoch_7.3.7-4-aarch64.pkg.tar.xz" for name in names])

    def test_mesa_is_main_only(self):
        names = {"mesa", "vulkan-freedreno", "vulkan-swrast", "vulkan-mesa-implicit-layers"}
        artifact = dict(unixnu=True, container="erhai-mesa-a8xx-typed-ssbo-test-packages.tar",
                        packages=[name + "-1:26.3.2-2.3-aarch64.pkg.tar.xz" for name in names])
        self.assertEqual(set(stage("mesa", artifact, "main")), names)
        with self.assertRaises(ValueError):
            stage("mesa", artifact, "testing")
        artifact["packages"][0] = artifact["packages"][0].replace("26.3.2", "26.3.1")
        with self.assertRaises(ValueError):
            stage("mesa", artifact, "main")

    def test_route(self):
        for names in (self.main, self.main | self.testing):
            artifact = self.archive(names)
            self.assertEqual(set(stage("kernel", artifact, "main")), self.main)
            self.assertEqual(set(stage("kernel", artifact, "testing")), names & self.testing)
            self.assertEqual(stage("kernel", artifact, "main")["linux-erhai"][1], "1:7.3.7-4")

    def test_lts_joins_main_with_independent_release(self):
        names = self.main | {"linux-erhai-lts", "linux-erhai-lts-headers"}
        artifact = self.archive(names)
        artifact["packages"] = [p.replace("7.3.7-4", "7.3.7-1") if "-lts-" in p else p
                                for p in artifact["packages"]]
        self.assertEqual(set(stage("kernel", artifact, "main")), names)
        self.assertEqual(stage("kernel", artifact, "testing"), {})
        for invalid in (names - {"linux-erhai-lts-headers"}, names | {"linux-erhai-testing"}):
            with self.assertRaises(ValueError):
                stage("kernel", self.archive(invalid), "main")
        artifact["packages"] = [p.replace("lts-headers-1_epoch", "lts-headers-2_epoch")
                                for p in artifact["packages"]]
        with self.assertRaises(ValueError):
            stage("kernel", artifact, "main")

    def test_retire_testing_preserves_mesa_and_main(self):
        indexed = {k: {"%FILENAME%": v} for k, v in TESTING.items()}
        indexed["mesa"] = {}
        self.assertEqual(retirement_names(indexed), [])
        self.assertEqual(set(retirement_names(indexed, "testing")), self.testing)
        self.assertEqual(retirement_names({"mesa": {}}, "testing"), [])
        indexed["mesa"]["%DEPENDS%"] = "linux-erhai-testing>=1:7.3.7-3"
        with self.assertRaises(ValueError):
            retirement_names(indexed, "testing")
        indexed["mesa"].clear()
        indexed["linux-erhai-testing"]["%FILENAME%"] = "other-build"
        with self.assertRaises(ValueError):
            retirement_names(indexed, "testing")
        del indexed["linux-erhai-testing"]
        with self.assertRaises(ValueError):
            retirement_names(indexed, "testing")

    def test_three_series(self):
        main = self.main | {"linux-erhai-lts", "linux-erhai-lts-headers"}
        artifact = self.archive(main | self.testing)
        self.assertEqual(set(stage("kernel", artifact, "main")), main)
        self.assertEqual(set(stage("kernel", artifact, "testing")), self.testing)
        indexed = {n: {"%VERSION%": "1:7.3.7-8", "%FILENAME%": n + "-1_epoch_7.3.7-8-aarch64.pkg.tar.xz"}
                   for n in self.testing}
        self.assertEqual(retirement_names(indexed, "testing"), [])
        legacy = {n: {"%FILENAME%": n + "-1_26.3.2-2.3-aarch64.pkg.tar.xz"} for n in PROMOTED_MESA}
        self.assertEqual(retirement_names(legacy, "testing"), [])
        self.assertEqual(set(retirement_names(indexed | legacy, "testing")), PROMOTED_MESA)
        legacy.pop("mesa")
        self.assertEqual(retirement_names(indexed | legacy, "testing"), [])
        indexed["linux-erhai-testing"]["%VERSION%"] = "1:7.3.7-3"
        with self.assertRaises(ValueError):
            retirement_names(indexed, "testing")

    def test_bad_pair(self):
        with self.assertRaises(ValueError):
            stage("kernel", self.archive(self.main | {"linux-erhai-testing"}), "main")
        artifact = self.archive(self.main | self.testing)
        artifact["packages"] = [p.replace("testing-headers-1_epoch", "testing-headers-2_epoch")
                                for p in artifact["packages"]]
        with self.assertRaises(ValueError):
            stage("kernel", artifact, "testing")

    def test_testing_only_archive(self):
        artifact = self.archive(self.testing)
        self.assertEqual(set(stage("kernel", artifact, "testing")), self.testing)
        self.assertEqual(stage("kernel", artifact, "main"), {})
        for invalid in (
            {"linux-erhai-testing"},
            self.testing | {"erhai-boot", "erhai-boot-switch"},
        ):
            with self.assertRaises(ValueError):
                stage("kernel", self.archive(invalid), "testing")
        bad = self.archive(self.testing)
        bad["packages"] = [p.replace("testing-headers-1_epoch", "testing-headers-2_epoch")
                           for p in bad["packages"]]
        with self.assertRaises(ValueError):
            stage("kernel", bad, "testing")

    def test_release_inputs_channel_isolation(self):
        import json
        from unittest.mock import patch

        mod = runpy.run_path(str(scripts / "stage-erhai.py"))
        sha = "a" * 40
        digest = "sha256:" + "b" * 64
        releases = [
            {
                "tag_name": "erhai-unixnu-packages-kernel-200-1",
                "draft": False,
                "prerelease": True,
                "body": json.dumps({
                    "revision": sha,
                    "build_run": 200,
                    "packages": [
                        "linux-erhai-testing-1_epoch_7.3.10-2-aarch64.pkg.tar.xz",
                        "linux-erhai-testing-headers-1_epoch_7.3.10-2-aarch64.pkg.tar.xz",
                    ],
                }),
                "assets": [{"name": "packages.zip", "state": "uploaded", "digest": digest}],
            },
            {
                "tag_name": "erhai-unixnu-packages-kernel-150-1",
                "draft": False,
                "prerelease": True,
                "body": json.dumps({
                    "revision": sha,
                    "build_run": 150,
                    "packages": [
                        "linux-erhai-1_epoch_7.3.10-1-aarch64.pkg.tar.xz",
                        "linux-erhai-headers-1_epoch_7.3.10-1-aarch64.pkg.tar.xz",
                        "erhai-boot-1-1-aarch64.pkg.tar.xz",
                        "erhai-boot-switch-1-1-aarch64.pkg.tar.xz",
                    ],
                }),
                "assets": [{"name": "packages.zip", "state": "uploaded", "digest": digest}],
            },
        ]

        def fake_github(path):
            if path.startswith("releases?"):
                return releases
            return {
                "head_sha": sha,
                "head_branch": "arch-erhai-unixnu",
                "conclusion": "success",
                "head_repository": {"full_name": "shaklow/arch-erhai"},
                "event": "push",
                "path": ".github/workflows/build-kernel.yml",
            }

        with patch.dict(mod["release_inputs"].__globals__, {"github_json": fake_github}):
            main_inputs = mod["release_inputs"]({"kernel"}, channel="main")
            testing_inputs = mod["release_inputs"]({"kernel"}, channel="testing")
        self.assertEqual(main_inputs["kernel"]["label"], "erhai-unixnu-packages-kernel-150-1")
        self.assertEqual(testing_inputs["kernel"]["label"], "erhai-unixnu-packages-kernel-200-1")
