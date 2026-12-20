"""Unit tests for progress.save validation and the monotone merge."""

from __future__ import annotations

import json
import unittest

from fixtures import EPOCH_IDS, deep, fresh_modded, nested_character, pm, progress


def epoch_rank(doc: dict) -> dict:
    return {epoch["id"]: pm.EPOCH_RANK[epoch["state"]] for epoch in doc["epochs"]}


def ascension(doc: dict) -> dict:
    return {entry["id"]: entry["max_ascension"] for entry in doc["character_stats"]}


class ValidationTests(unittest.TestCase):
    def test_accepts_known_schemas(self):
        for schema in (21, 22, 23, 24, 25, 26, 27):
            self.assertEqual(pm.validate_progress(progress(schema=schema)), schema)

    def test_rejects_unknown_schema(self):
        for schema in (20, 28):
            with self.assertRaises(pm.ProgressFormatError):
                pm.validate_progress(progress(schema=schema))

    def test_rejects_unknown_field(self):
        doc = progress()
        doc["new_mystery_field"] = 1
        with self.assertRaisesRegex(pm.ProgressFormatError, "unknown field"):
            pm.validate_progress(doc)

    def test_rejects_wrong_types_and_duplicates(self):
        doc = progress()
        doc["total_unlocks"] = "3"
        with self.assertRaises(pm.ProgressFormatError):
            pm.validate_progress(doc)
        doc = progress()
        doc["enable_ftues"] = 1
        with self.assertRaises(pm.ProgressFormatError):
            pm.validate_progress(doc)
        doc = progress()
        doc["epochs"].append(deep(doc["epochs"][0]))
        with self.assertRaisesRegex(pm.ProgressFormatError, "duplicate"):
            pm.validate_progress(doc)
        doc = progress()
        doc["epochs"][0]["state"] = "half_obtained"
        with self.assertRaisesRegex(pm.ProgressFormatError, "unknown state"):
            pm.validate_progress(doc)

    def test_rejects_layout_of_other_schema(self):
        doc = progress(schema=27)
        doc["character_stats"][0]["total_wins"] = 3  # flat counter in a nested (27) document
        with self.assertRaises(pm.ProgressFormatError):
            pm.validate_progress(doc)
        doc = progress(schema=27)
        doc["character_stats"][0]["standard_stats_multiplayer"] = None  # the game crashes on a null mode
        with self.assertRaises(pm.ProgressFormatError):
            pm.validate_progress(doc)
        doc = progress(schema=25)
        doc["character_stats"][0]["standard_stats"] = None  # nested field in a flat document
        with self.assertRaises(pm.ProgressFormatError):
            pm.validate_progress(doc)

    def test_rejects_bad_bytes(self):
        for data in (b"", b"   ", b"{not json", "日本".encode("utf-16"), b"[]"):
            with self.assertRaises(pm.ProgressFormatError):
                pm.load_progress_bytes(data)

    def test_dump_matches_game_style(self):
        data = pm.dump_progress(progress())
        self.assertTrue(data.startswith(b"{\r\n  \""))
        self.assertFalse(data.endswith(b"\n"))
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        self.assertEqual(pm.load_progress_bytes(data), progress())
        self.assertEqual(pm.load_progress_bytes(b"\xef\xbb\xbf" + data), progress())


class MergeTests(unittest.TestCase):
    def test_without_modded_side_copies_normal(self):
        normal = progress()
        merged, report = pm.merge_progress(normal, None)
        self.assertEqual(merged, normal)
        self.assertFalse(report.not_merged)

    def test_inputs_are_not_mutated(self):
        normal, modded = progress(), fresh_modded(schema=25)
        before = (json.dumps(normal), json.dumps(modded))
        pm.merge_progress(normal, modded)
        self.assertEqual((json.dumps(normal), json.dumps(modded)), before)

    def test_fresh_modded_side_gets_normal_progress(self):
        normal, modded = progress(), fresh_modded(schema=21)
        merged, report = pm.merge_progress(normal, modded)
        self.assertEqual(ascension(merged), ascension(normal))
        self.assertEqual(epoch_rank(merged), epoch_rank(normal))
        self.assertEqual(merged["schema_version"], 25)
        self.assertEqual(merged["unique_id"], "modded-1111")
        self.assertIn("multiplayer_warning", merged["ftue_completed"])
        self.assertEqual(merged["current_score"], normal["current_score"])  # pair rule: normal has more unlocks
        self.assertTrue(merged["enable_ftues"])  # preferences follow the normal side
        self.assertEqual(report.not_merged, [])

    def test_never_regresses_either_side_same_schema(self):
        normal = progress(schema=25)
        modded = progress(
            schema=25,
            unique_id="modded-2",
            ascensions={"CHARACTER.IRONCLAD": 1, "CHARACTER.SILENT": 5, "CHARACTER.DEFECT": 2},
            revealed=["NEOW_EPOCH", "DEFECT1_EPOCH", "IRONCLAD2_EPOCH"],
            discovered_cards=["CARD.ZAP"],
            unlocked_achievements=[{"achievement": "FIRST_WIN", "unlock_time": 9}],
            floors_climbed=999,
            card_stats=[{"id": "CARD.ZAP", "times_lost": 0, "times_picked": 9, "times_skipped": 0, "times_won": 1}],
        )
        merged, report = pm.merge_progress(normal, modded)
        for source in (normal, modded):
            for eid, rank in epoch_rank(source).items():
                self.assertGreaterEqual(epoch_rank(merged)[eid], rank)
            for cid, level in ascension(source).items():
                self.assertGreaterEqual(ascension(merged)[cid], level)
            for key in pm.DISCOVERED_KEYS + ("ftue_completed",):
                self.assertTrue(set(source[key]) <= set(merged[key]), key)
        self.assertEqual(ascension(merged)["CHARACTER.SILENT"], 5)
        self.assertEqual(ascension(merged)["CHARACTER.DEFECT"], 2)
        self.assertEqual(merged["floors_climbed"], 999)
        self.assertIn({"achievement": "FIRST_WIN", "unlock_time": 9}, merged["unlocked_achievements"])
        self.assertIn("CARD.ZAP", [row["id"] for row in merged["card_stats"]])
        self.assertEqual(report.not_merged, [])

    def test_merge_is_idempotent(self):
        normal = progress(schema=25)
        modded = progress(schema=25, unique_id="m", ascensions={"CHARACTER.REGENT": 4}, revealed=["DEFECT1_EPOCH"])
        once, _ = pm.merge_progress(normal, modded)
        twice, report = pm.merge_progress(normal, once)
        self.assertEqual(once, twice)
        self.assertEqual(report.not_merged, [])

    def test_cross_schema_does_not_carry_unknown_ids(self):
        normal = progress(schema=25)
        modded = fresh_modded(schema=21)
        modded["discovered_relics"] = ["RELIC.OLD_NAME"]
        modded["epochs"].append({"id": "REMOVED_EPOCH", "obtain_date": 5, "state": "revealed"})
        merged, report = pm.merge_progress(normal, modded)
        self.assertNotIn("RELIC.OLD_NAME", merged["discovered_relics"])
        self.assertNotIn("REMOVED_EPOCH", [epoch["id"] for epoch in merged["epochs"]])
        self.assertEqual(len(report.not_merged), 2)

    def test_cross_schema_still_keeps_stable_progress(self):
        normal = progress(schema=25, ascensions={"CHARACTER.IRONCLAD": 1})
        modded = progress(schema=21, unique_id="m", ascensions={"CHARACTER.IRONCLAD": 6}, revealed=EPOCH_IDS)
        merged, report = pm.merge_progress(normal, modded)
        self.assertEqual(ascension(merged)["CHARACTER.IRONCLAD"], 6)
        self.assertTrue(all(rank == pm.EPOCH_RANK["revealed"] for rank in epoch_rank(merged).values()))
        self.assertEqual(merged["schema_version"], 25)

    def test_nested_and_flat_layouts(self):
        normal = progress(schema=25, ascensions={"CHARACTER.IRONCLAD": 2})
        modded = progress(schema=27, unique_id="m", ascensions={"CHARACTER.IRONCLAD": 4})
        merged, report = pm.merge_progress(normal, modded)
        self.assertEqual(ascension(merged)["CHARACTER.IRONCLAD"], 4)
        self.assertEqual(merged["schema_version"], 25)
        self.assertNotIn("standard_stats", merged["character_stats"][0])
        self.assertTrue(any("stat layout differs" in item for item in report.not_merged))
        pm.validate_progress(merged)

    def test_nested_same_schema_merges_modes(self):
        normal = progress(schema=27, ascensions={"CHARACTER.IRONCLAD": 2})
        modded = progress(schema=27, unique_id="m", ascensions={"CHARACTER.IRONCLAD": 1})
        modded["character_stats"][0]["standard_stats"]["total_wins"] = 50
        modded["character_stats"][0]["blitz_stats"] = {"total_wins": 1, "total_losses": 0, "fastest_win_time": 10, "best_win_streak": 1, "current_streak": 1, "badges": []}
        merged, report = pm.merge_progress(normal, modded)
        ironclad = merged["character_stats"][0]
        self.assertEqual(ironclad["standard_stats"]["total_wins"], 50)
        self.assertEqual(ironclad["blitz_stats"]["total_wins"], 1)
        self.assertEqual(ironclad["max_ascension"], 2)
        self.assertEqual(report.not_merged, [])

    def test_fastest_win_time_prefers_real_lower_time(self):
        normal = progress(schema=25)
        modded = deep(normal)
        modded["unique_id"] = "m"
        normal["character_stats"][0]["fastest_win_time"] = -1
        modded["character_stats"][0]["fastest_win_time"] = 900
        merged, _ = pm.merge_progress(normal, modded)
        self.assertEqual(merged["character_stats"][0]["fastest_win_time"], 900)
        modded["character_stats"][0]["fastest_win_time"] = -1
        normal["character_stats"][0]["fastest_win_time"] = 700
        merged, _ = pm.merge_progress(normal, modded)
        self.assertEqual(merged["character_stats"][0]["fastest_win_time"], 700)

    def test_unlock_score_moves_as_a_pair(self):
        normal = progress(total_unlocks=3, current_score=10)
        modded = progress(unique_id="m", total_unlocks=4, current_score=1)
        merged, _ = pm.merge_progress(normal, modded)
        self.assertEqual((merged["total_unlocks"], merged["current_score"]), (4, 1))
        modded = progress(unique_id="m", total_unlocks=2, current_score=99)
        merged, _ = pm.merge_progress(normal, modded)
        self.assertEqual((merged["total_unlocks"], merged["current_score"]), (3, 10))

    def test_badges_merge_by_id_and_rarity(self):
        normal = progress(schema=25)
        modded = deep(normal)
        modded["unique_id"] = "m"
        normal["character_stats"][0]["badges"] = [{"id": "ELITE", "count": 2, "rarity": "bronze"}]
        modded["character_stats"][0]["badges"] = [{"id": "ELITE", "count": 5, "rarity": "bronze"}, {"id": "ELITE", "count": 1, "rarity": "silver"}]
        merged, _ = pm.merge_progress(normal, modded)
        self.assertEqual(sorted((b["rarity"], b["count"]) for b in merged["character_stats"][0]["badges"]), [("bronze", 5), ("silver", 1)])

    def test_summary_has_no_unique_id(self):
        summary = pm.progress_summary(progress(unique_id="secret-id"))
        self.assertNotIn("secret-id", json.dumps(summary))
        nested = pm.progress_summary(progress(schema=27))
        self.assertEqual(nested["characters"][0]["id"], "CHARACTER.IRONCLAD")

    def test_nested_fixture_is_valid(self):
        doc = progress(schema=27)
        doc["character_stats"].append(nested_character("CHARACTER.DEFECT", 1, 1, 1))
        pm.validate_progress(doc)


if __name__ == "__main__":
    unittest.main()
