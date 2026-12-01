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

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry

INCH = 25.4


@dataclass(frozen=True)
class Robot:
    """The StarterBot's measures, read from the STEP, mm."""

    floor_z: float = -52.4  # the mecanum wheels' lowest point
    top_z: float = 257.7  # the highest solid, a zip tie on the top gridplate
    front_y: float = -262.4  # the 72 mm Gecko intake wheels
    intake_wheel_y: float = -224.0  # the Gecko wheels' centres; their axles are upright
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


ROBOT = Robot()

# The agreed choices, mm.
THICKNESS = 0.25 * INCH  # 1/4 in polycarbonate, chosen at ssp.thickness
CLEARANCE = 0.25 * INCH  # around a wheel and the battery
HAND_HOLE = (5.0 * INCH, 1.5 * INCH)  # for a large adult hand
HAND_HOLE_FILLET = THICKNESS / 2  # the outer face's edge only, milled from that side
BATTERY_ACCESS = 20.0  # more than CLEARANCE, at the battery's front and rear
BATTERY_TOP_ACCESS = 40.0  # more than CLEARANCE, above the battery
HEAD_ALLOWANCE = 6.0  # a bolt head and washer on the plate's outer face; set from the parts chosen
INSIDE_RADIUS_MIN = INCH / 16  # a 1/8 in end mill
MIN_WEB = 0.5 * INCH  # polycarbonate narrower than this is cut away
MAX_HEIGHT = 17.5 * INCH

# The holders in use, 2025-license-plate-holder-*-side-b1.step, mm: the sign's slot, its window,
# the solid base under the slot, and the end walls beyond the slot, 5.0 mm there.
SLOT_LENGTH = 186.8
WINDOW = (177.8, 78.7)  # along y, and up from the base
HOLDER_BASE = 12.7
# This holder's end walls, widened to hold an M4 bolt and its captured nut; the slot and window
# are the holder in use's.
HOLDER_END = 13.0
M4_HOLE = 4.5
M4_NUT_FLATS = 7.0
# length along y, height, depth
HOLDER = (SLOT_LENGTH + 2 * HOLDER_END, 101.4, 12.5)

# Chosen for the concept, mm.
PLATE_Z = (-24.0, 355.0)
HOLDER_Z0 = 170.0
HAND_HOLE_Z = 315.0
PART_GAP = 2.0  # between two printed parts

# A 1/2 in hex shaft, its ends tapped 10-32, each end held by a 10-32 hex cap bolt through a plate.
HEX = 0.5 * INCH  # across the flats
SHAFT_BOLT_HOLE = 0.201 * INCH  # a 10-32 clearance hole, the #7 drill


@dataclass(frozen=True)
class Block:
    """A printed standoff or rail, a box from the robot's metal to the plate's inner face."""

    name: str
    x: tuple[float, float]
    y: tuple[float, float]
    z: tuple[float, float]
    bolts_robot: tuple[tuple[float, float], ...]  # (y, z) of the robot's holes it bolts to


@dataclass(frozen=True)
class Shaft:
    """A hex shaft from one plate's inner face to the other's, along x, at (y, z)."""

    name: str
    y: float
    z: float


def plate_outer_x() -> float:
    """In from the wheels' outer faces, so a bolt head on the plate stays in the robot's box."""
    return ROBOT.wheel_outer_x - HEAD_ALLOWANCE


def plate_inner_x() -> float:
    return plate_outer_x() - THICKNESS


def shafts() -> list[Shaft]:
    """Side to side, across the top front and low at the rear."""
    return [
        Shaft("top front shaft", ROBOT.intake_wheel_y + 20.0, PLATE_Z[1] - 20.0),
        Shaft("rear shaft", 176.0, 75.0),
    ]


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
    c, a, t = CLEARANCE, CLEARANCE + BATTERY_ACCESS, CLEARANCE + BATTERY_TOP_ACCESS
    r = 2 * INSIDE_RADIUS_MIN
    return box(y0 - a + r, z0 - c + r, y1 + a - r, z1 + t - r).buffer(r, quad_segs=8)


def plate_middle_y() -> float:
    """Halfway along the plate, front to back."""
    return (ROBOT.intake_wheel_y + ROBOT.rear_y) / 2


def hand_holes() -> list[BaseGeometry]:
    """One hand hold a plate, halfway along it and near its top."""
    return [_slot(plate_middle_y(), HAND_HOLE_Z, *HAND_HOLE)]


def plate(side: int) -> BaseGeometry:
    """A side plate's outline in (y, z), with its cutouts; the battery cutout on +x only."""
    r = 4 * INSIDE_RADIUS_MIN
    y0, y1 = ROBOT.intake_wheel_y, ROBOT.rear_y
    z0, z1 = PLATE_Z
    shape: BaseGeometry = box(y0 + r, z0 + r, y1 - r, z1 - r).buffer(r, quad_segs=8)
    bolts = [Point(s.y, s.z).buffer(SHAFT_BOLT_HOLE / 2, quad_segs=16) for s in shafts()]
    bolts += [Point(y, z).buffer(M4_HOLE / 2, quad_segs=16) for y, z in holder_bolts()]
    for cut in wheel_cutouts() + hand_holes() + bolts:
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
    """The sign holder's box on the +x side, (x, y, z) ranges: against the plate's inner face,
    centred on the plate, or moved forward to end `PART_GAP` before the upper rail standoff."""
    length, height, depth = HOLDER
    xi = plate_inner_x()
    (upper,) = [b for b in blocks() if b.name == "upper rail to the rear upright"]
    y1 = min(plate_middle_y() + length / 2, upper.y[0] - PART_GAP)
    return (xi - depth, xi), (y1 - length, y1), (HOLDER_Z0, HOLDER_Z0 + height)


def window_inset() -> float:
    """How far the holder's window starts from each of its ends."""
    return (HOLDER[0] - WINDOW[0]) / 2


def nut_fits(end_wall: float) -> bool:
    """Whether an M4 nut, centred in an end wall `end_wall` wide, stays clear of the slot."""
    corners = M4_NUT_FLATS / np.cos(np.pi / 6)
    return corners < end_wall


def holder_bolts() -> list[tuple[float, float]]:
    """(y, z) of the four bolts holding the holder to its plate: one low and one high in each end
    wall, centred in it."""
    _, (y0, y1), (z0, z1) = holder_box()
    inset = HOLDER_END / 2
    return [(y, z) for y in (y0 + inset, y1 - inset) for z in (z0 + inset, z1 - inset)]


def blocks() -> list[Block]:
    """The printed standoffs and rails on the +x side."""
    xi = plate_inner_x()
    return [
        Block(
            "lower rail standoff",
            (ROBOT.rail_outer_x, xi),
            (8.0, 48.0),
            (-24.0, 0.0),
            ((16.0, -16.0), (40.0, -16.0)),  # the rail's bottom row, reached from below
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
