"""The concept: side plates, standoffs and sign holders on the StarterBot, in its STEP's frame.

**Status: illustrative.** The concept the Onshape parts are designed from, for the Developer's
review; the Onshape document becomes controlling once built.

The frame is the STEP's, in mm: z up, the wheels' axles at z = 0 and the floor at z = -52.4;
the intake at -y, the front; +x is the robot's left looking from behind, its battery side. The
numbers placed below were read from goBILDA's STEP, 3200-2627-0004, on 2026-12-01; `ROBOT`
names each. A side is +1 for +x and -1 for -x; the -x side is the +x side mirrored, less the
battery cutout.
"""

from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry

INCH = 25.4


@dataclass(frozen=True)
class Robot:
    """The StarterBot's measures, read from the STEP, mm."""

    floor_z: float = -52.4  # the mecanum wheels' lowest point
    top_z: float = 257.7  # the highest solid, a zip tie on the top gridplate
    front_y: float = -262.4  # the 72 mm Gecko intake wheels
    rear_y: float = 192.1  # the rear cross channel and the side rails' ends
    wheel_outer_x: float = 226.5  # the mecanum wheels' outer faces; 226.2 on -x
    wheel_r: float = 52.4
    wheel_front_y: float = -144.0
    wheel_rear_y: float = 120.0
    rail_outer_x: float = 180.0  # the side U-channel's outer wall, 1120-0015-0384
    rail_z: tuple[float, float] = (-24.0, 24.0)
    corner_channel_y: tuple[float, float] = (
        -168.0,
        -120.0,
    )  # the front 1-hole channel atop the rail, 1120-0001-0048
    corner_channel_z: tuple[float, float] = (24.0, 72.0)
    upright_outer_x: float = 92.0  # the rear upright's outer wall, 1120-0010-0264
    upright_y: tuple[float, float] = (64.0, 112.0)
    battery_y: tuple[float, float] = (-38.3, 86.3)  # the battery, 3100-0012-0020, on the +x rail
    battery_z: tuple[float, float] = (32.0, 79.8)
    centre_y: float = -31.9  # the solids' volume-weighted centre, a stand-in for the mass centre


ROBOT = Robot()

# The agreed choices, mm.
THICKNESS = 0.25 * INCH  # 3/16 in or 1/4 in, chosen at ssp.thickness
CLEARANCE = 0.25 * INCH  # around a wheel and the battery
HAND_HOLE = (4.5 * INCH, 1.25 * INCH)
INSIDE_RADIUS_MIN = INCH / 16  # a 1/8 in end mill
MIN_WEB = 0.5 * INCH  # polycarbonate narrower than this is cut away
MAX_HEIGHT = 17.5 * INCH

# The holders in use, 2025-license-plate-holder-*-side-b1.step, mm: length along y, height, depth.
HOLDER = (196.8, 101.4, 12.5)

# Chosen for the concept, mm.
PLATE_Z = (-24.0, 280.0)
HOLDER_Z0 = 95.0
HAND_HOLE_Z = 240.0
HAND_HOLE_SPACING = 220.0


@dataclass(frozen=True)
class Block:
    """A printed standoff or rail, a box from the robot's metal to the plate's inner face."""

    name: str
    x: tuple[float, float]
    y: tuple[float, float]
    z: tuple[float, float]
    bolts_robot: tuple[tuple[float, float], ...]  # (y, z) of the robot's holes it bolts to


def plate_inner_x() -> float:
    return ROBOT.wheel_outer_x - THICKNESS


def _slot(cy: float, cz: float, length: float, width: float) -> BaseGeometry:
    """A slot with round ends, `length` along y and `width` along z, centred on (cy, cz)."""
    r = width / 2
    return LineString([(cy - length / 2 + r, cz), (cy + length / 2 - r, cz)]).buffer(
        r, quad_segs=16
    )


def wheel_cutouts() -> list[BaseGeometry]:
    r = ROBOT.wheel_r + CLEARANCE
    return [
        Point(y, 0.0).buffer(r, quad_segs=32) for y in (ROBOT.wheel_front_y, ROBOT.wheel_rear_y)
    ]


def battery_cutout() -> BaseGeometry:
    (y0, y1), (z0, z1) = ROBOT.battery_y, ROBOT.battery_z
    c = CLEARANCE
    r = 2 * INSIDE_RADIUS_MIN
    return box(y0 - c + r, z0 - c + r, y1 + c - r, z1 + c - r).buffer(r, quad_segs=8)


def hand_holes() -> list[BaseGeometry]:
    cy = ROBOT.centre_y
    d = HAND_HOLE_SPACING / 2
    return [_slot(cy - d, HAND_HOLE_Z, *HAND_HOLE), _slot(cy + d, HAND_HOLE_Z, *HAND_HOLE)]


def plate(side: int) -> BaseGeometry:
    """A side plate's outline in (y, z), with its cutouts; the battery cutout on +x only."""
    r = 4 * INSIDE_RADIUS_MIN
    y0, y1 = ROBOT.front_y, ROBOT.rear_y
    z0, z1 = PLATE_Z
    shape: BaseGeometry = box(y0 + r, z0 + r, y1 - r, z1 - r).buffer(r, quad_segs=8)
    for cut in wheel_cutouts() + hand_holes():
        shape = shape.difference(cut)
    if side > 0:
        shape = shape.difference(battery_cutout())
    return round_corners(shape)


def round_corners(shape: BaseGeometry) -> BaseGeometry:
    """The shape with each web narrower than `MIN_WEB` cut away, which rounds each outside corner
    to half of it, and each inside corner rounded to the end mill's radius."""
    w = MIN_WEB / 2 + 0.05
    opened = shape.buffer(-w, quad_segs=16).buffer(w, quad_segs=16)
    r = INSIDE_RADIUS_MIN + 0.05
    return opened.buffer(r, quad_segs=16).buffer(-r, quad_segs=16)


def holder_box() -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    """The sign holder's box on the +x side, (x, y, z) ranges: against the plate's inner face."""
    length, height, depth = HOLDER
    cy = ROBOT.centre_y
    xi = plate_inner_x()
    return (xi - depth, xi), (cy - length / 2, cy + length / 2), (HOLDER_Z0, HOLDER_Z0 + height)


def blocks() -> list[Block]:
    """The printed standoffs and rails on the +x side."""
    xi = plate_inner_x()
    return [
        Block(
            "lower rail standoff",
            (ROBOT.rail_outer_x, xi),
            (8.0, 48.0),
            (-12.0, 12.0),
            ((16.0, 8.0), (40.0, -8.0)),
        ),
        Block(
            "front corner standoff",
            (ROBOT.rail_outer_x, xi),
            (-160.0, -128.0),
            (ROBOT.wheel_r + CLEARANCE, ROBOT.corner_channel_z[1]),
            ((-152.0, 64.0), (-136.0, 64.0)),
        ),
        Block(
            "upper rail to the rear upright",
            (ROBOT.upright_outer_x, xi),
            (72.0, 104.0),
            (188.0, 212.0),
            ((80.0, 200.0), (96.0, 200.0)),
        ),
    ]


def mirror_x(r: tuple[float, float]) -> tuple[float, float]:
    return (-r[1], -r[0])


def as_polygons(g: BaseGeometry) -> list[Polygon]:
    return list(getattr(g, "geoms", [g]))
