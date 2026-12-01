"""Which of goBILDA's parts the simplified robot leaves out, by part number.

The StarterBot's STEP names each part instance by its goBILDA part number, such as
`2800-0004-0010:3`. The simplified robot drops the fasteners and the parts hidden inside others:
the screws, nuts, washers, shims and pins, goBILDA's 28xx families; the zip ties, `2909-0101`;
and the bearings inside the mecanum wheels' rollers, `1600-0307-0003`. Other makers' fasteners
carry no goBILDA part number and are dropped by name, `DROPPED_NAMES`: the rollers' axle pins, the
servos' case screws and the motors' screws.
"""

from __future__ import annotations

import re

DROPPED_FAMILIES = ("2800", "2801", "2806", "2807", "2812", "2822", "2824")
DROPPED_PREFIXES = ("2909-0101", "1600-0307-0003")
# A name starting with "Pin" or "Screw", or holding "screw" or "screws" as a word.
DROPPED_NAMES = re.compile(r"^(pin|screw)\b|\bscrews?\b", re.IGNORECASE)

_PART = re.compile(r"(\d{4})-(\d{4})-(\d{4})")


def part_number(name: str) -> str | None:
    """The goBILDA part number an instance name starts with, or None."""
    m = _PART.match(name)
    return m.group(0) if m else None


def dropped(name: str) -> bool:
    """Whether the part an instance or product name holds is left out of the simplified robot."""
    if DROPPED_NAMES.search(name):
        return True
    pn = part_number(name)
    if pn is None:
        return False
    return pn[:4] in DROPPED_FAMILIES or pn.startswith(DROPPED_PREFIXES)
