"""Synthetic Slay the Spire 2 saves for the progress carryover tests.

Everything here is invented test data shaped like the v0.107.1 (schema 21),
pre-update (schema 25) and v0.115.0 (schema 27) progress files.  No real
profile content is used.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "progress"))

import progress_merge as pm  # noqa: E402

STEAM_ID = "76561198000000042"
ACCOUNT_ID32 = str(int(STEAM_ID) - 76561197960265728)
EPOCH_IDS = ["NEOW_EPOCH", "SILENT1_EPOCH", "REGENT1_EPOCH", "NECROBINDER1_EPOCH", "DEFECT1_EPOCH", "IRONCLAD2_EPOCH"]
CHARACTERS = ["CHARACTER.IRONCLAD", "CHARACTER.SILENT", "CHARACTER.REGENT", "CHARACTER.NECROBINDER", "CHARACTER.DEFECT"]


def flat_character(cid: str, ascension: int = 0, wins: int = 0, losses: int = 0, schema: int = 25) -> dict:
    entry = {
        "badges": [],
        "best_win_streak": min(wins, 1),
        "current_streak": 0,
        "fastest_win_time": 1500 if wins else -1,
        "id": cid,
        "max_ascension": ascension,
        "playtime": 100 * (wins + losses),
        "preferred_ascension": ascension,
        "total_losses": losses,
        "total_wins": wins,
    }
    if schema >= 26:
        entry["highest_ascension_won"] = max(ascension - 1, 0)
    return entry


def nested_character(cid: str, ascension: int = 0, wins: int = 0, losses: int = 0) -> dict:
    mode = {"badges": [], "best_win_streak": min(wins, 1), "current_streak": 0, "fastest_win_time": 1500 if wins else -1, "total_losses": losses, "total_wins": wins}
    return {
        "id": cid,
        "max_ascension": ascension,
        "highest_ascension_won": max(ascension - 1, 0),
        "preferred_ascension": ascension,
        "playtime": 100 * (wins + losses),
        "standard_stats": mode,
        "standard_stats_multiplayer": None,
    }


def progress(schema: int = 25, unique_id: str = "normal-0000", ascensions: dict | None = None, revealed: list[str] | None = None, **overrides) -> dict:
    """A small, valid progress document."""

    ascensions = ascensions if ascensions is not None else {"CHARACTER.IRONCLAD": 3, "CHARACTER.SILENT": 1}
    revealed = revealed if revealed is not None else EPOCH_IDS[:4]
    characters = []
    for cid in CHARACTERS:
        if cid not in ascensions:
            continue
        level = ascensions[cid]
        if schema >= 27:
            characters.append(nested_character(cid, level, wins=level, losses=level + 2))
        else:
            characters.append(flat_character(cid, level, wins=level, losses=level + 2, schema=schema))
    doc = {
        "ancient_stats": [{"ancient_id": "EVENT.NEOW", "character_stats": [{"character": "CHARACTER.IRONCLAD", "losses": 1, "wins": 2}]}],
        "architect_damage": 10,
        "card_stats": [{"id": "CARD.STRIKE_IRONCLAD", "times_lost": 1, "times_picked": 2, "times_skipped": 3, "times_won": 4}],
        "character_stats": characters,
        "current_score": 5,
        "discovered_acts": ["ACT.OVERGROWTH"],
        "discovered_cards": ["CARD.STRIKE_IRONCLAD", "CARD.BASH"],
        "discovered_events": [],
        "discovered_potions": [],
        "discovered_relics": ["RELIC.BURNING_BLOOD"],
        "enable_ftues": True,
        "encounter_stats": [],
        "enemy_stats": [{"enemy_id": "MONSTER.SLIME", "fight_stats": [{"character": "CHARACTER.IRONCLAD", "losses": 0, "wins": 3}]}],
        "epochs": [{"id": eid, "obtain_date": 1000 + i if eid in revealed else 0, "state": "revealed" if eid in revealed else "not_obtained"} for i, eid in enumerate(EPOCH_IDS)],
        "floors_climbed": 40,
        "ftue_completed": ["map_tutorial"],
        "max_multiplayer_ascension": 0,
        "pending_character_unlock": "NONE.NONE",
        "preferred_multiplayer_ascension": 0,
        "schema_version": schema,
        "test_subject_kills": 0,
        "total_playtime": 5000,
        "total_unlocks": len(revealed),
        "unique_id": unique_id,
        "unlocked_achievements": [],
        "wongo_points": 0,
    }
    doc.update(overrides)
    return doc


def fresh_modded(schema: int = 21) -> dict:
    """What an almost unplayed modded profile looks like."""

    return progress(
        schema=schema,
        unique_id="modded-1111",
        ascensions={"CHARACTER.IRONCLAD": 0},
        revealed=["NEOW_EPOCH"],
        floors_climbed=2,
        total_playtime=19,
        current_score=20,
        enable_ftues=False,
        ftue_completed=["multiplayer_warning"],
        card_stats=[],
        enemy_stats=[],
        ancient_stats=[],
    )


def write(path: Path, data, mtime: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        path.write_bytes(pm.dump_progress(data) if isinstance(data, dict) and "epochs" in data else json.dumps(data, indent=2).replace("\n", "\r\n").encode())
    elif isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def make_game(root: Path, version: str = "v0.115.0", commit: str = "5b7e59a8") -> Path:
    game = root / "game"
    write(game / "release_info.json", {"commit": commit, "version": version, "date": "2026-12-10T22:46:58+00:00", "branch": version})
    return game


def make_account(root: Path, platform: str = "steam", modded: dict | None | str = "fresh", normal: dict | None = None, with_history: bool = True) -> Path:
    """Create <root>/user/SlayTheSpire2/<platform>/<id>/ with normal (and optionally modded) saves."""

    account = root / "user" / "SlayTheSpire2" / platform / (STEAM_ID if platform == "steam" else "1")
    write(account / "profile.save", {"last_profile_id": 1, "schema_version": 2}, 1_700_000_000)
    write(account / "settings.save", {"mod_settings": {"mod_list": [{"id": "PopSpireWomen", "is_enabled": True, "source": "mods_directory"}], "mods_enabled": True}, "schema_version": 8}, 1_700_000_001)
    saves = account / "profile1" / "saves"
    normal_doc = normal if normal is not None else progress()
    write(saves / "progress.save", normal_doc, 1_700_000_100)
    write(saves / "progress.save.backup", normal_doc, 1_700_000_100)
    write(saves / "prefs.save", {"fast_mode": "fast", "schema_version": 2, "screenshake": 1}, 1_700_000_101)
    write(saves / "current_run.save", {"schema_version": 21, "acts": []}, 1_700_000_102)
    if with_history:
        write(saves / "history" / "1700000001.run", '{"seed":"A"}', 1_700_000_001)
        write(saves / "history" / "1700000002.run", '{"seed":"B"}', 1_700_000_002)
        write(saves / "history" / "1700000002.run.backup", '{"seed":"B"}', 1_700_000_002)
    write(account / "profile1" / "replays" / "latest.mcr", b"\x00replay", 1_700_000_103)
    if modded is not None:
        modded_doc = fresh_modded() if modded == "fresh" else modded
        msaves = account / "modded" / "profile1" / "saves"
        write(msaves / "progress.save", modded_doc, 1_760_000_000)
        write(msaves / "progress.save.backup", modded_doc, 1_760_000_000)
        write(msaves / "prefs.save", {"fast_mode": "normal", "schema_version": 2}, 1_760_000_001)
        write(msaves / "history" / "1760000000.run", '{"seed":"MODDED"}', 1_760_000_002)
        write(account / "modded" / "profile1" / "replays" / "latest.mcr", b"\x00modded", 1_760_000_003)
    return account


def sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def make_cloud(root: Path, account: Path, include: list[str] | None = None, time_shift: int = 0) -> Path:
    """Steam/userdata/<id32>/2868840/remotecache.vdf mirroring the given account files."""

    steam = root / "steam"
    app = steam / "userdata" / ACCOUNT_ID32 / "2868840"
    include = include if include is not None else [
        "profile.save",
        "profile1/saves/progress.save",
        "profile1/saves/prefs.save",
        "modded/profile1/saves/progress.save",
        "modded/profile1/saves/prefs.save",
    ]
    lines = ['"2868840"', "{", '\t"ChangeNumber"\t\t"7"']
    for name in include:
        local = account / name
        if not local.exists():
            continue
        remote = app / "remote" / name
        remote.parent.mkdir(parents=True, exist_ok=True)
        remote.write_bytes(local.read_bytes())
        time = int(local.stat().st_mtime) + time_shift
        lines += [f'\t"{name}"', "\t{", '\t\t"root"\t\t"0"', f'\t\t"size"\t\t"{local.stat().st_size}"', f'\t\t"localtime"\t\t"{time}"', f'\t\t"time"\t\t"{time}"', f'\t\t"sha"\t\t"{sha1(local)}"', '\t\t"syncstate"\t\t"1"', "\t}"]
    lines.append("}")
    (app).mkdir(parents=True, exist_ok=True)
    (app / "remotecache.vdf").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return steam


def snapshot(root: Path) -> dict:
    """{relative path: (size, sha256, mtime_ns)} for every file under root."""

    result = {}
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            path = Path(dirpath) / name
            stat = path.stat()
            result[path.relative_to(root).as_posix()] = (stat.st_size, hashlib.sha256(path.read_bytes()).hexdigest(), stat.st_mtime_ns)
    return result


def deep(doc: dict) -> dict:
    return copy.deepcopy(doc)
