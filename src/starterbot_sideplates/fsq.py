"""FeatureScript read-backs: the faces, edges and bodies a sketch or a feature is tied to.

Each script is evaluated against the Part Studio by `POST .../featurescript` and returns plain
text, one entity a line, its transient id first. Onshape takes that id as a `geometryId` in a
query, as `stick-e-bot`'s `.docs/onshape-api.md` § *Resolving a face or edge you cannot name*
records. Lengths are in mm.
"""

from __future__ import annotations

from dataclasses import dataclass

BODIES = """function(context is Context, queries is map)
{
    var s = "";
    for (var b in evaluateQuery(context, qBodyType(qEverything(EntityType.BODY), BodyType.SOLID)))
    {
        var name = getProperty(context, { "entity" : b, "propertyType" : PropertyType.NAME });
        var bb = evBox3d(context, { "topology" : b, "tight" : true });
        s = s ~ transientQueriesToStrings(b) ~ "|" ~ name ~ "|"
              ~ toString(bb.minCorner / millimeter) ~ "|"
              ~ toString(bb.maxCorner / millimeter) ~ "\\n";
    }
    return s;
}"""

ENTITIES = """function(context is Context, queries is map)
{
    var s = "";
    var body = qTransient("%(body)s");
    for (var f in evaluateQuery(context, qOwnedByBody(body, EntityType.FACE)))
    {
        var d = evSurfaceDefinition(context, { "face" : f });
        var bb = evBox3d(context, { "topology" : f, "tight" : true });
        var bx = toString(bb.minCorner / millimeter) ~ "|" ~ toString(bb.maxCorner / millimeter);
        if (d is Plane)
            s = s ~ transientQueriesToStrings(f) ~ "|plane|" ~ toString(d.normal)
                  ~ "|" ~ bx ~ "\\n";
        else if (d is Cylinder)
            s = s ~ transientQueriesToStrings(f) ~ "|cylinder|" ~ toString(d.radius / millimeter)
                  ~ "|" ~ toString(d.coordSystem.zAxis) ~ "|" ~  bx ~ "\\n";
    }
    for (var e in evaluateQuery(context, qOwnedByBody(body, EntityType.EDGE)))
    {
        var d = evCurveDefinition(context, { "edge" : e });
        var bb = evBox3d(context, { "topology" : e, "tight" : true });
        var bx = toString(bb.minCorner / millimeter) ~ "|" ~ toString(bb.maxCorner / millimeter);
        if (d is Line)
            s = s ~ transientQueriesToStrings(e) ~ "|line|" ~ toString(d.direction)
                  ~ "|" ~ bx ~ "\\n";
        else if (d is Circle)
            s = s ~ transientQueriesToStrings(e) ~ "|circle|" ~ toString(d.radius / millimeter)
                  ~ "|" ~ toString(d.coordSystem.origin / millimeter)
                  ~ "|" ~ toString(d.coordSystem.zAxis)
                  ~ "|" ~  bx ~ "\\n";
    }
    return s;
}"""


def _vec(text: str) -> tuple[float, ...]:
    return tuple(float(v) for v in text.strip("() ").split(","))


@dataclass(frozen=True)
class Body:
    id: str
    name: str
    lo: tuple[float, ...]
    hi: tuple[float, ...]


@dataclass(frozen=True)
class Entity:
    id: str
    kind: str  # plane, cylinder, line or circle
    radius: float  # a cylinder's or a circle's, else 0
    axis: tuple[float, ...]  # a plane's normal, a line's direction, a cylinder's or circle's axis
    centre: tuple[float, ...]  # a circle's centre, else ()
    lo: tuple[float, ...]
    hi: tuple[float, ...]


def bodies(text: str) -> list[Body]:
    out = []
    for row in text.strip().splitlines():
        tid, name, lo, hi = row.split("|")
        out.append(Body(tid, name, _vec(lo), _vec(hi)))
    return out


def entities(text: str) -> list[Entity]:
    out = []
    for row in text.strip().splitlines():
        f = row.split("|")
        tid, kind = f[0], f[1]
        if kind in ("plane", "line"):
            out.append(Entity(tid, kind, 0.0, _vec(f[2]), (), _vec(f[3]), _vec(f[4])))
        elif kind == "cylinder":
            out.append(Entity(tid, kind, float(f[2]), _vec(f[3]), (), _vec(f[4]), _vec(f[5])))
        else:
            out.append(
                Entity(tid, kind, float(f[2]), _vec(f[4]), _vec(f[3]), _vec(f[5]), _vec(f[6]))
            )
    return out


def entities_script(body_id: str) -> str:
    return ENTITIES % {"body": body_id}


def _mm(v: list[float]) -> tuple[float, ...]:
    return tuple(x * 1000 for x in v)


def from_details(body: dict[str, object]) -> list[Entity]:
    """A body from `GET .../bodydetails`, in metres, as the entities above, in mm."""
    out: list[Entity] = []
    for f in body["faces"]:  # type: ignore[attr-defined]
        s, b = f["surface"], f["box"]
        lo, hi = _mm(b["minCorner"]), _mm(b["maxCorner"])
        if s["type"] == "plane":
            out.append(Entity(f["id"], "plane", 0.0, tuple(s["normal"]), (), lo, hi))
        elif s["type"] == "cylinder":
            out.append(
                Entity(f["id"], "cylinder", s["radius"] * 1000, tuple(s["axis"]), (), lo, hi)
            )
    for e in body["edges"]:  # type: ignore[attr-defined]
        c, g = e.get("curve", {}), e["geometry"]
        pts = [_mm(g[k]) for k in ("startPoint", "endPoint", "midPoint", "quarterPoint") if k in g]
        lo = tuple(min(p[i] for p in pts) for i in range(3))
        hi = tuple(max(p[i] for p in pts) for i in range(3))
        if c.get("type") == "line":
            a, b = pts[0], pts[1]
            n = sum((b[i] - a[i]) ** 2 for i in range(3)) ** 0.5
            d = tuple((b[i] - a[i]) / n for i in range(3))
            out.append(Entity(e["id"], "line", 0.0, d, (), lo, hi))
        elif c.get("type") == "circle":
            r = c["radius"] * 1000
            ctr = _mm(c["origin"])
            out.append(Entity(e["id"], "circle", r, tuple(c["normal"]), ctr, lo, hi))
    return out


def box(es: list[Entity]) -> tuple[tuple[float, ...], tuple[float, ...]]:
    faces = [e for e in es if e.kind in ("plane", "cylinder")] or es
    lo = tuple(min(e.lo[i] for e in faces) for i in range(3))
    hi = tuple(max(e.hi[i] for e in faces) for i in range(3))
    return lo, hi
