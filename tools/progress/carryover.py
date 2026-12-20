#!/usr/bin/env python3
"""Carry Slay the Spire 2 progress from the normal (unmodded) saves to the modded saves.

The game keeps a separate save area for modded play
(``<account>/modded/profileN/...``).  v0.115.0 copies the unmodded saves there
only the very first time mods are used (empty mod list and no ``modded/``
folder), so a player who already has a modded area sees an almost empty
progress.  This tool reproduces that copy for such players:

* the normal side is opened read-only and never written;
* the modded ``progress.save`` becomes the normal progress plus anything the
  modded side already had (monotone merge, see progress_merge.py);
* normal run-history files missing on the modded side are added; existing
  modded files are never overwritten or deleted;
* runs in progress (``current_run*.save``), replays and ``settings.save`` are
  not copied;
* every change is preceded by a full backup of ``modded/`` and can be undone
  with ``restore``.

Default mode is a dry run.  ``apply --execute`` / ``restore --execute`` write.
Python 3.11+, standard library only.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import processes  # noqa: E402
import progress_merge as pm  # noqa: E402
import steam_cloud  # noqa: E402

TOOL_VERSION = "1.0.0"
# Versions whose save logic was read for this tool (UserDataPathProvider, ModManager,
# CloudSaveStore, ProgressSaveV*); other versions are refused.
KNOWN_GAME_VERSIONS = {("v0.115.0", "5b7e59a8")}
PROFILE_IDS = (1, 2, 3)
PLATFORM_DIRS = ("steam", "default", "editor")
MODDED = "modded"
MANIFEST = "manifest.json"
SNAPSHOT = "snapshot"


class CarryoverError(RuntimeError):
    """A refusal or failure with a message meant for the user."""


# ---------------------------------------------------------------------------
# accounts and paths


@dataclass(frozen=True)
class Account:
    path: Path

    @property
    def platform(self) -> str:
        return self.path.parent.name

    @property
    def account_id(self) -> str:
        return self.path.name

    @property
    def user_dir(self) -> Path:
        return self.path.parent.parent

    @property
    def is_steam(self) -> bool:
        return self.platform == "steam"

    @property
    def modded(self) -> Path:
        return self.path / MODDED

    def label(self) -> str:
        """Path label without the account id (safe to paste into reports)."""
        return f"{self.user_dir.name}/{self.platform}/<account>"


def resolve_account(account_dir: str | None, user_dir: str | None) -> Account:
    if bool(account_dir) == bool(user_dir):
        raise CarryoverError("give exactly one of --account-dir or --user-dir")
    if account_dir:
        path = Path(account_dir).expanduser()
        if not path.is_dir():
            raise CarryoverError(f"account directory not found: {path}")
        if path.parent.name not in PLATFORM_DIRS or not path.name.isdigit():
            raise CarryoverError("--account-dir must be <user dir>/<steam|default>/<numeric id>")
        return Account(path.resolve())
    root = Path(user_dir).expanduser()
    found = []
    for platform in PLATFORM_DIRS:
        base = root / platform
        if base.is_dir():
            found += [child for child in base.iterdir() if child.is_dir() and child.name.isdigit()]
    if len(found) != 1:
        raise CarryoverError(f"expected one account under {root}, found {len(found)}; use --account-dir")
    return Account(found[0].resolve())


def rel(account: Account, path: Path) -> str:
    return path.relative_to(account.path).as_posix()


def normal_saves(account: Account, profile: int) -> Path:
    return account.path / f"profile{profile}" / "saves"


def modded_saves(account: Account, profile: int) -> Path:
    return account.modded / f"profile{profile}" / "saves"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_state(root: Path) -> dict[str, dict]:
    """{relative posix path: {size, sha256, mtime_ns}} for every file below root."""

    state: dict[str, dict] = {}
    if not root.exists():
        return state
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        for name in dirnames:
            if (base / name).is_symlink():
                raise CarryoverError(f"refusing symlink in save tree: {base / name}")
        for name in filenames:
            path = base / name
            if path.is_symlink():
                raise CarryoverError(f"refusing symlink in save tree: {path}")
            stat = path.stat()
            state[path.relative_to(root).as_posix()] = {"size": stat.st_size, "sha256": sha256_file(path), "mtime_ns": stat.st_mtime_ns}
    return state


def dir_list(root: Path) -> list[str]:
    if not root.exists():
        return []
    return sorted(Path(dirpath).relative_to(root).as_posix() for dirpath, _, _ in os.walk(root))


def read_json_object(path: Path, what: str) -> dict:
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CarryoverError(f"{what} is not valid JSON ({error})") from None
    if not isinstance(data, dict) or not isinstance(data.get("schema_version"), int) or isinstance(data.get("schema_version"), bool):
        raise CarryoverError(f"{what} is not a known save file (no integer schema_version)")
    return data


def check_profile_save(path: Path) -> None:
    data = read_json_object(path, path.name)
    if set(data) - {"schema_version", "last_profile_id"} or not isinstance(data.get("last_profile_id", 1), int):
        raise CarryoverError(f"{path.name} has unknown fields")


PREFS_FIELDS = {
    "schema_version", "fast_mode", "phobia_mode", "screenshake", "show_run_timer", "show_card_indices", "upload_data",
    "mute_in_background", "long_press", "text_effects_enabled", "show_mp_drawings", "bestiary_actions_preferred", "keyboard_mode",
}


def check_prefs_save(path: Path) -> None:
    data = read_json_object(path, path.name)
    unknown = set(data) - PREFS_FIELDS
    if unknown:
        raise CarryoverError(f"{path.name} has unknown fields {sorted(unknown)}")


def load_progress(path: Path, what: str) -> dict:
    try:
        return pm.load_progress_bytes(path.read_bytes())
    except pm.ProgressFormatError as error:
        raise CarryoverError(f"{what}: {error}") from None


# ---------------------------------------------------------------------------
# game version and Steam Cloud


def default_game_dirs() -> list[Path]:
    return [
        Path("C:/Program Files (x86)/Steam/steamapps/common/Slay the Spire 2"),
        Path("/mnt/c/Program Files (x86)/Steam/steamapps/common/Slay the Spire 2"),
    ]


def check_game_version(game_dir: str | None) -> dict:
    candidates = [Path(game_dir)] if game_dir else default_game_dirs()
    for directory in candidates:
        info = directory / "release_info.json"
        if info.is_file():
            data = json.loads(info.read_text(encoding="utf-8-sig"))
            key = (data.get("version"), data.get("commit"))
            if key not in KNOWN_GAME_VERSIONS:
                raise CarryoverError(
                    f"game {key[0]} ({key[1]}) is not a version this tool was checked against "
                    f"({', '.join(v for v, _ in sorted(KNOWN_GAME_VERSIONS))}); refusing"
                )
            return {"version": key[0], "commit": key[1]}
    raise CarryoverError("release_info.json not found; pass --game-dir <game folder>")


@dataclass
class CloudState:
    mode: str  # "not-steam", "cache", "declared-off"
    cache: steam_cloud.CloudCache | None = None

    def describe(self) -> str:
        if self.mode == "cache":
            return f"Steam Cloud cache found ({len(self.cache.entries)} entries); only cloud-synced modded files are changed"
        if self.mode == "declared-off":
            return "Steam Cloud declared unused (--no-steam-cloud); local files only"
        return "offline/non-Steam account; no Steam Cloud"


def resolve_cloud(account: Account, steam_dir: str | None, no_steam_cloud: bool) -> CloudState:
    if not account.is_steam:
        return CloudState("not-steam")
    candidates = [Path(steam_dir)] if steam_dir else steam_cloud.default_steam_dirs()
    for directory in candidates:
        vdf = steam_cloud.cache_path(directory, account.account_id)
        if vdf.is_file():
            try:
                return CloudState("cache", steam_cloud.load_cloud_cache(vdf))
            except steam_cloud.VdfError as error:
                raise CarryoverError(f"Steam Cloud cache is unreadable ({error}); refusing") from None
    if no_steam_cloud:
        return CloudState("declared-off")
    raise CarryoverError(
        "Steam account but no Steam Cloud cache (userdata/<id>/2868840/remotecache.vdf) was found. "
        "Pass --steam-dir <Steam folder>, or --no-steam-cloud if Steam Cloud is really not used for this game."
    )


# ---------------------------------------------------------------------------
# planning


@dataclass
class Op:
    kind: str  # "write" or "copy"
    target: str  # relative to the account dir
    data: bytes | None = None
    source: Path | None = None
    mtime_ns: int | None = None
    why: str = ""

    def describe(self) -> str:
        return f"{self.kind:5} {self.target}  ({self.why})"


@dataclass
class ProfilePlan:
    profile: int
    normal: dict | None = None
    modded_before: dict | None = None
    report: pm.Report = field(default_factory=pm.Report)
    notes: list[str] = field(default_factory=list)
    history_added: int = 0


@dataclass
class Plan:
    account: Account
    game: dict
    cloud: CloudState
    ops: list[Op] = field(default_factory=list)
    profiles: list[ProfilePlan] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    modded_state: dict = field(default_factory=dict)

    @property
    def regressions(self) -> list[str]:
        return [f"profile{p.profile}: {item}" for p in self.profiles for item in p.report.not_merged]

    def as_dict(self) -> dict:
        return {
            "tool_version": TOOL_VERSION,
            "account": self.account.label(),
            "game": self.game,
            "cloud": self.cloud.describe(),
            "profiles": [
                {
                    "profile": p.profile,
                    "normal": pm.progress_summary(p.normal) if p.normal else None,
                    "modded_before": pm.progress_summary(p.modded_before) if p.modded_before else None,
                    "merge": p.report.as_dict(),
                    "history_added": p.history_added,
                    "notes": p.notes,
                }
                for p in self.profiles
            ],
            "operations": [op.describe() for op in self.ops],
            "regressions": self.regressions,
            "blockers": self.blockers,
            "notes": self.notes,
        }


def _cloud_entry(plan: Plan, relative: str):
    return plan.cloud.cache.get(relative) if plan.cloud.mode == "cache" else None


def _plan_profile(plan: Plan, profile: int, include_history: bool) -> None:
    account = plan.account
    normal_dir, modded_dir = normal_saves(account, profile), modded_saves(account, profile)
    normal_progress = normal_dir / "progress.save"
    if not normal_progress.is_file():
        return
    pp = ProfilePlan(profile)
    plan.profiles.append(pp)
    pp.normal = load_progress(normal_progress, f"normal profile{profile} progress.save")
    modded_progress = modded_dir / "progress.save"
    target = rel(account, modded_progress)
    entry = _cloud_entry(plan, target)
    if modded_progress.exists():
        pp.modded_before = load_progress(modded_progress, f"modded profile{profile} progress.save")
    if plan.cloud.mode == "cache":
        if entry is None:
            plan.blockers.append(
                f"profile{profile}: Steam Cloud has no modded progress for this profile, so the game would delete a carried copy at start-up. "
                "Start the game once with mods enabled on this profile, quit, then run again."
            )
            return
        if pp.modded_before is None:
            plan.blockers.append(f"profile{profile}: the cloud has modded progress that is not on this PC yet. Start the game once with mods enabled, quit, then run again.")
            return
        ok, why = steam_cloud.local_matches_cloud(modded_progress, entry)
        if not ok:
            plan.blockers.append(
                f"profile{profile}: local modded progress is not the synced cloud copy ({why}); the game would replace it at start-up. "
                "Start the game once with mods enabled, quit, then run again."
            )
            return
    merged, pp.report = pm.merge_progress(pp.normal, pp.modded_before)
    if pp.modded_before is not None and merged == pp.modded_before:
        pp.notes.append("progress already carried over (no change)")
    else:
        if pp.modded_before is None:
            data = normal_progress.read_bytes()  # identical to the game's own first-time copy
            mtime = None
        else:
            data = pm.dump_progress(merged)
            mtime = modded_progress.stat().st_mtime_ns  # equals the cloud time when synced
        plan.ops.append(Op("write", target, data=data, mtime_ns=mtime, why="normal progress + modded-only progress"))
    # Runs in progress are deliberately left where they are.
    for run in ("current_run.save", "current_run_mp.save"):
        if (normal_dir / run).exists():
            pp.notes.append(f"{run} on the normal side is not copied (a run continues only where it was started)")
    prefs_target = modded_dir / "prefs.save"
    if not prefs_target.exists() and (normal_dir / "prefs.save").is_file():
        check_prefs_save(normal_dir / "prefs.save")
        if plan.cloud.mode == "cache" and _cloud_entry(plan, rel(account, prefs_target)) is None:
            pp.notes.append("prefs.save not created: it is not in Steam Cloud and the game would delete it at start-up")
        else:
            plan.ops.append(Op("copy", rel(account, prefs_target), source=normal_dir / "prefs.save", why="no modded prefs yet"))
    if include_history:
        source_dir, target_dir = normal_dir / "history", modded_dir / "history"
        if source_dir.is_dir():
            for source in sorted(source_dir.iterdir()):
                if not source.is_file() or not source.name.endswith(".run"):
                    continue
                destination = target_dir / source.name
                if not destination.exists():
                    plan.ops.append(Op("copy", rel(account, destination), source=source, mtime_ns=source.stat().st_mtime_ns, why="run history"))
                    pp.history_added += 1
                elif sha256_file(destination) != sha256_file(source):
                    pp.notes.append(f"history/{source.name} differs on the modded side and is kept as is")
            if pp.history_added and plan.cloud.mode == "cache":
                pp.notes.append("added history files are local-only; the game keeps them because the modded unique_id is preserved")


def build_plan(account: Account, game: dict, cloud: CloudState, include_history: bool = True) -> Plan:
    plan = Plan(account, game, cloud)
    # Walk the modded tree first: refuses symlinks; apply checks nothing moved since.
    plan.modded_state = tree_state(account.modded)
    for profile in PROFILE_IDS:
        normal_dir = normal_saves(account, profile)
        if normal_dir.is_symlink():
            raise CarryoverError(f"refusing symlink: {normal_dir}")
        _plan_profile(plan, profile, include_history)
    if not plan.profiles:
        plan.blockers.append("no normal progress.save was found for profiles 1-3")
    profile_save, modded_profile_save = account.path / "profile.save", account.modded / "profile.save"
    if profile_save.is_file() and not modded_profile_save.exists():
        check_profile_save(profile_save)
        if cloud.mode == "cache" and cloud.cache.get(rel(account, modded_profile_save)) is None:
            plan.notes.append("modded/profile.save not created: Steam Cloud has none, so the game would delete it; the game then opens profile 1")
        else:
            plan.ops.append(Op("copy", rel(account, modded_profile_save), source=profile_save, why="selected profile, as in the game's first-time copy"))
    plan.notes.append("settings.save is shared by normal and modded play and is not touched")
    return plan


# ---------------------------------------------------------------------------
# backup, apply, restore


def _now_tag() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _ensure_outside(account: Account, backup_root: Path) -> Path:
    backup_root = backup_root.expanduser().resolve()
    user_dir = account.user_dir.resolve()
    if backup_root == user_dir or user_dir in backup_root.parents:
        raise CarryoverError("--backup-root must be outside the game's save folder")
    return backup_root


def _write_json(path: Path, data: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _copy_tree(source: Path, destination: Path) -> None:
    for dirpath, _, filenames in os.walk(source):
        base = Path(dirpath)
        target_dir = destination / base.relative_to(source)
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in filenames:
            shutil.copy2(base / name, target_dir / name)


def make_backup(account: Account, backup_root: Path, purpose: str, extra: dict | None = None) -> Path:
    backup_root = _ensure_outside(account, backup_root)
    backup_root.mkdir(parents=True, exist_ok=True)
    folder = backup_root / f"sts2-progress-{purpose}-{_now_tag()}"
    folder.mkdir()
    state = tree_state(account.modded)
    existed = account.modded.exists()
    if existed:
        _copy_tree(account.modded, folder / SNAPSHOT / MODDED)
    copied = tree_state(folder / SNAPSHOT / MODDED)
    if {k: (v["size"], v["sha256"]) for k, v in copied.items()} != {k: (v["size"], v["sha256"]) for k, v in state.items()}:
        raise CarryoverError("backup verification failed; nothing was changed")
    manifest = {
        "tool": "tools/progress/carryover.py",
        "tool_version": TOOL_VERSION,
        "purpose": purpose,
        "created": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "account_dir": str(account.path),
        "modded_existed": existed,
        "modded_dirs": dir_list(account.modded),
        "modded_files": state,
        "status": "backed-up",
        **(extra or {}),
    }
    _write_json(folder / MANIFEST, manifest)
    return folder


def _write_bytes(path: Path, data: bytes, mtime_ns: int | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".carryover.tmp")
    with temporary.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    if mtime_ns is not None:
        os.utime(path, ns=(mtime_ns, mtime_ns))


def apply_plan(plan: Plan, backup_root: Path) -> Path:
    account = plan.account
    normal_before = {p: tree_state(account.path / f"profile{p}") for p in PROFILE_IDS}
    shared_before = {name: tree_state_file(account.path / name) for name in ("profile.save", "settings.save")}
    backup = make_backup(account, backup_root, "apply", {"game": plan.game, "plan": plan.as_dict()})
    manifest_path = backup / MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["modded_files"] != plan.modded_state:
        raise CarryoverError(f"the modded saves changed after planning (game running?); nothing was written. Backup: {backup}")
    manifest["status"] = "applying"
    _write_json(manifest_path, manifest)
    for op in plan.ops:
        destination = account.path / op.target
        if MODDED not in Path(op.target).parts[:1]:
            raise CarryoverError(f"internal error: refusing to write outside modded/: {op.target}")
        if op.kind == "write":
            _write_bytes(destination, op.data, op.mtime_ns)
        else:
            if destination.exists():
                raise CarryoverError(f"{op.target} appeared during apply; stopping (restore from {backup})")
            _write_bytes(destination, op.source.read_bytes(), op.mtime_ns)
    after = tree_state(account.modded)
    for op in plan.ops:
        expected = hashlib.sha256(op.data if op.kind == "write" else op.source.read_bytes()).hexdigest()
        if after[Path(op.target).relative_to(MODDED).as_posix()]["sha256"] != expected:
            raise CarryoverError(f"verification failed for {op.target}; restore from {backup}")
    if {p: tree_state(account.path / f"profile{p}") for p in PROFILE_IDS} != normal_before or shared_before != {
        name: tree_state_file(account.path / name) for name in ("profile.save", "settings.save")
    }:
        raise CarryoverError(f"the normal side changed during apply (game running?); restore from {backup}")
    manifest["status"] = "applied"
    manifest["after_files"] = after
    manifest["after_dirs"] = dir_list(account.modded)
    manifest["applied"] = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    _write_json(manifest_path, manifest)
    return backup


def tree_state_file(path: Path) -> dict | None:
    if not path.exists():
        return None
    stat = path.stat()
    return {"size": stat.st_size, "sha256": sha256_file(path), "mtime_ns": stat.st_mtime_ns}


def _content(state: dict) -> dict:
    return {key: (value["size"], value["sha256"]) for key, value in state.items()}


def load_backup(backup: Path) -> dict:
    manifest_path = backup / MANIFEST
    if not manifest_path.is_file():
        raise CarryoverError(f"{backup} is not a carryover backup (no {MANIFEST})")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("tool") != "tools/progress/carryover.py":
        raise CarryoverError(f"{backup} was not written by this tool")
    snapshot = tree_state(backup / SNAPSHOT / MODDED)
    if _content(snapshot) != _content(manifest["modded_files"]):
        raise CarryoverError(f"backup {backup} is damaged (snapshot does not match its manifest); refusing")
    return manifest


def plan_restore(account: Account, backup: Path, cloud: CloudState, force: bool) -> tuple[dict, list[str], list[str]]:
    manifest = load_backup(backup)
    blockers, notes = [], []
    if Path(manifest["account_dir"]).resolve() != account.path.resolve():
        blockers.append("the backup belongs to a different account directory")
    current = tree_state(account.modded)
    expected_now = manifest.get("after_files")
    if expected_now is None:
        notes.append(f"backup status is '{manifest.get('status')}'; the modded tree will be reset to the snapshot")
    elif _content(current) != _content(expected_now):
        message = "the modded saves changed after this carryover (for example a run was played); restoring would discard that"
        if force:
            notes.append(message + " — --force given, a safety backup of the current state is taken first")
        else:
            blockers.append(message + ". Use --force to restore anyway (a safety backup is taken first).")
    if cloud.mode == "cache":
        for name, info in manifest["modded_files"].items():
            entry = cloud.cache.get(f"{MODDED}/{name}")
            if entry and entry.time != info["mtime_ns"] // 1_000_000_000:
                notes.append(f"{MODDED}/{name}: the cloud copy changed since the backup; the restored file gets the cloud time so the game keeps it")
    return manifest, blockers, notes


def execute_restore(account: Account, backup: Path, manifest: dict, cloud: CloudState, backup_root: Path) -> Path:
    safety = make_backup(account, backup_root, "pre-restore", {"restoring": str(backup)})
    snapshot_root = backup / SNAPSHOT / MODDED
    wanted = manifest["modded_files"]
    current = tree_state(account.modded)
    for name in sorted(set(current) - set(wanted)):
        (account.modded / name).unlink()
    for name, info in wanted.items():
        destination = account.modded / name
        mtime = info["mtime_ns"]
        entry = cloud.cache.get(f"{MODDED}/{name}") if cloud.mode == "cache" else None
        if entry and mtime // 1_000_000_000 != entry.time:
            mtime = entry.time * 1_000_000_000
        have = current.get(name)
        if have and have["sha256"] == info["sha256"] and have["mtime_ns"] == mtime:
            continue
        _write_bytes(destination, (snapshot_root / name).read_bytes(), mtime)
    keep_dirs = set(manifest.get("modded_dirs", []))
    for directory in sorted(dir_list(account.modded), key=lambda item: item.count("/"), reverse=True):
        path = account.modded / directory if directory != "." else account.modded
        if directory not in keep_dirs and path.exists() and not any(path.iterdir()):
            path.rmdir()
    if not manifest.get("modded_existed") and account.modded.exists() and not any(account.modded.iterdir()):
        account.modded.rmdir()
    if _content(tree_state(account.modded)) != _content(wanted):
        raise CarryoverError(f"restore verification failed; the pre-restore state is in {safety}")
    return safety


# ---------------------------------------------------------------------------
# CLI


def _print(data: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    print(f"account : {data['account']}")
    print(f"game    : {data['game']['version']} ({data['game']['commit']})")
    print(f"cloud   : {data['cloud']}")
    for profile in data["profiles"]:
        print(f"\nprofile{profile['profile']}")
        for side in ("normal", "modded_before"):
            summary = profile[side]
            if summary is None:
                print(f"  {side:13}: (none)")
                continue
            chars = ", ".join(f"{c['id'].split('.')[-1]} A{c['max_ascension']}" for c in summary["characters"])
            print(f"  {side:13}: schema {summary['schema_version']}, unlocks {summary['total_unlocks']}, epochs {summary['epochs']}, {chars}")
        for item in profile["merge"]["merged"]:
            print(f"  kept from modded: {item}")
        for item in profile["merge"]["not_merged"]:
            print(f"  NOT MERGED      : {item}")
        for item in profile["merge"]["notes"] + profile["notes"]:
            print(f"  note            : {item}")
        if profile["history_added"]:
            print(f"  history         : +{profile['history_added']} file(s)")
    print("\noperations:" if data["operations"] else "\noperations: none (already up to date)")
    history = [line for line in data["operations"] if line.endswith("(run history)")]
    for line in data["operations"]:
        if line not in history or len(history) <= 5:
            print("  " + line)
    if len(history) > 5:
        print(f"  copy  {len(history)} run-history file(s) into modded/profileN/saves/history/ (use --json for the list)")
    for note in data["notes"]:
        print("note: " + note)
    for blocker in data["blockers"]:
        print("BLOCKED: " + blocker)


def _common(parser: argparse.ArgumentParser) -> None:
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--account-dir", help="<save folder>/steam/<SteamID64> (or default/<n> for offline copies)")
    where.add_argument("--user-dir", help="save folder such as %%APPDATA%%/SlayTheSpire2; must contain one account")
    parser.add_argument("--game-dir", help="game folder with release_info.json (default: the usual Steam location)")
    parser.add_argument("--steam-dir", help="Steam folder with userdata/ (default: the usual location)")
    parser.add_argument("--no-steam-cloud", action="store_true", help="declare that Steam Cloud is not used for this game")
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def _process_gate(account: Account) -> None:
    reasons = processes.check_safe(account.user_dir.name, account.is_steam)
    if reasons:
        raise CarryoverError("not safe to write now:\n  - " + "\n  - ".join(reasons))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("inspect", "summarise normal and modded progress"), ("plan", "show what apply would do (dry run)")):
        _common(sub.add_parser(name, help=text))
    apply_parser = sub.add_parser("apply", help="back up modded/ and carry progress over (dry run without --execute)")
    _common(apply_parser)
    apply_parser.add_argument("--backup-root", help="folder for backups, outside the save folder (required with --execute)")
    apply_parser.add_argument("--no-history", action="store_true", help="do not add normal run-history files")
    apply_parser.add_argument("--accept-regressions", action="store_true", help="apply even if some modded-only records cannot be merged")
    apply_parser.add_argument("--execute", action="store_true", help="really write (otherwise dry run)")
    restore_parser = sub.add_parser("restore", help="put modded/ back exactly as in a backup (dry run without --execute)")
    _common(restore_parser)
    restore_parser.add_argument("--backup", required=True, help="backup folder printed by apply")
    restore_parser.add_argument("--backup-root", help="folder for the safety backup taken before restoring (default: the backup's parent)")
    restore_parser.add_argument("--force", action="store_true", help="restore even if the modded saves changed after the carryover")
    restore_parser.add_argument("--execute", action="store_true", help="really write (otherwise dry run)")
    args = parser.parse_args(argv)
    try:
        account = resolve_account(args.account_dir, args.user_dir)
        cloud = resolve_cloud(account, args.steam_dir, args.no_steam_cloud)
        if args.command in ("plan", "apply"):
            game = check_game_version(args.game_dir)
        else:  # inspect/restore must keep working after a game update
            try:
                game = check_game_version(args.game_dir)
            except CarryoverError as error:
                print(f"warning: {error}", file=sys.stderr)
                game = {"version": "unchecked", "commit": "-"}
        if args.command == "restore":
            backup = Path(args.backup).expanduser().resolve()
            manifest, blockers, notes = plan_restore(account, backup, cloud, args.force)
            report = {"account": account.label(), "backup": str(backup), "files_in_backup": len(manifest["modded_files"]), "blockers": blockers, "notes": notes}
            print(json.dumps(report, indent=2, ensure_ascii=False))
            if blockers:
                return 2
            if not args.execute:
                print("dry run: add --execute to restore")
                return 0
            _process_gate(account)
            safety = execute_restore(account, backup, manifest, cloud, Path(args.backup_root) if args.backup_root else backup.parent)
            print(f"restored modded/ from {backup}\nsafety backup of the previous state: {safety}")
            return 0
        plan = build_plan(account, game, cloud, include_history=not getattr(args, "no_history", False))
        data = plan.as_dict()
        _print(data, args.json)
        if args.command in ("inspect", "plan"):
            return 0 if not plan.blockers else 2
        if plan.blockers:
            return 2
        if plan.regressions and not args.accept_regressions:
            print("BLOCKED: some modded-only records cannot be merged (listed as NOT MERGED). Re-run with --accept-regressions to accept that; they stay in the backup.")
            return 2
        if not plan.ops:
            return 0
        if not args.execute:
            print("\ndry run: nothing was written. Add --execute --backup-root <folder> to apply.")
            return 0
        if not args.backup_root:
            raise CarryoverError("--backup-root is required with --execute")
        _process_gate(account)
        backup = apply_plan(plan, Path(args.backup_root))
        print(f"\napplied {len(plan.ops)} operation(s). backup: {backup}")
        print(f"undo: restore --backup '{backup}' --execute")
        return 0
    except CarryoverError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
