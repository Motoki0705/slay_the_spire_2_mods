#!/usr/bin/env python3
"""Stage a throwaway Godot project and run map_stamps/tests/godot/run_tests.gd headless.

Usage: python3 map_stamps/tests/run_godot_tests.py --godot /path/to/Godot_v4.5.1-stable
Exit code 0 only when every check passes. Nothing outside a temporary directory is written.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parent
MOD = TESTS.parent


def run(godot: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="pss-godot-tests-") as temp:
        project = Path(temp)
        (project / "project.godot").write_text('config_version=5\n[application]\nconfig/name="pss-tests"\n', encoding="utf-8")
        shutil.copytree(MOD / "runtime", project / "PopSpireStamps/runtime")
        stamps = project / "PopSpireStamps/stamps"
        stamps.mkdir(parents=True)
        for path in (MOD / "assets/stamps").glob("*.json"):
            shutil.copyfile(path, stamps / path.name)
        shutil.copytree(MOD / "assets/stamps/icons", stamps / "icons")
        shutil.copytree(TESTS / "fixtures", project / "fixtures")
        shutil.copyfile(TESTS / "godot/run_tests.gd", project / "run_tests.gd")
        report = project / "report.json"
        result = subprocess.run([godot, "--headless", "--path", str(project), "--script", "res://run_tests.gd", "--", str(report)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
        if not report.is_file():
            raise RuntimeError("Godot produced no report:\n" + result.stdout[-3000:])
        data = json.loads(report.read_text(encoding="utf-8"))
        data["script_errors"] = [line for line in result.stdout.splitlines() if "SCRIPT ERROR" in line or "Parse Error" in line]
        data["returncode"] = result.returncode
        return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", required=True)
    args = parser.parse_args()
    data = run(args.godot)
    print(json.dumps(data, indent=2, ensure_ascii=False))
    return 0 if data["failed"] == 0 and not data["script_errors"] and data["returncode"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
