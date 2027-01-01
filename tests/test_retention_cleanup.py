from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/retention"))
import cleanup
import preview
from retired_erhai import RETIRED, retirement_names

START = datetime(2026, 12, 18, tzinfo=timezone.utc)
OLD = (START - timedelta(days=40)).isoformat()
FILE = "tool-1-1-aarch64.pkg.tar.zst"
PAIR = {"github": {"entries": [(10, "sha256:a", 200), (11, "sha256:b", 100)],
                  "updated": OLD, "bytes": 300}}


def github(names):
    assets = {}
    for i, name in enumerate(names, 1):
        for suffix in ("", ".sig"):
            stamp = (START - timedelta(days=40 - i)).isoformat()
            assets[name + suffix] = {"id": 2 * i + bool(suffix), "digest": "sha256:abc",
                                    "size": 20, "state": "uploaded",
                                    "created_at": stamp, "updated_at": stamp}
    return assets


def r2(names):
    return {n+s: {"ETag": f"etag{i}{s}", "LastModified": (START - timedelta(days=40 - i)).isoformat(),
                  "Size": 20}
            for i, n in enumerate(names, 1) for s in ("", ".sig")}


class Cleanup(unittest.TestCase):
    def timeline(self, days=14):
        state = {}
        for day in range(days + 1):
            state, eligible = cleanup.advance(state, "same", {FILE: PAIR}, START + timedelta(days=day))
            if day < 14:
                self.assertEqual(eligible, [])
        return state, eligible

    def test_exact_14_days_needs_continuous_observation_not_old_upload(self):
        state, eligible = self.timeline()
        self.assertEqual(eligible, [FILE])

    def test_gap_restarts_but_unrelated_index_change_does_not(self):
        state, _ = self.timeline()
        _, eligible = cleanup.advance(state, "same", {FILE: PAIR}, START + timedelta(days=16))
        self.assertEqual(eligible, [])
        _, eligible = cleanup.advance(state, "new", {FILE: PAIR}, START + timedelta(days=15))
        self.assertEqual(eligible, [FILE])

    def test_rollouts_preserve_only_continuously_unreferenced_pairs(self):
        state = {}
        second = "another-" + FILE
        for day in range(15):
            items = {FILE: PAIR, second: PAIR}
            if day == 7:
                del items[second]
            state, eligible = cleanup.advance(state, str(day), items, START + timedelta(days=day))
        self.assertEqual(eligible, [FILE])

    def test_exact_retired_files_still_require_observation_and_pair_checks(self):
        names = list(cleanup.RETIRED.values())
        self.assertEqual(len(names), 10)
        gh, r = github(names), r2(names)
        candidates = cleanup.search_pairs("aarch64", set(), gh, r)
        self.assertEqual(set(candidates), set(names))
        self.assertEqual(cleanup.advance({}, "first", candidates, START)[1], [])
        self.assertFalse(cleanup.search_pairs("testing/aarch64", set(), gh, r))
        del r[names[1] + ".sig"]
        kept = cleanup.search_pairs("aarch64", {names[0]}, gh, r)
        self.assertEqual(set(kept), set(names[2:]))

    def test_asset_replacement_restarts_and_referenced_file_loses_history(self):
        state, _ = self.timeline()
        new = {"github": {**PAIR["github"], "entries": [(12, "sha256:n", 2)]}}
        _, eligible = cleanup.advance(state, "same", {FILE: new}, START + timedelta(days=15))
        self.assertEqual(eligible, [])
        state, _ = cleanup.advance(state, "same", {}, START + timedelta(days=15))
        _, eligible = cleanup.advance(state, "same", {FILE: PAIR}, START + timedelta(days=16))
        self.assertEqual(eligible, [])

    def test_cross_mirror_protection_and_r2_only_candidates(self):
        names = [f"tool-{i}-1-aarch64.pkg.tar.zst" for i in range(1, 7)]
        gh = github([names[0], names[1], names[4], names[5]])
        r = r2([names[0], names[2], names[3], names[4]])
        result = cleanup.search_pairs("aarch64", {names[1]}, gh, r)
        self.assertEqual(set(result), {names[0], names[2]})
        self.assertIn("r2", result[names[2]])
        self.assertNotIn("github", result[names[2]])

    def test_keep_incomplete_pairs_and_rollback_even_if_many_versions(self):
        names = [f"tool-{i}-1-aarch64.pkg.tar.zst" for i in range(1, 4)]
        rollback = [f"linux-erhai-headers-7.3.7-perpetua-erhai-3-7.3.7-{i}-aarch64.pkg.tar.xz"
                    for i in range(1, 5)]
        r = r2([names[0]])
        del r[names[0]]
        self.assertEqual(cleanup.search_pairs("aarch64", set(), github(names + rollback), r), {})

    def test_perpetua_retirement_preserves_fixed_names(self):
        packages = {"erhai-boot": {}}
        legacy = set()
        for rev in (3, 4):
            suffix = f"1_epoch_7.3.7-{rev}-aarch64.pkg.tar.xz"
            for base in ("linux-erhai", "linux-erhai-headers"):
                name = f"{base}-7.3.7-perpetua-erhai-{rev}"
                packages[name] = {"%FILENAME%": f"{name}-{suffix}"}
                legacy.add(name)
                for fixed in (base, base.replace("linux-erhai", "linux-erhai-testing")):
                    packages[fixed] = {"%FILENAME%": f"{fixed}-{suffix}"}
            self.assertEqual(retirement_names(packages), sorted(legacy))

    def test_retirement_scope_and_dependency_check(self):
        packages = {n: {} for n in ("linux-erhai", "linux-erhai-headers", "erhai-boot")}
        packages.update({n: {"%FILENAME%": f} for n, f in RETIRED.items()})
        self.assertEqual(retirement_names(packages), sorted(RETIRED))
        legacy = "linux-erhai-7.3.7-perpetua-erhai-1"
        packages["linux-erhai"]["%DEPENDS%"] = legacy + "=1:7.3.7-1"
        with self.assertRaises(ValueError):
            retirement_names(packages)
        packages["linux-erhai"].clear()
        packages[legacy]["%FILENAME%"] = "other-build"
        self.assertNotIn(legacy, retirement_names(packages))
        del packages["erhai-boot"]
        with self.assertRaises(ValueError):
            retirement_names(packages)

    def test_retirement_preview_matches_cleanup(self):
        names = list(RETIRED.values())
        assets = github(names)
        for name, asset in assets.items():
            asset["name"] = name
        previewed = preview.plan(assets, {names[0]}, START, "aarch64", prefix="aarch64")
        self.assertEqual({row["file"] for row in previewed}, set(names[1:]))
        self.assertFalse(list(preview.plan(assets, set(), START, "aarch64", prefix="testing/aarch64")))

    def test_still_present_after_delete_fails(self):
        tag = "packages-aarch64"
        assets = github([FILE])
        entry = cleanup.search_pairs("aarch64", set(), assets, {})
        pair = {"entries": [(assets[n]["id"], assets[n]["digest"], assets[n]["size"])
                            for n in (FILE, FILE + ".sig")]}
        with patch.object(cleanup, "asset_list", return_value=assets), \
             patch.object(cleanup, "subprocess") as cli, patch.object(cleanup, "r2_assets", return_value={}):
            with self.assertRaisesRegex(ValueError, "still exists"):
                cleanup.purge("aarch64", FILE, {"github": pair})
            self.assertEqual(cli.run.call_count, 2)

    def test_first_apply_only_writes_observation_no_delete(self):
        with tempfile.TemporaryDirectory() as dp, \
             patch.object(cleanup, "active_publication", return_value=False), \
             patch.object(cleanup, "read_state", return_value={}), \
             patch.object(cleanup, "scan", return_value={"aarch64": ("g", {FILE: PAIR})}), \
             patch.object(cleanup, "put") as put, patch.object(cleanup, "purge") as purge:
            root = Path(dp)
            report = cleanup.execute(root, root / "state.json", True)
            self.assertEqual(report["deleted"], [])
            put.assert_called_once()
            purge.assert_not_called()

    def test_r2_purge_normalizes_head_object_last_modified(self):
        pair = {
            "r2": {
                "entries": [
                    ('"etag-pkg"', "2026-12-10T12:34:56.789000+00:00", 200),
                    ('"etag-sig"', "2026-12-10T12:34:57.123Z", 100),
                ],
                "updated": "2026-12-10T12:34:57.123000+00:00",
                "bytes": 300,
            }
        }
        heads = {
            f"aarch64/{FILE}": {"ETag": '"etag-pkg"', "LastModified": "2026-12-10T12:34:56+00:00", "ContentLength": 200},
            f"aarch64/{FILE}.sig": {"ETag": '"etag-sig"', "LastModified": "Thu, 10 Dec 2026 12:34:57 GMT", "ContentLength": 100},
        }
        deleted = []

        def fake_aws(cmd, *args):
            key = args[args.index("--key") + 1]
            if cmd == "head-object":
                return heads[key]
            if cmd == "delete-object":
                deleted.append(key)
                return {}
            raise AssertionError(f"unexpected aws call: {cmd} {args}")

        with patch.object(cleanup, "aws", side_effect=fake_aws), \
             patch.object(cleanup, "asset_list", return_value={}), \
             patch.object(cleanup, "r2_assets", return_value={}):
            cleanup.purge("aarch64", FILE, pair)
        self.assertEqual(deleted, [f"aarch64/{FILE}", f"aarch64/{FILE}.sig"])

        heads[f"aarch64/{FILE}"]["LastModified"] = "2026-12-10T12:34:57+00:00"
        with patch.object(cleanup, "aws", side_effect=fake_aws):
            with self.assertRaisesRegex(ValueError, "Object changed"):
                cleanup.purge("aarch64", FILE, pair)


if __name__ == "__main__":
    unittest.main()
