"""Schema 1 checks for map stamp line data (Python 3 stdlib only).

The contract is shared with the runtime (wheel UI / map drawing). Keep this module the
single place that states it; build_stamps.py and the unit tests both call it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

SCHEMA = 1
CHARACTERS = ("ironclad", "silent", "regent", "necrobinder", "defect", "osty")
# Wheel order, clockwise from the top. Fixed by Issue #68.
EXPECTED_SLOTS = {"maru": 0, "oni": 1, "boss": 2, "hatena": 3, "oko": 4, "heart": 5}
STAMP_KEYS = ("schema", "id", "label_ja", "meaning_ja", "character", "slot", "strokes")
MANIFEST_ENTRY_KEYS = ("id", "file", "slot")


@dataclass(frozen=True)
class Budget:
    """Provisional per-stamp budget (Issue #68). Change only when the parent says so."""

    max_strokes: int = 24
    max_points: int = 400
    min_points_per_stroke: int = 2
    min_spacing: float = 0.01
    # The origin is where the player pressed Alt and must be the visual centre.
    max_center_offset: float = 0.1


DEFAULT_BUDGET = Budget()


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def bbox(strokes) -> tuple[float, float, float, float]:
    xs = [p[0] for s in strokes for p in s]
    ys = [p[1] for s in strokes for p in s]
    return min(xs), min(ys), max(xs), max(ys)


def validate_stamp(doc, budget: Budget = DEFAULT_BUDGET, expected_id: str | None = None) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["stamp document is not an object"]
    for key in STAMP_KEYS:
        if key not in doc:
            errs.append(f"missing key {key!r}")
    for key in doc:
        if key not in STAMP_KEYS:
            errs.append(f"unknown key {key!r} (schema {SCHEMA} is closed)")
    if errs:
        return errs
    sid = doc["id"]
    if doc["schema"] != SCHEMA or isinstance(doc["schema"], bool):
        errs.append(f"schema must be {SCHEMA}")
    if not isinstance(sid, str) or sid not in EXPECTED_SLOTS:
        errs.append(f"id {sid!r} is not one of {sorted(EXPECTED_SLOTS)}")
    elif expected_id is not None and sid != expected_id:
        errs.append(f"id {sid!r} does not match file name {expected_id!r}")
    for key in ("label_ja", "meaning_ja"):
        if not isinstance(doc[key], str) or not doc[key].strip():
            errs.append(f"{key} must be a non-empty string")
    if doc["character"] not in CHARACTERS:
        errs.append(f"character {doc['character']!r} not in {CHARACTERS}")
    slot = doc["slot"]
    if not isinstance(slot, int) or isinstance(slot, bool):
        errs.append("slot must be an integer")
    elif isinstance(sid, str) and sid in EXPECTED_SLOTS and slot != EXPECTED_SLOTS[sid]:
        errs.append(f"slot {slot} for {sid!r}; Issue #68 fixes it at {EXPECTED_SLOTS[sid]}")

    strokes = doc["strokes"]
    if not isinstance(strokes, list) or not strokes:
        return errs + ["strokes must be a non-empty list"]
    if len(strokes) > budget.max_strokes:
        errs.append(f"{len(strokes)} strokes > budget {budget.max_strokes}")
    total = 0
    for si, stroke in enumerate(strokes):
        if not isinstance(stroke, list) or len(stroke) < budget.min_points_per_stroke:
            errs.append(f"stroke {si}: needs >= {budget.min_points_per_stroke} points")
            continue
        total += len(stroke)
        prev = None
        for pi, pt in enumerate(stroke):
            if not (isinstance(pt, list) and len(pt) == 2 and all(_is_num(v) for v in pt)):
                errs.append(f"stroke {si} point {pi}: must be [x, y] numbers")
                prev = None
                continue
            x, y = pt
            if not (-1.0 <= x <= 1.0 and -1.0 <= y <= 1.0):
                errs.append(f"stroke {si} point {pi}: {pt} outside [-1, 1]")
            if prev is not None:
                gap = math.dist(prev, pt)
                if gap == 0:
                    errs.append(f"stroke {si} point {pi}: duplicate of previous point")
                elif gap < budget.min_spacing - 1e-9:
                    errs.append(f"stroke {si} point {pi}: spacing {gap:.4f} < {budget.min_spacing}")
            prev = pt
    if total > budget.max_points:
        errs.append(f"{total} points > budget {budget.max_points}")
    if not errs:
        x0, y0, x1, y1 = bbox(strokes)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if max(abs(cx), abs(cy)) > budget.max_center_offset:
            errs.append(
                f"bounding-box centre ({cx:.3f}, {cy:.3f}) is more than "
                f"{budget.max_center_offset} from the origin (origin = visual centre)"
            )
    return errs


def validate_manifest(manifest, stamps_by_file: dict) -> list[str]:
    """``stamps_by_file`` maps manifest ``file`` values to loaded stamp documents (or None)."""
    errs: list[str] = []
    if not isinstance(manifest, dict) or set(manifest) != {"schema", "stamps"}:
        return ["manifest must be an object with exactly 'schema' and 'stamps'"]
    if manifest["schema"] != SCHEMA:
        errs.append(f"manifest schema must be {SCHEMA}")
    entries = manifest["stamps"]
    if not isinstance(entries, list):
        return errs + ["manifest stamps must be a list"]
    if len(entries) != len(EXPECTED_SLOTS):
        errs.append(f"manifest has {len(entries)} stamps, expected {len(EXPECTED_SLOTS)}")
    seen_ids, seen_slots = set(), set()
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) != set(MANIFEST_ENTRY_KEYS):
            errs.append(f"entry {i}: must have exactly {MANIFEST_ENTRY_KEYS}")
            continue
        sid, fname, slot = entry["id"], entry["file"], entry["slot"]
        if sid in seen_ids:
            errs.append(f"entry {i}: duplicate id {sid!r}")
        if slot in seen_slots:
            errs.append(f"entry {i}: duplicate slot {slot!r}")
        seen_ids.add(sid)
        seen_slots.add(slot)
        if EXPECTED_SLOTS.get(sid) != slot:
            errs.append(f"entry {i}: {sid!r} must be slot {EXPECTED_SLOTS.get(sid)}, got {slot!r}")
        if fname != f"{sid}.json":
            errs.append(f"entry {i}: file must be {sid}.json, got {fname!r}")
        doc = stamps_by_file.get(fname)
        if doc is None:
            errs.append(f"entry {i}: {fname} is missing")
        elif isinstance(doc, dict) and (doc.get("id") != sid or doc.get("slot") != slot):
            errs.append(f"entry {i}: {fname} id/slot disagree with manifest")
    if seen_ids != set(EXPECTED_SLOTS):
        errs.append(f"manifest ids {sorted(seen_ids)} != {sorted(EXPECTED_SLOTS)}")
    return errs


def stats(doc) -> dict:
    strokes = doc["strokes"]
    x0, y0, x1, y1 = bbox(strokes)
    return {
        "strokes": len(strokes),
        "points": sum(len(s) for s in strokes),
        "bbox": [round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)],
    }
