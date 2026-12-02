"""The bill of materials, from `build/export/`, written as Markdown to `build/export/bom.md`.

    python -m starterbot_sideplates.bom

**Status: controlling**, written 2026-12-01, the two threads past the nut 2026-12-02. Each M4
bolt is the shortest of goBILDA's lengths that reaches `PAST` beyond its nut, goBILDA's
nylon-insert `2812-0004-0007`, the nut pulled against the near side of its pocket. The holes are
counted from each plate's DXF: a hole is the sign holder's when it lies within the holder's box,
the upper standoff's when within that standoff's, and a lower or corner standoff's otherwise. A
standoff's hole takes a bolt from the plate and one from the robot.
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

from starterbot_sideplates import plate_dxf

EXPORT = Path("build/export")
# goBILDA's M4 socket head cap screws, 2800-0004-00xx, xx the length, read 2026-12-01 from
# https://www.gobilda.com/m4-socket-head-screws/.
LENGTHS = [5, 6, 7, 8, 9, 10, 11, 12, 14, 16, 18, 20, 22, 25]  # mm
LONGEST = 25.0  # mm, the Developer's limit
WASHER = 1.0  # mm, 2801-0004-0008 in goBILDA's STEP
NUT_IN = 3.0  # mm of plastic between a standoff's end and its nut's slot, onshape_build.NUT_IN
NUT = 4.87  # mm, 2812-0004-0007 along the bolt in goBILDA's STEP
PAST = 1.4  # mm, two threads of M4 × 0.7 beyond the nut, the Developer's words of 2026-12-02
WALL = 2.5  # mm, each U-channel wall a standoff bolts to, read from Onshape 2026-12-01
GAP = 0.5  # mm, the upper standoff's plug off the post's inner leg, onshape_upper.GAP_IN
HOLDER_BACK_POCKET = 5.0  # mm, the holder's nut pockets cut from its back face
M4_RADIUS = 2.15  # mm, onshape_build.M4_HOLE / 2
SHAFT_RADIUS = 0.201 * 25.4 / 2  # mm, the hex shafts' bolt holes, a 10-32 clearance


def bolt(reach: float) -> int:
    """The shortest length reaching `reach` from under the head."""
    for n in LENGTHS:
        if n >= reach - 1e-6:
            if n > LONGEST:
                break
            return n
    raise ValueError(f"no goBILDA M4 of {LONGEST} mm or less reaches {reach} mm")


@dataclass(frozen=True)
class Joint:
    what: str
    reach: float  # mm from under the head to the far side of the nut's pocket
    count: int

    @property
    def length(self) -> int:
        return bolt(self.reach)


def joints(report: dict, plate_t: float, holder_t: float) -> tuple[list[Joint], int]:
    """The M4 joints and the count of 10-32 bolts, from the plates' DXFs."""
    holder_holes = standoff_holes = upper_holes = shaft_holes = 0
    for pid, part in report["parts"].items():
        if "dxf" not in part:
            continue
        side = part["name"].split("-side")[0]
        holder = next(
            p for p in report["parts"].values() if p["name"] == f"{side}-side sign holder"
        )
        hb = holder["box_mm"]
        ub = next(
            p["box_mm"]
            for p in report["parts"].values()
            if p["name"] == f"{side}-side upper rail to the rear upright"
        )
        name = next(f["file"] for f in part["files"] if f["file"].endswith(".dxf"))
        loops = plate_dxf.read(EXPORT / name, "CUT")
        b = part["box_mm"]
        u_sign = 1.0 if b[0] > 0 else -1.0
        u0 = min(u_sign * b[2], u_sign * b[3])
        for loop in loops:
            s = loop[0]
            if len(loop) != 1 or not isinstance(s, plate_dxf.Arc):
                continue
            y, z = u_sign * (s.centre[0] + u0), s.centre[1] + b[4]
            if math.isclose(s.radius, SHAFT_RADIUS, abs_tol=0.01):
                shaft_holes += 1
            elif not math.isclose(s.radius, M4_RADIUS, abs_tol=0.01):
                raise ValueError(f"{pid}: a hole of radius {s.radius} mm")
            elif hb[2] <= y <= hb[3] and hb[4] <= z <= hb[5]:
                holder_holes += 1
            elif ub[2] <= y <= ub[3] and ub[4] <= z <= ub[5]:
                upper_holes += 1
            else:
                standoff_holes += 1
    nut = NUT + PAST
    holder_nut = holder_t - HOLDER_BACK_POCKET + nut
    found = [
        Joint(
            "a standoff to its plate",
            WASHER + plate_t + NUT_IN + nut,
            standoff_holes + upper_holes,
        ),
        Joint(
            "a lower or corner standoff to the robot's U-channel",
            WASHER + WALL + NUT_IN + nut,
            standoff_holes,
        ),
        Joint(
            "an upper standoff's plug to its top post's inner leg",
            WASHER + WALL + GAP + NUT_IN + nut,
            upper_holes,
        ),
        Joint("a sign holder to its plate", WASHER + plate_t + holder_nut, holder_holes),
    ]
    return found, shaft_holes


def mm(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def table(report: dict) -> str:
    parts = report["parts"]
    plate = next(p for p in parts.values() if "dxf" in p)
    holder = next(p for p in parts.values() if p["name"].endswith("sign holder"))
    plate_t = round(plate["box_mm"][1] - plate["box_mm"][0], 3)
    holder_t = round(holder["box_mm"][1] - holder["box_mm"][0], 3)
    js, shafts = joints(report, plate_t, holder_t)
    rows = ["| Count | Item | Source or material |", "| --- | --- | --- |"]
    for p in parts.values():
        b = p["box_mm"]
        size = " × ".join(mm(abs(b[i + 1] - b[i])) for i in (0, 2, 4))
        kind = "1/4 in clear polycarbonate, CNC" if "dxf" in p else "PLA, printed"
        rows.append(f"| 1 | {p['name']}, {size} mm | {kind} |")
    span = parts["JKD"]["box_mm"][0] - parts["RGBD"]["box_mm"][1]
    rows.append(
        f"| 2 | hex shaft, {mm(span)} mm long | 1/2 in hex stock, tapped 10-32 at each end, "
        "at least 1/2 in deep |"
    )
    lengths: dict[int, list[Joint]] = {}
    for j in js:
        lengths.setdefault(j.length, []).append(j)
    for n, group in sorted(lengths.items()):
        uses = "; ".join(f"{j.count} for {j.what}" for j in group)
        rows.append(
            f"| {sum(j.count for j in group)} | M4 × {n} mm socket head cap screw, {uses} "
            f"| goBILDA `2800-0004-{n:04d}` |"
        )
    total = sum(j.count for j in js)
    rows.append(f"| {total} | M4 washer, one under each M4 head | goBILDA `2801-0004-0008` |")
    rows.append(
        f"| {total} | M4 nylon-insert nut, captured in the print | goBILDA `2812-0004-0007` |"
    )
    rows.append(f"| {shafts} | 10-32 × 5/8 in hex cap bolt, through a plate into a shaft | |")
    return "\n".join(rows) + "\n"


def main(argv: list[str]) -> int:
    report = json.loads((EXPORT / "report.json").read_text())
    text = table(report)
    (EXPORT / "bom.md").write_text(text)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
