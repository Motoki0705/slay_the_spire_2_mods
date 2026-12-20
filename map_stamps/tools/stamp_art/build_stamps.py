#!/usr/bin/env python3
"""Convert stroke-only SVG sources into schema 1 stamp JSON + manifest (stdlib only).

    python3 map_stamps/tools/stamp_art/build_stamps.py          # write JSON + manifest
    python3 map_stamps/tools/stamp_art/build_stamps.py --check  # fail if committed JSON is stale

Icons, the review sheet and the draw-order GIF are rendered from the *JSON* by
render_stamps.py (needs Pillow), so what the wheel shows is what gets drawn.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from stamp_schema import DEFAULT_BUDGET, EXPECTED_SLOTS, SCHEMA, stats, validate_manifest, validate_stamp  # noqa: E402
from svg_strokes import read_svg  # noqa: E402

REPO = HERE.parents[2]
STAMP_DIR = REPO / "map_stamps" / "assets" / "stamps"
SRC_DIR = STAMP_DIR / "src"

# Simplification, in normalised units (frame half-width = 1.0).
RDP_EPSILON = 0.005  # max deviation from the authored curve
THIN_GAP = 0.012  # > schema minimum 0.01 so rounding cannot push a gap below it
DECIMALS = 4


def rdp(points: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i0, i1 = stack.pop()
        ax, ay = points[i0]
        bx, by = points[i1]
        dx, dy = bx - ax, by - ay
        seg = math.hypot(dx, dy)
        best, best_i = -1.0, -1
        for i in range(i0 + 1, i1):
            px, py = points[i]
            if seg == 0:
                d = math.hypot(px - ax, py - ay)
            else:
                d = abs(dy * px - dx * py + bx * ay - by * ax) / seg
            if d > best:
                best, best_i = d, i
        if best > eps:
            keep[best_i] = True
            stack.append((i0, best_i))
            stack.append((best_i, i1))
    return [p for p, k in zip(points, keep) if k]


def thin(points: list[tuple[float, float]], gap: float) -> list[tuple[float, float]]:
    if len(points) < 2:
        return list(points)
    out = [points[0]]
    for p in points[1:-1]:
        if math.dist(out[-1], p) >= gap:
            out.append(p)
    last = points[-1]
    if math.dist(out[-1], last) >= gap:
        out.append(last)
    elif len(out) > 1:
        out[-1] = last  # keep the true end point; drop the near-duplicate before it
    return out


def _round(v: float) -> float:
    r = round(v, DECIMALS)
    return 0.0 if r == 0 else r


def convert(svg_path: Path) -> dict:
    src, raw = read_svg(str(svg_path))
    cx, cy = src.view_center
    h = src.view_half
    strokes = []
    for si, sub in enumerate(raw):
        pts = [((x - cx) / h, (y - cy) / h) for x, y in sub]
        pts = rdp(pts, RDP_EPSILON)
        pts = [(_round(x), _round(y)) for x, y in pts]
        dedup = [pts[0]]
        for p in pts[1:]:
            if p != dedup[-1]:
                dedup.append(p)
        pts = thin(dedup, THIN_GAP)
        if len(pts) < 2:
            raise ValueError(f"{svg_path.name}: stroke {si} ({src.parts[si] or 'unnamed'}) collapses below 2 points")
        strokes.append([[x, y] for x, y in pts])
    return {
        "schema": SCHEMA,
        "id": src.stamp_id,
        "label_ja": src.label_ja,
        "meaning_ja": src.meaning_ja,
        "character": src.character,
        "slot": src.slot,
        "strokes": strokes,
    }


def _num(v: float) -> str:
    text = f"{v:.{DECIMALS}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def dumps_stamp(doc: dict) -> str:
    """Stable, diff-friendly JSON: one stroke per line."""
    head = {k: doc[k] for k in ("schema", "id", "label_ja", "meaning_ja", "character", "slot")}
    lines = ["{"]
    for k, v in head.items():
        lines.append(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},")
    lines.append('  "strokes": [')
    for i, stroke in enumerate(doc["strokes"]):
        body = ", ".join(f"[{_num(x)}, {_num(y)}]" for x, y in stroke)
        lines.append(f"    [{body}]{',' if i < len(doc['strokes']) - 1 else ''}")
    lines.append("  ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


def dumps_manifest(docs: list[dict]) -> str:
    entries = sorted(({"id": d["id"], "file": f"{d['id']}.json", "slot": d["slot"]} for d in docs), key=lambda e: e["slot"])
    lines = ["{", f'  "schema": {SCHEMA},', '  "stamps": [']
    for i, e in enumerate(entries):
        lines.append(f"    {json.dumps(e, ensure_ascii=False)}{',' if i < len(entries) - 1 else ''}")
    lines += ["  ]", "}"]
    return "\n".join(lines) + "\n"


def build(src_dir: Path = SRC_DIR) -> tuple[dict[str, str], list[str]]:
    """Return {relative file name: text} and a list of errors."""
    files: dict[str, str] = {}
    errors: list[str] = []
    docs = []
    for sid in EXPECTED_SLOTS:
        svg = src_dir / f"{sid}.svg"
        if not svg.exists():
            errors.append(f"missing source {svg}")
            continue
        doc = convert(svg)
        errs = validate_stamp(doc, DEFAULT_BUDGET, expected_id=sid)
        errors += [f"{sid}: {e}" for e in errs]
        docs.append(doc)
        files[f"{sid}.json"] = dumps_stamp(doc)
    files["manifest.json"] = dumps_manifest(docs)
    errors += validate_manifest(json.loads(files["manifest.json"]), {f"{d['id']}.json": d for d in docs})
    return files, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="do not write; fail if committed files differ")
    ap.add_argument("--out", type=Path, default=STAMP_DIR, help="output directory (default: assets/stamps)")
    ap.add_argument("--draft", action="store_true", help="write even if checks fail (for previews; still exits 1)")
    args = ap.parse_args(argv)

    files, errors = build()
    for name, text in files.items():
        if name == "manifest.json":
            continue
        s = stats(json.loads(text))
        print(f"{name:12s} strokes={s['strokes']:2d} points={s['points']:3d} bbox={s['bbox']}")
    if errors:
        print("\n".join(f"ERROR {e}" for e in errors), file=sys.stderr)
        if not args.draft:
            return 1
    stale = []
    for name, text in files.items():
        target = args.out / name
        if args.check:
            if not target.exists() or target.read_text(encoding="utf-8") != text:
                stale.append(name)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
    if stale:
        print(f"STALE (re-run build_stamps.py): {', '.join(stale)}", file=sys.stderr)
        return 1
    print("checked" if args.check else f"wrote {len(files)} files to {args.out}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
