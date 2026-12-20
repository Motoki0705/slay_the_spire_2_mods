"""Validate and merge Slay the Spire 2 ``progress.save`` documents.

The rules come from a read-only review of the v0.115.0 (commit 5b7e59a8)
``sts2.dll``: ``SerializableProgress`` property names, the progress-save
migrations V20→V27 and ``EpochState``.  See
``docs/development/progress-carryover.md`` for the evidence and the reasons.

``merge_progress(normal, modded)`` never mutates its inputs.  The result is
based on the normal (unmodded) document.  Progress the existing modded
document already has is kept by a monotone join (max / union), so running the
merge again with the same inputs, or with its own output, gives the same
result.  Anything the modded side has that cannot be merged safely is listed
in ``Report.not_merged`` so the caller can refuse to apply.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any

SUPPORTED_PROGRESS_SCHEMAS = range(21, 28)  # 21 (v0.107.1) .. 27 (v0.115.0)
FIRST_NESTED_CHARACTER_SCHEMA = 27  # ProgressSaveV26ToV27 splits stats by mode

# SerializableProgressPropInit (v0.115.0).  Older schemas use a subset.
TOP_LEVEL_TYPES: dict[str, tuple[type, ...]] = {
    "schema_version": (int,),
    "unique_id": (str,),
    "character_stats": (list,),
    "card_stats": (list,),
    "encounter_stats": (list,),
    "enemy_stats": (list,),
    "ancient_stats": (list,),
    "enable_ftues": (bool,),
    "epochs": (list,),
    "ftue_completed": (list,),
    "unlocked_achievements": (list,),
    "discovered_cards": (list,),
    "discovered_relics": (list,),
    "discovered_events": (list,),
    "discovered_potions": (list,),
    "discovered_acts": (list,),
    "total_playtime": (int,),
    "total_unlocks": (int,),
    "current_score": (int,),
    "floors_climbed": (int,),
    "architect_damage": (int,),
    "wongo_points": (int,),
    "preferred_multiplayer_ascension": (int,),
    "max_multiplayer_ascension": (int,),
    "preferred_blitz_ascension": (int,),
    "max_blitz_ascension": (int,),
    "test_subject_kills": (int,),
    "pending_character_unlock": (str,),
    "preferred_standard_character": (str,),
    "preferred_multiplayer_standard_character": (str,),
    "preferred_blitz_character": (str,),
    "preferred_multiplayer_blitz_character": (str,),
    "preferred_dread_character": (str,),
    "preferred_multiplayer_dread_character": (str,),
    "preferred_dread_rotating_tickbox_on_singleplayer": (bool,),
    "preferred_dread_rotating_tickbox_on_multiplayer": (bool,),
    "current_singleplayer_dread_starting_character_for_rotation": (str,),
    "current_multiplayer_dread_starting_character_for_rotation": (str,),
    "pending_singleplayer_dread_win_streak_result": (dict, type(None)),
    "pending_multiplayer_dread_win_streak_result": (dict, type(None)),
}
REQUIRED_TOP_LEVEL = ("schema_version", "unique_id", "character_stats", "epochs")

DISCOVERED_KEYS = (
    "discovered_acts",
    "discovered_cards",
    "discovered_events",
    "discovered_potions",
    "discovered_relics",
)
# Stable, schema-independent top-level counters: the larger value wins.
TOP_LEVEL_COUNTERS = (
    "total_playtime",
    "floors_climbed",
    "architect_damage",
    "wongo_points",
    "test_subject_kills",
)
TOP_LEVEL_MAXIMA = ("max_multiplayer_ascension", "max_blitz_ascension")

# CharacterModeStatsPropInit; before schema 27 these lived directly on the character.
MODE_TYPES: dict[str, tuple[type, ...]] = {
    "total_wins": (int,),
    "total_losses": (int,),
    "fastest_win_time": (int,),
    "best_win_streak": (int,),
    "current_streak": (int,),
    "badges": (list,),
}
MODE_FIELDS = (
    "standard_stats",
    "standard_stats_multiplayer",
    "blitz_stats",
    "blitz_stats_multiplayer",
    "dread_stats",
    "dread_stats_multiplayer",
)
DREAD_FIELDS: dict[str, tuple[type, ...]] = {
    "best_singleplayer_dread_win_streak_this_version": (int,),
    "best_singleplayer_dread_win_streak_this_version_tag": (str, type(None)),
    "best_singleplayer_dread_win_streak_old_version": (int,),
    "best_singleplayer_dread_win_streak_old_version_tag": (str, type(None)),
    "current_singleplayer_dread_win_streak": (int,),
    "best_multiplayer_dread_win_streak_this_version": (int,),
    "best_multiplayer_dread_win_streak_this_version_tag": (str, type(None)),
    "best_multiplayer_dread_win_streak_old_version": (int,),
    "best_multiplayer_dread_win_streak_old_version_tag": (str, type(None)),
    "current_multiplayer_dread_win_streak": (int,),
}
CHARACTER_COMMON_TYPES: dict[str, tuple[type, ...]] = {
    "id": (str,),
    "max_ascension": (int,),
    "highest_ascension_won": (int,),
    "preferred_ascension": (int,),
    "playtime": (int,),
    **DREAD_FIELDS,
}
# v0.115.0 ProgressState.ClampCharacterModeStatsFields dereferences every mode object that is present,
# so a null mode crashes the game at start-up (seen in the isolated QA run). Absent is fine, null is not.
CHARACTER_NESTED_TYPES = {**CHARACTER_COMMON_TYPES, **{name: (dict,) for name in MODE_FIELDS}}
CHARACTER_FLAT_TYPES = {**CHARACTER_COMMON_TYPES, **MODE_TYPES}

# EpochState (v0.115.0): None=0, NoSlot=1, NotObtained=2, ObtainedNoSlot=3, Obtained=4, Revealed=5.
EPOCH_RANK = {
    "none": 0,
    "no_slot": 1,
    "not_obtained": 2,
    "obtained_no_slot": 3,
    "obtained": 4,
    "revealed": 5,
}

CARD_COUNTERS = ("times_picked", "times_skipped", "times_won", "times_lost")
FIGHT_COUNTERS = ("wins", "losses")
KEYED_FIGHT_STATS = (
    ("encounter_stats", "encounter_id", "fight_stats"),
    ("enemy_stats", "enemy_id", "fight_stats"),
    ("ancient_stats", "ancient_id", "character_stats"),
)


class ProgressFormatError(ValueError):
    """The document is not a progress.save this tool understands."""


@dataclass
class Report:
    """What the merge kept from the modded side and what it could not keep."""

    merged: list[str] = field(default_factory=list)
    not_merged: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, list[str]]:
        return {"merged": list(self.merged), "not_merged": list(self.not_merged), "notes": list(self.notes)}


def _fail(where: str, message: str) -> None:
    raise ProgressFormatError(f"{where}: {message}")


def _check_type(where: str, value: Any, types: tuple[type, ...]) -> None:
    # bool is a subclass of int; keep the two apart.
    if isinstance(value, bool) and bool not in types:
        _fail(where, f"expected {'/'.join(t.__name__ for t in types)}, got bool")
    if not isinstance(value, types):
        _fail(where, f"expected {'/'.join(t.__name__ for t in types)}, got {type(value).__name__}")


def _check_object(where: str, value: Any, types: dict[str, tuple[type, ...]], required: tuple[str, ...] = ()) -> None:
    _check_type(where, value, (dict,))
    unknown = sorted(set(value) - set(types))
    if unknown:
        _fail(where, f"unknown field(s) {unknown}")
    for name in required:
        if name not in value:
            _fail(where, f"missing field '{name}'")
    for name, item in value.items():
        _check_type(f"{where}.{name}", item, types[name])


def _check_keyed_list(where: str, value: list, key: str, types: dict[str, tuple[type, ...]]) -> None:
    seen: set[Any] = set()
    for index, item in enumerate(value):
        _check_object(f"{where}[{index}]", item, types, (key,))
        marker = item[key]
        if marker in seen:
            _fail(where, f"duplicate {key} {marker!r}")
        seen.add(marker)


def _check_badges(where: str, badges: list) -> None:
    seen = set()
    for index, badge in enumerate(badges):
        _check_object(f"{where}[{index}]", badge, {"id": (str,), "count": (int,), "rarity": (str,)}, ("id",))
        marker = (badge["id"], badge.get("rarity"))
        if marker in seen:
            _fail(where, f"duplicate badge {marker!r}")
        seen.add(marker)


def _check_mode(where: str, value: Any) -> None:
    if value is None:
        return
    _check_object(where, value, MODE_TYPES)
    _check_badges(f"{where}.badges", value.get("badges", []))


def validate_progress(doc: Any) -> int:
    """Raise ProgressFormatError unless ``doc`` is a known progress.save; return its schema."""

    _check_type("progress", doc, (dict,))
    _check_object("progress", doc, TOP_LEVEL_TYPES, REQUIRED_TOP_LEVEL)
    schema = doc["schema_version"]
    if schema not in SUPPORTED_PROGRESS_SCHEMAS:
        _fail("progress.schema_version", f"{schema} is outside the analysed range {SUPPORTED_PROGRESS_SCHEMAS.start}-{SUPPORTED_PROGRESS_SCHEMAS.stop - 1}")
    if not doc["unique_id"]:
        _fail("progress.unique_id", "empty")
    nested = schema >= FIRST_NESTED_CHARACTER_SCHEMA
    character_types = CHARACTER_NESTED_TYPES if nested else CHARACTER_FLAT_TYPES
    _check_keyed_list("progress.character_stats", doc["character_stats"], "id", character_types)
    for index, entry in enumerate(doc["character_stats"]):
        where = f"progress.character_stats[{index}]"
        if nested:
            for mode in MODE_FIELDS:
                if mode in entry:
                    _check_mode(f"{where}.{mode}", entry[mode])
        else:
            _check_badges(f"{where}.badges", entry.get("badges", []))
    _check_keyed_list("progress.epochs", doc["epochs"], "id", {"id": (str,), "state": (str,), "obtain_date": (int,)})
    for index, epoch in enumerate(doc["epochs"]):
        if epoch.get("state", "not_obtained") not in EPOCH_RANK:
            _fail(f"progress.epochs[{index}].state", f"unknown state {epoch.get('state')!r}")
    for name in ("ftue_completed", *DISCOVERED_KEYS):
        values = doc.get(name, [])
        for index, item in enumerate(values):
            _check_type(f"progress.{name}[{index}]", item, (str,))
        if len(set(values)) != len(values):
            _fail(f"progress.{name}", "duplicate entries")
    _check_keyed_list(
        "progress.unlocked_achievements",
        doc.get("unlocked_achievements", []),
        "achievement",
        {"achievement": (str,), "unlock_time": (int,)},
    )
    _check_keyed_list(
        "progress.card_stats",
        doc.get("card_stats", []),
        "id",
        {"id": (str,), **{name: (int,) for name in CARD_COUNTERS}},
    )
    fight_types = {"character": (str,), **{name: (int,) for name in FIGHT_COUNTERS}}
    for name, key, inner in KEYED_FIGHT_STATS:
        values = doc.get(name, [])
        _check_keyed_list(f"progress.{name}", values, key, {key: (str,), inner: (list,)})
        for index, item in enumerate(values):
            _check_keyed_list(f"progress.{name}[{index}].{inner}", item.get(inner, []), "character", fight_types)
    for name in ("pending_singleplayer_dread_win_streak_result", "pending_multiplayer_dread_win_streak_result"):
        if isinstance(doc.get(name), dict):
            _check_object(
                f"progress.{name}",
                doc[name],
                {
                    "character_id": (str,),
                    "was_reset": (bool,),
                    "win_streak_before_reset": (int,),
                    "initial_rotating_character_before_reset": (str, type(None)),
                    "win_streak_increase": (int,),
                },
            )
    return schema


def load_progress_bytes(data: bytes) -> dict:
    """Parse UTF-8 (optionally BOM-prefixed) JSON bytes and validate them."""

    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ProgressFormatError(f"progress: not UTF-8 ({error})") from None
    if not text.strip():
        raise ProgressFormatError("progress: empty file")
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as error:
        raise ProgressFormatError(f"progress: invalid JSON ({error})") from None
    validate_progress(doc)
    return doc


def dump_progress(doc: dict) -> bytes:
    """Serialise like the game: two-space indent, CRLF, no trailing newline."""

    validate_progress(doc)
    text = json.dumps(doc, indent=2, ensure_ascii=False)
    return text.replace("\n", "\r\n").encode("utf-8")


# ---------------------------------------------------------------------------
# merge helpers


def _by_key(items: list, key: str) -> dict:
    return {item[key]: item for item in items}


def _counter_max(target: dict, source: dict, name: str, label: str, report: Report) -> None:
    if name not in source:
        return
    if name not in target:
        if source[name]:
            report.not_merged.append(f"{label}.{name}={source[name]} (field absent on the normal side)")
        return
    if source[name] > target[name]:
        report.merged.append(f"{label}.{name}: {target[name]} -> {source[name]}")
        target[name] = source[name]


def _merge_union(target: dict, source: dict, name: str, allow_new: bool, report: Report) -> None:
    present = set(target.get(name, []))
    incoming = [value for value in source.get(name, []) if value not in present]
    if not incoming:
        return
    if not allow_new:
        report.not_merged.append(f"{name}: {len(incoming)} modded-only id(s) not carried across schema versions")
        return
    target.setdefault(name, [])
    target[name].extend(incoming)
    report.merged.append(f"{name}: +{len(incoming)} modded-only")


def _merge_badges(target: list, source: list, label: str, report: Report) -> None:
    index = {(badge["id"], badge.get("rarity")): badge for badge in target}
    for badge in source:
        marker = (badge["id"], badge.get("rarity"))
        mine = index.get(marker)
        if mine is None:
            target.append(copy.deepcopy(badge))
            index[marker] = target[-1]
            report.merged.append(f"{label}.badges: +{marker[0]}/{marker[1]}")
        elif badge.get("count", 0) > mine.get("count", 0):
            report.merged.append(f"{label}.badges {marker[0]}/{marker[1]}: {mine.get('count', 0)} -> {badge['count']}")
            mine["count"] = badge["count"]


def _merge_mode(target: dict, source: dict, label: str, report: Report) -> None:
    for name in ("total_wins", "total_losses", "best_win_streak"):
        _counter_max(target, source, name, label, report)
    fastest = source.get("fastest_win_time", -1)
    if fastest >= 0 and "fastest_win_time" in target:
        current = target["fastest_win_time"]
        if current < 0 or fastest < current:
            report.merged.append(f"{label}.fastest_win_time: {current} -> {fastest}")
            target["fastest_win_time"] = fastest
    if "badges" in source:
        target.setdefault("badges", [])
        _merge_badges(target["badges"], source["badges"], label, report)
    # current_streak is run state, not a record: the normal value is kept.


def _mode_has_records(mode: dict | None) -> bool:
    if not mode:
        return False
    return bool(
        mode.get("total_wins", 0)
        or mode.get("total_losses", 0)
        or mode.get("best_win_streak", 0)
        or mode.get("fastest_win_time", -1) >= 0
        or mode.get("badges")
    )


def _character_has_records(entry: dict, nested: bool) -> bool:
    if entry.get("max_ascension", 0) or entry.get("highest_ascension_won", 0) or entry.get("playtime", 0):
        return True
    if nested:
        return any(_mode_has_records(entry.get(mode)) for mode in MODE_FIELDS)
    return _mode_has_records(entry)


def _merge_characters(out: dict, modded: dict, same_schema: bool, normal_nested: bool, modded_nested: bool, report: Report) -> None:
    same_family = normal_nested == modded_nested
    index = _by_key(out["character_stats"], "id")
    for source in modded["character_stats"]:
        label = f"character_stats[{source['id']}]"
        target = index.get(source["id"])
        if target is None:
            if same_schema:
                out["character_stats"].append(copy.deepcopy(source))
                index[source["id"]] = out["character_stats"][-1]
                report.merged.append(f"{label}: added from modded")
            elif _character_has_records(source, modded_nested):
                report.not_merged.append(f"{label}: modded-only character not carried across schema versions")
            continue
        for name in ("max_ascension", "highest_ascension_won", "playtime"):
            _counter_max(target, source, name, label, report)
        if same_family and normal_nested:
            for mode in MODE_FIELDS:
                incoming = source.get(mode)
                if not incoming:
                    continue
                if not target.get(mode):
                    target[mode] = copy.deepcopy(incoming)
                    report.merged.append(f"{label}.{mode}: added from modded")
                else:
                    _merge_mode(target[mode], incoming, f"{label}.{mode}", report)
        elif same_family:
            _merge_mode(target, source, label, report)
        else:
            modes = [source.get(mode) for mode in MODE_FIELDS] if modded_nested else [source]
            normal_modes = [target.get(mode) for mode in MODE_FIELDS] if normal_nested else [target]
            def total(rows: list, name: str) -> int:
                return sum((row or {}).get(name, 0) for row in rows)
            for name in ("total_wins", "total_losses", "best_win_streak"):
                if total(modes, name) > total(normal_modes, name):
                    report.not_merged.append(f"{label}.{name}: modded {total(modes, name)} > normal {total(normal_modes, name)} (stat layout differs between schemas)")
        for name in DREAD_FIELDS:
            if name.startswith("best_") and not name.endswith("_tag"):
                if source.get(name, 0) > target.get(name, 0):
                    report.not_merged.append(f"{label}.{name}: modded {source.get(name)} > normal {target.get(name, 0)} (version-tagged streak kept from normal)")


def _merge_epochs(out: dict, modded: dict, same_schema: bool, report: Report) -> None:
    index = _by_key(out["epochs"], "id")
    for source in modded["epochs"]:
        target = index.get(source["id"])
        rank = EPOCH_RANK[source.get("state", "not_obtained")]
        if target is None:
            if rank <= EPOCH_RANK["not_obtained"]:
                continue
            if same_schema:
                out["epochs"].append(copy.deepcopy(source))
                index[source["id"]] = out["epochs"][-1]
                report.merged.append(f"epochs[{source['id']}]: added as {source['state']}")
            else:
                report.not_merged.append(f"epochs[{source['id']}]: {source['state']} only on the modded side (schema differs)")
            continue
        current = target.get("state", "not_obtained")
        if rank > EPOCH_RANK[current]:
            report.merged.append(f"epochs[{source['id']}]: {current} -> {source['state']}")
            target["state"] = source["state"]
            if source.get("obtain_date"):
                target["obtain_date"] = source["obtain_date"]


def _merge_achievements(out: dict, modded: dict, report: Report) -> None:
    out.setdefault("unlocked_achievements", [])
    index = _by_key(out["unlocked_achievements"], "achievement")
    for source in modded.get("unlocked_achievements", []):
        if source["achievement"] not in index:
            out["unlocked_achievements"].append(copy.deepcopy(source))
            index[source["achievement"]] = out["unlocked_achievements"][-1]
            report.merged.append(f"unlocked_achievements: +{source['achievement']}")


def _merge_unlock_score(out: dict, modded: dict, report: Report) -> None:
    # current_score is the game-over bar toward the next unlock (NGameOverScreen.AnimateScoreBar);
    # it is only meaningful together with total_unlocks, so the pair moves as one.
    normal_pair = (out.get("total_unlocks", 0), out.get("current_score", 0))
    modded_pair = (modded.get("total_unlocks", 0), modded.get("current_score", 0))
    if modded_pair > normal_pair:
        for name, value in zip(("total_unlocks", "current_score"), modded_pair):
            if name in out or value:
                out[name] = value
        report.merged.append(f"total_unlocks/current_score: {normal_pair} -> {modded_pair}")


def _merge_card_stats(out: dict, modded: dict, same_schema: bool, report: Report) -> None:
    out.setdefault("card_stats", [])
    index = _by_key(out["card_stats"], "id")
    missing = 0
    for source in modded.get("card_stats", []):
        target = index.get(source["id"])
        if target is None:
            if same_schema:
                out["card_stats"].append(copy.deepcopy(source))
                index[source["id"]] = out["card_stats"][-1]
                report.merged.append(f"card_stats[{source['id']}]: added")
            elif any(source.get(name, 0) for name in CARD_COUNTERS):
                missing += 1
            continue
        for name in CARD_COUNTERS:
            _counter_max(target, source, name, f"card_stats[{source['id']}]", report)
    if missing:
        report.not_merged.append(f"card_stats: {missing} modded-only card id(s) not carried across schema versions")


def _merge_fight_stats(out: dict, modded: dict, name: str, key: str, inner: str, same_schema: bool, report: Report) -> None:
    out.setdefault(name, [])
    index = _by_key(out[name], key)
    missing = 0
    for source in modded.get(name, []):
        target = index.get(source[key])
        if target is None:
            if same_schema:
                out[name].append(copy.deepcopy(source))
                index[source[key]] = out[name][-1]
                report.merged.append(f"{name}[{source[key]}]: added")
            elif any(row.get("wins", 0) or row.get("losses", 0) for row in source.get(inner, [])):
                missing += 1
            continue
        target.setdefault(inner, [])
        rows = _by_key(target[inner], "character")
        for row in source.get(inner, []):
            label = f"{name}[{source[key]}].{row['character']}"
            mine = rows.get(row["character"])
            if mine is None:
                target[inner].append(copy.deepcopy(row))
                rows[row["character"]] = target[inner][-1]
                report.merged.append(f"{label}: added")
            else:
                for counter in FIGHT_COUNTERS:
                    _counter_max(mine, row, counter, label, report)
    if missing:
        report.not_merged.append(f"{name}: {missing} modded-only id(s) not carried across schema versions")


PREFERENCE_FIELDS = (
    "enable_ftues",
    "pending_character_unlock",
    "preferred_multiplayer_ascension",
    "preferred_blitz_ascension",
    "preferred_standard_character",
    "preferred_multiplayer_standard_character",
    "preferred_blitz_character",
    "preferred_multiplayer_blitz_character",
    "preferred_dread_character",
    "preferred_multiplayer_dread_character",
    "preferred_dread_rotating_tickbox_on_singleplayer",
    "preferred_dread_rotating_tickbox_on_multiplayer",
)


def merge_progress(normal: dict, modded: dict | None) -> tuple[dict, Report]:
    """Return (merged document, report).  ``modded=None`` means no modded progress yet."""

    normal_schema = validate_progress(normal)
    report = Report()
    out = copy.deepcopy(normal)
    if modded is None:
        report.notes.append("no modded progress: the normal progress is copied unchanged (same as the game's first-time copy)")
        return out, report
    modded_schema = validate_progress(modded)
    same_schema = normal_schema == modded_schema
    normal_nested = normal_schema >= FIRST_NESTED_CHARACTER_SCHEMA
    modded_nested = modded_schema >= FIRST_NESTED_CHARACTER_SCHEMA
    if not same_schema:
        report.notes.append(
            f"schema normal={normal_schema} modded={modded_schema}: the result keeps the normal schema; the game migrates it on load. "
            "Ids that exist only on the modded side are not carried because migrations rename model ids."
        )
    if out["unique_id"] != modded["unique_id"]:
        out["unique_id"] = modded["unique_id"]
        report.notes.append("unique_id kept from the modded profile (Steam Cloud profile match)")
    _merge_epochs(out, modded, same_schema, report)
    _merge_union(out, modded, "ftue_completed", True, report)
    _merge_achievements(out, modded, report)
    for name in DISCOVERED_KEYS:
        _merge_union(out, modded, name, same_schema, report)
    _merge_unlock_score(out, modded, report)
    for name in (*TOP_LEVEL_MAXIMA, *TOP_LEVEL_COUNTERS):
        _counter_max(out, modded, name, "progress", report)
    _merge_characters(out, modded, same_schema, normal_nested, modded_nested, report)
    _merge_card_stats(out, modded, same_schema, report)
    for name, key, inner in KEYED_FIGHT_STATS:
        _merge_fight_stats(out, modded, name, key, inner, same_schema, report)
    changed_prefs = [name for name in PREFERENCE_FIELDS if name in modded and modded.get(name) != out.get(name)]
    if changed_prefs:
        report.notes.append("preferences taken from the normal side: " + ", ".join(changed_prefs))
    validate_progress(out)
    return out, report


def progress_summary(doc: dict) -> dict:
    """Small, non-identifying summary for inspect/plan output (no unique_id)."""

    characters = []
    nested = doc["schema_version"] >= FIRST_NESTED_CHARACTER_SCHEMA
    for entry in doc["character_stats"]:
        if nested:
            wins = sum((entry.get(mode) or {}).get("total_wins", 0) for mode in MODE_FIELDS)
            losses = sum((entry.get(mode) or {}).get("total_losses", 0) for mode in MODE_FIELDS)
        else:
            wins, losses = entry.get("total_wins", 0), entry.get("total_losses", 0)
        characters.append({"id": entry["id"], "max_ascension": entry.get("max_ascension", 0), "wins": wins, "losses": losses})
    states: dict[str, int] = {}
    for epoch in doc["epochs"]:
        states[epoch.get("state", "not_obtained")] = states.get(epoch.get("state", "not_obtained"), 0) + 1
    return {
        "schema_version": doc["schema_version"],
        "characters": characters,
        "epochs": dict(sorted(states.items())),
        "total_unlocks": doc.get("total_unlocks", 0),
        "discovered": {name.removeprefix("discovered_"): len(doc.get(name, [])) for name in DISCOVERED_KEYS},
    }
