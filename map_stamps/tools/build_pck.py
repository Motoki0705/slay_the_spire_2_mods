#!/usr/bin/env python3
"""Pop Spire Stamps: public sources -> pinned local PCK -> explicit, owned installation.

Commands (none of them launches the game or touches saves/settings):
  build      generate the local-only PCK from the owned game into a NEW output directory
  verify     re-check a build directory against the pinned game
  install    copy a verified build into an explicit mods directory, with an ownership receipt
  uninstall  remove only a verified, receipt-owned installation
  bundle     public source ZIP (no game resources, no PCK, no DLL)
  local-zip  ZIP of a verified build's mod folder (local-only, not redistributable)
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
MOD_ROOT = HERE.parent
ROOT = MOD_ROOT.parent
sys.path.insert(0, str(ROOT))
from tools.spine.pck import ExtractionError, Pck, resource_path  # noqa: E402  (read-only reuse)

MOD_ID = "PopSpireStamps"
PREFIX = MOD_ID + "/"
PIN_FILE = HERE / "game-version.json"
MANIFEST = MOD_ROOT / (MOD_ID + ".json")
STAMPS = MOD_ROOT / "assets/stamps"
RUNTIME = ("stamp_overlay.gd", "wheel_math.gd", "stamp_library.gd", "settings.gd", "native_map_drawing.gd")
MAP_SCENE = "scenes/screens/map/map_screen.tscn"
PACK_SCRIPT = ROOT / "tools/pck_mod/pack.gd"
PACKAGE_FILES = (MOD_ID + ".json", MOD_ID + ".pck", "LOCAL_ONLY.txt")
INSTALL_RECEIPT = "pss-install.receipt"
LOCAL_NOTICE = ("Locally generated from your owned game (contains a modified copy of the game's map screen scene). "
                "Do not redistribute this folder, its PCK or a ZIP of it. Distribute the source bundle instead.\n")
OVERLAY_NODE = "PopSpireStampsOverlay"
SLOT_IDS = ("maru", "oni", "boss", "hatena", "oko", "heart")

# Mirrors map_stamps/runtime/settings.gd (tests check both against the same cases).
SETTINGS_DEFAULTS = {"SchemaVersion": 1, "Enabled": True, "TriggerKey": "Alt", "StampSize": 140.0,
                     "WheelRadius": 132.0, "DeadZone": 26.0, "StrokesPerFrame": 3, "MaxQueuedStamps": 4,
                     "MinPointStep": 1.5}
SETTINGS_RANGES = {"StampSize": (60.0, 400.0), "WheelRadius": (80.0, 260.0), "DeadZone": (8.0, 80.0),
                   "StrokesPerFrame": (1, 24), "MaxQueuedStamps": (1, 8), "MinPointStep": (0.5, 4.0)}
TRIGGER_KEYS = ("Alt", "LeftAlt", "RightAlt", "Q", "E", "R", "T", "F", "G", "Z", "X", "C", "B")


class BuildError(ValueError):
    pass


def digest(path) -> str:
    with Path(path).open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write_json(path, value) -> None:
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def no_symlinks(path) -> Path:
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise BuildError(f"Symlink paths are not accepted: {path}")
    return path.resolve()


def new_output(path, protected=()) -> Path:
    output = no_symlinks(path)
    if output.exists():
        raise BuildError(f"Output already exists; use a new output path: {output}")
    for other in protected:
        other = no_symlinks(other)
        if output == other or output.is_relative_to(other) or other.is_relative_to(output):
            raise BuildError("Output must be separate from the sources and the game")
    output.parent.mkdir(parents=True, exist_ok=True)
    return output


def load_stamp_schema():
    """The stamp contract lives with the stamp art (single source of truth)."""
    spec = importlib.util.spec_from_file_location("pss_stamp_schema", MOD_ROOT / "tools/stamp_art/stamp_schema.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- settings

def validate_settings(data):
    """Returns (values, error). Same rules as runtime/settings.gd."""
    if not isinstance(data, dict):
        return None, "not an object"
    values = dict(SETTINGS_DEFAULTS)
    for key, value in data.items():
        if key not in SETTINGS_DEFAULTS:
            return None, f"unknown key {key}"
        expected = SETTINGS_DEFAULTS[key]
        if isinstance(expected, bool):
            if not isinstance(value, bool):
                return None, f"{key} must be true/false"
        elif isinstance(expected, str):
            if not isinstance(value, str):
                return None, f"{key} must be a string"
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
            return None, f"{key} must be a number"
        elif isinstance(expected, int):
            if float(value) != int(value):
                return None, f"{key} must be an integer"
            value = int(value)
        else:
            value = float(value)
        if key in SETTINGS_RANGES and not SETTINGS_RANGES[key][0] <= value <= SETTINGS_RANGES[key][1]:
            return None, f"{key} outside {SETTINGS_RANGES[key][0]}..{SETTINGS_RANGES[key][1]}"
        values[key] = value
    if values["SchemaVersion"] != 1:
        return None, "SchemaVersion must be 1"
    if values["TriggerKey"] not in TRIGGER_KEYS:
        return None, "TriggerKey must be one of " + ", ".join(TRIGGER_KEYS)
    if values["DeadZone"] >= values["WheelRadius"] * 0.5:
        return None, "DeadZone must be under half the WheelRadius"
    return values, ""


def read_settings(path):
    if path is None:
        return dict(SETTINGS_DEFAULTS)
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BuildError(f"Settings unreadable: {error}") from error
    values, error = validate_settings(data)
    if values is None:
        raise BuildError(f"Invalid settings ({error}); nothing was built")
    return values


# ---------------------------------------------------------------- game + scaffold

def check_game(game):
    game = no_symlinks(game)
    pins = json.loads(PIN_FILE.read_text(encoding="utf-8"))
    for name, expected in pins["files"].items():
        path = no_symlinks(game / resource_path(name))
        if not path.is_file() or digest(path) != expected:
            raise BuildError(f"Game differs from pinned {pins['version']} / {pins['build']}: {name}. "
                             "After a game update, remove the mod and review compatibility before regenerating.")
    return game, pins


def fingerprints(game, pins):
    return {name: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns) for name in pins["files"] for s in [(game / name).stat()]}


def overlay_map_scene(original: str) -> str:
    """Append one last child; every original node, resource, uid and connection is kept."""
    if not original.startswith("[gd_scene ") or 'path="res://src/Core/Nodes/Screens/Map/NMapScreen.cs"' not in original:
        raise BuildError("Map screen scaffold contract mismatch")
    if OVERLAY_NODE in original or 'id="pss_overlay"' in original:
        raise BuildError("Map screen already contains the stamp overlay")
    if '[node name="MapScreen" type="Control"]' not in original or '[node name="Drawings"' not in original:
        raise BuildError("Map screen structure changed; review this game version")
    changed, count = re.subn(r"\A\[gd_scene load_steps=(\d+)", lambda m: f"[gd_scene load_steps={int(m[1]) + 1}", original, count=1)
    if count != 1:
        raise BuildError("Unsupported scene header")
    head = changed.index("\n") + 1
    changed = (changed[:head] + '\n[ext_resource type="Script" path="res://PopSpireStamps/runtime/stamp_overlay.gd" id="pss_overlay"]\n'
               + changed[head:])
    node = (f'[node name="{OVERLAY_NODE}" type="Control" parent="."]\n'
            "layout_mode = 1\nanchors_preset = 15\nanchor_right = 1.0\nanchor_bottom = 1.0\n"
            "grow_horizontal = 2\ngrow_vertical = 2\nmouse_filter = 2\n"
            'script = ExtResource("pss_overlay")\n')
    # Node sections must precede [connection] sections.
    match = re.search(r"^\[connection ", changed, flags=re.MULTILINE)
    if match:
        return changed[:match.start()] + node + "\n" + changed[match.start():]
    return changed.rstrip() + "\n\n" + node


# ---------------------------------------------------------------- stamps

def png_size(data: bytes):
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    width, height, depth, colour = struct.unpack(">IIBB", data[16:26])
    return width, height, depth, colour


def collect_stamps(stamps_dir: Path):
    """Valid stamps (and icons) to pack, plus the reasons for anything left out.
    A rejected stamp only disables its own slot; the runtime applies the same rule."""
    schema = load_stamp_schema()
    stamps_dir = no_symlinks(stamps_dir)
    files, skipped, stats = {}, [], {}
    try:
        manifest = json.loads((stamps_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BuildError(f"Stamp manifest unreadable: {error}") from error
    documents = {}
    for entry in manifest.get("stamps", []) if isinstance(manifest, dict) else []:
        name = entry.get("file") if isinstance(entry, dict) else None
        if isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,31}\.json", name):
            try:
                documents[name] = json.loads((stamps_dir / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                documents[name] = None
    problems = schema.validate_manifest(manifest, documents)
    if problems:
        skipped += ["manifest: " + p for p in problems]
    if not isinstance(manifest, dict) or not isinstance(manifest.get("stamps"), list):
        raise BuildError("Stamp manifest has no stamp list")
    kept_entries = []
    for entry in manifest["stamps"]:
        if not isinstance(entry, dict) or entry.get("id") not in SLOT_IDS:
            continue
        sid = entry["id"]
        doc = documents.get(f"{sid}.json")
        errors = ["missing or unreadable"] if doc is None else schema.validate_stamp(doc, expected_id=sid)
        if errors:
            skipped.append(f"{sid}: " + "; ".join(errors[:3]))
            continue
        kept_entries.append({"id": sid, "file": f"{sid}.json", "slot": entry["slot"]})
        files[PREFIX + f"stamps/{sid}.json"] = stamps_dir / f"{sid}.json"
        stats[sid] = schema.stats(doc)
        icon = stamps_dir / "icons" / f"{sid}.png"
        info = png_size(icon.read_bytes()) if icon.is_file() and not icon.is_symlink() else None
        if info is None or info[:2] != (256, 256) or info[3] != 6:
            skipped.append(f"{sid}: icon missing or not 256x256 RGBA (wheel previews the strokes)")
        else:
            files[PREFIX + f"stamps/icons/{sid}.png"] = icon
    if not kept_entries:
        raise BuildError("No valid stamp; nothing to build")
    return {"schema": 1, "stamps": kept_entries}, files, skipped, stats


# ---------------------------------------------------------------- godot

def godot_version(godot) -> tuple[str, str]:
    godot = shutil.which(str(godot)) or str(Path(godot).resolve())
    version = subprocess.check_output([godot, "--version"], text=True, timeout=30).strip()
    if not version.startswith("4.5.1.stable."):
        raise BuildError(f"Use standard Godot 4.5.1 stable, got: {version}")
    return godot, version


def run_godot(godot, project: Path, arguments, log: Path) -> str:
    try:
        result = subprocess.run([godot, "--headless", "--path", str(project), *map(str, arguments)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
    except subprocess.TimeoutExpired as error:
        raise BuildError(f"Godot timed out ({log.name})") from error
    log.write_text(result.stdout, encoding="utf-8", newline="\n")
    if result.returncode or "SCRIPT ERROR" in result.stdout or "Parse Error" in result.stdout:
        raise BuildError(f"Godot failed; see {log}:\n{result.stdout[-3000:]}")
    return result.stdout


def verify_pack(path, expected: dict) -> None:
    with Pck(path) as pack:
        if set(pack.entries) != set(expected):
            raise BuildError("Packed resource set differs from the reviewed file map")
        for name, value in expected.items():
            _, receipt = pack.read(name)
            if receipt["sha256"] != value:
                raise BuildError(f"Packed resource differs: {name}")
        pack.assert_unchanged()


def loader_manifest(path=MANIFEST) -> dict:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if value.get("id") != MOD_ID:
        raise BuildError("Manifest id must be PopSpireStamps")
    value.update(has_dll=False, has_pck=True, dependencies=[], affects_gameplay=False)
    return value


# ---------------------------------------------------------------- commands

def build(args):
    initial_pins = json.loads(PIN_FILE.read_text(encoding="utf-8"))
    initial_game = no_symlinks(args.game_dir)
    initial = fingerprints(initial_game, initial_pins)
    game, pins = check_game(args.game_dir)
    output = new_output(args.output, (MOD_ROOT, game))
    godot, version = godot_version(args.godot)
    preferences = read_settings(args.settings)
    stamp_manifest, stamp_files, skipped, stamp_stats = collect_stamps(args.stamps)
    with tempfile.TemporaryDirectory(prefix=".pss-local-", dir=output.parent) as temp:
        workspace = Path(temp)
        result = workspace / "result"
        result.mkdir()
        stage = workspace / "stage"
        (stage / PREFIX).mkdir(parents=True)
        (stage / "project.godot").write_text('config_version=5\n[application]\nconfig/name="pss-build"\n', encoding="utf-8", newline="\n")
        files = {}
        for name in RUNTIME:
            files[PREFIX + "runtime/" + name] = MOD_ROOT / "runtime" / name
        files.update(stamp_files)
        generated = {
            PREFIX + "config/settings.json": json.dumps(preferences, indent=2) + "\n",
            PREFIX + "config/pck-build.json": json.dumps({"schema": 1, "game": pins["version"], "build": pins["build"],
                                                          "source_pck_sha256": pins["files"]["SlayTheSpire2.pck"]}, indent=2) + "\n",
            PREFIX + "stamps/manifest.json": json.dumps(stamp_manifest, indent=2) + "\n",
        }
        with Pck(game / "SlayTheSpire2.pck") as pack:
            data, info = pack.read(MAP_SCENE, max_size=1024 * 1024)
            pack.assert_unchanged()
        if info["sha256"] != pins["scaffolds"][MAP_SCENE]:
            raise BuildError("Original map screen differs from the reviewed v0.115.0 scaffold")
        generated[MAP_SCENE] = overlay_map_scene(data.decode("utf-8"))
        staged = {}
        for name, source in files.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(no_symlinks(source), target)
            staged[name] = target
        for name, text in generated.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
            staged[name] = target
        shutil.copyfile(HERE / "pss_check.gd", stage / "pss_check.gd")
        run_godot(godot, stage, ["--script", "res://pss_check.gd", "--", "stage", result / "stage-check.json"], result / "stage-check.log")
        shutil.copyfile(PACK_SCRIPT, stage / "pack.gd")
        file_map = workspace / "file-map.json"
        write_json(file_map, {name: str(path) for name, path in sorted(staged.items())})
        package = result / MOD_ID
        package.mkdir()
        write_json(package / (MOD_ID + ".json"), loader_manifest(args.manifest))
        (package / "LOCAL_ONLY.txt").write_text(LOCAL_NOTICE, encoding="utf-8", newline="\n")
        pck = package / (MOD_ID + ".pck")
        run_godot(godot, stage, ["--script", "res://pack.gd", "--", file_map, pck], result / "pack.log")
        hashes = {name: digest(path) for name, path in sorted(staged.items())}
        verify_pack(pck, hashes)
        host = workspace / "readback"
        host.mkdir()
        (host / "project.godot").write_text('config_version=5\n[application]\nconfig/name="pss-readback"\n', encoding="utf-8", newline="\n")
        shutil.copyfile(HERE / "pss_check.gd", host / "pss_check.gd")
        run_godot(godot, host, ["--script", "res://pss_check.gd", "--", "pck", pck, result / "pck-check.json"], result / "pck-check.log")
        check = json.loads((result / "pck-check.json").read_text(encoding="utf-8"))
        if not check.get("ok") or not all(s["ok"] for s in check["slots"] if s["slot"] < len(SLOT_IDS) and SLOT_IDS[s["slot"]] in stamp_stats):
            raise BuildError(f"Packed runtime readback failed; see {result / 'pck-check.json'}")
        if fingerprints(game, pins) != initial:
            raise BuildError("Game files changed during the build; nothing was published")
        receipt = {"schema": 1, "kind": "PopSpireStamps-local-pck", "redistributable": False, "game_pins": pins,
                   "godot": version, "settings": preferences, "stamps": stamp_stats, "skipped": skipped,
                   "slot_costs": check["slots"],
                   "scaffold": {"path": MAP_SCENE, "original_sha256": info["sha256"], "generated_sha256": hashes[MAP_SCENE]},
                   "tool_sources": {p.relative_to(ROOT).as_posix(): digest(p) for p in [*sorted(HERE.glob("*.py")), *sorted(HERE.glob("*.gd")), PACK_SCRIPT]},
                   "packed_resources": hashes,
                   "package_files": {name: digest(package / name) for name in PACKAGE_FILES},
                   "custom_dlls": [], "game_launched": False}
        write_json(result / "build-receipt.json", receipt)
        result.rename(output)
    print(f"Built local-only PCK: {output / MOD_ID}\nNo game installation or launch performed.")
    for line in skipped:
        print("Skipped: " + line)
    return output


def check_package(build_dir, game):
    _, pins = check_game(game)
    build_dir = no_symlinks(build_dir)
    receipt = json.loads(no_symlinks(build_dir / "build-receipt.json").read_text(encoding="utf-8"))
    if (receipt.get("kind") != "PopSpireStamps-local-pck" or receipt.get("game_pins") != pins
            or set(receipt.get("package_files", {})) != set(PACKAGE_FILES)):
        raise BuildError("Local build receipt is missing, incompatible or malformed")
    package = build_dir / MOD_ID
    if {p.name for p in package.iterdir()} != set(PACKAGE_FILES):
        raise BuildError("Local package contains unexpected files")
    for name, expected in receipt["package_files"].items():
        if digest(no_symlinks(package / name)) != expected:
            raise BuildError(f"Local package was modified: {name}")
    manifest = json.loads((package / (MOD_ID + ".json")).read_text(encoding="utf-8"))
    if manifest.get("has_dll") is not False or manifest.get("has_pck") is not True or manifest.get("dependencies") != []:
        raise BuildError("Package manifest is not DLL-free")
    verify_pack(package / (MOD_ID + ".pck"), receipt["packed_resources"])
    return package, receipt


def check_owned_install(destination):
    destination = no_symlinks(destination)
    receipt_path = no_symlinks(destination / INSTALL_RECEIPT)
    if not receipt_path.is_file():
        raise BuildError("Existing folder has no Pop Spire Stamps ownership receipt; refusing to adopt or delete it")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if receipt.get("kind") != "PopSpireStamps-owned-install" or set(receipt.get("files", {})) != set(PACKAGE_FILES):
        raise BuildError("Unrecognized installation receipt")
    if {p.name for p in destination.iterdir()} != set(PACKAGE_FILES) | {INSTALL_RECEIPT}:
        raise BuildError("Installation contains unowned files; refusing to change it")
    for name, expected in receipt["files"].items():
        if digest(no_symlinks(destination / name)) != expected:
            raise BuildError(f"Installed file changed; keep it manually before replacing/removing: {name}")
    return receipt


def install(args):
    package, receipt = check_package(args.build_dir, args.game_dir)
    mods = no_symlinks(args.mods_dir)
    if not mods.exists() and mods.parent.is_dir():
        mods.mkdir()
    if not mods.is_dir():
        raise BuildError("--mods-dir must be a directory (or new directory under an existing parent)")
    destination = no_symlinks(mods / MOD_ID)
    if destination.exists():
        check_owned_install(destination)
    with tempfile.TemporaryDirectory(prefix=".pss-install-", dir=mods) as temp:
        staged = Path(temp) / MOD_ID
        staged.mkdir()
        for name in PACKAGE_FILES:
            shutil.copyfile(package / name, staged / name)
        write_json(staged / INSTALL_RECEIPT, {"schema": 1, "kind": "PopSpireStamps-owned-install",
                                              "files": receipt["package_files"], "game_pins": receipt["game_pins"]})
        check_owned_install(staged)
        previous = Path(temp) / "previous"
        if destination.exists():
            check_owned_install(destination)
            destination.rename(previous)
        try:
            staged.rename(destination)
        except BaseException:
            if previous.exists():
                previous.rename(destination)
            raise
    print(f"Installed only owned files: {destination}. Restart the game and enable Pop Spire Stamps in its mod settings.")


def uninstall(args):
    destination = no_symlinks(args.mods_dir) / MOD_ID
    check_owned_install(destination)
    shutil.rmtree(destination)
    print(f"Removed only the verified owned installation: {destination}. Saves and settings were not touched.")


def bundle_sources() -> dict:
    files = {}
    for sub in ("runtime", "config"):
        for path in sorted((MOD_ROOT / sub).rglob("*")):
            if path.is_file():
                files["map_stamps/" + path.relative_to(MOD_ROOT).as_posix()] = path
    for path in sorted(STAMPS.rglob("*")):
        if path.is_file() and path.suffix in {".json", ".png", ".svg"}:
            files["map_stamps/" + path.relative_to(MOD_ROOT).as_posix()] = path
    for path in sorted(MOD_ROOT.glob("tools/stamp_art/*.py")):
        files["map_stamps/" + path.relative_to(MOD_ROOT).as_posix()] = path
    for path in (HERE / "build_pck.py", HERE / "pss_check.gd", HERE / "game-version.json", MANIFEST):
        files["map_stamps/" + path.relative_to(MOD_ROOT).as_posix()] = path
    for name in ("tools/spine/pck.py", "tools/spine/__init__.py", "tools/pck_mod/pack.gd",
                 "docs/usage/map-stamps.md", "docs/development/map-stamps.md"):
        files[name] = ROOT / name
    return files


def bundle(args):
    """Public archive: only self-authored inputs and tools; nothing read from the game."""
    output = new_output(args.output, (MOD_ROOT,))
    files = bundle_sources()
    with tempfile.TemporaryDirectory(prefix=".pss-bundle-", dir=output.parent) as temp:
        staged = Path(temp) / "bundle.zip"
        hashes = {}
        with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, path in sorted(files.items()):
                data = no_symlinks(path).read_bytes()
                hashes[name] = hashlib.sha256(data).hexdigest()
                archive.writestr(name, data)
            archive.writestr("README.md", (ROOT / "docs/usage/map-stamps.md").read_text(encoding="utf-8"))
            archive.writestr("SOURCE_BUNDLE.json", json.dumps({"schema": 1, "mod": MOD_ID, "version": loader_manifest()["version"],
                                                               "redistributable": True, "game_resources": False,
                                                               "source_files": hashes}, indent=2) + "\n")
        staged.rename(output)
    print(f"Public source bundle (no game resources, DLLs or local PCK): {output}")


def local_zip(args):
    package, receipt = check_package(args.build_dir, args.game_dir)
    output = new_output(args.output, (package,))
    with tempfile.TemporaryDirectory(prefix=".pss-localzip-", dir=output.parent) as temp:
        staged = Path(temp) / "local.zip"
        with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in PACKAGE_FILES:
                archive.write(package / name, f"{MOD_ID}/{name}")
        staged.rename(output)
    print(f"Local-only ZIP (do not redistribute): {output}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("build")
    command.add_argument("--game-dir", type=Path, required=True)
    command.add_argument("--godot", default="godot")
    command.add_argument("--output", type=Path, required=True, help="new directory; existing paths are refused")
    command.add_argument("--settings", type=Path)
    command.add_argument("--stamps", type=Path, default=STAMPS)
    command.add_argument("--manifest", type=Path, default=MANIFEST)
    for name in ("verify", "install", "local-zip"):
        command = commands.add_parser(name)
        command.add_argument("--build-dir", type=Path, required=True)
        command.add_argument("--game-dir", type=Path, required=True)
        if name == "install":
            command.add_argument("--mods-dir", type=Path, required=True)
        if name == "local-zip":
            command.add_argument("--output", type=Path, required=True)
    command = commands.add_parser("uninstall")
    command.add_argument("--mods-dir", type=Path, required=True)
    command = commands.add_parser("bundle")
    command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "verify":
            check_package(args.build_dir, args.game_dir)
            print("Package contents, loader manifest and pinned game match.")
        else:
            {"build": build, "install": install, "uninstall": uninstall, "bundle": bundle, "local-zip": local_zip}[args.command](args)
    except (BuildError, ExtractionError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"build_pck: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
