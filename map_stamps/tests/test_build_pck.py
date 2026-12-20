"""Unit tests for map_stamps/tools/build_pck.py (Python stdlib only; no game, no Godot).

Run: python3 -m unittest discover -s map_stamps/tests -p 'test_*.py'
Optional: PSS_GODOT=/path/to/Godot_v4.5.1-stable also runs the Godot headless suite.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

TESTS = Path(__file__).resolve().parent
MOD = TESTS.parent
ROOT = MOD.parent
spec = importlib.util.spec_from_file_location("pss_build", MOD / "tools/build_pck.py")
build = importlib.util.module_from_spec(spec)
sys.modules["pss_build"] = build
spec.loader.exec_module(build)

SCENE = """[gd_scene load_steps=3 format=3 uid="uid://sm6dqs1oybao"]

[ext_resource type="Script" uid="uid://bq0yj4xeu85h0" path="res://src/Core/Nodes/Screens/Map/NMapScreen.cs" id="1_se68p"]

[node name="MapScreen" type="Control"]
script = ExtResource("1_se68p")

[node name="TheMap" type="Control" parent="."]

[node name="Drawings" type="Control" parent="TheMap"]
"""


class SettingsTest(unittest.TestCase):
    def test_shared_cases_match_runtime_rules(self):
        cases = json.loads((TESTS / "fixtures/settings_cases.json").read_text(encoding="utf-8"))
        for case in cases:
            values, error = build.validate_settings(case["data"])
            self.assertEqual(values is not None, case["ok"], f"{case['name']}: {error}")

    def test_example_file_is_valid_and_default(self):
        data = json.loads((MOD / "config/settings.example.json").read_text(encoding="utf-8"))
        values, error = build.validate_settings(data)
        self.assertEqual(error, "")
        self.assertEqual(values, {**build.SETTINGS_DEFAULTS, **{k: type(build.SETTINGS_DEFAULTS[k])(v) for k, v in data.items()}})

    def test_runtime_defaults_mirror(self):
        text = (MOD / "runtime/settings.gd").read_text(encoding="utf-8")
        for key, value in build.SETTINGS_DEFAULTS.items():
            literal = json.dumps(value) if not isinstance(value, float) else repr(value)
            self.assertIn(f'"{key}": {literal}', text, key)
        for key in build.TRIGGER_KEYS:
            self.assertIn(f'"{key}"', text.split("TRIGGER_KEYS", 1)[1].split("\n", 1)[0])


class SceneTest(unittest.TestCase):
    def test_overlay_is_last_node_and_header_kept(self):
        out = build.overlay_map_scene(SCENE)
        self.assertTrue(out.startswith('[gd_scene load_steps=4 format=3 uid="uid://sm6dqs1oybao"]'))
        self.assertIn('path="res://PopSpireStamps/runtime/stamp_overlay.gd" id="pss_overlay"', out)
        last_node = out.rsplit("[node ", 1)[1]
        self.assertTrue(last_node.startswith('name="PopSpireStampsOverlay" type="Control" parent="."]'))
        self.assertIn("mouse_filter = 2", last_node)
        for line in SCENE.splitlines():
            if line.strip() and not line.startswith("[gd_scene"):
                self.assertIn(line, out)

    def test_overlay_goes_before_connections(self):
        out = build.overlay_map_scene(SCENE + '\n[connection signal="x" from="." to="." method="y"]\n')
        self.assertLess(out.index("PopSpireStampsOverlay"), out.index("[connection "))

    def test_rejects_unknown_or_repeated(self):
        with self.assertRaises(build.BuildError):
            build.overlay_map_scene(SCENE.replace("NMapScreen.cs", "Other.cs"))
        with self.assertRaises(build.BuildError):
            build.overlay_map_scene(build.overlay_map_scene(SCENE))
        with self.assertRaises(build.BuildError):
            build.overlay_map_scene(SCENE.replace('[node name="Drawings"', '[node name="Paint"'))


class StampsTest(unittest.TestCase):
    def test_real_stamps_all_packed(self):
        manifest, files, skipped, stats = build.collect_stamps(build.STAMPS)
        self.assertEqual(skipped, [])
        self.assertEqual([e["id"] for e in manifest["stamps"]], list(build.SLOT_IDS))
        self.assertEqual([e["slot"] for e in manifest["stamps"]], list(range(6)))
        self.assertEqual(len(files), 12)
        for sid, s in stats.items():
            self.assertLessEqual(s["strokes"], 24, sid)
            self.assertLessEqual(s["points"], 400, sid)

    def test_broken_stamps_disable_only_their_slots(self):
        manifest, files, skipped, _ = build.collect_stamps(TESTS / "fixtures/broken")
        kept = [e["id"] for e in manifest["stamps"]]
        self.assertEqual(kept, ["maru", "oko"])
        self.assertIn("PopSpireStamps/stamps/icons/maru.png", files)
        self.assertNotIn("PopSpireStamps/stamps/icons/oko.png", files)
        reasons = "\n".join(skipped)
        for sid in ("oni", "boss", "hatena", "heart"):
            self.assertIn(f"{sid}:", reasons)

    def test_png_header(self):
        size = build.png_size((build.STAMPS / "icons/maru.png").read_bytes())
        self.assertEqual(size[:2], (256, 256))
        self.assertEqual(size[3], 6)
        self.assertIsNone(build.png_size(b"not a png"))


class PackageTest(unittest.TestCase):
    def test_loader_manifest_is_pck_only(self):
        value = build.loader_manifest()
        self.assertEqual(value["id"], "PopSpireStamps")
        self.assertIs(value["has_dll"], False)
        self.assertIs(value["has_pck"], True)
        self.assertIs(value["affects_gameplay"], False)
        self.assertEqual(value["dependencies"], [])

    def test_source_bundle_has_no_game_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "bundle.zip"
            self.assertEqual(build.main(["bundle", "--output", str(out)]), 0)
            names = zipfile.ZipFile(out).namelist()
        self.assertIn("map_stamps/runtime/stamp_overlay.gd", names)
        self.assertIn("map_stamps/assets/stamps/manifest.json", names)
        self.assertIn("SOURCE_BUNDLE.json", names)
        for name in names:
            self.assertFalse(name.endswith((".pck", ".dll", ".tscn", ".exe")), name)
            self.assertNotIn("scenes/", name)
            self.assertNotIn("/qa/", name)

    def test_output_must_be_new(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(build.BuildError):
                build.new_output(temp)

    def test_install_refuses_unowned_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "PopSpireStamps"
            folder.mkdir()
            (folder / "PopSpireStamps.pck").write_bytes(b"someone else's")
            with self.assertRaises(build.BuildError):
                build.check_owned_install(folder)
            self.assertEqual(build.main(["uninstall", "--mods-dir", temp]), 1)
            self.assertTrue((folder / "PopSpireStamps.pck").is_file())


@unittest.skipUnless(os.environ.get("PSS_GODOT"), "set PSS_GODOT to run the Godot headless suite")
class GodotSuite(unittest.TestCase):
    def test_godot_headless(self):
        result = subprocess.run([sys.executable, str(TESTS / "run_godot_tests.py"), "--godot", os.environ["PSS_GODOT"]],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout[-3000:])


if __name__ == "__main__":
    unittest.main()
