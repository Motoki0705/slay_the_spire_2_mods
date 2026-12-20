"""Schema 1 / budget / freshness checks for the map stamps (Python 3 stdlib only).

    python3 -m unittest discover -s map_stamps/tools/stamp_art -p 'test_*.py'
"""

from __future__ import annotations

import copy
import json
import math
import struct
import sys
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_stamps  # noqa: E402
from stamp_schema import CHARACTERS, DEFAULT_BUDGET, EXPECTED_SLOTS, validate_manifest, validate_stamp  # noqa: E402
from svg_strokes import parse_path, parse_transform, mat_apply  # noqa: E402

STAMP_DIR = build_stamps.STAMP_DIR
ICON_DIR = STAMP_DIR / "icons"


def load(name: str):
    return json.loads((STAMP_DIR / name).read_text(encoding="utf-8"))


def png_rgba(path: Path) -> tuple[int, int, int, int, list[bytearray]]:
    """(width, height, bit depth, colour type, unfiltered rows) without Pillow (8-bit RGBA)."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a PNG"
    pos, idat, ihdr = 8, b"", None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    w, h, depth, ctype, _, _, interlace = ihdr
    if (depth, ctype, interlace) != (8, 6, 0):
        return w, h, depth, ctype, []
    raw = zlib.decompress(idat)
    bpp, stride = 4, w * 4
    rows, prev = [], bytearray(stride)
    for y in range(h):
        ftype = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ftype == 1:
                line[i] = (line[i] + a) & 255
            elif ftype == 2:
                line[i] = (line[i] + b) & 255
            elif ftype == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif ftype == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(line)
        prev = line
    return w, h, depth, ctype, rows


class CommittedStamps(unittest.TestCase):
    def test_manifest_and_all_six(self):
        manifest = load("manifest.json")
        docs = {e["file"]: load(e["file"]) for e in manifest["stamps"] if (STAMP_DIR / e["file"]).exists()}
        self.assertEqual(validate_manifest(manifest, docs), [])
        self.assertEqual([e["slot"] for e in manifest["stamps"]], list(range(6)))

    def test_each_stamp_schema_and_budget(self):
        for sid, slot in EXPECTED_SLOTS.items():
            with self.subTest(stamp=sid):
                doc = load(f"{sid}.json")
                self.assertEqual(validate_stamp(doc, DEFAULT_BUDGET, expected_id=sid), [])
                self.assertEqual(doc["slot"], slot)
                self.assertIn(doc["character"], CHARACTERS)

    def test_characters_cover_the_cast(self):
        chars = {load(f"{sid}.json")["character"] for sid in EXPECTED_SLOTS}
        self.assertEqual(chars, set(CHARACTERS), "each stamp has its own character")

    def test_json_is_fresh_from_svg(self):
        files, errors = build_stamps.build()
        self.assertEqual(errors, [])
        for name, text in files.items():
            with self.subTest(file=name):
                self.assertEqual((STAMP_DIR / name).read_text(encoding="utf-8"), text, "re-run build_stamps.py")

    def test_icons_are_256_rgba_and_not_empty(self):
        for sid in EXPECTED_SLOTS:
            with self.subTest(icon=sid):
                w, h, depth, ctype, rows = png_rgba(ICON_DIR / f"{sid}.png")
                self.assertEqual((w, h, depth, ctype), (256, 256, 8, 6))
                alpha = [row[3::4] for row in rows]
                corners = [alpha[0][0], alpha[0][-1], alpha[-1][0], alpha[-1][-1]]
                self.assertEqual(corners, [0, 0, 0, 0], "transparent background")
                opaque = sum(1 for row in alpha for v in row if v == 255)
                self.assertGreater(opaque, 256 * 256 // 50, "the line drawing is present")


class Provenance(unittest.TestCase):
    def test_heart_bones_come_from_the_helper(self):
        import geometry_helpers

        svg = (STAMP_DIR / "src" / "heart.svg").read_text(encoding="utf-8")
        for d in geometry_helpers.heart_osty():
            self.assertIn(f'd="{d}"', svg)


class Validator(unittest.TestCase):
    """The checker itself must catch contract violations."""

    def setUp(self):
        self.good = load("maru.json")

    def errs(self, doc):
        return validate_stamp(doc, DEFAULT_BUDGET, expected_id="maru")

    def test_good(self):
        self.assertEqual(self.errs(self.good), [])

    def test_out_of_range(self):
        doc = copy.deepcopy(self.good)
        doc["strokes"][0][0] = [1.2, 0.0]
        self.assertTrue(any("outside" in e for e in self.errs(doc)))

    def test_duplicate_and_spacing(self):
        doc = copy.deepcopy(self.good)
        p = doc["strokes"][0][0]
        doc["strokes"][0].insert(1, list(p))
        self.assertTrue(any("duplicate" in e for e in self.errs(doc)))
        doc = copy.deepcopy(self.good)
        doc["strokes"][0].insert(1, [p[0] + 0.004, p[1]])
        self.assertTrue(any("spacing" in e for e in self.errs(doc)))

    def test_budget(self):
        doc = copy.deepcopy(self.good)
        doc["strokes"] = [[[-0.5, 0.0], [0.5, 0.0]]] * (DEFAULT_BUDGET.max_strokes + 1)
        self.assertTrue(any("strokes >" in e for e in self.errs(doc)))
        doc = copy.deepcopy(self.good)
        doc["strokes"] = [[[math.cos(i / 70), math.sin(i / 70) * 0.9] for i in range(DEFAULT_BUDGET.max_points + 1)]]
        self.assertTrue(any("points >" in e for e in self.errs(doc)))

    def test_single_point_stroke(self):
        doc = copy.deepcopy(self.good)
        doc["strokes"].append([[0.0, 0.0]])
        self.assertTrue(any(">= 2 points" in e for e in self.errs(doc)))

    def test_closed_schema(self):
        doc = copy.deepcopy(self.good)
        doc["color"] = "red"
        self.assertTrue(any("unknown key" in e for e in self.errs(doc)))

    def test_off_centre(self):
        doc = copy.deepcopy(self.good)
        doc["strokes"] = [[[0.3, 0.0], [0.9, 0.2]]]
        self.assertTrue(any("centre" in e for e in self.errs(doc)))

    def test_wrong_slot(self):
        doc = copy.deepcopy(self.good)
        doc["slot"] = 3
        self.assertTrue(any("slot" in e for e in self.errs(doc)))

    def test_manifest_duplicate_slot(self):
        manifest = load("manifest.json")
        docs = {e["file"]: load(e["file"]) for e in manifest["stamps"]}
        manifest["stamps"][1]["slot"] = 0
        self.assertNotEqual(validate_manifest(manifest, docs), [])


class SvgParsing(unittest.TestCase):
    def test_relative_commands_and_close(self):
        (sub,) = parse_path("m 0 0 l 10 0 v 10 h -10 z")
        self.assertEqual(sub[0], sub[-1])
        self.assertEqual(sub[:4], [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)])

    def test_subpaths_are_separate_strokes(self):
        self.assertEqual(len(parse_path("M 0 0 L 1 1 M 5 5 L 6 6")), 2)

    def test_arc_endpoints(self):
        (sub,) = parse_path("M -10 0 A 10 10 0 0 1 10 0")
        self.assertAlmostEqual(sub[-1][0], 10.0)
        mid = sub[len(sub) // 2]
        self.assertAlmostEqual(math.hypot(*mid), 10.0, places=3)
        self.assertLess(mid[1], 0, "sweep=1 from left to right passes over the top (y down)")

    def test_rotate_about_point(self):
        m = parse_transform("rotate(90 10 0)")
        x, y = mat_apply(m, 20, 0)
        self.assertAlmostEqual(x, 10.0)
        self.assertAlmostEqual(y, 10.0)


if __name__ == "__main__":
    unittest.main()
