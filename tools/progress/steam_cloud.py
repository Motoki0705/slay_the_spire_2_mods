"""Read-only view of the Steam Cloud cache for Slay the Spire 2 (app 2868840).

The game keeps saves in ``%APPDATA%/SlayTheSpire2/steam/<SteamID64>/`` and
mirrors them through ISteamRemoteStorage.  Steam's local cache of that cloud is
``<Steam>/userdata/<AccountID>/2868840/remotecache.vdf`` plus ``remote/``.

At start-up the game (``CloudSaveStore.SyncCloudToLocalInternal``) compares the
cloud timestamp of every save path with the local file's modification time.  If
they differ it downloads the cloud copy over the local file; if the cloud has no
copy it deletes the local file (history files are kept only when the cloud and
local progress share the same ``unique_id``).  This module only reads; it never
writes into the Steam directory.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

APP_ID = "2868840"
STEAMID64_BASE = 76561197960265728


class VdfError(ValueError):
    pass


def _tokens(text: str):
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
        elif ch == "/" and text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end < 0 else end + 1
        elif ch in "{}":
            yield ch
            i += 1
        elif ch == '"':
            j, out = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    out.append(text[j + 1])
                    j += 2
                else:
                    out.append(text[j])
                    j += 1
            if j >= n:
                raise VdfError("unterminated string")
            yield ("s", "".join(out))
            i = j + 1
        else:
            raise VdfError(f"unexpected character {ch!r}")


def parse_vdf(text: str) -> dict:
    """Parse Valve KeyValues text into nested dicts (string leaves)."""

    stack: list[dict] = [{}]
    pending: str | None = None
    for token in _tokens(text):
        if token == "{":
            if pending is None:
                raise VdfError("block without a key")
            child: dict = {}
            stack[-1][pending] = child
            stack.append(child)
            pending = None
        elif token == "}":
            if pending is not None or len(stack) == 1:
                raise VdfError("unbalanced block")
            stack.pop()
        else:
            value = token[1]
            if pending is None:
                pending = value
            else:
                stack[-1][pending] = value
                pending = None
    if pending is not None or len(stack) != 1:
        raise VdfError("truncated file")
    return stack[0]


@dataclass(frozen=True)
class CloudEntry:
    path: str
    size: int
    time: int
    sha1: str


@dataclass
class CloudCache:
    vdf_path: Path
    entries: dict[str, CloudEntry]

    @property
    def remote_dir(self) -> Path:
        return self.vdf_path.parent / "remote"

    def get(self, relative: str) -> CloudEntry | None:
        return self.entries.get(relative.replace("\\", "/"))

    def read_remote(self, relative: str) -> bytes | None:
        path = self.remote_dir / relative
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None


def load_cloud_cache(vdf_path: Path) -> CloudCache:
    data = parse_vdf(vdf_path.read_text(encoding="utf-8"))
    root = data.get(APP_ID)
    if not isinstance(root, dict):
        raise VdfError(f"{vdf_path}: no '{APP_ID}' block")
    entries = {}
    for key, value in root.items():
        if not isinstance(value, dict):
            continue
        try:
            entries[key] = CloudEntry(key, int(value["size"]), int(value["time"]), value["sha"].lower())
        except (KeyError, ValueError) as error:
            raise VdfError(f"{vdf_path}: malformed entry {key!r} ({error})") from None
    return CloudCache(vdf_path, entries)


def account_id32(steam_id64: str) -> str:
    value = int(steam_id64)
    if value <= STEAMID64_BASE:
        raise ValueError("not a SteamID64")
    return str(value - STEAMID64_BASE)


def cache_path(steam_dir: Path, steam_id64: str) -> Path:
    return steam_dir / "userdata" / account_id32(steam_id64) / APP_ID / "remotecache.vdf"


def default_steam_dirs() -> list[Path]:
    candidates = []
    program_files = os.environ.get("ProgramFiles(x86)")
    if program_files:
        candidates.append(Path(program_files) / "Steam")
    candidates.append(Path("C:/Program Files (x86)/Steam"))
    candidates.append(Path("/mnt/c/Program Files (x86)/Steam"))
    return candidates


def sha1_file(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def local_matches_cloud(local: Path, entry: CloudEntry) -> tuple[bool, str]:
    """True when the game will keep the local file at start-up.

    The game compares only timestamps (``DateTimeOffset`` inequality); equal
    timestamps mean "already synced", so local content is kept even if it
    differs (for example after a carryover that the game has not uploaded yet).
    """

    if not local.is_file():
        return False, "local file missing"
    stat = local.stat()
    if int(stat.st_mtime) != entry.time:
        return False, f"local mtime {int(stat.st_mtime)} != cloud time {entry.time}"
    if stat.st_size == entry.size and sha1_file(local) == entry.sha1:
        return True, "in sync with the cloud copy"
    return True, "same timestamp as the cloud copy; local changes are not uploaded yet"
