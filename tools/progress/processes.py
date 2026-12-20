"""Refuse to touch saves while the game (or Steam, for Steam accounts) is running.

A running Slay the Spire 2 keeps its progress in memory and writes it back, so
editing the files underneath it would be overwritten or produce a mix.  A copy
of the game can point at another user directory through ``override.cfg``
(``config/custom_user_dir_name``); such a copy is not a conflict for this
profile.  Anything that cannot be identified is treated as a conflict.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

GAME_EXE = "slaythespire2.exe"
STEAM_EXE = "steam.exe"
DEFAULT_USER_DIR_NAME = "SlayTheSpire2"


@dataclass(frozen=True)
class Proc:
    name: str
    pid: int
    path: str | None


class ProcessQueryError(RuntimeError):
    pass


def _is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def _powershell() -> str | None:
    for name in ("powershell.exe", "powershell", "pwsh.exe", "pwsh"):
        found = shutil.which(name)
        if found:
            return found
    return None


def query_processes() -> list[Proc]:
    """Return running SlayTheSpire2.exe / steam.exe processes (Windows or WSL)."""

    if sys.platform == "win32" or _is_wsl():
        shell = _powershell()
        if shell is None:
            raise ProcessQueryError("PowerShell is unavailable; cannot confirm that the game and Steam are closed")
        script = (
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
            "@(Get-CimInstance Win32_Process -Filter \"Name='SlayTheSpire2.exe' OR Name='steam.exe'\" | "
            "Select-Object Name,ProcessId,ExecutablePath) | ConvertTo-Json -Compress"
        )
        try:
            result = subprocess.run(
                [shell, "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ProcessQueryError(f"process query failed: {error}") from None
        if result.returncode != 0:
            raise ProcessQueryError("process query failed: " + result.stderr.decode("utf-8", "replace").strip()[:300])
        text = result.stdout.decode("utf-8-sig", "replace").strip()
        if not text:
            return []
        try:
            rows = json.loads(text)
        except json.JSONDecodeError:
            raise ProcessQueryError("process query returned unreadable output") from None
        if isinstance(rows, dict):
            rows = [rows]
        return [Proc(str(row.get("Name", "")), int(row.get("ProcessId", 0)), row.get("ExecutablePath")) for row in rows]
    procs = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            comm = (entry / "comm").read_text().strip()
        except OSError:
            continue
        if comm.lower().startswith("slaythespire2") or comm.lower() == "steam":
            procs.append(Proc(comm, int(entry.name), None))
    return procs


def _local_path(windows_path: str) -> Path:
    if sys.platform == "win32":
        return Path(windows_path)
    if re.match(r"^[A-Za-z]:[\\/]", windows_path):
        converter = shutil.which("wslpath")
        if converter:
            result = subprocess.run([converter, "-u", windows_path], capture_output=True, text=True, check=False)
            if result.returncode == 0 and result.stdout.strip():
                return Path(result.stdout.strip())
        drive = windows_path[0].lower()
        return Path(f"/mnt/{drive}") / windows_path[3:].replace("\\", "/")
    return Path(windows_path)


def user_dir_name_for_exe(executable: str | None) -> str | None:
    """Godot user-dir name a running game copy uses, or None when unknown."""

    if not executable:
        return None
    exe = _local_path(executable)
    override = exe.parent / "override.cfg"
    if not override.exists():
        return DEFAULT_USER_DIR_NAME
    try:
        text = override.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    use_custom = re.search(r"^\s*config/use_custom_user_dir\s*=\s*true\s*$", text, re.M)
    name = re.search(r'^\s*config/custom_user_dir_name\s*=\s*"([^"]+)"\s*$', text, re.M)
    if use_custom and name:
        return name.group(1)
    if re.search(r"config/(use_custom_user_dir|custom_user_dir_name)", text):
        return None
    return DEFAULT_USER_DIR_NAME


def conflicts(procs: list[Proc], user_dir_name: str, steam_account: bool) -> list[str]:
    """Human-readable reasons why writing to ``user_dir_name`` is unsafe now."""

    reasons = []
    for proc in procs:
        lowered = proc.name.lower()
        if lowered.startswith("slaythespire2"):
            used = user_dir_name_for_exe(proc.path)
            if used is None:
                reasons.append(f"Slay the Spire 2 is running (pid {proc.pid}) and its save folder cannot be identified")
            elif used.lower() == user_dir_name.lower():
                reasons.append(f"Slay the Spire 2 is running (pid {proc.pid}) on this save folder")
        elif lowered in (STEAM_EXE, "steam") and steam_account:
            reasons.append(f"Steam is running (pid {proc.pid}); exit Steam completely first")
    return reasons


def check_safe(user_dir_name: str, steam_account: bool, query=None) -> list[str]:
    try:
        procs = (query or query_processes)()
    except ProcessQueryError as error:
        return [str(error)]
    return conflicts(procs, user_dir_name, steam_account)


if __name__ == "__main__":  # pragma: no cover - manual diagnostic
    for proc in query_processes():
        print(proc.name, proc.pid, user_dir_name_for_exe(proc.path) if proc.name.lower().startswith("slay") else "")
    sys.exit(0)
