"""Fail-closed fixtures for the sole opt-in prerelease importer."""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import verified_release_input as policy

spec = importlib.util.spec_from_file_location("stage_github_releases", SCRIPTS / "stage-github-releases.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


class NativeInputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "myarchrepo.db.tar.gz"
        self.version = "0.1.0.umbriel1-3.1"

        # The generic retention PR checks run on stock Ubuntu without Arch tools.
        # Uncompressed fixture data and the *explicit* ordering of our fixture versions
        # stand in only for the two OS commands. No production validation is bypassed.
        # The signing workflow requires real bsdtar and libalpm vercmp here.
        has_tar, has_cmp = shutil.which("bsdtar"), shutil.which("vercmp")
        if os.environ.get("BGPICKER_TEST_NATIVE") == "1":
            self.assertTrue(has_tar and has_cmp, "native archive/vercmp commands required")
        else:
            real = policy.subprocess.check_output

            def fixture_command(args, **kwargs):
                if args[0] == "bsdtar" and not has_tar:
                    self.assertEqual(args[1], "-xOf")
                    with tarfile.open(args[2], "r:") as tar:
                        data = tar.extractfile(args[3]).read()
                    return data.decode() if kwargs.get("text") else data
                if args[0] == "vercmp" and not has_cmp:
                    expected = {(self.version, self.version): 0,
                                (self.version, "0.1.0.umbriel1-3.10"): -1,
                                (self.version, "0.1.0.umbriel1-3"): 1}
                    return str(expected[tuple(args[1:])]) + "\n"
                return real(args, **kwargs)

            patcher = mock.patch.object(policy.subprocess, "check_output", side_effect=fixture_command)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.sha = "a" * 40
        self.tag = policy.PREFIX + self.version
        self.source_hash = "2" * 64
        self.run = 987
        self.files = {}
        self.source = {"repository": policy.REPO, "packages": [policy.PACKAGE],
                       "arch": "aarch64", "policy": policy.POLICY}
        self.release = {"draft": False, "prerelease": True, "tag_name": self.tag,
                        "target_commitish": self.sha, "assets": [],
                        "body": f"Source: {self.sha}\nSource archive SHA-256: {self.source_hash}\n"
                                f"Build: https://github.com/{policy.REPO}/actions/runs/{self.run}"}
        manifest = {"tag": self.tag, "commit": self.sha, "version": self.version,
                    "pkgrel": "3.1", "archive_sha256": self.source_hash, "distance": 1}
        self.asset("source.json", json.dumps(manifest).encode())
        recipe = (f"_commit={self.sha}\npkgver=0.1.0.umbriel1\npkgrel=3.1\n"
                  f"sha256sums=('{self.source_hash}' 'fixtures')\n").encode()
        self.recipe_hash = hashlib.sha256(recipe).hexdigest()
        self.asset("PKGBUILD", recipe)
        self.origin = {"id": 987, "head_sha": self.sha, "head_branch": policy.BRANCH,
                       "repository_id": 432, "head_repository_id": 432}
        self.run_info = {"id": 987, "run_attempt": 1, "path": policy.WORKFLOW, "event": "push",
                         "status": "completed", "conclusion": "success", "head_sha": self.sha,
                         "head_branch": policy.BRANCH, "repository": {"full_name": policy.REPO, "id": 432},
                         "head_repository": {"full_name": policy.REPO}}
        self.ref = {"ref": "refs/tags/" + self.tag, "object": {"type": "commit", "sha": self.sha}}
        self.compare = {"status": "ahead", "behind_by": 0, "merge_base_commit": {"sha": self.sha}}
        self.jobs = [{"name": name, "status": "completed", "conclusion": "success",
                      "run_id": 987, "head_sha": self.sha} for name in policy.JOBS]
        self.artifacts = []
        for arch in policy.ARCHES:
            self.package(arch)

    def asset(self, name, data):
        digest = hashlib.sha256(data).hexdigest()
        self.files[name] = data
        self.release["assets"] = [a for a in self.release["assets"] if a["name"] != name]
        self.release["assets"].append({"name": name, "state": "uploaded", "size": len(data),
                                       "digest": "sha256:" + digest})
        return digest

    def package(self, arch, *, machine=None, abi=True, recipe=None, meta_arch=None, conflict=False):
        def entry(key, value): return (key + " = " + value + "\n")
        name = f"{policy.PACKAGE}-{self.version}-{arch}.pkg.tar.zst"
        ident = entry("pkgname", policy.PACKAGE) + entry("pkgver", self.version)
        info = ident + entry("arch", meta_arch or arch) + "depend = ffmpeg\ndepend = python\n"
        if abi:
            info += "".join(f"depend = {lib}.so=55-64\n" for lib in ["libavcodec", "libavutil", "libavformat", "libswscale"])
        if conflict:
            info += "conflict = ffmpeg-denial\n"
        build = ident + entry("pkgarch", arch) + entry("pkgbuild_sha256sum", recipe or self.recipe_hash)
        elf = b"\x7fELF\x02\x01" + b"\0"*12 + (machine or {"aarch64": 183, "x86_64": 62}[arch]).to_bytes(2, "little")
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for member, data in ((".PKGINFO", info.encode()), (".BUILDINFO", build.encode()), ("usr/bin/bgpickerctl", elf)):
                item = tarfile.TarInfo(member)
                item.size = len(data)
                tar.addfile(item, io.BytesIO(data))
        digest = self.asset(name, buf.getvalue())
        pref = f"bgpicker-checked-{arch}-"
        self.artifacts[:] = [a for a in self.artifacts if not a["name"].startswith(pref)]
        self.artifacts.append({"name": pref + digest, "expired": False, "workflow_run": self.origin})

    def curl(self, *args):
        api = f"https://api.github.com/repos/{policy.REPO}/"
        if len(args) == 1:
            endpoint = args[0].removeprefix(api)
            obj = {f"releases?per_page=30&page=1": [self.release],
                   f"git/ref/tags/{self.tag}": self.ref, "actions/runs/987": self.run_info,
                   f"compare/{self.sha}...{policy.BRANCH}?per_page=1": self.compare,
                   "actions/runs/987/attempts/1/jobs?per_page=100": {"total_count": len(self.jobs), "jobs": self.jobs},
                   "actions/runs/987/artifacts?per_page=100": {"total_count": len(self.artifacts), "artifacts": self.artifacts}}[endpoint]
            return json.dumps(obj).encode()
        self.assertEqual(args[0], "--max-filesize")
        self.assertEqual(args[2], "--output")
        name = args[3].name
        self.assertEqual(args[4], f"https://github.com/{policy.REPO}/releases/download/{self.tag}/{name}")
        args[3].write_bytes(self.files[name])
        return b""

    def stage(self, current=None, published=()):
        with mock.patch.object(entry, "curl", self.curl):
            entry.stage_release(self.source, self.db, {policy.PACKAGE: current} if current else {}, set(published))
        return list(self.root.glob("*.pkg.tar.zst"))

    def reject(self):
        with self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(list(self.root.glob("*.pkg.tar.zst")))

    def test_config_is_opt_in_and_both_architectures_stage(self):
        sources = [s for s in json.loads(entry.SOURCES.read_text()) if s["repository"] == policy.REPO]
        self.assertCountEqual(sources, [dict(self.source, arch=a) for a in policy.ARCHES])
        for arch in policy.ARCHES:
            self.source["arch"] = arch
            staged, = self.stage()
            self.assertEqual(staged.name, f"{policy.PACKAGE}-{self.version}-{arch}.pkg.tar.zst")
            self.assertEqual(staged.read_bytes(), self.files[staged.name])
            staged.unlink()

    def test_other_repositories_still_require_stable(self):
        self.source.pop("policy")
        with mock.patch.object(entry, "curl", return_value=json.dumps(self.release).encode()) as read:
            with self.assertRaisesRegex(ValueError, "stable"):
                entry.stage_release(self.source, self.db, {}, set())
        read.assert_called_once_with("https://api.github.com/repos/shaklow/bgpicker/releases/latest")
        self.source.update(policy=policy.POLICY, repository="someone/other")
        self.reject()

    def test_wrong_tag_branch_workflow_or_result(self):
        for obj, key, bad in [(self.ref["object"], "sha", "d"*40), (self.run_info, "path", "other.yml"),
                              (self.run_info, "head_branch", "main"), (self.run_info, "event", "pull_request"),
                              (self.run_info["head_repository"], "full_name", "fork/bgpicker"),
                              (self.run_info, "head_sha", "f"*40), (self.run_info, "conclusion", "failure"),
                              (self.compare, "status", "diverged"), (self.jobs[0], "conclusion", "skipped")]:
            with self.subTest(key=key), mock.patch.dict(obj, {key: bad}):
                self.reject()
        with mock.patch.dict(self.run_info, status="in_progress"):
            self.assertEqual(self.stage(), [])

    def test_missing_tampered_or_ambiguous_peer(self):
        key = next(a for a in self.release["assets"] if "x86_64.pkg" in a["name"])
        with mock.patch.dict(self.release, assets=[a for a in self.release["assets"] if a is not key]):
            self.reject()
        with mock.patch.dict(self.release, assets=self.release["assets"] + [key]):
            self.reject()
        with mock.patch.dict(key, digest="sha256:" + "b"*64):
            self.reject()
        with mock.patch.dict(self.files, {key["name"]: b"wrong bytes"}):
            self.reject()
        with mock.patch.dict(self.artifacts[0], expired=True):
            self.reject()
        with mock.patch.dict(self.origin, id=111):
            self.reject()

    def test_package_identity_elf_recipe_and_ffmpeg_on_other_arch(self):
        for opts in ({"meta_arch": "aarch64"}, {"machine": 183}, {"recipe": "e"*64},
                     {"abi": False}, {"conflict": True}):
            with self.subTest(opts=opts):
                self.package("x86_64", **opts)
                self.reject()

    def test_manifest_and_note_are_bound(self):
        original = self.files["source.json"]
        for field, value in (("commit", "e"*40), ("tag", "bad"), ("pkgrel", "4"), ("archive_sha256", "3"*64)):
            with self.subTest(field=field):
                manifest = json.loads(original)
                self.asset("source.json", json.dumps(dict(manifest, **{field: value})).encode())
                self.reject()
        self.asset("source.json", original)
        with mock.patch.dict(self.release, body=self.release["body"] + "\nBuild: https://attacker.invalid/"):
            self.reject()

    def test_published_versions_are_idempotent_and_never_replaced_or_downgraded(self):
        name = f"{policy.PACKAGE}-{self.version}-aarch64.pkg.tar.zst"
        current = {"%VERSION%": self.version, "%FILENAME%": name,
                   "%SHA256SUM%": hashlib.sha256(self.files[name]).hexdigest()}
        published = [name, name+".sig"]
        # Native artifact retention expiring doesn't break the signed repo's future scheduled builds.
        with mock.patch.dict(self.artifacts[0], expired=True):
            self.assertEqual(self.stage(current, published), [])
        for modified in ({"%VERSION%": "0.1.0.umbriel1-3.10"}, {"%SHA256SUM%": "0"*64}):
            with self.subTest(modified=modified), self.assertRaises(ValueError):
                self.stage(dict(current, **modified), published)
        self.assertEqual([p.name for p in self.stage(current, [name])], [name])
        (self.root / name).unlink()
        self.assertEqual([p.name for p in self.stage(dict(current, **{"%VERSION%": "0.1.0.umbriel1-3"}), [])], [name])


if __name__ == "__main__":
    unittest.main()
