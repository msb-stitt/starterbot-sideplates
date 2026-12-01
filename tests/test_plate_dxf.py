"""The DXF's inside-corner check, on loops written to a DXF and read back."""

from __future__ import annotations

import math
from pathlib import Path

from starterbot_sideplates.plate_dxf import Arc, Line, Loop, inside_corners, read, write

R = 1.5875  # a 1/8 in end mill's radius, mm


def poly(*pts: tuple[float, float]) -> Loop:
    return [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]


def rounded_square(x0: float, y0: float, x1: float, y1: float, r: float) -> Loop:
    return [
        Line((x0 + r, y0), (x1 - r, y0)),
        Arc((x1 - r, y0 + r), r, (x1 - r, y0), (x1, y0 + r), True),
        Line((x1, y0 + r), (x1, y1 - r)),
        Arc((x1 - r, y1 - r), r, (x1, y1 - r), (x1 - r, y1), True),
        Line((x1 - r, y1), (x0 + r, y1)),
        Arc((x0 + r, y1 - r), r, (x0 + r, y1), (x0, y1 - r), True),
        Line((x0, y1 - r), (x0, y0 + r)),
        Arc((x0 + r, y0 + r), r, (x0, y0 + r), (x0 + r, y0), True),
    ]


def circle(c: tuple[float, float], r: float) -> Loop:
    p = (c[0] + r, c[1])
    return [Arc(c, r, p, p, True)]


def round_trip(tmp_path: Path, loops: list[Loop]) -> list[Loop]:
    path = tmp_path / "plate.dxf"
    write(path, {"CUT": loops})
    return read(path, "CUT")


def test_a_plate_with_sharp_outside_corners_and_rounded_holes_passes(tmp_path: Path) -> None:
    loops = [poly((0, 0), (100, 0), (100, 80), (0, 80))]
    loops += [rounded_square(20, 20, 60, 50, R), circle((80, 60), 2.15)]
    assert inside_corners(round_trip(tmp_path, loops), R) == []


def test_a_square_hole_has_four_sharp_inside_corners(tmp_path: Path) -> None:
    loops = [
        poly((0, 0), (100, 0), (100, 80), (0, 80)),
        poly((20, 20), (60, 20), (60, 50), (20, 50)),
    ]
    found = inside_corners(round_trip(tmp_path, loops), R)
    assert sorted((round(p[0]), round(p[1])) for p, _ in found) == [
        (20, 20),
        (20, 50),
        (60, 20),
        (60, 50),
    ]


def test_a_notch_in_the_outline_has_two_sharp_inside_corners(tmp_path: Path) -> None:
    outline = poly((0, 0), (40, 0), (40, 30), (60, 30), (60, 0), (100, 0), (100, 80), (0, 80))
    found = inside_corners(round_trip(tmp_path, [outline]), R)
    assert sorted((round(p[0]), round(p[1])) for p, _ in found) == [(40, 30), (60, 30)]


def test_a_hole_smaller_than_the_cutter_is_caught(tmp_path: Path) -> None:
    loops = [poly((0, 0), (100, 0), (100, 80), (0, 80)), circle((50, 40), 1.0)]
    found = inside_corners(round_trip(tmp_path, loops), R)
    assert [round(r, 3) for _, r in found] == [1.0]


def test_a_rounded_hole_tighter_than_the_cutter_is_caught(tmp_path: Path) -> None:
    loops = [poly((0, 0), (100, 0), (100, 80), (0, 80)), rounded_square(20, 20, 60, 50, 1.0)]
    found = inside_corners(round_trip(tmp_path, loops), R)
    assert len(found) == 4 and all(math.isclose(r, 1.0) for _, r in found)
