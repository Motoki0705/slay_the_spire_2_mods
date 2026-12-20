#!/usr/bin/env python3
"""Helpers that produced the computed path data pasted into the SVG sources (stdlib only).

Most strokes were authored by hand. The ones below are geometry that is tedious to type:

    python3 map_stamps/tools/stamp_art/geometry_helpers.py heart-osty

prints the six closed "bone" capsules used in src/heart.svg (four finger bones along the
right half of the heart, then two wrist bones). Edit the parameters here and paste the
output back into the SVG if the heart is reshaped.
"""

from __future__ import annotations

import math
import sys

Point = tuple[float, float]
Cubic = tuple[Point, Point, Point, Point]

# The heart's right half in heart.svg (mirror of the smooth left half).
HEART_RIGHT: tuple[Cubic, Cubic] = (
    ((0, -6), (12, -30), (64, -30), (64, 8)),
    ((64, 8), (62, 38), (28, 64), (0, 94)),
)
# Finger-bone spans in "curve units": 0..1 is the first cubic, 1..2 the second.
FINGER_SPANS = ((0.03, 0.30), (0.38, 0.80), (0.88, 1.30), (1.38, 1.97))
BONE_HALF_WIDTH = 3.5
# Wrist bones: two straight capsules raised outward from the right lobe.
WRIST_DIRECTION = (0.8, -0.6)
WRIST_BASES = ((66.0, 20.0), (72.0, 28.0))
WRIST_FROM_TO = (6.0, 27.0)


def bezier(c: Cubic, t: float) -> Point:
    u = 1 - t
    return (
        u**3 * c[0][0] + 3 * u * u * t * c[1][0] + 3 * u * t * t * c[2][0] + t**3 * c[3][0],
        u**3 * c[0][1] + 3 * u * u * t * c[1][1] + 3 * u * t * t * c[2][1] + t**3 * c[3][1],
    )


def sample(curves, s0: float, s1: float, n: int = 10) -> list[Point]:
    out = []
    for i in range(n + 1):
        s = s0 + (s1 - s0) * i / n
        k = min(int(s), len(curves) - 1)
        out.append(bezier(curves[k], s - k))
    return out


def capsule(pts: list[Point], hw: float) -> str:
    """Closed outline around a centre line, with round end caps (SVG path data)."""

    def normal(i: int) -> Point:
        a, b = pts[max(i - 1, 0)], pts[min(i + 1, len(pts) - 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        return (-dy / length, dx / length)

    left = [(p[0] + normal(i)[0] * hw, p[1] + normal(i)[1] * hw) for i, p in enumerate(pts)]
    right = [(p[0] - normal(i)[0] * hw, p[1] - normal(i)[1] * hw) for i, p in enumerate(pts)]
    f = lambda p: f"{p[0]:.1f} {p[1]:.1f}"  # noqa: E731
    d = "M " + f(left[0]) + " " + " ".join("L " + f(p) for p in left[1:])
    d += f" A {hw:g} {hw:g} 0 0 0 " + f(right[-1])
    d += " " + " ".join("L " + f(p) for p in reversed(right[:-1]))
    d += f" A {hw:g} {hw:g} 0 0 0 " + f(left[0]) + " Z"
    return d


def heart_osty() -> list[str]:
    paths = [capsule(sample(HEART_RIGHT, s0, s1), BONE_HALF_WIDTH) for s0, s1 in FINGER_SPANS]
    dx, dy = WRIST_DIRECTION
    a, b = WRIST_FROM_TO
    for bx, by in WRIST_BASES:
        p0, p1 = (bx + dx * a, by + dy * a), (bx + dx * b, by + dy * b)
        mid = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
        paths.append(capsule([p0, mid, p1], BONE_HALF_WIDTH))
    return paths


def main(argv: list[str]) -> int:
    if argv[1:] != ["heart-osty"]:
        print(__doc__)
        return 2
    print("\n".join(heart_osty()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
