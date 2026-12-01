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
RIGHT_PLANE = "JHD"  # the Right plane's geometry id in a Part Studio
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

    def __init__(self, page: Page) -> None:
        self.page = page
        self.tree = {f["message"]["name"]: f for f in osn.features(page, DOC)}
        self._parts: list[J] | None = None

    def add(self, feature: J) -> str:
        """Write `feature` unless one of its name exists; its id once it regenerates."""
        name = feature["message"]["name"]
        if name in self.tree:
            return str(self.tree[name]["message"]["featureId"])
        res = osn.api(
            self.page, "POST", f"/api/partstudios/{DOC.path}/features", {"feature": feature}
        )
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
        res = osn.api(
            self.page, "GET", f"/api/partstudios/{DOC.path}/bodydetails?partIds={part_id}"
        )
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
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with sync_playwright() as pw:
        _, _, page = osn.connect(pw)
        osn.require_signed_in(page)
        st = Studio(page)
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
        edges = plate_edges(st, plate.id, plate.hi[0])
        cid = st.add(plate_cutouts(fr, refs, plane, edges))
        st.add(extrude_remove("cut the plate's cutouts", cid, [plate.id], True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
