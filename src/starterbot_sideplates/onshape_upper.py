"""The upper standoff on each top post's cleared channel, rewritten in the Onshape document.

    python -m starterbot_sideplates.onshape_upper

**Status: controlling**, written 2026-12-02 to the plan's decision of that day. On the real
robot each top post, goBILDA's `1120-0010-0264`, carries a hub on its outer leg and the top cover
sheet's zip ties on its base, so the upper standoff no longer bolts to the outer leg. An arm from
the plate sits on the post's top, and a plug 24 mm wide drops from it 18 mm into the U, 0.5 mm off
the inner leg and 4 mm off the base. M4 bolts from the hopper side pass the inner leg's top-row
holes into nuts dropped into the plug from the arm's top, and two more pass the plate into nuts
dropped into the arm the same way.

The features `onshape_build` wrote for the old standoff are rewritten in place by their ids, and
the new ones are written before "Mirror 1", the Developer's mirror of the battery side's parts,
so the other side follows; a rerun rewrites those by name. The mirror gave the other side's
parts new ids, `RGB...` for `J6...`, when it was rerun.
"""

from __future__ import annotations

import logging
import sys

from playwright.sync_api import Page, sync_playwright

from starterbot_sideplates import fsq, sk
from starterbot_sideplates import onshape_build as B
from starterbot_sideplates.onshape_rewrite import PLANE, PLATE, entities, update
from stickbot import onshape_session as osn

log = logging.getLogger("starterbot_sideplates.onshape_upper")

# Feature ids written by onshape_build on 2026-12-01.
ARM_SKETCH = "FdMnBJMNkHzOR9n_320"  # was "upright standoff outline"
ARM = "F3Xbee2kKVbF2xu_320"  # was "upright standoff"
BOLT_HOLES = "FdpuNIM2cCUEzQn_322"  # "standoff bolt holes"
PLATE_NUT_SLOTS = "FOC7dx3VeyPWGTe_322"  # "standoff nut slots at the plate"
PLUG_SKETCH = "F5f0iTVcxBosVzu_322"  # was "standoff nut slots at the upright"
PLUG = "Fm8xBfoFCEYtf0j_322"  # was "cut the nut slots at the upright"
BEFORE = "FAYzYSkcfdYsJ4U_322"  # "round the plate's corners", the first feature after these
UPPER = "JUD"  # the battery side's upper standoff
LOWER, CORNER = "JRD", "JRH"
PLATE_INNER = "JOm"  # the battery-side plate's inner face
POST = "1120-0010-0264_1"  # the +x top post

GAP_IN = "0.5 mm"  # the plug off the inner leg
KEEP = "4 mm"  # the plug off the U's base, for the top cover sheet's zip ties
PLUG_WIDTH = "24 mm"
PLUG_DEPTH = "18 mm"
ARM_HEIGHT = "24 mm"
TOP = B.TOP_FRAME  # a sketch on the Top plane has world x and y as its axes


def post_refs(st: B.Studio) -> dict[str, fsq.Entity]:
    """The post's faces, top edges and inner leg's top-row holes the standoff is held to."""
    es = st.entities(st.body(POST).id)
    lo, hi = fsq.box(es)
    x_in, top = lo[0], hi[2]
    planes = [e for e in es if e.kind == "plane"]
    lines = [e for e in es if e.kind == "line" and B.near(e.lo[2], top) and B.near(e.hi[2], top)]
    leg = B.one(
        [e for e in planes if B.near(e.lo[0], x_in + 2.5) and B.near(e.hi[0], x_in + 2.5)],
        "the inner leg's channel-side face",
    )
    refs = {
        "leg": leg,
        "top": B.one(
            [e for e in planes if B.near(e.lo[2], top) and B.near(e.hi[2], top)], "the post's top"
        ),
        "topLine": B.one(
            [e for e in lines if B.near(e.lo[0], x_in) and B.near(e.hi[0], x_in)],
            "the inner leg's hopper-side top edge",
        ),
        "baseEdge": B.one(
            [
                e
                for e in lines
                if B.near(e.lo[1], lo[1] + 2.5)
                and B.near(e.hi[1], lo[1] + 2.5)
                and B.near(e.hi[0] - e.lo[0], hi[0] - lo[0] - 5.0)
            ],
            "the base's channel-side top edge",
        ),
    }
    for k, y in enumerate((80.0, 96.0)):
        for face, x in (("hopper", x_in), ("channel", x_in + 2.5)):
            refs[f"{face}Hole{k}"] = B.one(
                [
                    e
                    for e in es
                    if e.kind == "circle"
                    and B.near(e.centre[0], x)
                    and B.near(e.centre[1], y, 0.1)
                    and B.near(e.centre[2], top - 8.0, 0.1)
                ],
                f"the inner leg's top-row hole at y {y} on its {face} side",
            )
    return refs


def arm_outline(fr: B.Frame, p: dict[str, fsq.Entity]) -> B.J:
    """The arm on the plate: its bottom on the post's top, 8 mm before the first top-row hole and
    6 mm behind the second. The lines keep the old standoff's names, which the sign holder's
    outline is held to."""
    ents = B._rect("upper", fr, (72.0, 102.0), (256.0, 280.0))
    cons = B._rect_cons("upper")
    for k in range(2):
        h = p[f"hopperHole{k}"]
        ents.append(sk.circle(f"postHole{k}", fr.uv(h.centre), h.radius, construction=True))  # type: ignore[arg-type]
        cons.append(sk.use(f"postHole{k}", h.id))
    t = p["topLine"]
    ents.append(sk.line("postTop", fr.uv(t.lo), fr.uv(t.hi), construction=True))  # type: ignore[arg-type]
    cons += [
        sk.use("postTop", t.id),
        sk.coincident("upperBottom", "postTop"),
        sk.distance("upperFront", "postHole0.center", "8 mm"),
        sk.distance("upperRear", "postHole1.center", "6 mm"),
        sk.distance("upperTop", "upperBottom", ARM_HEIGHT),
    ]
    return sk.sketch("upper standoff arm outline", PLANE, ents, cons)


def arm(leg: str, offset_opposite: bool) -> B.J:
    """The arm from the plate's inner face to `GAP_IN` short of the inner leg's channel side."""
    return sk.feature(
        "extrude",
        "upper standoff arm",
        sk.enum("bodyType", "ExtendedToolBodyType", "SOLID"),
        sk.enum("operationType", "NewBodyOperationType", "NEW"),
        sk.regions(ARM_SKETCH),
        sk.boolean("startOffset", True),
        sk.enum("startOffsetBound", "StartOffsetType", "ENTITY"),
        sk.queries("startOffsetEntity", PLATE_INNER),
        sk.enum("endBound", "BoundingType", "UP_TO_SURFACE"),
        sk.queries("endBoundEntityFace", leg),
        sk.boolean("hasOffset", True),
        sk.qty("offsetDistance", GAP_IN),
        sk.boolean("offsetOppositeDirection", offset_opposite),
        sk.boolean("oppositeDirection", True),
    )


def bolt_holes(
    fr: B.Frame, robot: list[fsq.Entity], p: dict[str, fsq.Entity], arm_top_end: fsq.Entity
) -> B.J:
    """The plate's M4 holes: on the lower and front corner standoffs' robot holes, as
    `onshape_build.standoff_holes` draws them, and for the arm in line with the post's top-row
    holes, halfway up the arm."""
    old = B.standoff_holes(fr, PLANE, robot)["message"]
    ents = list(old["entities"])
    cons = list(old["constraints"])
    e = arm_top_end
    ents.append(sk.line("armTop", fr.uv(e.lo), fr.uv(e.hi), construction=True))  # type: ignore[arg-type]
    cons.append(sk.use("armTop", e.id))
    for k in range(2):
        h = p[f"hopperHole{k}"]
        i = len(robot) + k
        y = h.centre[1]
        ents += [
            sk.circle(f"post{k}", fr.uv(h.centre), h.radius, construction=True),  # type: ignore[arg-type]
            sk.circle(f"hole{i}", fr.uv((0.0, y, 268.0)), B.M4_HOLE / 2),
        ]
        cons += [
            sk.use(f"post{k}", h.id),
            sk.vertical(f"hole{i}.center", f"post{k}.center"),
            sk.distance(f"hole{i}.center", "armTop", ARM_HEIGHT + " / 2"),
            sk.diameter(f"hole{i}", f"{B.M4_HOLE} mm"),
        ]
    return sk.sketch("standoff bolt holes", PLANE, ents, cons)


def _top_rect(key: str, x: tuple[float, float], y: tuple[float, float]) -> list[B.J]:
    """A rectangle on the Top plane named as `onshape_build._rect` names one: Bottom at y's low
    end, Rear at x's high end, Top at y's high end, Front at x's low end."""
    return [
        sk.line(f"{key}Bottom", (x[0], y[0]), (x[1], y[0])),
        sk.line(f"{key}Rear", (x[1], y[0]), (x[1], y[1])),
        sk.line(f"{key}Top", (x[1], y[1]), (x[0], y[1])),
        sk.line(f"{key}Front", (x[0], y[1]), (x[0], y[0])),
    ]


def _use_line(eid: str, e: fsq.Entity) -> tuple[B.J, B.J]:
    return sk.line(eid, TOP.uv(e.lo), TOP.uv(e.hi), construction=True), sk.use(eid, e.id)  # type: ignore[arg-type]


def plug_outline(p: dict[str, fsq.Entity], arm_end: fsq.Entity, arm_rear: fsq.Entity) -> B.J:
    """The plug on the Top plane: flush with the arm's inner end and rear, `KEEP` off the U's
    base, `PLUG_WIDTH` wide."""
    ents = _top_rect("plug", (47.0, 71.0), (70.5, 102.0))
    cons = B._rect_cons("plug")
    for eid, e in (("baseEdge", p["baseEdge"]), ("armEnd", arm_end), ("armRear", arm_rear)):
        le, lc = _use_line(eid, e)
        ents.append(le)
        cons.append(lc)
    cons += [
        sk.coincident("plugFront.start", "armEnd"),
        sk.coincident("plugTop.start", "armRear"),
        sk.distance("plugBottom", "baseEdge", KEEP),
        sk.distance("plugFront", "plugRear", PLUG_WIDTH),
    ]
    return sk.sketch("upper standoff plug outline", B.TOP_PLANE, ents, cons)


def nut_slots(
    name: str, x: tuple[float, float], arm_top: dict[str, fsq.Entity], at: str, face: str
) -> B.J:
    """A slot for each nut, `NUT_THICK` along the bolt and `NUT_FLATS` across, centred on the
    top-row holes' y as the arm's front and rear are placed from them; `NUT_IN` from the arm's
    end `at`, "End" or "PlateEnd"; sketched on the arm's top `face`, whose axes are world x and
    y."""
    ents: list[B.J] = []
    cons: list[B.J] = []
    for eid in ("Front", "Rear", at):
        le, lc = _use_line(f"arm{eid}", arm_top[eid])
        ents.append(le)
        cons.append(lc)
    for k, (y, side, side_ref, gap) in enumerate(
        (
            (80.0, "Bottom", "armFront", "8 mm"),
            (96.0, "Top", "armRear", "6 mm"),
        )
    ):
        key = f"nut{k}"
        ents += _top_rect(key, x, (y - 3.6, y + 3.6))
        near_end = f"{key}Front.start" if at == "End" else f"{key}Rear.start"
        cons += B._rect_cons(key) + [
            sk.distance(near_end, f"arm{at}", B.NUT_IN),
            sk.length(f"{key}Bottom", B.NUT_THICK),
            sk.distance(f"{key}{side}.start", side_ref, f"{gap} - {B.NUT_FLATS} / 2"),
            sk.length(f"{key}Rear", B.NUT_FLATS),
        ]
    return sk.sketch(name, face, ents, cons)


def plug_bolt_holes(fr: B.Frame, p: dict[str, fsq.Entity]) -> B.J:
    """An M4 hole on each of the inner leg's two top-row holes, drilled through the plug."""
    ents: list[B.J] = []
    cons: list[B.J] = []
    for k in range(2):
        h = p[f"channelHole{k}"]
        ents += [
            sk.circle(f"post{k}", fr.uv(h.centre), h.radius, construction=True),  # type: ignore[arg-type]
            sk.circle(f"hole{k}", fr.uv(h.centre), B.M4_HOLE / 2),  # type: ignore[arg-type]
        ]
        cons += [
            sk.use(f"post{k}", h.id),
            sk.concentric(f"hole{k}", f"post{k}"),
            sk.diameter(f"hole{k}", f"{B.M4_HOLE} mm"),
        ]
    return sk.sketch("upper standoff bolt holes", PLANE, ents, cons)


def add(page: Page, feature: B.J) -> str:
    """Write a new feature at the rollback bar; its id once it regenerates."""
    res = osn.api(page, "POST", f"/api/partstudios/{B.DOC.path}/features", {"feature": feature})
    if not res["ok"]:
        raise RuntimeError(f"{feature['message']['name']} refused: {res['status']} {res['body']}")
    fid = str(res["body"]["feature"]["message"]["featureId"])
    state = res["body"].get("featureState", {}).get("message", {}).get("featureStatus", "missing")
    log.info("wrote %s, %s: %s", feature["message"]["name"], fid, state)
    osn.pace(page)
    if state not in ("OK", "INFO"):
        raise RuntimeError(f"{feature['message']['name']} ({fid}) regenerates {state}")
    return fid


def put(page: Page, tree: dict[str, str], feature: B.J) -> str:
    """Rewrite the feature of `feature`'s name in place if a run has written it, else write it."""
    name = feature["message"]["name"]
    if name in tree:
        update(page, tree[name], feature)
        return tree[name]
    tree[name] = add(page, feature)
    return tree[name]


def rollback(page: Page, index: int) -> None:
    res = osn.api(
        page,
        "POST",
        f"/api/partstudios/{B.DOC.path}/features/rollback",
        {"rollbackIndex": index},
    )
    if not res["ok"]:
        raise RuntimeError(f"rollback to {index} refused: {res['status']} {res['body']}")
    log.info("rollback bar at %d", index)
    osn.pace(page)


def edges(es: list[fsq.Entity], z: float) -> dict[str, fsq.Entity]:
    """The arm's edges on its face at height `z`: its front and rear along x, its inner end and
    its plate end along y."""
    at = [e for e in es if e.kind == "line" and B.near(e.lo[2], z) and B.near(e.hi[2], z)]
    along_x = [e for e in at if B.near(abs(e.axis[0]), 1.0)]
    along_y = [e for e in at if B.near(abs(e.axis[1]), 1.0)]
    return {
        "Front": min(along_x, key=lambda e: e.lo[1]),
        "Rear": max(along_x, key=lambda e: e.lo[1]),
        "End": min(along_y, key=lambda e: e.lo[0]),
        "PlateEnd": max(along_y, key=lambda e: e.lo[0]),
    }


def box(page: Page, part: str) -> list[float]:
    return [round(v, 2) for v in sum(map(list, fsq.box(entities(page, part))), [])]


def rebuild(page: Page) -> None:
    st = B.Studio(page)
    fr = B.PLATE_FRAME
    p = post_refs(st)
    log.info("post: %s", {k: v.id for k, v in p.items()})

    update(page, ARM_SKETCH, arm_outline(fr, p))
    update(page, ARM, arm(p["leg"].id, False))
    lo, hi = fsq.box(entities(page, UPPER))
    if not B.near(lo[0], 47.0):
        log.info("the arm ends at x %.2f; offsetting the other way", lo[0])
        update(page, ARM, arm(p["leg"].id, True))
        lo, hi = fsq.box(entities(page, UPPER))
    # The arm's bottom is the post's top, or the plug's bottom once a run has made the plug.
    if not (B.near(lo[0], 47.0) and B.near(hi[2], 280.0) and B.near(min(lo[2], 256.0), lo[2])):
        raise RuntimeError(f"the arm is {lo} to {hi}")
    arm_top = edges(entities(page, UPPER), 280.0)  # the plug, made below, leaves these alone

    rail = B.mount(st, "1120-0015-0384", 180.0, [(16.0, -16.0), (40.0, -16.0)], -24.0)
    corner = B.mount(st, "1120-0001-0048_1", 180.0, [(-152.0, 64.0), (-136.0, 64.0)], 72.0)
    update(page, BOLT_HOLES, bolt_holes(fr, [*rail.holes, *corner.holes], p, arm_top["PlateEnd"]))
    pairs = []
    for part, m in ((LOWER, rail), (CORNER, corner)):
        es = entities(page, part)
        z = fsq.box(es)[0][2]
        pairs += [(h, B.bottom_edge(es, 213.847, z)) for h in m.holes]
    update(
        page,
        PLATE_NUT_SLOTS,
        B.nut_slots("standoff nut slots at the plate", fr, PLANE, pairs),
    )

    update(page, PLUG_SKETCH, plug_outline(p, arm_top["End"], arm_top["Rear"]))
    update(
        page,
        PLUG,
        B.extrude_from(
            "upper standoff plug",
            PLUG_SKETCH,
            "ADD",
            p["top"].id,
            PLUG_DEPTH,
            toward=False,
            scope=[UPPER],
        ),
    )
    lo, hi = fsq.box(entities(page, UPPER))
    if not (B.near(lo[2], 238.0) and B.near(lo[1], 70.5)):
        raise RuntimeError(f"the standoff with its plug is {lo} to {hi}")

    es = entities(page, UPPER)
    top = edges(es, 280.0)
    top_face = B.one(
        [e for e in es if e.kind == "plane" and B.near(e.lo[2], 280.0) and B.near(e.hi[2], 280.0)],
        "the arm's top",
    )
    tree = {f["message"]["name"]: f["message"]["featureId"] for f in osn.features(page, B.DOC)}
    index = list(tree.values()).index(BEFORE)
    rollback(page, index)
    plate_x = (205.847, 210.847)  # NUT_IN and NUT_THICK in from the plate's inner face
    for key, x, at, depth in (
        ("plug", (50.0, 55.0), "End", f"{ARM_HEIGHT} + 8 mm + {B.NUT_CORNER}"),
        ("plate", plate_x, "PlateEnd", f"{ARM_HEIGHT} / 2 + {B.NUT_CORNER}"),
    ):
        name = f"upper standoff {key} nut slots"
        sid = put(page, tree, nut_slots(name, x, top, at, top_face.id))
        put(page, tree, B.extrude_from_sketch(f"cut the {name}", sid, depth, [UPPER]))
    sid = put(page, tree, plug_bolt_holes(fr, p))
    put(page, tree, B.extrude_remove("drill the upper standoff bolt holes", sid, [UPPER], True))
    rollback(page, len(osn.features(page, B.DOC)))
    for part in (UPPER, "RGBP", PLATE):
        log.info("%s box %s", part, box(page, part))


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with sync_playwright() as pw:
        _, _, page = osn.connect(pw)
        osn.require_signed_in(page)
        rebuild(page)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
