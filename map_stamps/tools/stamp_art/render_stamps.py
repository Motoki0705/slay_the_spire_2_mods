#!/usr/bin/env python3
"""Render wheel icons, the review sheet and the draw-order GIF from stamp JSON.

Needs Pillow (same pin as the other asset tools in this repository):

    uv run --no-project --with pillow==11.3.0 python map_stamps/tools/stamp_art/render_stamps.py icons
    uv run --no-project --with pillow==11.3.0 python map_stamps/tools/stamp_art/render_stamps.py sheet docs/design/map-stamps/sheet-v02.png
    uv run --no-project --with pillow==11.3.0 python map_stamps/tools/stamp_art/render_stamps.py gif docs/design/map-stamps/draw-order-v02.gif
    uv run --no-project --with pillow==11.3.0 python map_stamps/tools/stamp_art/render_stamps.py preview /tmp/preview.png

Everything is drawn from map_stamps/assets/stamps/<id>.json — never from the SVG — so the
icons and sheets show exactly the polylines the runtime will hand to the map drawing.
The map-like background is procedural (no game resources are read or embedded).
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from stamp_schema import EXPECTED_SLOTS, stats  # noqa: E402

REPO = HERE.parents[2]
STAMP_DIR = REPO / "map_stamps" / "assets" / "stamps"
ICON_DIR = STAMP_DIR / "icons"

SS = 4  # supersampling factor
ICON_SIZE = 256
ICON_EXTENT = 0.86  # fraction of the icon the [-1, 1] frame occupies
ICON_LINE = (255, 248, 236, 255)
ICON_EDGE = (24, 18, 30, 255)
ICON_LINE_W = 7.0  # px at 256
ICON_EDGE_W = 4.0  # px of dark rim on each side of the light line

# Stand-ins for co-op player colours (the real palette is the game's; not read here).
PLAYER_COLORS = {
    "red": (214, 64, 58),
    "blue": (52, 120, 214),
    "green": (46, 150, 82),
    "gold": (214, 160, 34),
}
FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/mnt/c/Windows/Fonts/meiryob.ttc",
)


def load_stamps(stamp_dir: Path = STAMP_DIR) -> list[dict]:
    manifest = json.loads((stamp_dir / "manifest.json").read_text(encoding="utf-8"))
    docs = [json.loads((stamp_dir / e["file"]).read_text(encoding="utf-8")) for e in manifest["stamps"]]
    return sorted(docs, key=lambda d: d["slot"])


def font(size: int) -> ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


# --------------------------------------------------------------------------- drawing


def _polyline(draw: ImageDraw.ImageDraw, pts, width: float, color) -> None:
    w = max(1, round(width))
    if len(pts) >= 2:
        draw.line(pts, fill=color, width=w, joint="curve")
    r = width / 2
    for x, y in (pts[0], pts[-1]):  # round caps
        draw.ellipse((x - r, y - r, x + r, y + r), fill=color)


def stroke_layer(
    size: tuple[int, int],
    strokes,
    center: tuple[float, float],
    radius_px: float,
    width_px: float,
    color,
    limit: float | None = None,
) -> Image.Image:
    """Supersampled RGBA layer with constant-width round-capped polylines.

    ``limit`` (0..1) draws only that fraction of the total path length, in stroke order.
    """
    W, H = size[0] * SS, size[1] * SS
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cx, cy = center[0] * SS, center[1] * SS
    k = radius_px * SS
    paths = [[(cx + x * k, cy + y * k) for x, y in s] for s in strokes]
    if limit is not None:
        lengths = [sum(math.dist(a, b) for a, b in zip(p, p[1:])) for p in paths]
        budget = limit * sum(lengths)
        cut = []
        for p, length in zip(paths, lengths):
            if budget <= 0:
                break
            if budget >= length:
                cut.append(p)
                budget -= length
                continue
            part = [p[0]]
            for a, b in zip(p, p[1:]):
                d = math.dist(a, b)
                if budget >= d:
                    part.append(b)
                    budget -= d
                else:
                    t = budget / d if d else 0
                    part.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                    budget = 0
                    break
            cut.append(part)
        paths = cut
    for p in paths:
        _polyline(draw, p, width_px * SS, color)
    return layer.resize(size, Image.LANCZOS)


def outlined_layer(size, strokes, center, radius_px, line_w, edge_w, line_color=ICON_LINE, edge_color=ICON_EDGE, limit=None):
    edge = stroke_layer(size, strokes, center, radius_px, line_w + 2 * edge_w, edge_color, limit)
    line = stroke_layer(size, strokes, center, radius_px, line_w, line_color, limit)
    return Image.alpha_composite(edge, line)


def render_icon(doc: dict, size: int = ICON_SIZE) -> Image.Image:
    scale = size / ICON_SIZE
    return outlined_layer(
        (size, size),
        doc["strokes"],
        (size / 2, size / 2),
        size * ICON_EXTENT / 2,
        ICON_LINE_W * scale,
        ICON_EDGE_W * scale,
    )


# --------------------------------------------------------------------------- backgrounds


def map_background(size: tuple[int, int], seed: int = 7) -> Image.Image:
    """Procedural parchment with dotted routes and ink room marks (no game assets)."""
    W, H = size
    rng = random.Random(seed)
    base = Image.new("RGB", size, (214, 196, 156))
    small = (max(1, W // 2), max(1, H // 2))
    grain = bytes(min(255, max(0, int(rng.gauss(128, 22)))) for _ in range(small[0] * small[1]))
    noise = Image.frombytes("L", small, grain).resize(size, Image.BILINEAR).convert("RGB")
    base = Image.blend(base, ImageChops.multiply(base, noise), 0.22)
    vignette = Image.new("L", size, 0)
    vd = ImageDraw.Draw(vignette)
    vd.ellipse((-W * 0.25, -H * 0.35, W * 1.25, H * 1.35), fill=255)
    vignette = vignette.filter(ImageFilter.GaussianBlur(min(W, H) / 6))
    dark = Image.new("RGB", size, (150, 124, 86))
    base = Image.composite(base, dark, vignette)
    d = ImageDraw.Draw(base)
    ink = (92, 70, 52)
    cols = max(3, W // 150)
    rows = max(3, H // 120)
    nodes = [
        [
            (int((c + 0.5) * W / cols + rng.uniform(-30, 30)), int((r + 0.5) * H / rows + rng.uniform(-18, 18)))
            for c in range(cols)
        ]
        for r in range(rows)
    ]
    for r in range(rows - 1):
        for c in range(cols):
            for dc in (-1, 0, 1):
                if 0 <= c + dc < cols and rng.random() < (0.55 if dc else 0.7):
                    a, b = nodes[r][c], nodes[r + 1][c + dc]
                    n = int(math.dist(a, b) // 11)
                    for i in range(1, n):
                        t = i / n
                        x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
                        d.ellipse((x - 1.6, y - 1.6, x + 1.6, y + 1.6), fill=ink)
    for row in nodes:
        for x, y in row:
            kind = rng.choice("ooox?$")
            if kind == "o":
                d.ellipse((x - 9, y - 9, x + 9, y + 9), outline=ink, width=3)
            elif kind == "x":
                d.line((x - 8, y - 8, x + 8, y + 8), fill=ink, width=3)
                d.line((x - 8, y + 8, x + 8, y - 8), fill=ink, width=3)
            elif kind == "?":
                d.text((x, y), "?", fill=ink, font=font(22), anchor="mm")
            else:
                d.rectangle((x - 8, y - 6, x + 8, y + 7), outline=ink, width=3)
    return base


def checker(size: tuple[int, int], cell: int = 12) -> Image.Image:
    img = Image.new("RGB", size, (58, 56, 66))
    d = ImageDraw.Draw(img)
    for y in range(0, size[1], cell):
        for x in range(0, size[0], cell):
            if (x // cell + y // cell) % 2:
                d.rectangle((x, y, x + cell - 1, y + cell - 1), fill=(72, 70, 82))
    return img


# --------------------------------------------------------------------------- outputs


def write_icons(docs: list[dict], out_dir: Path = ICON_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for doc in docs:
        p = out_dir / f"{doc['id']}.png"
        render_icon(doc).save(p, optimize=True)
        paths.append(p)
    return paths


def _label(d: ImageDraw.ImageDraw, xy, text, size=18, fill=(236, 230, 220), anchor="la"):
    d.text(xy, text, fill=fill, font=font(size), anchor=anchor)


def render_sheet(docs: list[dict], title: str, notes: list[str] | None = None) -> Image.Image:
    """1:1 pixel review sheet. Map-size rows are drawn at their in-game pixel size."""
    pad = 24
    col_w = 300
    W = pad * 2 + col_w * 6
    widths = (3.0, 4.5, 6.0)
    sizes = (140, 90)
    row_heights = {"icon": 350, 140: 175, 90: 125}
    crop_h = 520
    H = 70 + row_heights["icon"] + len(widths) * (row_heights[140] + row_heights[90]) + crop_h + 16 + 22 * len(notes or []) + 14
    sheet = Image.new("RGB", (W, H), (30, 28, 36))
    d = ImageDraw.Draw(sheet)
    _label(d, (pad, 18), title, 26)
    y = 70
    # Row 1 — wheel icons at 256 px on a checker (alpha) background
    for i, doc in enumerate(docs):
        x = pad + i * col_w
        bg = checker((272, 272))
        sheet.paste(bg, (x, y))
        icon = render_icon(doc)
        sheet.paste(icon, (x + 8, y + 8), icon)
        s = stats(doc)
        _label(d, (x, y + 278), f"{doc['slot']} {doc['id']}「{doc['label_ja']}」 {doc['character']}", 17)
        _label(d, (x, y + 300), doc["meaning_ja"], 15, (210, 204, 196))
        _label(d, (x, y + 321), f"strokes {s['strokes']} / points {s['points']}", 15, (170, 166, 160))
    y += row_heights["icon"]
    # Rows 2.. — single colour, constant width, at map size on the procedural parchment
    colors = list(PLAYER_COLORS.values())
    for size in sizes:
        for wi, width in enumerate(widths):
            rh = row_heights[size]
            band = map_background((W - 2 * pad, rh - 20), seed=11 + wi + size)
            sheet.paste(band, (pad, y))
            for i, doc in enumerate(docs):
                cx = pad + i * col_w + col_w / 2
                tile = stroke_layer((size + 20, size + 20), doc["strokes"], ((size + 20) / 2, (size + 20) / 2), size / 2, width, colors[i % len(colors)] + (255,))
                sheet.paste(tile, (int(cx - (size + 20) / 2), int(y + (rh - 20) / 2 - (size + 20) / 2)), tile)
            _label(d, (pad + 6, y + 4), f"直径{size}px・線幅{width:g}px・単色（1:1、1920×1080想定）", 15, (60, 44, 30))
            y += rh
    # Final block — a 1:1 map crop with mixed stamps, sizes and colours
    scene = map_background((W - 2 * pad, crop_h), seed=3)
    sd = ImageDraw.Draw(scene)
    rng = random.Random(5)
    placements = []
    for i, doc in enumerate(docs):
        for j, size in enumerate((140, 90)):
            px = 100 + i * 296 + (j * 120) + rng.uniform(-20, 20)
            py = 140 + j * 230 + rng.uniform(-30, 30)
            placements.append((doc, size, (px, py), colors[(i + j) % len(colors)], 4.5 if j == 0 else 3.5))
    for doc, size, (px, py), color, width in placements:
        tile = stroke_layer((size + 20, size + 20), doc["strokes"], ((size + 20) / 2, (size + 20) / 2), size / 2, width, color + (255,))
        scene.paste(tile, (int(px - (size + 20) / 2), int(py - (size + 20) / 2)), tile)
        sd.line((px - 5, py, px + 5, py), fill=(20, 20, 20), width=1)
        sd.line((px, py - 5, px, py + 5), fill=(20, 20, 20), width=1)
    sheet.paste(scene, (pad, y))
    _label(d, (pad + 6, y + 4), "マップ想定（手続き生成の背景・1:1）。＋ = Altを押した点（原点）", 15, (60, 44, 30))
    y += crop_h + 16
    for note in notes or []:
        _label(d, (pad, y), note, 15, (190, 186, 178))
        y += 22
    return sheet


def render_gif(docs: list[dict], out: Path, cell: int = 220, frames: int = 48) -> None:
    cols = 3
    rows = math.ceil(len(docs) / cols)
    W, H = cols * cell, rows * cell
    bg = map_background((W, H), seed=21)
    images = []
    total = frames + 12  # hold the finished drawing
    for f in range(total):
        t = min(1.0, (f + 1) / frames)
        img = bg.copy()
        for i, doc in enumerate(docs):
            ox, oy = (i % cols) * cell, (i // cols) * cell
            tile = stroke_layer((cell, cell), doc["strokes"], (cell / 2, cell / 2 + 6), cell * 0.4, 4.0, PLAYER_COLORS["red"] + (255,), limit=t)
            img.paste(tile, (ox, oy), tile)
            ImageDraw.Draw(img).text((ox + 8, oy + 6), f"{doc['slot']} {doc['id']}", fill=(60, 44, 30), font=font(15))
        images.append(img.convert("P", palette=Image.ADAPTIVE, colors=64))
    images[0].save(out, save_all=True, append_images=images[1:], duration=[60] * frames + [1200] + [60] * 11, loop=0, optimize=True)


def render_preview(docs: list[dict], out: Path) -> None:
    """Working preview: big numbered strokes + small single-colour sizes."""
    big = 420
    W = big * 3
    H = (big + 140) * 2
    img = Image.new("RGB", (W, H), (240, 236, 228))
    d = ImageDraw.Draw(img)
    palette = [(200, 40, 40), (30, 110, 200), (20, 140, 70), (170, 90, 10), (130, 40, 170), (0, 130, 140)]
    for i, doc in enumerate(docs):
        ox, oy = (i % 3) * big, (i // 3) * (big + 140)
        d.rectangle((ox + 10, oy + 10, ox + big - 10, oy + big - 10), outline=(200, 196, 188))
        for si, stroke in enumerate(doc["strokes"]):
            layer = stroke_layer((big, big), [stroke], (big / 2, big / 2), big * 0.47, 3.0, palette[si % len(palette)] + (255,))
            img.paste(layer, (ox, oy), layer)
            x, y = stroke[0]
            d.text((ox + big / 2 + x * big * 0.47 + 3, oy + big / 2 + y * big * 0.47 - 12), str(si), fill=(0, 0, 0), font=font(11))
        s = stats(doc)
        d.text((ox + 14, oy + 14), f"{doc['id']} s{s['strokes']} p{s['points']}", fill=(0, 0, 0), font=font(16))
        bx = ox + 10
        for size, width in ((140, 4.5), (90, 4.5), (90, 3.0)):
            tile = stroke_layer((size + 10, size + 10), doc["strokes"], ((size + 10) / 2, (size + 10) / 2), size / 2, width, (180, 40, 40, 255))
            img.paste(tile, (bx, oy + big - 5), tile)
            bx += size + 18
    img.save(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("icons", "sheet", "gif", "preview"))
    ap.add_argument("out", nargs="?", type=Path)
    ap.add_argument("--title", default="Map Stamps — review sheet")
    ap.add_argument("--note", action="append", default=[])
    args = ap.parse_args(argv)
    docs = load_stamps()
    if args.what == "icons":
        for p in write_icons(docs, args.out or ICON_DIR):
            print(p)
    elif args.what == "sheet":
        render_sheet(docs, args.title, args.note).save(args.out, optimize=True)
        print(args.out)
    elif args.what == "gif":
        render_gif(docs, args.out)
        print(args.out)
    else:
        render_preview(docs, args.out)
        print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
