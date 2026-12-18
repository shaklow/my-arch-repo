import importlib.util
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "retention_preview", Path(__file__).resolve().parents[1] / "scripts/retention/preview.py"
)
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)
NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)


def asset(name, day, id=1, changed=None):
    date = f"2026-10-{day:02d}T00:00:00Z"
    return dict(name=name, created_at=date, updated_at=changed or date,
                state="uploaded", size=128, id=id)


def pairs(names):
    result = {}
    for i, name in enumerate(names, 1):
        for suffix in ("", ".sig"):
            result[name + suffix] = asset(name + suffix, i, i)
    return result


class Retention(unittest.TestCase):
    def test_only_older_complete_unreferenced_pairs_are_candidates(self):
        names = [f"some-editor-{i}-1-aarch64.pkg.tar.zst" for i in range(1, 7)]
        assets = pairs(names)
        del assets[names[1] + ".sig"]
        candidates = list(preview.plan(assets, {names[5]}, NOW, "aarch64"))
        self.assertEqual([x["file"] for x in candidates], [names[2], names[0]])
        self.assertEqual(candidates[0]["github_bytes"], 256)
        self.assertEqual(candidates[0]["status"], "needs_14_day_unreferenced_history")

    def test_rollback_pairs_and_non_package_assets_are_not_candidates(self):
        names = [
            f"linux-erhai-headers-7.3.7-perpetua-erhai-3-1_epoch_7.3.7-{i}-aarch64.pkg.tar.xz"
            for i in range(1, 5)
        ]
        assets = pairs(names + ["myarchrepo.db", "myarchrepo.files.tar.gz", "random.zip"])
        self.assertEqual(list(preview.plan(assets, set(), NOW, "aarch64")), [])
        self.assertTrue(preview.PACKAGE.fullmatch(names[0]))

    def test_pair_age_is_based_on_more_recent_of_two_files(self):
        names = [f"tool-{i}-1-x86_64.pkg.tar.zst" for i in range(1, 4)]
        assets = pairs(names)
        assets[names[0] + ".sig"]["updated_at"] = "2026-12-10T00:00:00Z"
        candidate, = preview.plan(assets, set(), NOW, "x86_64")
        self.assertEqual(candidate["days_since_last_asset_change"], 8)
        self.assertEqual(candidate["status"], "too_recent")

    def test_fourteen_day_boundary_is_not_deletion_approval(self):
        names = [f"tool-{i}-1-x86_64.pkg.tar.zst" for i in range(1, 4)]
        assets = pairs(names)
        for name in (names[0], names[0] + ".sig"):
            assets[name]["updated_at"] = "2026-12-04T00:00:00Z"
        candidate, = preview.plan(assets, set(), NOW, "x86_64")
        self.assertEqual(preview.MIN_UNREFERENCED_DAYS, 14)
        self.assertEqual(candidate["days_since_last_asset_change"], 14)
        self.assertEqual(candidate["status"], "needs_14_day_unreferenced_history")

    def test_incomplete_r2_pair_is_not_counted(self):
        names = [f"tool-{i}-1-x86_64.pkg.tar.zst" for i in range(1, 4)]
        assets = pairs(names)
        with patch.object(preview, "signed_indexes", return_value=({}, {})), \
             patch.object(preview, "asset_list", return_value=assets), \
             patch.object(preview, "mirror_size", side_effect=[128, 0]):
            candidate, = preview.inspect("x86_64", None, NOW)["candidate_pairs"]
        self.assertIsNone(candidate["r2_bytes"])

    def test_changed_index_fails_closed(self):
        with patch.object(preview, "signed_indexes", side_effect=[({}, {"a": 1}), ({}, {"a": 2})]), \
             patch.object(preview, "asset_list", return_value={}):
            with self.assertRaisesRegex(ValueError, "changed"):
                preview.inspect("aarch64", None, NOW)

    def test_divergent_signed_mirror_stops_before_asset_classification(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(preview, "bytes_from", side_effect=lambda url: url.encode()), \
             patch.object(preview, "verify"), \
             patch.object(preview, "indexed_packages", return_value={"a": {"%FILENAME%": "a"}}):
            with self.assertRaisesRegex(ValueError, "snapshots differ"):
                preview.signed_indexes("aarch64", Path(tmp))

    def test_active_publication_short_circuits(self):
        with patch.object(preview, "api", return_value={"total_count": 1}) as api:
            self.assertTrue(preview.active_publication())
            api.assert_called_once()

    def test_github_assets_paginate(self):
        first = [dict(name=f"asset-{i}") for i in range(100)]
        with patch.object(preview, "api", side_effect=[{"id": 5}, first, [{"name": "last"}]]):
            self.assertEqual(len(preview.asset_list("packages-aarch64")), 101)


if __name__ == "__main__":
    unittest.main()
