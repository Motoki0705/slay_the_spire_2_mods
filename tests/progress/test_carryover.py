"""End-to-end tests of tools/progress/carryover.py on synthetic save folders.

Each test builds its own temporary user folder, Steam Cloud cache and game
folder.  The process check is replaced by a fake list so no real game, Steam or
user profile is involved.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fixtures as fx

import carryover  # noqa: E402  (path set up by fixtures)
import processes  # noqa: E402
import steam_cloud  # noqa: E402


def run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = carryover.main(list(args))
    return code, out.getvalue(), err.getvalue()


class Sandbox:
    def __init__(self, platform: str = "steam", modded="fresh", normal=None, cloud=True, cloud_include=None, cloud_shift=0):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.account = fx.make_account(self.root, platform=platform, modded=modded, normal=normal)
        self.game = fx.make_game(self.root)
        self.steam = fx.make_cloud(self.root, self.account, cloud_include, cloud_shift) if cloud else self.root / "nosteam"
        self.backups = self.root / "backups"

    def close(self):
        self._tmp.cleanup()

    def args(self, *extra: str) -> list[str]:
        return ["--account-dir", str(self.account), "--game-dir", str(self.game), "--steam-dir", str(self.steam), *extra]

    def normal_state(self) -> dict:
        state = {"profile1": fx.snapshot(self.account / "profile1")}
        for name in ("profile.save", "settings.save"):
            path = self.account / name
            stat = path.stat()
            state[name] = (stat.st_size, path.read_bytes(), stat.st_mtime_ns)
        return state

    def modded_state(self) -> dict:
        return fx.snapshot(self.account / "modded")

    def modded_progress(self) -> dict:
        return fx.pm.load_progress_bytes((self.account / "modded/profile1/saves/progress.save").read_bytes())

    def apply(self, *extra: str) -> tuple[int, str, str]:
        return run("apply", *self.args("--execute", "--backup-root", str(self.backups), *extra))

    def backup_dirs(self) -> list[Path]:
        return sorted(self.backups.iterdir()) if self.backups.exists() else []


class CarryoverTestCase(unittest.TestCase):
    def sandbox(self, **kwargs) -> Sandbox:
        box = Sandbox(**kwargs)
        self.addCleanup(box.close)
        patcher = mock.patch.object(processes, "query_processes", lambda: [])
        patcher.start()
        self.addCleanup(patcher.stop)
        return box


class DryRunTests(CarryoverTestCase):
    def test_plan_inspect_and_apply_without_execute_write_nothing(self):
        box = self.sandbox()
        before = fx.snapshot(box.root)
        for command in (["plan", *box.args()], ["inspect", *box.args()], ["apply", *box.args()], ["plan", *box.args("--json")]):
            code, out, _ = run(*command)
            self.assertEqual(code, 0, out)
        self.assertEqual(fx.snapshot(box.root), before)

    def test_plan_output_hides_account_and_profile_ids(self):
        box = self.sandbox()
        code, out, _ = run("plan", *box.args("--json"))
        self.assertEqual(code, 0)
        for secret in (fx.STEAM_ID, "modded-1111", "normal-0000"):
            self.assertNotIn(secret, out)


class ApplyTests(CarryoverTestCase):
    def test_apply_carries_progress_and_keeps_normal_side(self):
        box = self.sandbox()
        normal_before = box.normal_state()
        modded_before = box.modded_state()
        code, out, err = box.apply()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(box.normal_state(), normal_before)
        merged = box.modded_progress()
        normal = fx.pm.load_progress_bytes((box.account / "profile1/saves/progress.save").read_bytes())
        self.assertEqual({c["id"]: c["max_ascension"] for c in merged["character_stats"]}, {c["id"]: c["max_ascension"] for c in normal["character_stats"]})
        self.assertEqual({e["id"]: e["state"] for e in merged["epochs"]}, {e["id"]: e["state"] for e in normal["epochs"]})
        self.assertEqual(merged["unique_id"], "modded-1111")
        self.assertIn("multiplayer_warning", merged["ftue_completed"])
        history = box.account / "modded/profile1/saves/history"
        self.assertEqual(sorted(p.name for p in history.iterdir()), ["1700000001.run", "1700000002.run", "1760000000.run"])
        self.assertFalse((box.account / "modded/profile1/saves/current_run.save").exists())
        self.assertEqual(box.modded_state()["profile1/saves/prefs.save"], modded_before["profile1/saves/prefs.save"])
        self.assertEqual(box.modded_state()["profile1/replays/latest.mcr"], modded_before["profile1/replays/latest.mcr"])
        # the overwritten progress keeps its time, so the game treats it as synced with the cloud
        self.assertEqual((box.account / "modded/profile1/saves/progress.save").stat().st_mtime_ns, modded_before["profile1/saves/progress.save"][2])
        [backup] = box.backup_dirs()
        self.assertEqual(fx.snapshot(backup / "snapshot" / "modded"), modded_before)
        manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "applied")

    def test_second_apply_is_a_no_op(self):
        box = self.sandbox()
        self.assertEqual(box.apply()[0], 0)
        after_first = box.modded_state()
        code, out, _ = box.apply()
        self.assertEqual(code, 0, out)
        self.assertIn("already up to date", out)
        self.assertEqual(box.modded_state(), after_first)
        self.assertEqual(len(box.backup_dirs()), 1)

    def test_rerun_picks_up_new_normal_progress_without_losing_modded_play(self):
        box = self.sandbox()
        self.assertEqual(box.apply()[0], 0)
        merged = box.modded_progress()
        merged["character_stats"][0]["max_ascension"] = 9  # progress made while modded
        path = box.account / "modded/profile1/saves/progress.save"
        mtime = path.stat().st_mtime_ns
        fx.write(path, merged)
        os.utime(path, ns=(mtime, mtime))
        normal = fx.pm.load_progress_bytes((box.account / "profile1/saves/progress.save").read_bytes())
        normal["epochs"][-1]["state"] = "revealed"  # progress made in vanilla afterwards
        fx.write(box.account / "profile1/saves/progress.save", normal)
        code, out, err = box.apply()
        self.assertEqual(code, 0, out + err)
        result = box.modded_progress()
        self.assertEqual(result["character_stats"][0]["max_ascension"], 9)
        self.assertEqual(result["epochs"][-1]["state"], "revealed")

    def test_first_copy_without_modded_area_on_offline_account(self):
        box = self.sandbox(platform="default", modded=None, cloud=False)
        code, out, err = box.apply()
        self.assertEqual(code, 0, out + err)
        self.assertEqual((box.account / "modded/profile1/saves/progress.save").read_bytes(), (box.account / "profile1/saves/progress.save").read_bytes())
        self.assertTrue((box.account / "modded/profile.save").exists())
        self.assertTrue((box.account / "modded/profile1/saves/prefs.save").exists())

    def test_modded_profile_save_is_not_created_when_cloud_would_delete_it(self):
        box = self.sandbox()
        code, out, _ = box.apply()
        self.assertEqual(code, 0, out)
        self.assertFalse((box.account / "modded/profile.save").exists())
        self.assertIn("modded/profile.save not created", out)


class RefusalTests(CarryoverTestCase):
    def assertRefused(self, box: Sandbox, code: int, text: str, pattern: str):
        self.assertEqual(code, 2, text)
        self.assertRegex(text, pattern)
        self.assertEqual(box.backup_dirs(), [])

    def _exe(self, box: Sandbox, folder: str, override: str | None = None) -> Path:
        exe = box.root / folder / "SlayTheSpire2.exe"
        exe.parent.mkdir()
        exe.write_bytes(b"")
        if override is not None:
            (exe.parent / "override.cfg").write_text(override)
        return exe

    def test_refuses_while_game_runs_on_this_save_folder(self):
        box = self.sandbox()
        exe = self._exe(box, "SteamGame")
        before = fx.snapshot(box.root)
        with mock.patch.object(processes, "query_processes", lambda: [processes.Proc("SlayTheSpire2.exe", 7, str(exe))]):
            code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "running .* on this save folder")
        self.assertEqual(fx.snapshot(box.root), before)

    def test_isolated_copy_with_other_user_dir_is_not_a_conflict(self):
        box = self.sandbox(platform="default", cloud=False)
        exe = self._exe(box, "QaCopy", '[application]\nconfig/use_custom_user_dir=true\nconfig/custom_user_dir_name="SomeOtherQA"\n')
        with mock.patch.object(processes, "query_processes", lambda: [processes.Proc("SlayTheSpire2.exe", 8, str(exe))]):
            code, out, err = box.apply()
        self.assertEqual(code, 0, out + err)

    def test_unidentified_game_process_is_a_conflict(self):
        box = self.sandbox(platform="default", cloud=False)
        with mock.patch.object(processes, "query_processes", lambda: [processes.Proc("SlayTheSpire2.exe", 9, None)]):
            code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "cannot be identified")

    def test_refuses_while_steam_runs_for_steam_accounts(self):
        box = self.sandbox()
        with mock.patch.object(processes, "query_processes", lambda: [processes.Proc("steam.exe", 10, "C:/Steam/steam.exe")]):
            code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "Steam is running")

    def test_refuses_when_process_query_fails(self):
        box = self.sandbox()

        def broken():
            raise processes.ProcessQueryError("PowerShell is unavailable")

        with mock.patch.object(processes, "query_processes", broken):
            code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "PowerShell is unavailable")

    def test_refuses_unknown_game_version(self):
        box = self.sandbox()
        fx.make_game(box.root, version="v0.120.0", commit="deadbeef")
        code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "not a version this tool was checked against")

    def test_refuses_unknown_modded_format_and_leaves_both_sides(self):
        box = self.sandbox()
        bad = fx.fresh_modded()
        bad["schema_version"] = 99
        (box.account / "modded/profile1/saves/progress.save").write_bytes(json.dumps(bad).encode())
        before = fx.snapshot(box.root)
        code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "schema_version")
        self.assertEqual(fx.snapshot(box.root), before)

    def test_refuses_corrupt_normal_progress(self):
        box = self.sandbox()
        (box.account / "profile1/saves/progress.save").write_bytes(b"{broken")
        code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "invalid JSON")

    def test_refuses_when_local_modded_is_not_synced_with_cloud(self):
        box = self.sandbox(cloud_shift=60)
        code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "not the synced cloud copy")

    def test_refuses_when_cloud_has_no_modded_progress(self):
        box = self.sandbox(cloud_include=["profile.save", "profile1/saves/progress.save"])
        code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "Steam Cloud has no modded progress")

    def test_steam_account_needs_cloud_cache_or_explicit_flag(self):
        box = self.sandbox(cloud=False)
        code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "no Steam Cloud cache")
        code, out, err = box.apply("--no-steam-cloud")
        self.assertEqual(code, 0, out + err)

    def test_regressions_need_explicit_acceptance(self):
        modded = fx.progress(schema=21, unique_id="m", ascensions={"CHARACTER.IRONCLAD": 0}, revealed=["NEOW_EPOCH"], discovered_relics=["RELIC.OLD_NAME"])
        box = self.sandbox(modded=modded)
        before = fx.snapshot(box.root)
        code, out, err = box.apply()
        self.assertRefused(box, code, out + err, "NOT MERGED")
        self.assertEqual(fx.snapshot(box.root), before)
        code, out, err = box.apply("--accept-regressions")
        self.assertEqual(code, 0, out + err)

    def test_backup_root_inside_save_folder_is_refused(self):
        box = self.sandbox()
        code, out, err = run("apply", *box.args("--execute", "--backup-root", str(box.account.parent.parent / "bk")))
        self.assertEqual(code, 2)
        self.assertIn("outside the game's save folder", err)

    def test_symlink_in_modded_tree_is_refused(self):
        box = self.sandbox(platform="default", cloud=False)
        (box.account / "modded/profile1/saves/link.save").symlink_to(box.account / "profile1/saves/progress.save")
        code, out, err = box.apply()
        self.assertEqual(code, 2)
        self.assertIn("symlink", err)

    def test_execute_requires_backup_root(self):
        box = self.sandbox()
        code, out, err = run("apply", *box.args("--execute"))
        self.assertEqual(code, 2)
        self.assertIn("--backup-root is required", err)


class RestoreTests(CarryoverTestCase):
    def modded_dirs(self, box: Sandbox) -> list[str]:
        return sorted(p.relative_to(box.account).as_posix() for p in (box.account / "modded").rglob("*") if p.is_dir())

    def test_restore_returns_exact_previous_modded_tree(self):
        box = self.sandbox()
        modded_before, normal_before, dirs_before = box.modded_state(), box.normal_state(), self.modded_dirs(box)
        self.assertEqual(box.apply()[0], 0)
        [backup] = box.backup_dirs()
        code, out, _ = run("restore", *box.args("--backup", str(backup)))
        self.assertEqual(code, 0, out)
        self.assertNotEqual(box.modded_state(), modded_before)  # the dry run changed nothing
        code, out, err = run("restore", *box.args("--backup", str(backup), "--execute"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(box.modded_state(), modded_before)
        self.assertEqual(box.normal_state(), normal_before)
        self.assertEqual(self.modded_dirs(box), dirs_before)

    def test_restore_removes_a_modded_area_that_did_not_exist(self):
        box = self.sandbox(platform="default", modded=None, cloud=False)
        self.assertEqual(box.apply()[0], 0)
        [backup] = box.backup_dirs()
        code, out, err = run("restore", *box.args("--backup", str(backup), "--execute"))
        self.assertEqual(code, 0, out + err)
        self.assertFalse((box.account / "modded").exists())

    def test_restore_refuses_after_new_modded_play_unless_forced(self):
        box = self.sandbox()
        self.assertEqual(box.apply()[0], 0)
        [backup] = box.backup_dirs()
        fx.write(box.account / "modded/profile1/saves/history/1790000000.run", '{"seed":"NEW"}')
        code, out, _ = run("restore", *box.args("--backup", str(backup), "--execute"))
        self.assertEqual(code, 2)
        self.assertIn("changed after this carryover", out)
        code, out, err = run("restore", *box.args("--backup", str(backup), "--execute", "--force"))
        self.assertEqual(code, 0, out + err)
        safety = [p for p in box.backup_dirs() if "pre-restore" in p.name]
        self.assertEqual(len(safety), 1)
        self.assertTrue((safety[0] / "snapshot/modded/profile1/saves/history/1790000000.run").exists())
        self.assertFalse((box.account / "modded/profile1/saves/history/1790000000.run").exists())

    def test_restore_aligns_mtime_with_a_changed_cloud_copy(self):
        box = self.sandbox()
        self.assertEqual(box.apply()[0], 0)
        [backup] = box.backup_dirs()
        # the game uploaded the carried progress afterwards: the cloud time moved on
        progress = box.account / "modded/profile1/saves/progress.save"
        os.utime(progress, (1_780_000_000, 1_780_000_000))
        fx.make_cloud(box.root, box.account)
        manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
        manifest["after_files"] = carryover.tree_state(box.account / "modded")
        (backup / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        code, out, err = run("restore", *box.args("--backup", str(backup), "--execute"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(int(progress.stat().st_mtime), 1_780_000_000)
        self.assertEqual(progress.read_bytes(), (backup / "snapshot/modded/profile1/saves/progress.save").read_bytes())

    def test_damaged_backup_is_refused(self):
        box = self.sandbox()
        self.assertEqual(box.apply()[0], 0)
        [backup] = box.backup_dirs()
        (backup / "snapshot/modded/profile1/saves/progress.save").write_bytes(b"{}")
        before = box.modded_state()
        code, out, err = run("restore", *box.args("--backup", str(backup), "--execute"))
        self.assertEqual(code, 2)
        self.assertIn("damaged", err)
        self.assertEqual(box.modded_state(), before)

    def test_restore_still_works_after_a_game_update(self):
        box = self.sandbox()
        self.assertEqual(box.apply()[0], 0)
        [backup] = box.backup_dirs()
        fx.make_game(box.root, version="v0.120.0", commit="deadbeef")
        code, out, err = run("restore", *box.args("--backup", str(backup), "--execute"))
        self.assertEqual(code, 0, out + err)


class CloudParserTests(unittest.TestCase):
    def test_vdf_parser(self):
        data = steam_cloud.parse_vdf('"a"\n{\n\t"k"\t\t"v"\n\t"b"\n\t{\n\t\t"x"\t"1" // c\n\t}\n}\n')
        self.assertEqual(data, {"a": {"k": "v", "b": {"x": "1"}}})
        for broken in ('"a"\n{\n', '"a" "b" }', "{", "x"):
            with self.assertRaises(steam_cloud.VdfError):
                steam_cloud.parse_vdf(broken)
        self.assertEqual(steam_cloud.account_id32("76561198000000042"), "39734314")


if __name__ == "__main__":
    unittest.main()
