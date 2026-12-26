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
KERNEL = "7.4.0-perpetua-erhai-testing-1"
RUN = 1234
MANIFEST = b'{"source":"a"*40}'


def package_entries(version="0.1.0-12", module_version="7.4.0-1.12"):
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
        {"name": "v4l2loopback-erhai-testing", "version": module_version,
         "arch": "aarch64",
         "filename": f"v4l2loopback-erhai-testing-{module_version}-aarch64.pkg.tar.xz",
         "sha256": "4" * 64, "size": 400},
    ]


def release():
    return {
        "tag_name": "ci-latest",
        "draft": False,
        "prerelease": True,
        "body": (
            "Rolling build from main.\n\n"
            f"Source: {COMMIT}\nKernel: {KERNEL}\n"
            f"Build: https://github.com/shaklow/px13-face-unlock/actions/runs/{RUN}"
        ),
        "assets": [],
    }


def asset(name, digest, size=100):
    return {"name": name, "state": "uploaded", "size": size,
            "digest": "sha256:" + digest}


class Pad2ProTests(unittest.TestCase):
    def test_parse_notes(self):
        self.assertEqual(STAGE["parse_notes"](release()), (COMMIT, RUN, KERNEL))
        for body in (
            f"Source: {COMMIT}\nKernel: {KERNEL}\n",
            f"Source: {COMMIT}\nKernel: {KERNEL}\nBuild: https://github.com/other/repo/actions/runs/1",
            f"Source: nope\nKernel: {KERNEL}\nBuild: https://github.com/shaklow/px13-face-unlock/actions/runs/{RUN}",
            f"Source: {COMMIT}\nKernel: bad kernel\nBuild: https://github.com/shaklow/px13-face-unlock/actions/runs/{RUN}",
        ):
            broken = release()
            broken["body"] = body
            with self.subTest(body=body), self.assertRaises(ValueError):
                STAGE["parse_notes"](broken)

    def test_manifest_packages(self):
        manifest = {"source": COMMIT, "run": RUN, "kernel_release": KERNEL,
                    "packages": package_entries()}
        packages = STAGE["manifest_packages"](manifest, COMMIT, RUN, KERNEL)
        self.assertEqual(set(packages), set(STAGE["PACKAGES"]))
        self.assertEqual(
            packages["gaze-bridge"]["filename"],
            "gaze-bridge-0.1.0-12-aarch64.pkg.tar.xz",
        )
        self.assertEqual(
            packages["v4l2loopback-erhai-testing"]["filename"],
            "v4l2loopback-erhai-testing-7.4.0-1.12-aarch64.pkg.tar.xz",
        )
        for mutate in (
            lambda m: m.update(run=1),
            lambda m: m.update(kernel_release="other"),
            lambda m: m["packages"].pop(),
            lambda m: m["packages"].append(dict(m["packages"][0])),
            lambda m: m["packages"][0].update(size=0),
            lambda m: m["packages"][0].update(version="0.1.0-13"),
            lambda m: m["packages"][0].update(filename="gaze-bridge-0.1.0-12-x86_64.pkg.tar.xz"),
            lambda m: m["packages"][0].update(sha256="nope"),
        ):
            broken = {"source": COMMIT, "run": RUN, "kernel_release": KERNEL,
                      "packages": [dict(entry) for entry in package_entries()]}
            mutate(broken)
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                STAGE["manifest_packages"](broken, COMMIT, RUN, KERNEL)

    def test_release_assets(self):
        manifest = {"source": COMMIT, "run": RUN, "kernel_release": KERNEL,
                    "packages": package_entries()}
        packages = STAGE["manifest_packages"](manifest, COMMIT, RUN, KERNEL)
        rel = release()
        rel["assets"] = [asset("manifest.json", "5" * 64, 50)] + [
            asset(p["filename"], p["sha256"], p["size"]) for p in packages.values()
        ]
        assets = STAGE["release_assets"](rel, packages)
        self.assertEqual(assets["manifest.json"], (50, "5" * 64))
        rel["assets"][1]["sha256"] = "f" * 64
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
        manifest = {"source": COMMIT, "run": RUN, "kernel_release": KERNEL,
                    "packages": package_entries()}
        packages = STAGE["manifest_packages"](manifest, COMMIT, RUN, KERNEL)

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
        published = {
            pkg["filename"] for pkg in packages.values()
        } | {pkg["filename"] + ".sig" for pkg in packages.values()}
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
