"""Unit tests for scripts/stage-pad2pro.py."""

from pathlib import Path
import runpy
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
STAGE = runpy.run_path(str(SCRIPTS / "stage-pad2pro.py"))

COMMIT = "a" * 40
KERNELS = (
    "7.3.10-perpetua-erhai-4",
    "7.3.10-perpetua-erhai-lts-4",
    "7.4.0-perpetua-erhai-testing-1",
)
RUN = 1234
KERNELS_LINE = ", ".join(KERNELS)


def package_entries(version="0.1.0-12", main_rev="4.12", test_rev="1.12"):
    return [
        {"name": "gaze-bridge", "version": version, "arch": "aarch64",
         "filename": f"gaze-bridge-{version}-aarch64.pkg.tar.xz",
         "sha256": "1" * 64, "size": 100},
        {"name": "gaze-overlay", "version": version, "arch": "aarch64",
         "filename": f"gaze-overlay-{version}-aarch64.pkg.tar.xz",
         "sha256": "2" * 64, "size": 200},
        {"name": "pad2pro-face-unlock", "version": version, "arch": "aarch64",
         "filename": f"pad2pro-face-unlock-{version}-aarch64.pkg.tar.xz",
         "sha256": "3" * 64, "size": 300},
        {"name": "v4l2loopback-erhai", "version": f"7.3.10-{main_rev}",
         "arch": "aarch64",
         "filename": f"v4l2loopback-erhai-7.3.10-{main_rev}-aarch64.pkg.tar.xz",
         "sha256": "4" * 64, "size": 400},
        {"name": "v4l2loopback-erhai-lts", "version": f"7.3.10-{main_rev}",
         "arch": "aarch64",
         "filename": f"v4l2loopback-erhai-lts-7.3.10-{main_rev}-aarch64.pkg.tar.xz",
         "sha256": "5" * 64, "size": 500},
        {"name": "v4l2loopback-erhai-testing", "version": f"7.4.0-{test_rev}",
         "arch": "aarch64",
         "filename": f"v4l2loopback-erhai-testing-7.4.0-{test_rev}-aarch64.pkg.tar.xz",
         "sha256": "6" * 64, "size": 600},
    ]


def manifest():
    return {"source": COMMIT, "run": RUN, "kernels": list(KERNELS),
            "packages": package_entries()}


def release():
    return {
        "tag_name": "ci-latest",
        "draft": False,
        "prerelease": True,
        "body": (
            "Rolling build from main.\n\n"
            f"Source: {COMMIT}\nKernels: {KERNELS_LINE}\n"
            f"Build: https://github.com/shaklow/px13-face-unlock/actions/runs/{RUN}"
        ),
        "assets": [],
    }


def asset(name, digest, size=100):
    return {"name": name, "state": "uploaded", "size": size,
            "digest": "sha256:" + digest}


class Pad2ProTests(unittest.TestCase):
    def test_parse_notes(self):
        self.assertEqual(STAGE["parse_notes"](release()), (COMMIT, RUN, KERNELS))
        single = release()
        single["body"] = (
            f"Source: {COMMIT}\nKernel: {KERNELS[-1]}\n"
            f"Build: https://github.com/shaklow/px13-face-unlock/actions/runs/{RUN}"
        )
        self.assertEqual(STAGE["parse_notes"](single), (COMMIT, RUN, (KERNELS[-1],)))
        for body in (
            f"Source: {COMMIT}\nKernels: {KERNELS_LINE}\n",
            f"Source: {COMMIT}\nKernels: {KERNELS_LINE}\nBuild: https://github.com/other/repo/actions/runs/1",
            f"Source: nope\nKernels: {KERNELS_LINE}\nBuild: https://github.com/shaklow/px13-face-unlock/actions/runs/{RUN}",
            f"Source: {COMMIT}\nKernels: bad kernel\nBuild: https://github.com/shaklow/px13-face-unlock/actions/runs/{RUN}",
            f"Source: {COMMIT}\nKernels: {KERNELS[0]}, {KERNELS[0]}\nBuild: https://github.com/shaklow/px13-face-unlock/actions/runs/{RUN}",
        ):
            broken = release()
            broken["body"] = body
            with self.subTest(body=body), self.assertRaises(ValueError):
                STAGE["parse_notes"](broken)

    def test_manifest_packages(self):
        packages = STAGE["manifest_packages"](manifest(), COMMIT, RUN, KERNELS)
        self.assertEqual(set(packages), set(STAGE["PACKAGES"]))
        self.assertEqual(
            packages["gaze-bridge"]["filename"],
            "gaze-bridge-0.1.0-12-aarch64.pkg.tar.xz",
        )
        self.assertEqual(
            packages["v4l2loopback-erhai"]["filename"],
            "v4l2loopback-erhai-7.3.10-4.12-aarch64.pkg.tar.xz",
        )
        self.assertEqual(
            packages["v4l2loopback-erhai-testing"]["filename"],
            "v4l2loopback-erhai-testing-7.4.0-1.12-aarch64.pkg.tar.xz",
        )
        for mutate in (
            lambda m: m.update(run=1),
            lambda m: m.update(kernels=list(KERNELS[:-1])),
            lambda m: m["packages"].pop(),
            lambda m: m["packages"].append(dict(m["packages"][0])),
            lambda m: m["packages"][0].update(size=0),
            lambda m: m["packages"][0].update(version="0.1.0-13"),
            lambda m: m["packages"][0].update(filename="gaze-bridge-0.1.0-12-x86_64.pkg.tar.xz"),
            lambda m: m["packages"][0].update(sha256="nope"),
        ):
            broken = manifest()
            broken["packages"] = [dict(entry) for entry in broken["packages"]]
            mutate(broken)
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                STAGE["manifest_packages"](broken, COMMIT, RUN, KERNELS)

    def test_release_assets(self):
        packages = STAGE["manifest_packages"](manifest(), COMMIT, RUN, KERNELS)
        rel = release()
        rel["assets"] = [asset("manifest.json", "7" * 64, 50)] + [
            asset(p["filename"], p["sha256"], p["size"]) for p in packages.values()
        ]
        assets = STAGE["release_assets"](rel, packages)
        self.assertEqual(assets["manifest.json"], (50, "7" * 64))
        rel["assets"][1]["digest"] = "sha256:" + "f" * 64
        with self.assertRaises(ValueError):
            STAGE["release_assets"](rel, packages)
        rel["assets"].pop()
        with self.assertRaises(ValueError):
            STAGE["release_assets"](rel, packages)

    def test_workflow_ready(self):
        run = {"id": RUN, "head_sha": COMMIT, "head_branch": "main",
               "path": ".github/workflows/build.yml", "event": "push",
               "status": "completed", "conclusion": "success",
               "head_repository": {"full_name": "shaklow/px13-face-unlock"}}
        compare = {"status": "identical", "behind_by": 0,
                   "merge_base_commit": {"sha": COMMIT}}
        api = lambda path: compare
        self.assertTrue(STAGE["workflow_ready"](run, COMMIT, RUN, api=api))
        pending = dict(run, status="in_progress", conclusion=None)
        self.assertFalse(STAGE["workflow_ready"](pending, COMMIT, RUN, api=api))
        for mutate in (
            lambda r: r.update(conclusion="failure"),
            lambda r: r.update(head_sha="b" * 40),
            lambda r: r.update(head_branch="feature"),
            lambda r: r.update(event="pull_request"),
            lambda r: r["head_repository"].update(full_name="other/repo"),
        ):
            broken = {**run, "head_repository": dict(run["head_repository"])}
            mutate(broken)
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                STAGE["workflow_ready"](broken, COMMIT, RUN, api=api)
        with self.assertRaises(ValueError):
            STAGE["workflow_ready"](run, COMMIT, RUN,
                                    api=lambda path: dict(compare, behind_by=1))

    def test_pending_packages(self):
        packages = STAGE["manifest_packages"](manifest(), COMMIT, RUN, KERNELS)

        def vercmp(new, old):
            to_tuple = lambda v: tuple(int(x) for x in v.replace("-", ".").split("."))
            a, b = to_tuple(new), to_tuple(old)
            return (a > b) - (a < b)

        self.assertEqual(
            STAGE["pending_packages"](packages, {}, set(), vercmp=vercmp),
            list(STAGE["PACKAGES"]),
        )
        indexed = {
            name: {"%VERSION%": pkg["version"], "%FILENAME%": pkg["filename"],
                   "%SHA256SUM%": pkg["sha256"]}
            for name, pkg in packages.items()
        }
        published = {pkg["filename"] for pkg in packages.values()} | {
            pkg["filename"] + ".sig" for pkg in packages.values()
        }
        self.assertEqual(
            STAGE["pending_packages"](packages, indexed, published, vercmp=vercmp), []
        )
        changed = {**indexed, "gaze-bridge": dict(indexed["gaze-bridge"],
                                                  **{"%SHA256SUM%": "9" * 64})}
        with self.assertRaisesRegex(ValueError, "replaced published bytes"):
            STAGE["pending_packages"](packages, changed, published, vercmp=vercmp)
        newer = {**indexed, "gaze-bridge": dict(indexed["gaze-bridge"],
                                                **{"%VERSION%": "0.1.0-13"})}
        with self.assertRaisesRegex(ValueError, "downgrade"):
            STAGE["pending_packages"](packages, newer, set(), vercmp=vercmp)


if __name__ == "__main__":
    unittest.main()
