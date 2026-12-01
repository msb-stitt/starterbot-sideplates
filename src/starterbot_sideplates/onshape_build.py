"""Build the side plates, standoffs, sign holders and hex shafts in the Onshape document.

    python -m starterbot_sideplates.onshape_build

**Status: controlling** for how the Onshape parts are made; the parts themselves are in the
document "StarterBot side plates", the controlling source of the design.

The parts are built in the Part Studio `starterbot-simplified`, where the robot was imported
flat, each part where the robot holds it, so each sketch is tied to the robot's own edges. Each
feature is found by name before it is written, so a run that stopped resumes; a feature written
is read back, and the run stops on one that does not regenerate. The robot's faces and edges are
found by part name and by where they lie, read from Onshape by `fsq`; a number that places a
sketch is a seed for the solver, and the constraints place it.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from dataclasses import dataclass
from typing import Any

from playwright.sync_api import Page, sync_playwright

from starterbot_sideplates import fsq, sk
from stickbot import onshape_session as osn

log = logging.getLogger("starterbot_sideplates.onshape_build")

DOC = osn.Doc("c02233a3fa3f13ea38e2459e", "2e1a5e6ee4faa8089b64cca1", "f2ae2865e36c61c46bdf43eb")
RIGHT_PLANE = "JEC"  # the Right plane's geometry id in a Part Studio, as stick-e-bot's
NEW_PART_NAMES: set[str] = set()  # the names given to parts made here, once named

J = dict[str, Any]


@dataclass(frozen=True)
class Frame:
    """A plane's frame, mm: world point of the sketch origin, its u and v axes and normal."""

    origin: tuple[float, ...]
    u: tuple[float, ...]
    v: tuple[float, ...]
    normal: tuple[float, ...]

    def uv(self, p: tuple[float, float, float]) -> tuple[float, float]:
        """A world point in the sketch's axes. Onshape measures a sketch's coordinates from the
        world origin's projection onto the plane, not from the plane's own origin, as
        `stick-e-bot`'s `.docs/onshape-api.md` § *Sketch-on-a-face coordinates* found."""
        return (
            sum(p[i] * self.u[i] for i in range(3)),
            sum(p[i] * self.v[i] for i in range(3)),
        )


class Studio:
    """The Part Studio, read and written through the agent's browser.

    Onshape gives each endpoint family a daily quota. `/features` is read once a run and each
    write's own reply carries its state; geometry is read from `/parts` and `/bodydetails`, whose
    quotas are larger. `/featurescript` is not used: the robot's references took its quota on
    2026-12-01."""

    def __init__(self, page: Page, replace: frozenset[str] = frozenset()) -> None:
        self.page = page
        self.replace = replace
        self.tree = {f["message"]["name"]: f for f in osn.features(page, DOC)}
        self._parts: list[J] | None = None

    def add(self, feature: J) -> str:
        """Write `feature` unless one of its name exists, or rewrite that one in place if its name
        is in `replace`; its id once it regenerates."""
        name = feature["message"]["name"]
        url = f"/api/partstudios/{DOC.path}/features"
        if name in self.tree:
            fid = str(self.tree[name]["message"]["featureId"])
            if name not in self.replace:
                return fid
            feature["message"]["featureId"] = fid
            url += f"/featureid/{fid}"
        res = osn.api(self.page, "POST", url, {"feature": feature})
        if not res["ok"]:
            raise RuntimeError(f"{name} refused: {res['status']} {str(res['body'])[:400]}")
        body = res["body"]
        fid = str(body["feature"]["message"]["featureId"])
        state = body.get("featureState", {}).get("message", {}).get("featureStatus", "missing")
        osn.pace(self.page)
        self.tree[name] = body["feature"]
        self._parts = None
        log.info("wrote %s, %s: %s", name, fid, state)
        if state not in ("OK", "INFO"):
            raise RuntimeError(f"{name} ({fid}) regenerates {state}")
        return fid

    def parameter(self, feature: str, pid: str) -> list[str]:
        """The geometry ids a written feature's query parameter `pid` holds."""
        for p in self.tree[feature]["message"]["parameters"]:
            if p["message"]["parameterId"] == pid:
                return [i for q in p["message"]["queries"] for i in q["message"]["geometryIds"]]
        raise KeyError(pid)

    def parts(self) -> list[J]:
        if self._parts is None:
            self._parts = osn.api(self.page, "GET", f"/api/parts/{DOC.path}")["body"]
        return self._parts

    def details(self, part_id: str) -> J:
        res = osn.api(self.page, "GET", f"/api/parts/{DOC.path}/partid/{part_id}/bodydetails")
        bodies: list[J] = res["body"]["bodies"]
        return bodies[0]

    def entities(self, part_id: str) -> list[fsq.Entity]:
        return fsq.from_details(self.details(part_id))

    def body(self, name: str, y: float | None = None, side: int = 1) -> fsq.Body:
        """The part named `name` on `side` (+1 for +x), its box's middle nearest `y`."""
        found = []
        for p in self.parts():
            if p["name"] != name:
                continue
            lo, hi = fsq.box(self.entities(p["partId"]))
            if (lo[0] + hi[0]) * side > 0:
                found.append(fsq.Body(p["partId"], name, lo, hi))
        if y is not None and found:
            found = [min(found, key=lambda b: abs((b.lo[1] + b.hi[1]) / 2 - y))]
        if len(found) != 1:
            raise RuntimeError(f"{len(found)} parts named {name!r} on side {side}")
        return found[0]

    def new_part(self, inside: tuple[float, float, float]) -> fsq.Body:
        """The part made here, not imported, whose box holds the point `inside`."""
        for p in self.parts():
            if not p["name"].startswith("Part ") and p["name"] not in NEW_PART_NAMES:
                continue
            lo, hi = fsq.box(self.entities(p["partId"]))
            if all(lo[i] - 0.01 <= inside[i] <= hi[i] + 0.01 for i in range(3)):
                return fsq.Body(p["partId"], p["name"], lo, hi)
        raise RuntimeError(f"no new part holds {inside}")


APPEARANCE = "57f3fb8efa3416c06701d60c"  # the Appearance property's id in a part's metadata
POLYCARBONATE = {"color": {"red": 200, "green": 225, "blue": 240}, "opacity": 60}  # of 255


def set_appearance(page: Page, part_id: str, value: J) -> None:
    """Give a part an appearance through its metadata, which has a quota of its own."""
    res = osn.api(
        page,
        "POST",
        f"/api/metadata/d/{DOC.did}/w/{DOC.wid}/e/{DOC.eid}/p/{part_id}",
        {"properties": [{"propertyId": APPEARANCE, "value": value}]},
    )
    if not res["ok"]:
        raise RuntimeError(f"appearance of {part_id} refused: {res['status']} {res['body']}")
    log.info("appearance of %s set to %s", part_id, value)


def one(found: list[fsq.Entity], what: str) -> fsq.Entity:
    if len(found) != 1:
        raise RuntimeError(f"{len(found)} entities for {what}")
    return found[0]


def near(a: float, b: float, tol: float = 0.05) -> bool:
    return abs(a - b) < tol


# The robot's references on the battery side, +x.


@dataclass(frozen=True)
class Refs:
    wheel_face: str  # the front mecanum wheel's outer face
    front_wheel_rim: fsq.Entity  # its largest circle, the tread's
    rear_wheel_rim: fsq.Entity
    intake_rim: fsq.Entity  # the Gecko intake wheel's top circle; its axis is upright
    rail_bottom: fsq.Entity  # the side rail's bottom outer edge, along y


def robot_refs(st: Studio) -> Refs:
    def rim(name: str) -> fsq.Entity:
        es = st.entities(st.body(name).id)
        r = max(e.radius for e in es if e.kind == "circle")
        rims = [e for e in es if e.kind == "circle" and near(e.radius, r, 0.01)]
        return max(rims, key=lambda e: e.centre[0])  # the outermost of the tread's circles

    front = st.entities(st.body("3625-0100-0104 wheel").id)
    face = max(
        (e for e in front if e.kind == "plane" and near(abs(e.axis[0]), 1.0)),
        key=lambda e: e.hi[0],
    )
    intake = st.entities(st.body("3613-0014-0072_1").id)
    top = max((e for e in intake if e.kind == "circle"), key=lambda e: (e.centre[2], e.radius))
    rail = st.entities(st.body("1120-0015-0384").id)
    bottom = one(
        [
            e
            for e in rail
            if e.kind == "line"
            and near(abs(e.axis[1]), 1.0)
            and near(e.lo[0], e.hi[0])
            and near(e.lo[0], max(x.hi[0] for x in rail))
            and near(e.lo[2], min(x.lo[2] for x in rail))
        ],
        "the side rail's bottom outer edge",
    )
    return Refs(face.id, rim("3625-0100-0104 wheel"), rim("3625-0001-0104 wheel"), top, bottom)


def offset_plane(name: str, face: str, offset: str, opposite: bool) -> J:
    return sk.feature(
        "cPlane",
        name,
        sk.queries("entities", face),
        sk.enum("cplaneType", "CPlaneType", "OFFSET"),
        sk.qty("offset", offset),
        sk.boolean("oppositeDirection", opposite),
    )


def extrude_new(name: str, sketch_id: str, depth: str, opposite: bool) -> J:
    return sk.feature(
        "extrude",
        name,
        sk.enum("bodyType", "ExtendedToolBodyType", "SOLID"),
        sk.enum("operationType", "NewBodyOperationType", "NEW"),
        sk.regions(sketch_id),
        sk.enum("endBound", "BoundingType", "BLIND"),
        sk.qty("depth", depth),
        sk.boolean("oppositeDirection", opposite),
    )


TOP_PLANE = "JDC"  # the Top plane's geometry id in a Part Studio


def intake_centre(refs: Refs) -> J:
    """A point on the Top plane at the intake wheel's centre, from its rim seen from above;
    a sketch on the plate's plane sees the rim edge-on, and **Use** refuses it there."""
    ir = refs.intake_rim
    c = (ir.centre[0], ir.centre[1])
    return sk.sketch(
        "intake wheel centre",
        TOP_PLANE,
        [sk.circle("rimUse", c, ir.radius, construction=True), sk.point("centre", c)],
        [sk.use("rimUse", ir.id), sk.coincident("centre", "rimUse.center")],
    )


def plate_outline(fr: Frame, refs: Refs, plane: str, intake: str) -> J:
    """The plate's outline: its bottom on the side rail's bottom edge, its rear at the rail's
    rear end, its front on the intake wheel's centre plane, its top a typed height above."""
    rb = refs.rail_bottom
    rail_a = fr.uv((rb.lo[0], rb.lo[1], rb.lo[2]))
    rail_b = fr.uv((rb.hi[0], rb.hi[1], rb.hi[2]))
    centre = fr.uv((0.0, -224.0, 0.0))
    c = {
        "fb": fr.uv((0.0, -224.0, -24.0)),
        "rb": fr.uv((0.0, 192.0, -24.0)),
        "rt": fr.uv((0.0, 192.0, 355.0)),
        "ft": fr.uv((0.0, -224.0, 355.0)),
    }
    ents = [
        sk.line("railUse", rail_a, rail_b, construction=True),
        sk.point("intakeCentre", centre),
        sk.line("bottom", c["fb"], c["rb"]),
        sk.line("rear", c["rb"], c["rt"]),
        sk.line("top", c["rt"], c["ft"]),
        sk.line("front", c["ft"], c["fb"]),
    ]
    cons = [
        sk.use("railUse", rb.id),
        sk.use("intakeCentre", intake),
        sk.coincident("bottom.end", "rear.start"),
        sk.coincident("rear.end", "top.start"),
        sk.coincident("top.end", "front.start"),
        sk.coincident("front.end", "bottom.start"),
        sk.coincident("bottom", "railUse"),
        sk.perpendicular("bottom", "rear"),
        sk.parallel("rear", "front"),
        sk.parallel("top", "bottom"),
        sk.coincident("rear.start", "railUse." + ("end" if rail_b[0] > rail_a[0] else "start")),
        sk.distance("top", "bottom", "379 mm"),
        sk.coincident("front", "intakeCentre"),
    ]
    return sk.sketch("battery side plate outline", plane, ents, cons)


def extrude_remove(name: str, sketch_id: str, scope: list[str], opposite: bool) -> J:
    """Cut the sketch's regions through all, from only the bodies in `scope`."""
    return sk.feature(
        "extrude",
        name,
        sk.enum("bodyType", "ExtendedToolBodyType", "SOLID"),
        sk.enum("operationType", "NewBodyOperationType", "REMOVE"),
        sk.regions(sketch_id),
        sk.enum("endBound", "BoundingType", "THROUGH_ALL"),
        sk.boolean("oppositeDirection", opposite),
        sk.boolean("defaultScope", False),
        sk.queries("booleanScope", *scope),
    )


@dataclass(frozen=True)
class Edge:
    """An edge of a part with its end vertices' ids, for **Use** with its ends."""

    id: str
    a_id: str
    b_id: str
    a: tuple[float, ...]
    b: tuple[float, ...]


def plate_edges(st: Studio, plate: str, x: float) -> dict[str, Edge]:
    """The straight edges of the plate's face at `x`: its top, bottom, front and rear."""
    d = st.details(plate)
    verts = {v["id"]: tuple(c * 1000 for c in v["point"]) for v in d["vertices"]}
    out: dict[str, Edge] = {}
    for e in d["edges"]:
        if e.get("curve", {}).get("type") != "line" or len(e.get("vertices", [])) != 2:
            continue
        ia, ib = e["vertices"]
        a, b = verts[ia], verts[ib]
        if not (near(a[0], x) and near(b[0], x)):
            continue
        if near(a[2], b[2]):
            key = "top" if a[2] > 100 else "bottom"
        elif near(a[1], b[1]):
            key = "front" if a[1] < 0 else "rear"
        else:
            continue
        out[key] = Edge(e["id"], ia, ib, a, b)
    if sorted(out) != ["bottom", "front", "rear", "top"]:
        raise RuntimeError(f"the plate's face at x {x} has edges {sorted(out)}")
    return out


def use_edge(eid: str, edge: Edge, fr: Frame) -> tuple[J, list[J]]:
    """A construction line held to `edge` and to its ends, as **Use** draws one."""
    ent = sk.line(eid, fr.uv(edge.a), fr.uv(edge.b), construction=True)  # type: ignore[arg-type]
    return ent, [
        sk.use(eid, edge.id),
        sk.use_end(f"{eid}.start", edge.a_id, edge.id),
        sk.use_end(f"{eid}.end", edge.b_id, edge.id),
    ]


def plate_cutouts(fr: Frame, refs: Refs, plane: str, edges: dict[str, Edge]) -> J:
    """The wheel cutouts, `#clearance` round each wheel's tread; the hand hold, halfway along the
    plate and 40 mm below its top; and the two hex shafts' 10-32 bolt holes, placed from the
    plate's edges as `concept.shafts` places them."""
    ents: list[J] = []
    cons: list[J] = []
    for key in ("top", "bottom", "front", "rear"):
        e, c = use_edge(f"{key}Use", edges[key], fr)
        ents.append(e)
        cons += c
    for key, rim in (("front", refs.front_wheel_rim), ("rear", refs.rear_wheel_rim)):
        c0 = fr.uv((0.0, rim.centre[1], rim.centre[2]))
        ents += [
            sk.circle(f"{key}Rim", c0, rim.radius, construction=True),
            sk.circle(f"{key}Cut", c0, rim.radius + 6.35),
        ]
        cons += [
            sk.use(f"{key}Rim", rim.id),
            sk.coincident(f"{key}Cut.center", f"{key}Rim.center"),
            sk.distance(f"{key}Cut", f"{key}Rim", "#clearance"),
        ]
    # The hand hold, a slot with round ends about a construction centre line.
    mid = (edges["top"].a[1] + edges["top"].b[1]) / 2
    zc, half, r = 315.0, (127.0 - 38.1) / 2, 19.05
    left, right = fr.uv((0.0, mid - half, zc)), fr.uv((0.0, mid + half, zc))
    ents += [
        sk.line("handLine", left, right, construction=True),
        sk.point("handMid", fr.uv((0.0, mid, zc))),
        sk.point("topMid", fr.uv((0.0, mid, 355.0))),
        sk.arc("handFront", left, r, math.pi / 2, 3 * math.pi / 2),
        sk.arc("handRear", right, r, -math.pi / 2, math.pi / 2),
        sk.line("handTop", (left[0], left[1] + r), (right[0], right[1] + r)),
        sk.line("handBottom", (left[0], left[1] - r), (right[0], right[1] - r)),
    ]
    cons += [
        sk.midpoint2("topMid", "topUse.start", "topUse.end"),
        sk.midpoint2("handMid", "handLine.start", "handLine.end"),
        sk.vertical("handMid", "topMid"),
        sk.parallel("handLine", "topUse"),
        sk.distance("handLine", "topUse", "40 mm"),
        sk.length("handLine", "#handL - #handW"),
        sk.coincident("handFront.center", "handLine.start"),
        sk.coincident("handRear.center", "handLine.end"),
        sk.coincident("handTop.start", "handFront.start"),
        sk.coincident("handTop.end", "handRear.end"),
        sk.coincident("handBottom.start", "handFront.end"),
        sk.coincident("handBottom.end", "handRear.start"),
        sk.tangent("handTop", "handFront"),
        sk.tangent("handTop", "handRear"),
        sk.tangent("handBottom", "handFront"),
        sk.tangent("handBottom", "handRear"),
        sk.equal("handFront", "handRear"),
        sk.radius("handFront", "#handW / 2"),
    ]
    # The hex shafts' bolt holes.
    for key, (y, z), (e1, d1), (e2, d2) in (
        ("frontShaft", (-204.0, 335.0), ("frontUse", "20 mm"), ("topUse", "20 mm")),
        ("rearShaft", (176.0, 75.0), ("rearUse", "16 mm"), ("bottomUse", "99 mm")),
    ):
        ents.append(sk.circle(key, fr.uv((0.0, y, z)), 0.201 * 25.4 / 2))
        cons += [
            sk.diameter(key, "0.201 in"),
            sk.distance(f"{key}.center", e1, d1),
            sk.distance(f"{key}.center", e2, d2),
        ]
    return sk.sketch("battery side plate cutouts", plane, ents, cons)


def extrude_between(name: str, sketch_id: str, start_face: str, end_face: str) -> J:
    """A new part from the sketch's regions, from `start_face` up to the surface of `end_face`,
    away from the sketch plane's normal."""
    return sk.feature(
        "extrude",
        name,
        sk.enum("bodyType", "ExtendedToolBodyType", "SOLID"),
        sk.enum("operationType", "NewBodyOperationType", "NEW"),
        sk.regions(sketch_id),
        sk.boolean("startOffset", True),
        sk.enum("startOffsetBound", "StartOffsetType", "ENTITY"),
        sk.queries("startOffsetEntity", start_face),
        sk.enum("endBound", "BoundingType", "UP_TO_SURFACE"),
        sk.queries("endBoundEntityFace", end_face),
        sk.boolean("oppositeDirection", True),
    )


@dataclass(frozen=True)
class Mount:
    """A part of the robot a standoff bolts to: its outer face, its two holes, and an edge."""

    face: fsq.Entity
    holes: tuple[fsq.Entity, fsq.Entity]
    edge: fsq.Entity | None


def mount(
    st: Studio, name: str, x: float, holes: list[tuple[float, float]], edge_z: float
) -> Mount:
    """The face of part `name` at `x`, its holes at the (y, z) given, and its edge along y at
    `edge_z` on that face."""
    es = st.entities(st.body(name).id)
    face = one(
        [e for e in es if e.kind == "plane" and near(e.lo[0], x) and near(e.hi[0], x)],
        f"{name}'s face at x {x}",
    )
    found = []
    for y, z in holes:
        found.append(
            one(
                [
                    e
                    for e in es
                    if e.kind == "circle"
                    and near(e.centre[0], x)
                    and near(e.centre[1], y, 0.1)
                    and near(e.centre[2], z, 0.1)
                ],
                f"{name}'s hole at ({y}, {z})",
            )
        )
    edges = [
        e
        for e in es
        if e.kind == "line"
        and near(abs(e.axis[1]), 1.0)
        and near(e.lo[0], x)
        and near(e.hi[0], x)
        and near(e.lo[2], edge_z)
    ]
    return Mount(face, (found[0], found[1]), max(edges, key=lambda e: e.hi[1] - e.lo[1]))


def _rect(key: str, fr: Frame, y: tuple[float, float], z: tuple[float, float]) -> list[J]:
    a, b = fr.uv((0.0, y[0], z[0])), fr.uv((0.0, y[1], z[1]))
    return [
        sk.line(f"{key}Bottom", (a[0], a[1]), (b[0], a[1])),
        sk.line(f"{key}Rear", (b[0], a[1]), (b[0], b[1])),
        sk.line(f"{key}Top", (b[0], b[1]), (a[0], b[1])),
        sk.line(f"{key}Front", (a[0], b[1]), (a[0], a[1])),
    ]


def _rect_cons(key: str) -> list[J]:
    return [
        sk.coincident(f"{key}Bottom.end", f"{key}Rear.start"),
        sk.coincident(f"{key}Rear.end", f"{key}Top.start"),
        sk.coincident(f"{key}Top.end", f"{key}Front.start"),
        sk.coincident(f"{key}Front.end", f"{key}Bottom.start"),
        sk.horizontal(f"{key}Bottom"),
        sk.horizontal(f"{key}Top"),
        sk.vertical(f"{key}Front"),
        sk.vertical(f"{key}Rear"),
    ]


def _holes(key: str, fr: Frame, m: Mount) -> tuple[list[J], list[J]]:
    ents, cons = [], []
    for i, h in enumerate(m.holes):
        ents.append(sk.circle(f"{key}Hole{i}", fr.uv(h.centre), h.radius, construction=True))  # type: ignore[arg-type]
        cons.append(sk.use(f"{key}Hole{i}", h.id))
    return ents, cons


def rail_standoffs(fr: Frame, plane: str, rail: Mount, corner: Mount, wheel_cut: str) -> J:
    """The lower rail standoff and the front corner standoff, each 8 mm past its two holes
    front and rear. The lower one sits on the rail's bottom edge and reaches 24 mm up, to the
    holes' row above; the corner one's top is the corner channel's top edge and its bottom
    touches the plate's front wheel cutout."""
    ents = _rect("lower", fr, (8.0, 48.0), (-24.0, 0.0)) + _rect(
        "corner", fr, (-160.0, -128.0), (58.75, 72.0)
    )
    cons = _rect_cons("lower") + _rect_cons("corner")
    for key, m in (("lower", rail), ("corner", corner)):
        e, c = _holes(key, fr, m)
        ents += e
        cons += c
        assert m.edge is not None
        a = fr.uv((0.0, m.edge.lo[1], m.edge.lo[2]))
        b = fr.uv((0.0, m.edge.hi[1], m.edge.hi[2]))
        ents.append(sk.line(f"{key}Edge", a, b, construction=True))
        cons.append(sk.use(f"{key}Edge", m.edge.id))
        cons += [
            sk.distance(f"{key}Front", f"{key}Hole0.center", "8 mm"),
            sk.distance(f"{key}Rear", f"{key}Hole1.center", "8 mm"),
        ]
    cut = fr.uv((0.0, -144.0, 58.5))
    ents.append(sk.circle("wheelCut", (cut[0], cut[1] - 58.5), 58.5, construction=True))
    cons += [
        sk.use("wheelCut", wheel_cut),
        sk.coincident("lowerBottom", "lowerEdge"),
        sk.distance("lowerTop", "lowerBottom", "24 mm"),
        sk.coincident("cornerTop", "cornerEdge"),
        sk.tangent("cornerBottom", "wheelCut"),
    ]
    return sk.sketch("rail standoff outlines", plane, ents, cons)


def upright_standoff(fr: Frame, plane: str, upright: Mount) -> J:
    """The upper standoff to the rear upright: 8 mm past its two holes front and rear, 12 mm
    above and below them."""
    ents = _rect("upper", fr, (72.0, 104.0), (188.0, 212.0))
    cons = _rect_cons("upper")
    e, c = _holes("upper", fr, upright)
    ents += e
    cons += c + [
        sk.distance("upperFront", "upperHole0.center", "8 mm"),
        sk.distance("upperRear", "upperHole1.center", "8 mm"),
        sk.distance("upperBottom", "upperHole0.center", "12 mm"),
        sk.distance("upperTop", "upperHole0.center", "12 mm"),
    ]
    return sk.sketch("upright standoff outline", plane, ents, cons)


def extrude_from(
    name: str,
    sketch_id: str,
    op: str,
    start_face: str,
    depth: str,
    toward: bool,
    scope: list[str] | None = None,
) -> J:
    """The sketch's regions extruded `depth` from `start_face`, along the sketch plane's normal
    if `toward`, else against it; a cut takes only the bodies in `scope`."""
    ps = [
        sk.enum("bodyType", "ExtendedToolBodyType", "SOLID"),
        sk.enum("operationType", "NewBodyOperationType", op),
        sk.regions(sketch_id),
        sk.boolean("startOffset", True),
        sk.enum("startOffsetBound", "StartOffsetType", "ENTITY"),
        sk.queries("startOffsetEntity", start_face),
        sk.enum("endBound", "BoundingType", "BLIND"),
        sk.qty("depth", depth),
        sk.boolean("oppositeDirection", not toward),
    ]
    if scope is not None:
        ps += [sk.boolean("defaultScope", False), sk.queries("booleanScope", *scope)]
    return sk.feature("extrude", name, *ps)


def extrude_from_sketch(name: str, sketch_id: str, depth: str, scope: list[str]) -> J:
    """Cut the sketch's regions `depth` into the face it is sketched on."""
    return sk.feature(
        "extrude",
        name,
        sk.enum("bodyType", "ExtendedToolBodyType", "SOLID"),
        sk.enum("operationType", "NewBodyOperationType", "REMOVE"),
        sk.regions(sketch_id),
        sk.enum("endBound", "BoundingType", "BLIND"),
        sk.qty("depth", depth),
        sk.boolean("oppositeDirection", True),
        sk.boolean("defaultScope", False),
        sk.queries("booleanScope", *scope),
    )


M4_HOLE = 4.3  # mm, the bolt by 0.3 mm
NUT_FLATS = "7.2 mm"  # goBILDA's 7 mm M4 nut by 0.2 mm
NUT_CORNER = "7.2 mm / (2 * cos(30 deg))"  # half the pocket across its corners
NUT_THICK = "5 mm"
NUT_IN = "3 mm"  # plastic between a standoff's end and its nut
HOLDER_LENGTH = "212.8 mm"  # the slot in use, 186.8 mm, and an end wall of 13 mm each side
HOLDER_HEIGHT = "101.4 mm"
HOLDER_DEPTH = "12.5 mm"
HOLDER_FRONT_WALL = "5 mm"  # against the plate, the window cut through it
HOLDER_SLOT = "5 mm"
HOLDER_FLOOR = "12.7 mm"
HOLDER_END = "13 mm"
WINDOW = ("177.8 mm", "78.7 mm")
BACK_CUT = "8.65 mm"


def use_line(eid: str, fr: Frame, e: fsq.Entity) -> tuple[J, J]:
    return (
        sk.line(eid, fr.uv(e.lo), fr.uv(e.hi), construction=True),  # type: ignore[arg-type]
        sk.use(eid, e.id),
    )


def holder_outline(fr: Frame, plane: str, edges: dict[str, Edge], upper_front: fsq.Entity) -> J:
    """The sign holder's outline on the plate, its rear end 2 mm before the upright standoff, its
    bottom 194 mm above the plate's, z 170 mm as the concept has it."""
    ents = _rect("holder", fr, (-142.8, 70.0), (170.0, 271.4))
    cons = _rect_cons("holder")
    e, c = use_edge("bottomUse", edges["bottom"], fr)
    ents.append(e)
    cons += c
    le, lc = use_line("standoffFront", fr, upper_front)
    ents.append(le)
    cons += [
        lc,
        sk.distance("holderRear", "standoffFront", "2 mm"),
        sk.distance("holderBottom", "bottomUse", "194 mm"),
        sk.length("holderBottom", HOLDER_LENGTH),
        sk.length("holderFront", HOLDER_HEIGHT),
    ]
    return sk.sketch("sign holder outline", plane, ents, cons)


def holder_bolt_holes(fr: Frame, plane: str, face: dict[str, fsq.Entity]) -> J:
    """The sign holder's four M4 bolt holes, `M4_HOLE` across, one low and one high in each end
    wall, centred in it, from the holder's edges on the plate; drilled through the plate and the
    holder."""
    ents: list[J] = []
    cons: list[J] = []
    for eid in ("bottom", "top", "front", "rear"):
        le, lc = use_line(f"{eid}Use", fr, face[eid])
        ents.append(le)
        cons.append(lc)
    y0, y1 = face["bottom"].lo[1], face["bottom"].hi[1]
    z0, z1 = face["front"].lo[2], face["front"].hi[2]
    for key, y, z, ey, ez in (
        ("boltFL", y0 + 6.5, z0 + 6.5, "frontUse", "bottomUse"),
        ("boltFH", y0 + 6.5, z1 - 6.5, "frontUse", "topUse"),
        ("boltRL", y1 - 6.5, z0 + 6.5, "rearUse", "bottomUse"),
        ("boltRH", y1 - 6.5, z1 - 6.5, "rearUse", "topUse"),
    ):
        ents.append(sk.circle(key, fr.uv((0.0, y, z)), M4_HOLE / 2))
        cons += [
            sk.diameter(key, f"{M4_HOLE} mm"),
            sk.distance(f"{key}.center", ey, HOLDER_END + " / 2"),
            sk.distance(f"{key}.center", ez, HOLDER_END + " / 2"),
        ]
    return sk.sketch("sign holder bolt holes", plane, ents, cons)


def standoff_holes(fr: Frame, plane: str, holes: list[fsq.Entity]) -> J:
    """An M4 hole on each robot hole a standoff bolts to, concentric with it, to be drilled
    through the plate and the standoffs."""
    ents: list[J] = []
    cons: list[J] = []
    for k, h in enumerate(holes):
        c = fr.uv((0.0, h.centre[1], h.centre[2]))
        ents += [
            sk.circle(f"robot{k}", c, h.radius, construction=True),
            sk.circle(f"hole{k}", c, M4_HOLE / 2),
        ]
        cons += [
            sk.use(f"robot{k}", h.id),
            sk.concentric(f"hole{k}", f"robot{k}"),
            sk.diameter(f"hole{k}", f"{M4_HOLE} mm"),
        ]
    return sk.sketch("standoff bolt holes", plane, ents, cons)


def nut_slots(name: str, fr: Frame, plane: str, pairs: list[tuple[fsq.Entity, fsq.Entity]]) -> J:
    """For each (hole, bottom edge), a slot `NUT_FLATS` wide, centred on the hole, from the
    standoff's bottom up past the hole by `NUT_CORNER`, so a nut slid up it sits on the bolt's
    axis."""
    ents: list[J] = []
    cons: list[J] = []
    for k, (h, edge) in enumerate(pairs):
        yc, zc = h.centre[1], h.centre[2]
        zb = edge.lo[2]
        key = f"slot{k}"
        ents += [
            sk.circle(f"{key}Hole", fr.uv((0.0, yc, zc)), h.radius, construction=True),
            sk.line(f"{key}Edge", fr.uv(edge.lo), fr.uv(edge.hi), construction=True),  # type: ignore[arg-type]
        ]
        ents += _rect(key, fr, (yc - 3.6, yc + 3.6), (zb, zc + 4.157))
        cons += _rect_cons(key) + [
            sk.use(f"{key}Hole", h.id),
            sk.use(f"{key}Edge", edge.id),
            sk.coincident(f"{key}Bottom", f"{key}Edge"),
            sk.distance(f"{key}Hole.center", f"{key}Front", NUT_FLATS + " / 2"),
            sk.distance(f"{key}Hole.center", f"{key}Rear", NUT_FLATS + " / 2"),
            sk.distance(f"{key}Hole.center", f"{key}Top", NUT_CORNER),
        ]
    return sk.sketch(name, plane, ents, cons)


def cut_offset(
    name: str, sketch_id: str, offset: str, depth: str, opposite: bool, scope: list[str]
) -> J:
    """Cut the sketch's regions `depth` deep, starting `offset` from its plane."""
    return sk.feature(
        "extrude",
        name,
        sk.enum("bodyType", "ExtendedToolBodyType", "SOLID"),
        sk.enum("operationType", "NewBodyOperationType", "REMOVE"),
        sk.regions(sketch_id),
        sk.boolean("startOffset", True),
        sk.enum("startOffsetBound", "StartOffsetType", "BLIND"),
        sk.qty("startOffsetDistance", offset),
        sk.boolean("startOffsetOppositeDirection", opposite),
        sk.enum("endBound", "BoundingType", "BLIND"),
        sk.qty("depth", depth),
        sk.boolean("oppositeDirection", opposite),
        sk.boolean("defaultScope", False),
        sk.queries("booleanScope", *scope),
    )


def bottom_edge(es: list[fsq.Entity], x: float, z: float) -> fsq.Entity:
    return one(
        [
            e
            for e in es
            if e.kind == "line"
            and near(abs(e.axis[1]), 1.0)
            and near(e.lo[0], x)
            and near(e.hi[0], x)
            and near(e.lo[2], z)
        ],
        f"a standoff's bottom edge at x {x}",
    )


def fillet(name: str, edges: list[str], radius: str) -> J:
    return sk.feature(
        "fillet",
        name,
        sk.enum("filletType", "FilletType", "EDGE"),
        sk.queries("entities", *edges),
        sk.boolean("tangentPropagation", True),
        sk.enum("crossSection", "FilletCrossSection", "CIRCULAR"),
        sk.qty("radius", radius),
    )


def plate_corners(es: list[fsq.Entity], lo: tuple[float, ...], hi: tuple[float, ...]) -> list[str]:
    """The plate's convex corners, each an edge through its thickness: the outline's four, and
    the four where the wheel cutouts meet its bottom edge."""
    return [
        e.id
        for e in es
        if e.kind == "line"
        and near(abs(e.axis[0]), 1.0)
        and (near(e.lo[2], lo[2]) or near(e.lo[2], hi[2]))
    ]


def hand_hold_edges(es: list[fsq.Entity], x: float) -> list[str]:
    """The hand hold's edges on the plate's face at `x`, inside the box round it; the top front
    shaft's hole is at its height."""
    return [
        e.id
        for e in es
        if e.kind in ("line", "circle")
        and near(e.lo[0], x)
        and near(e.hi[0], x)
        and e.lo[2] > 290.0
        and e.hi[2] < 340.0
        and e.lo[1] > -90.0
        and e.hi[1] < 60.0
    ]


FINGER_HOLE_W = "30 mm"
FINGER_HOLE_R = "15 mm"  # its round bottom; the hole is 30 mm deep from the holder's top


def finger_hole(fr: Frame, plane: str, face: dict[str, fsq.Entity]) -> J:
    """A hole `FINGER_HOLE_W` wide in the holder's back, centred along it and open at its top,
    30 mm deep with a round bottom, for a finger to pull the sign up and out."""
    top, front = face["top"], face["front"]
    z_top = top.lo[2]
    yc = (top.lo[1] + top.hi[1]) / 2
    r = 15.0
    zc = z_top - r
    above = z_top + 2.0
    ents: list[J] = []
    cons: list[J] = []
    for eid, e in (("topUse", top), ("frontUse", front)):
        le, lc = use_line(eid, fr, e)
        ents.append(le)
        cons.append(lc)
    ents += [
        sk.line("left", fr.uv((0.0, yc - r, above)), fr.uv((0.0, yc - r, zc))),
        sk.arc("bottom", fr.uv((0.0, yc, zc)), r, math.pi, 2 * math.pi),
        sk.line("right", fr.uv((0.0, yc + r, zc)), fr.uv((0.0, yc + r, above))),
        sk.line("over", fr.uv((0.0, yc + r, above)), fr.uv((0.0, yc - r, above))),
    ]
    cons += [
        sk.coincident("left.end", "bottom.start"),
        sk.coincident("bottom.end", "right.start"),
        sk.coincident("right.end", "over.start"),
        sk.coincident("over.end", "left.start"),
        sk.vertical("left"),
        sk.vertical("right"),
        sk.horizontal("over"),
        sk.tangent("left", "bottom"),
        sk.tangent("right", "bottom"),
        sk.radius("bottom", FINGER_HOLE_R),
        sk.distance("bottom.center", "topUse", FINGER_HOLE_R),
        sk.distance("bottom.center", "frontUse", HOLDER_LENGTH + " / 2"),
        sk.distance("over.start", "topUse", "2 mm"),
    ]
    return sk.sketch("finger hole", plane, ents, cons)


TOP_FRAME = Frame((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def holder_slot(holder: list[fsq.Entity], x_plate: float, top_face: str) -> J:
    """The sign's slot, sketched on the holder's top: `HOLDER_FRONT_WALL` in from its plate
    side, `HOLDER_SLOT` wide, `HOLDER_END` in from each end, held to the top's edges. A sketch on
    that face has world x and y as its axes, read 2026-12-01."""
    top_z = max(e.hi[2] for e in holder)
    lines = [
        e for e in holder if e.kind == "line" and near(e.lo[2], top_z) and near(e.hi[2], top_z)
    ]
    plate_side = one(
        [e for e in lines if near(e.lo[0], x_plate) and near(e.hi[0], x_plate)],
        "the holder top's plate-side edge",
    )
    front_end = min((e for e in lines if near(abs(e.axis[0]), 1.0)), key=lambda e: e.lo[1])
    rear_end = max((e for e in lines if near(abs(e.axis[0]), 1.0)), key=lambda e: e.lo[1])
    fr = TOP_FRAME
    y0, y1 = front_end.lo[1] + 13.0, rear_end.lo[1] - 13.0
    x0, x1 = x_plate - 10.0, x_plate - 5.0
    ents = [
        sk.line("slotBottom", (x0, y0), (x1, y0)),
        sk.line("slotRear", (x1, y0), (x1, y1)),
        sk.line("slotTop", (x1, y1), (x0, y1)),
        sk.line("slotFront", (x0, y1), (x0, y0)),
    ]
    cons = _rect_cons("slot")
    for eid, e in (("plateSide", plate_side), ("frontEnd", front_end), ("rearEnd", rear_end)):
        le, lc = use_line(eid, fr, e)
        ents.append(le)
        cons.append(lc)
    cons += [
        sk.distance("slotRear.start", "plateSide", HOLDER_FRONT_WALL),
        sk.distance("slotFront", "slotRear", HOLDER_SLOT),
        sk.distance("slotBottom.start", "frontEnd", HOLDER_END),
        sk.distance("slotTop.start", "rearEnd", HOLDER_END),
    ]
    return sk.sketch("sign slot", top_face, ents, cons)


def holder_face_edges(holder: list[fsq.Entity], x: float) -> dict[str, fsq.Entity]:
    """The straight edges of the holder's face at `x`."""
    lines = [e for e in holder if e.kind == "line" and near(e.lo[0], x) and near(e.hi[0], x)]
    horiz = [e for e in lines if near(abs(e.axis[1]), 1.0)]
    vert = [e for e in lines if near(abs(e.axis[2]), 1.0)]
    return {
        "bottom": min(horiz, key=lambda e: e.lo[2]),
        "top": max(horiz, key=lambda e: e.lo[2]),
        "front": min(vert, key=lambda e: e.lo[1]),
        "rear": max(vert, key=lambda e: e.lo[1]),
    }


def holder_cut(
    name: str, fr: Frame, plane: str, face: dict[str, fsq.Entity], width: str, height: str
) -> J:
    """A rectangle `width` long, centred along the holder, from its slot's floor up `height`."""
    b = face["bottom"]
    y0, y1 = b.lo[1] + 17.5, b.hi[1] - 17.5
    z0 = b.lo[2] + 12.7
    ents = _rect("cut", fr, (y0, y1), (z0, z0 + 50.0))
    cons = _rect_cons("cut")
    for eid in ("bottom", "front", "rear"):
        le, lc = use_line(f"{eid}Use", fr, face[eid])
        ents.append(le)
        cons.append(lc)
    cons += [
        sk.length("cutBottom", width),
        sk.distance("cutFront.start", "frontUse", "(" + HOLDER_LENGTH + " - " + width + ") / 2"),
        sk.distance("cutBottom.start", "bottomUse", HOLDER_FLOOR),
        sk.length("cutFront", height),
    ]
    return sk.sketch(name, plane, ents, cons)


def nut_pockets(fr: Frame, plane: str, holes: list[fsq.Entity]) -> J:
    """A hexagon 7.2 mm across its flats round each of the holder's bolt holes, for goBILDA's
    7 mm M4 nut with 0.2 mm of clearance, two of its flats level."""
    ents: list[J] = []
    cons: list[J] = []
    for k, h in enumerate(holes):
        c = fr.uv(h.centre)  # type: ignore[arg-type]
        r = 3.6 / math.cos(math.pi / 6)
        pts = [
            (
                c[0] + r * math.cos(math.pi / 6 + i * math.pi / 3),
                c[1] + r * math.sin(math.pi / 6 + i * math.pi / 3),
            )
            for i in range(6)
        ]
        key = f"nut{k}"
        ents.append(sk.circle(f"{key}Hole", c, h.radius, construction=True))
        ents.append(sk.circle(f"{key}Flats", c, 3.6, construction=True))
        cons += [
            sk.use(f"{key}Hole", h.id),
            sk.coincident(f"{key}Flats.center", f"{key}Hole.center"),
            sk.diameter(f"{key}Flats", "7.2 mm"),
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
    return sk.sketch("sign holder nut pockets", plane, ents, cons)


# The sketch frame of the plates' outer-face plane, read by evPlane on 2026-12-01: its u axis is
# world +y and its v axis world +z.
PLATE_FRAME = Frame((220.2, -144.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))


def written_plane(st: Studio) -> str:
    return st.parameter("battery side plate outline", "sketchPlane")[0]


def written_intake(st: Studio) -> str:
    """The intake wheel's centre vertex the written outline sketch is held to."""
    for c in st.tree["battery side plate outline"]["message"]["constraints"]:
        ps = {p["message"]["parameterId"]: p["message"] for p in c["message"]["parameters"]}
        if (
            c["message"]["constraintType"] == "PROJECTED"
            and ps["localFirst"]["value"] == "intakeCentre"
        ):
            return str(ps["externalSecond"]["queries"][0]["message"]["geometryIds"][0])
    raise RuntimeError("the outline sketch has no intake centre")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--replace", nargs="*", default=[], help="features to rewrite, by name")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with sync_playwright() as pw:
        _, _, page = osn.connect(pw)
        osn.require_signed_in(page)
        st = Studio(page, frozenset(args.replace))
        refs = robot_refs(st)
        log.info("references: %s", json.dumps(refs.__dict__, default=lambda o: o.id))
        st.add(offset_plane("battery side plate outer face", refs.wheel_face, "#inset", True))
        fr = PLATE_FRAME
        plane = written_plane(st)
        st.add(intake_centre(refs))
        sid = st.add(plate_outline(fr, refs, plane, written_intake(st)))
        st.add(extrude_new("battery side plate", sid, "#plateT", True))
        plate = st.new_part((217.0, 0.0, 100.0))
        log.info("battery side plate %s, %s to %s", plate.id, plate.lo, plate.hi)
        set_appearance(page, plate.id, POLYCARBONATE)  # clear, so the design shows through
        edges = plate_edges(st, plate.id, plate.hi[0])
        cid = st.add(plate_cutouts(fr, refs, plane, edges))
        st.add(extrude_remove("cut the plate's cutouts", cid, [plate.id], True))

        es = st.entities(plate.id)
        inner = one(
            [
                e
                for e in es
                if e.kind == "plane" and near(e.lo[0], plate.lo[0]) and near(e.hi[0], plate.lo[0])
            ],
            "the plate's inner face",
        )
        wheel_cut = one(
            [
                e
                for e in es
                if e.kind == "circle"
                and near(e.centre[0], plate.hi[0])
                and near(e.centre[1], -144.0, 0.1)
            ],
            "the front wheel cutout's edge on the outer face",
        )
        rail = mount(st, "1120-0015-0384", 180.0, [(16.0, -16.0), (40.0, -16.0)], -24.0)
        corner = mount(st, "1120-0001-0048_1", 180.0, [(-152.0, 64.0), (-136.0, 64.0)], 72.0)
        upright = mount(st, "1120-0010-0264_1", 92.0, [(80.0, 200.0), (96.0, 200.0)], 256.0)
        rid = st.add(rail_standoffs(fr, plane, rail, corner, wheel_cut.id))
        st.add(extrude_between("rail standoffs", rid, inner.id, rail.face.id))
        uid = st.add(upright_standoff(fr, plane, upright))
        st.add(extrude_between("upright standoff", uid, inner.id, upright.face.id))

        standoff = st.new_part((150.0, 88.0, 200.0))
        upper_front = one(
            [
                e
                for e in st.entities(standoff.id)
                if e.kind == "line"
                and near(e.lo[0], plate.lo[0])
                and near(e.hi[0], plate.lo[0])
                and near(e.lo[1], standoff.lo[1])
                and near(e.hi[1], standoff.lo[1])
            ],
            "the upright standoff's front edge on the plate",
        )
        hid = st.add(holder_outline(fr, plane, edges, upper_front))
        st.add(extrude_from("sign holder", hid, "NEW", inner.id, HOLDER_DEPTH, toward=False))
        holder = st.new_part((205.0, -36.0, 175.0))
        hes = st.entities(holder.id)
        face = holder_face_edges(hes, plate.lo[0])
        bid = st.add(holder_bolt_holes(fr, plane, face))
        st.add(
            extrude_remove("drill the sign holder's bolt holes", bid, [plate.id, holder.id], True)
        )
        top = one(
            [
                e
                for e in hes
                if e.kind == "plane" and near(e.lo[2], holder.hi[2]) and near(e.hi[2], holder.hi[2])
            ],
            "the holder's top",
        )
        sid2 = st.add(holder_slot(hes, plate.lo[0], top.id))
        st.add(extrude_from_sketch("cut the sign slot", sid2, "88.7 mm", [holder.id]))
        wid = st.add(holder_cut("sign window", fr, plane, face, WINDOW[0], WINDOW[1]))
        st.add(
            extrude_from(
                "cut the sign window",
                wid,
                "REMOVE",
                inner.id,
                HOLDER_FRONT_WALL,
                toward=False,
                scope=[holder.id],
            )
        )
        back = one(
            [
                e
                for e in hes
                if e.kind == "plane" and near(e.lo[0], holder.lo[0]) and near(e.hi[0], holder.lo[0])
            ],
            "the holder's back",
        )
        kid = st.add(holder_cut("sign back cut", fr, plane, face, WINDOW[0], BACK_CUT))
        st.add(
            extrude_from(
                "cut the sign back cut",
                kid,
                "REMOVE",
                back.id,
                "2.5 mm",
                toward=True,
                scope=[holder.id],
            )
        )
        hes = st.entities(holder.id)
        holes = [
            e
            for e in hes
            if e.kind == "circle"
            and near(e.centre[0], holder.hi[0])
            and near(e.radius, M4_HOLE / 2)
        ]
        if len(holes) != 4:
            raise RuntimeError(f"{len(holes)} bolt holes on the holder's plate side")
        nid = st.add(nut_pockets(fr, plane, holes))
        st.add(
            extrude_from(
                "cut the nut pockets",
                nid,
                "REMOVE",
                back.id,
                "5 mm",
                toward=True,
                scope=[holder.id],
            )
        )

        lower = st.new_part((200.0, 28.0, -12.0))
        corner_part = st.new_part((200.0, -144.0, 65.0))
        upper = st.new_part((150.0, 88.0, 200.0))
        standoffs = [lower.id, corner_part.id, upper.id]
        sid3 = st.add(standoff_holes(fr, plane, [*rail.holes, *corner.holes, *upright.holes]))
        st.add(extrude_remove("drill the standoff bolt holes", sid3, [plate.id, *standoffs], True))
        pairs = []
        for part, m in ((lower, rail), (corner_part, corner), (upper, upright)):
            es = st.entities(part.id)
            pairs += [(h, bottom_edge(es, plate.lo[0], part.lo[2])) for h in m.holes]
        pid2 = st.add(nut_slots("standoff nut slots at the plate", fr, plane, pairs))
        st.add(
            cut_offset(
                "cut the nut slots at the plate",
                pid2,
                "#plateT + " + NUT_IN,
                NUT_THICK,
                True,
                standoffs,
            )
        )
        for label, end, parts in (
            ("rail", rail, (lower, corner_part)),
            ("upright", upright, (upper,)),
        ):
            x = end.face.lo[0]
            pr = []
            for part in parts:
                m = rail if part is lower else corner if part is corner_part else upright
                es = st.entities(part.id)
                pr += [(h, bottom_edge(es, x, part.lo[2])) for h in m.holes]
            rid2 = st.add(nut_slots(f"standoff nut slots at the {label}", fr, end.face.id, pr))
            st.add(
                cut_offset(
                    f"cut the nut slots at the {label}",
                    rid2,
                    NUT_IN,
                    NUT_THICK,
                    False,
                    [p.id for p in parts],
                )
            )

        pes = st.entities(plate.id)
        corners = plate_corners(pes, plate.lo, plate.hi)
        if len(corners) != 8:
            raise RuntimeError(f"{len(corners)} convex corners on the plate")
        st.add(fillet("round the plate's corners", corners, "0.25 in"))
        hand = hand_hold_edges(pes, plate.hi[0])
        if len(hand) < 4:
            raise RuntimeError(f"{len(hand)} hand hold edges on the plate's outer face")
        st.add(fillet("round the hand hold's outer edge", hand, "#plateT / 2"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
