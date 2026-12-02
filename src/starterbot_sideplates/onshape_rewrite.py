"""Rewrite features of the Onshape document in place, by their ids.

    python -m starterbot_sideplates.onshape_rewrite holder|battery|shafts|names

**Status: controlling** for the changes it makes, written 2026-12-01 when `/features` had spent
its daily quota for writing a new feature; updating and deleting a feature by its id answer from
a quota of their own. `onshape_build` makes the parts; this rewrites what the Developer changed
after it ran.

`holder`: the sign holder as the Developer changed it on 2026-12-01. The sign sits against the
plate, in a slot open at the plate side and at the top, the holder a U round it and a 2.5 mm
back; its bottom slot is closed, and a finger hole is cut in the top of its back. The old slot
cut down from the holder's top was deleted the same day.

`battery` and `shafts` fill features made in Onshape's GUI on 2026-12-01 as placeholders, a
sketch and an extrude each, after the mirror the Developer made there: the battery cutout in
the battery-side plate only, and the two hex shafts from one plate's inner face to the other's.
The Developer made two features in the GUI that day, which nothing here writes: "Fillet 1", the
hand hold's outer edge rounded to `#plateT / 2`, and "Mirror 1", the battery side's plate,
standoffs and holder mirrored about the Right plane into new parts.

`names`: each new part's name, and its material as its description.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys

from playwright.sync_api import Page, sync_playwright

from starterbot_sideplates import fsq, sk
from starterbot_sideplates import onshape_build as B
from stickbot import onshape_session as osn

log = logging.getLogger("starterbot_sideplates.onshape_rewrite")

# Feature ids written by onshape_build on 2026-12-01.
OUTLINE_SKETCH = "FxXC1LyrknL9gA5_321"  # sign holder outline
HOLDER = "F1PiTOoC4svKU3J_321"  # sign holder
WINDOW_SKETCH = "FthWaJlZ8dMCpu3_322"  # sign window, now the sign slot
WINDOW_CUT = "FZwpyM3UqQ95oAS_322"  # cut the sign window, now cut the sign slot
BACK_CUT_SKETCH = "FUDCZFMvFj77snk_322"  # sign back cut, now the finger hole
BACK_CUT = "Fx3d9xr9WUOcg1P_322"  # cut the sign back cut, now cut the finger hole
# Feature ids made in the GUI on 2026-12-01, read from the Part Studio's code.
BATTERY_SKETCH = "Fark2FL4rYJIhbv_322"  # Sketch 1
BATTERY_CUT = "FyFq8kfxAUbFfhI_322"  # Extrude 1
SHAFT_SKETCH = "F5Wx0qqm8ty2aK8_323"  # Sketch 2
SHAFT_EXTRUDE = "FHgSb8Fndl8DX6D_323"  # Extrude 2
PLATE = "JKD"
OTHER_PLATE = "RGBD"  # the mirror of PLATE
BATTERY = "KFTM"  # the battery's case, 3100-0012-0020
HOLDER_PART = "JXD"
PLANE = "JGC"  # the battery side plate's outer face

# Each new part's name and description, its part id as Onshape gave it.
NAMES = {
    "JKD": ("battery-side plate", "1/4 in clear polycarbonate, CNC with a 1/8 in end mill"),
    "RGBD": ("other-side plate", "1/4 in clear polycarbonate, CNC with a 1/8 in end mill"),
    "JRD": ("battery-side lower rail standoff", "PLA, Bambu Lab X1 Carbon"),
    "RGBH": ("other-side lower rail standoff", "PLA, Bambu Lab X1 Carbon"),
    "JRH": ("battery-side front corner standoff", "PLA, Bambu Lab X1 Carbon"),
    "RGBL": ("other-side front corner standoff", "PLA, Bambu Lab X1 Carbon"),
    "JUD": ("battery-side upper rail to the rear upright", "PLA, Bambu Lab X1 Carbon"),
    "RGBP": ("other-side upper rail to the rear upright", "PLA, Bambu Lab X1 Carbon"),
    "JXD": ("battery-side sign holder", "PLA, Bambu Lab X1 Carbon"),
    "RGBT": ("other-side sign holder", "PLA, Bambu Lab X1 Carbon"),
    "RBBD": ("top front shaft", "1/2 in hex stock, tapped 10-32 at each end"),
    "RBBH": ("rear shaft", "1/2 in hex stock, tapped 10-32 at each end"),
}
NAME = "57f3fb8efa3416c06701d60d"  # the Name property's id
DESCRIPTION = "57f3fb8efa3416c06701d60e"

HOLDER_DEPTH = "7.5 mm"  # the slot, 5 mm, and the back, 2.5 mm
SLOT_LENGTH = "186.8 mm"
SLOT_HEIGHT = "88.7 mm"  # from the floor to the holder's top
BACK = "2.5 mm"


def update(page: Page, fid: str, feature: B.J) -> None:
    feature["message"]["featureId"] = fid
    res = osn.api(
        page,
        "POST",
        f"/api/partstudios/{B.DOC.path}/features/featureid/{fid}",
        {"feature": feature},
    )
    if not res["ok"]:
        raise RuntimeError(f"{fid} refused: {res['status']} {str(res['body'])[:400]}")
    state = res["body"].get("featureState", {}).get("message", {}).get("featureStatus", "missing")
    log.info("rewrote %s, %s: %s", feature["message"]["name"], fid, state)
    osn.pace(page)
    if state not in ("OK", "INFO"):
        raise RuntimeError(f"{feature['message']['name']} ({fid}) regenerates {state}")


def entities(page: Page, part: str) -> list[fsq.Entity]:
    res = osn.api(page, "GET", f"/api/parts/{B.DOC.path}/partid/{part}/bodydetails")
    return fsq.from_details(res["body"]["bodies"][0])


def holder(page: Page) -> None:
    pes = entities(page, PLATE)
    plo, _ = fsq.box(pes)
    inner = B.one(
        [
            e
            for e in pes
            if e.kind == "plane" and B.near(e.lo[0], plo[0]) and B.near(e.hi[0], plo[0])
        ],
        "the plate's inner face",
    )
    hes = entities(page, HOLDER_PART)
    hlo, _ = fsq.box(hes)
    face = B.holder_face_edges(hes, plo[0])
    back = B.one(
        [
            e
            for e in hes
            if e.kind == "plane" and B.near(e.lo[0], hlo[0]) and B.near(e.hi[0], hlo[0])
        ],
        "the holder's back",
    )
    fr = B.PLATE_FRAME
    update(
        page,
        HOLDER,
        B.extrude_from("sign holder", OUTLINE_SKETCH, "NEW", inner.id, HOLDER_DEPTH, toward=False),
    )
    update(
        page, WINDOW_SKETCH, B.holder_cut("sign slot", fr, PLANE, face, SLOT_LENGTH, SLOT_HEIGHT)
    )
    update(
        page,
        WINDOW_CUT,
        B.extrude_from(
            "cut the sign slot",
            WINDOW_SKETCH,
            "REMOVE",
            inner.id,
            B.HOLDER_SLOT,
            toward=False,
            scope=[HOLDER_PART],
        ),
    )
    update(page, BACK_CUT_SKETCH, B.finger_hole(fr, PLANE, face))
    update(
        page,
        BACK_CUT,
        B.extrude_from(
            "cut the finger hole",
            BACK_CUT_SKETCH,
            "REMOVE",
            back.id,
            BACK,
            toward=True,
            scope=[HOLDER_PART],
        ),
    )


def battery_cutout(fr: B.Frame, plane: str, battery: B.J) -> B.J:
    """The battery's cutout, a rectangle with 1/8 in inside corners, `#clearance` below the
    battery's case, `#clearance + #batteryAccess` before and behind it and
    `#clearance + #batteryTopAccess` above it. The case's edges are rounded, so the rectangle is
    held to its frontmost, rearmost, lowest and highest vertices, which the Developer allowed on
    2026-12-01: "The rounded edges can be approxiamate." """
    verts = {v["id"]: tuple(c * 1000 for c in v["point"]) for v in battery["vertices"]}
    ext = {
        "front": min(verts, key=lambda v: verts[v][1]),
        "rear": max(verts, key=lambda v: verts[v][1]),
        "low": min(verts, key=lambda v: verts[v][2]),
        "high": max(verts, key=lambda v: verts[v][2]),
    }
    for k, v in ext.items():
        log.info("battery %s vertex %s at %s", k, v, tuple(round(c, 2) for c in verts[v]))
    c, a, t = 6.35, 26.35, 46.35
    y0, y1 = verts[ext["front"]][1] - a, verts[ext["rear"]][1] + a
    z0, z1 = verts[ext["low"]][2] - c, verts[ext["high"]][2] + t
    r = 3.175
    p = fr.uv
    ents = [sk.point(f"{k}Pt", p(verts[v])) for k, v in ext.items()]
    cons = [sk.use(f"{k}Pt", v) for k, v in ext.items()]
    ents += [
        sk.arc("fb", p((0, y0 + r, z0 + r)), r, math.pi, 1.5 * math.pi),
        sk.line("bottom", p((0, y0 + r, z0)), p((0, y1 - r, z0))),
        sk.arc("rb", p((0, y1 - r, z0 + r)), r, 1.5 * math.pi, 2 * math.pi),
        sk.line("rear", p((0, y1, z0 + r)), p((0, y1, z1 - r))),
        sk.arc("rt", p((0, y1 - r, z1 - r)), r, 0.0, 0.5 * math.pi),
        sk.line("top", p((0, y1 - r, z1)), p((0, y0 + r, z1))),
        sk.arc("ft", p((0, y0 + r, z1 - r)), r, 0.5 * math.pi, math.pi),
        sk.line("front", p((0, y0, z1 - r)), p((0, y0, z0 + r))),
    ]
    ring = [
        ("fb", "bottom"),
        ("bottom", "rb"),
        ("rb", "rear"),
        ("rear", "rt"),
        ("rt", "top"),
        ("top", "ft"),
        ("ft", "front"),
        ("front", "fb"),
    ]
    for x, y in ring:
        cons += [sk.coincident(f"{x}.end", f"{y}.start"), sk.tangent(x, y)]
    cons += [
        sk.horizontal("bottom"),
        sk.horizontal("top"),
        sk.vertical("front"),
        sk.vertical("rear"),
        sk.equal("fb", "rb"),
        sk.equal("fb", "rt"),
        sk.equal("fb", "ft"),
        sk.radius("fb", "0.125 in"),
        sk.distance("frontPt", "front", "#clearance + #batteryAccess"),
        sk.distance("rearPt", "rear", "#clearance + #batteryAccess"),
        sk.distance("lowPt", "bottom", "#clearance"),
        sk.distance("highPt", "top", "#clearance + #batteryTopAccess"),
    ]
    return sk.sketch("battery cutout", plane, ents, cons)


def hex_shafts(fr: B.Frame, plane: str, holes: list[fsq.Entity]) -> B.J:
    """A hexagon 1/2 in across its flats round each hex shaft's bolt hole, two flats level."""
    ents: list[B.J] = []
    cons: list[B.J] = []
    flats = 6.35  # half of 1/2 in
    for k, h in enumerate(holes):
        c = fr.uv(h.centre)  # type: ignore[arg-type]
        r = flats / math.cos(math.pi / 6)
        pts = [
            (
                c[0] + r * math.cos(math.pi / 6 + i * math.pi / 3),
                c[1] + r * math.sin(math.pi / 6 + i * math.pi / 3),
            )
            for i in range(6)
        ]
        key = f"shaft{k}"
        ents += [
            sk.circle(f"{key}Hole", c, h.radius, construction=True),
            sk.circle(f"{key}Flats", c, flats, construction=True),
        ]
        cons += [
            sk.use(f"{key}Hole", h.id),
            sk.coincident(f"{key}Flats.center", f"{key}Hole.center"),
            sk.diameter(f"{key}Flats", "0.5 in"),
        ]
        for i in range(6):
            ents.append(sk.line(f"{key}S{i}", pts[i], pts[(i + 1) % 6]))
            cons += [
                sk.coincident(f"{key}S{i}.end", f"{key}S{(i + 1) % 6}.start"),
                sk.tangent(f"{key}S{i}", f"{key}Flats"),
            ]
            if i:
                cons.append(sk.equal(f"{key}S{i}", f"{key}S0"))
        cons.append(sk.horizontal(f"{key}S1"))
    return sk.sketch("hex shafts", plane, ents, cons)


def inner_face(es: list[fsq.Entity]) -> fsq.Entity:
    """The plate's face nearer the robot's middle."""
    lo, hi = fsq.box(es)
    x = lo[0] if abs(lo[0]) < abs(hi[0]) else hi[0]
    return B.one(
        [e for e in es if e.kind == "plane" and B.near(e.lo[0], x) and B.near(e.hi[0], x)],
        "a plate's inner face",
    )


def battery(page: Page) -> None:
    res = osn.api(page, "GET", f"/api/parts/{B.DOC.path}/partid/{BATTERY}/bodydetails")
    update(page, BATTERY_SKETCH, battery_cutout(B.PLATE_FRAME, PLANE, res["body"]["bodies"][0]))
    update(
        page, BATTERY_CUT, B.extrude_remove("cut the battery cutout", BATTERY_SKETCH, [PLATE], True)
    )


def shafts(page: Page) -> None:
    pes = entities(page, PLATE)
    inner = inner_face(pes)
    holes = [
        e
        for e in pes
        if e.kind == "circle"
        and B.near(e.centre[0], inner.lo[0])
        and B.near(e.radius, 0.201 * 25.4 / 2, 0.01)
    ]
    if len(holes) != 2:
        raise RuntimeError(f"{len(holes)} shaft holes on the plate's inner face")
    other = inner_face(entities(page, OTHER_PLATE))
    update(page, SHAFT_SKETCH, hex_shafts(B.PLATE_FRAME, PLANE, holes))
    update(page, SHAFT_EXTRUDE, B.extrude_between("hex shafts", SHAFT_SKETCH, inner.id, other.id))


def names(page: Page) -> None:
    d = B.DOC
    for pid, (name, description) in NAMES.items():
        res = osn.api(
            page,
            "POST",
            f"/api/metadata/d/{d.did}/w/{d.wid}/e/{d.eid}/p/{pid}",
            {
                "properties": [
                    {"propertyId": NAME, "value": name},
                    {"propertyId": DESCRIPTION, "value": description},
                ]
            },
        )
        if not res["ok"]:
            raise RuntimeError(f"name of {pid} refused: {res['status']} {res['body']}")
        log.info("%s named %s", pid, name)
        osn.pace(page)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("change", choices=["holder", "battery", "shafts", "names"])
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with sync_playwright() as pw:
        _, _, page = osn.connect(pw)
        osn.require_signed_in(page)
        {"holder": holder, "battery": battery, "shafts": shafts, "names": names}[args.change](page)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
