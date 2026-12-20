"""Read stroke-only SVG stamp sources into ordered polylines (Python 3 stdlib only).

Conventions for ``map_stamps/assets/stamps/src/<id>.svg``:

* The root ``viewBox`` must be square. Its centre becomes the stamp origin and its
  half-width becomes 1.0, so ``viewBox="-100 -100 200 200"`` maps SVG units / 100.
  SVG's y axis already points down, matching the stamp schema.
* Every sub-path (each ``M``/``m``) is one stroke: pen down, follow, pen up.
  Document order is drawing order.
* Supported elements: ``path``, ``polyline``, ``polygon``, ``line``, ``circle``,
  ``ellipse`` and ``g``; ``transform`` on any of them is honoured.
* Elements (or groups) with ``data-export="false"`` are editing guides and are skipped,
  as are ``defs``/``title``/``desc``/``metadata``.
* Fill is never exported. Sources should use ``fill="none"``.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

SVG_NS = "{http://www.w3.org/2000/svg}"
SKIP_TAGS = {"defs", "title", "desc", "metadata", "style"}

Matrix = tuple[float, float, float, float, float, float]  # a b c d e f (SVG order)
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mat_mul(m: Matrix, n: Matrix) -> Matrix:
    """Return m·n (apply n first, then m)."""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + c * b2,
        b * a2 + d * b2,
        a * c2 + c * d2,
        b * c2 + d * d2,
        a * e2 + c * f2 + e,
        b * e2 + d * f2 + f,
    )


def mat_apply(m: Matrix, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


_TRANSFORM_RE = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)")
_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def parse_transform(text: str | None) -> Matrix:
    if not text:
        return IDENTITY
    result = IDENTITY
    consumed = 0
    for match in _TRANSFORM_RE.finditer(text):
        if text[consumed:match.start()].strip(" ,\t\n"):
            raise ValueError(f"unsupported transform syntax: {text!r}")
        consumed = match.end()
        name = match.group(1)
        args = [float(v) for v in _NUMBER_RE.findall(match.group(2))]
        if name == "matrix" and len(args) == 6:
            m = tuple(args)
        elif name == "translate" and len(args) in (1, 2):
            m = (1.0, 0.0, 0.0, 1.0, args[0], args[1] if len(args) == 2 else 0.0)
        elif name == "scale" and len(args) in (1, 2):
            m = (args[0], 0.0, 0.0, args[1] if len(args) == 2 else args[0], 0.0, 0.0)
        elif name == "rotate" and len(args) in (1, 3):
            r = math.radians(args[0])
            m = (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0.0, 0.0)
            if len(args) == 3:
                cx, cy = args[1], args[2]
                m = mat_mul(mat_mul((1.0, 0.0, 0.0, 1.0, cx, cy), m), (1.0, 0.0, 0.0, 1.0, -cx, -cy))
        elif name == "skewX" and len(args) == 1:
            m = (1.0, 0.0, math.tan(math.radians(args[0])), 1.0, 0.0, 0.0)
        elif name == "skewY" and len(args) == 1:
            m = (1.0, math.tan(math.radians(args[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            raise ValueError(f"bad transform arguments: {match.group(0)!r}")
        result = mat_mul(result, m)  # type: ignore[arg-type]
    if text[consumed:].strip(" ,\t\n"):
        raise ValueError(f"unsupported transform syntax: {text!r}")
    return result


# --------------------------------------------------------------------------- path data


class _Scanner:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def _skip(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in " \t\r\n,":
            self.pos += 1

    def at_end(self) -> bool:
        self._skip()
        return self.pos >= len(self.text)

    def peek_command(self) -> str | None:
        self._skip()
        if self.pos < len(self.text) and self.text[self.pos].isalpha():
            return self.text[self.pos]
        return None

    def command(self) -> str:
        cmd = self.peek_command()
        if cmd is None:
            raise ValueError(f"expected path command at {self.pos} in {self.text!r}")
        self.pos += 1
        return cmd

    def number(self) -> float:
        self._skip()
        match = _NUMBER_RE.match(self.text, self.pos)
        if not match:
            raise ValueError(f"expected number at {self.pos} in {self.text!r}")
        self.pos = match.end()
        return float(match.group(0))

    def flag(self) -> bool:
        self._skip()
        ch = self.text[self.pos : self.pos + 1]
        if ch not in ("0", "1"):
            raise ValueError(f"expected arc flag at {self.pos} in {self.text!r}")
        self.pos += 1
        return ch == "1"

    def has_number(self) -> bool:
        self._skip()
        return bool(self.pos < len(self.text) and _NUMBER_RE.match(self.text, self.pos))


def _cubic(p0, p1, p2, p3, step):
    approx = (
        math.dist(p0, p1) + math.dist(p1, p2) + math.dist(p2, p3) + math.dist(p0, p3)
    ) / 2
    n = max(8, math.ceil(approx / step))
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append(
            (
                u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1],
            )
        )
    return out


def _quad(p0, p1, p2, step):
    approx = (math.dist(p0, p1) + math.dist(p1, p2) + math.dist(p0, p2)) / 2
    n = max(8, math.ceil(approx / step))
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append(
            (
                u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1],
            )
        )
    return out


def _arc(p0, rx, ry, phi_deg, large, sweep, p1, step):
    """SVG elliptical arc, endpoint parameterisation (SVG 1.1 F.6.5)."""
    if p0 == p1:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [p1]
    phi = math.radians(phi_deg)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1p = cos_p * dx + sin_p * dy
    y1p = -sin_p * dx + cos_p * dy
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (p0[0] + p1[0]) / 2
    cy = sin_p * cxp + cos_p * cyp + (p0[1] + p1[1]) / 2

    def angle(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    theta1 = angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi
    length = abs(dtheta) * max(rx, ry)
    n = max(8, math.ceil(length / step))
    out = []
    for i in range(1, n + 1):
        t = theta1 + dtheta * i / n
        x = rx * math.cos(t)
        y = ry * math.sin(t)
        out.append((cos_p * x - sin_p * y + cx, sin_p * x + cos_p * y + cy))
    out[-1] = p1
    return out


def parse_path(d: str, step: float = 0.5) -> list[list[tuple[float, float]]]:
    """Flatten SVG path data into sub-paths (lists of points in user units)."""
    sc = _Scanner(d)
    subpaths: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    pos = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl = None
    last_cmd = ""
    cmd = ""
    while not sc.at_end():
        if sc.peek_command() is not None:
            cmd = sc.command()
        elif not cmd or cmd in "Zz":
            raise ValueError(f"path data continues without a command: {d!r}")
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = pos if rel else (0.0, 0.0)
        if c == "M":
            x, y = sc.number() + ox, sc.number() + oy
            if len(current) > 1:
                subpaths.append(current)
            current = [(x, y)]
            pos = start = (x, y)
            cmd = "l" if rel else "L"  # implicit lineto after the first pair
            last_ctrl = None
        elif c == "Z":
            if current and current[-1] != start:
                current.append(start)
            pos = start
            if len(current) > 1:
                subpaths.append(current)
            current = [start]
            last_ctrl = None
        elif c == "L":
            pos = (sc.number() + ox, sc.number() + oy)
            current.append(pos)
            last_ctrl = None
        elif c == "H":
            pos = (sc.number() + ox, pos[1])
            current.append(pos)
            last_ctrl = None
        elif c == "V":
            pos = (pos[0], sc.number() + (pos[1] if rel else 0.0))
            current.append(pos)
            last_ctrl = None
        elif c in ("C", "S"):
            if c == "C":
                p1 = (sc.number() + ox, sc.number() + oy)
            else:
                p1 = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_ctrl and last_cmd in "CS" else pos
            p2 = (sc.number() + ox, sc.number() + oy)
            p3 = (sc.number() + ox, sc.number() + oy)
            current.extend(_cubic(pos, p1, p2, p3, step))
            last_ctrl, pos = p2, p3
        elif c in ("Q", "T"):
            if c == "Q":
                p1 = (sc.number() + ox, sc.number() + oy)
            else:
                p1 = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_ctrl and last_cmd in "QT" else pos
            p2 = (sc.number() + ox, sc.number() + oy)
            current.extend(_quad(pos, p1, p2, step))
            last_ctrl, pos = p1, p2
        elif c == "A":
            rx, ry, phi = sc.number(), sc.number(), sc.number()
            large, sweep = sc.flag(), sc.flag()
            p1 = (sc.number() + ox, sc.number() + oy)
            current.extend(_arc(pos, rx, ry, phi, large, sweep, p1, step))
            pos = p1
            last_ctrl = None
        else:
            raise ValueError(f"unsupported path command {cmd!r}")
        last_cmd = c
    if len(current) > 1:
        subpaths.append(current)
    return subpaths


# --------------------------------------------------------------------------- elements


@dataclass
class StampSource:
    stamp_id: str
    label_ja: str
    meaning_ja: str
    character: str
    slot: int
    view_center: tuple[float, float]
    view_half: float
    strokes: list[list[tuple[float, float]]] = field(default_factory=list)  # normalised
    parts: list[str] = field(default_factory=list)  # data-part per stroke (documentation)


def _floats(text: str) -> list[float]:
    return [float(v) for v in _NUMBER_RE.findall(text or "")]


def _ellipse(cx: float, cy: float, rx: float, ry: float, step: float) -> list[tuple[float, float]]:
    n = max(16, math.ceil(2 * math.pi * max(rx, ry) / step))
    pts = [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]
    pts.append(pts[0])
    return pts


def _local(tag: str) -> str:
    return tag[len(SVG_NS):] if tag.startswith(SVG_NS) else tag


def _element_subpaths(el: ET.Element, step: float) -> list[list[tuple[float, float]]]:
    tag = _local(el.tag)
    if tag == "path":
        return parse_path(el.get("d", ""), step)
    if tag in ("polyline", "polygon"):
        vals = _floats(el.get("points", ""))
        pts = list(zip(vals[0::2], vals[1::2]))
        if tag == "polygon" and pts and pts[0] != pts[-1]:
            pts.append(pts[0])
        return [pts] if len(pts) > 1 else []
    if tag == "line":
        g = lambda k: float(el.get(k, "0"))  # noqa: E731
        return [[(g("x1"), g("y1")), (g("x2"), g("y2"))]]
    if tag == "circle":
        r = float(el.get("r", "0"))
        return [_ellipse(float(el.get("cx", "0")), float(el.get("cy", "0")), r, r, step)]
    if tag == "ellipse":
        return [
            _ellipse(
                float(el.get("cx", "0")),
                float(el.get("cy", "0")),
                float(el.get("rx", "0")),
                float(el.get("ry", "0")),
                step,
            )
        ]
    return []


def read_svg(path: str, step: float = 0.5) -> tuple[StampSource, list[list[tuple[float, float]]]]:
    """Return metadata and raw (un-simplified) strokes in SVG user units after transforms."""
    root = ET.parse(path).getroot()
    if _local(root.tag) != "svg":
        raise ValueError(f"{path}: root element is not <svg>")
    vb = _floats(root.get("viewBox", ""))
    if len(vb) != 4 or abs(vb[2] - vb[3]) > 1e-9 or vb[2] <= 0:
        raise ValueError(f"{path}: viewBox must be square, got {root.get('viewBox')!r}")
    meta = {k: root.get(f"data-{k}") for k in ("stamp-id", "label-ja", "meaning-ja", "character", "slot")}
    missing = [k for k, v in meta.items() if not v]
    if missing:
        raise ValueError(f"{path}: missing root attributes data-{', data-'.join(missing)}")
    src = StampSource(
        stamp_id=meta["stamp-id"],  # type: ignore[arg-type]
        label_ja=meta["label-ja"],  # type: ignore[arg-type]
        meaning_ja=meta["meaning-ja"],  # type: ignore[arg-type]
        character=meta["character"],  # type: ignore[arg-type]
        slot=int(meta["slot"]),  # type: ignore[arg-type]
        view_center=(vb[0] + vb[2] / 2, vb[1] + vb[3] / 2),
        view_half=vb[2] / 2,
    )
    raw: list[list[tuple[float, float]]] = []

    def walk(el: ET.Element, m: Matrix, part: str) -> None:
        tag = _local(el.tag)
        if tag in SKIP_TAGS or el.get("data-export") == "false":
            return
        m = mat_mul(m, parse_transform(el.get("transform")))
        part = el.get("data-part", part)
        for sub in _element_subpaths(el, step):
            raw.append([mat_apply(m, x, y) for x, y in sub])
            src.parts.append(part)
        for child in el:
            walk(child, m, part)

    for child in root:
        walk(child, IDENTITY, "")
    return src, raw
