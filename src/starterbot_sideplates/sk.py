"""Onshape sketch entities, constraints and features as the REST API takes them, in mm.

The encodings are those `stick-e-bot`'s `.docs/onshape-api.md` records, read off sketches drawn
in Onshape's GUI: a constraint names its entities by string, `localFirst` and `localSecond`, and
reaches outside the sketch by a query list, `externalSecond`. **Use** is a construction entity
held by a `PROJECTED` constraint to the edge it was taken from, its ends by `USE_END`. Sketch
geometry is in metres; a dimension is an expression, so it can carry a variable.
"""

from __future__ import annotations

import math
from typing import Any

J = dict[str, Any]
M = 0.001  # metres in a mm


def _p(type_: int, type_name: str, message: J) -> J:
    return {"type": type_, "typeName": type_name, "message": message}


def string(pid: str, value: str) -> J:
    return _p(149, "BTMParameterString", {"parameterId": pid, "value": value})


def enum(pid: str, enum_name: str, value: str) -> J:
    return _p(145, "BTMParameterEnum", {"parameterId": pid, "enumName": enum_name, "value": value})


def boolean(pid: str, value: bool) -> J:
    return _p(144, "BTMParameterBoolean", {"parameterId": pid, "value": value})


def qty(pid: str, expression: str) -> J:
    return _p(147, "BTMParameterQuantity", {"parameterId": pid, "expression": expression})


def geom(*ids: str) -> J:
    return _p(138, "BTMIndividualQuery", {"geometryIds": list(ids)})


def queries(pid: str, *ids: str) -> J:
    return _p(148, "BTMParameterQueryList", {"parameterId": pid, "queries": [geom(*ids)]})


def regions(feature_id: str) -> J:
    """Every closed region of a sketch."""
    return _p(
        148,
        "BTMParameterQueryList",
        {
            "parameterId": "entities",
            "queries": [
                _p(
                    140,
                    "BTMIndividualSketchRegionQuery",
                    {"featureId": feature_id, "filterInnerLoops": True},
                )
            ],
        },
    )


# Entities. A point is (u, v) in the sketch's own axes, mm; it seeds the solver.


def line(eid: str, a: tuple[float, float], b: tuple[float, float], construction: bool = False) -> J:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    return _p(
        155,
        "BTMSketchCurveSegment",
        {
            "entityId": eid,
            "startPointId": f"{eid}.start",
            "endPointId": f"{eid}.end",
            "startParam": 0,
            "endParam": length * M,
            "isConstruction": construction,
            "geometry": _p(
                117,
                "BTCurveGeometryLine",
                {"pntX": a[0] * M, "pntY": a[1] * M, "dirX": dx / length, "dirY": dy / length},
            ),
        },
    )


def _circle_geometry(c: tuple[float, float], r: float) -> J:
    return _p(
        115,
        "BTCurveGeometryCircle",
        {
            "radius": r * M,
            "xCenter": c[0] * M,
            "yCenter": c[1] * M,
            "xDir": 1,
            "yDir": 0,
            "clockwise": False,
        },
    )


def circle(eid: str, c: tuple[float, float], r: float, construction: bool = False) -> J:
    return _p(
        4,
        "BTMSketchCurve",
        {
            "entityId": eid,
            "centerId": f"{eid}.center",
            "isConstruction": construction,
            "geometry": _circle_geometry(c, r),
        },
    )


def arc(eid: str, c: tuple[float, float], r: float, a0: float, a1: float) -> J:
    """Counter-clockwise from `a0` to `a1`, radians from the sketch's u axis."""
    return _p(
        155,
        "BTMSketchCurveSegment",
        {
            "entityId": eid,
            "startPointId": f"{eid}.start",
            "endPointId": f"{eid}.end",
            "centerId": f"{eid}.center",
            "startParam": a0,
            "endParam": a1,
            "isConstruction": False,
            "geometry": _circle_geometry(c, r),
        },
    )


def point(eid: str, p: tuple[float, float]) -> J:
    return _p(
        158,
        "BTMSketchPoint",
        {"entityId": eid, "isConstruction": True, "x": p[0] * M, "y": p[1] * M},
    )


# Constraints.

_n = 0


def _cid(kind: str) -> str:
    global _n
    _n += 1
    return f"{kind.lower()}{_n}"


def constraint(kind: str, *params: J) -> J:
    return _p(
        2,
        "BTMSketchConstraint",
        {"constraintType": kind, "entityId": _cid(kind), "parameters": list(params)},
    )


def two(kind: str, a: str, b: str | None = None) -> J:
    ps = [string("localFirst", a)]
    if b is not None:
        ps.append(string("localSecond", b))
    return constraint(kind, *ps)


def coincident(a: str, b: str) -> J:
    return two("COINCIDENT", a, b)


def parallel(a: str, b: str) -> J:
    return two("PARALLEL", a, b)


def perpendicular(a: str, b: str) -> J:
    return two("PERPENDICULAR", a, b)


def tangent(a: str, b: str) -> J:
    return two("TANGENT", a, b)


def equal(a: str, b: str) -> J:
    return two("EQUAL", a, b)


def concentric(a: str, b: str) -> J:
    return two("CONCENTRIC", a, b)


def horizontal(a: str, b: str | None = None) -> J:
    return two("HORIZONTAL", a, b)


def vertical(a: str, b: str | None = None) -> J:
    return two("VERTICAL", a, b)


def midpoint(pt: str, ln: str) -> J:
    """Point `pt` at the middle of line `ln`."""
    return constraint("MIDPOINT", string("localMidpoint", pt), string("localEntity1", ln))


def _dim(kind: str, value_id: str, expression: str, *refs: J, minimum: bool = True) -> J:
    ps = list(refs) + [qty(value_id, expression)]
    if minimum:
        ps.append(enum("direction", "DimensionDirection", "MINIMUM"))
    ps += [
        enum("alignment", "DimensionAlignment", "ALIGNED"),
        qty("labelRatio", "0.5"),
        qty("labelDistance", "0.01"),
    ]
    return constraint(kind, *ps)


def distance(a: str, b: str, expression: str) -> J:
    return _dim("DISTANCE", "length", expression, string("localFirst", a), string("localSecond", b))


def length(ln: str, expression: str) -> J:
    return _dim("LENGTH", "length", expression, string("localFirst", ln))


def diameter(c: str, expression: str) -> J:
    return _dim("DIAMETER", "length", expression, string("localFirst", c), minimum=False)


def radius(c: str, expression: str) -> J:
    return _dim("RADIUS", "length", expression, string("localFirst", c), minimum=False)


def use(eid: str, edge: str) -> J:
    """Hold construction entity `eid` to the edge `edge` it was taken from, as **Use** does."""
    return constraint(
        "PROJECTED",
        enum("projectionType", "SketchProjectionType", "USE"),
        string("localFirst", eid),
        queries("externalSecond", edge),
        enum("sketchToolType", "SketchToolType", "USE"),
    )


def use_end(pt: str, vertex: str, edge: str) -> J:
    return constraint(
        "PROJECTED",
        enum("projectionType", "SketchProjectionType", "USE_END"),
        string("localFirst", pt),
        queries("externalVertex", vertex),
        queries("externalVertexEdge", edge),
        enum("sketchToolType", "SketchToolType", "USE"),
    )


# Features.


def feature(feature_type: str, name: str, *params: J) -> J:
    return _p(
        134,
        "BTMFeature",
        {
            "featureType": feature_type,
            "name": name,
            "suppressed": False,
            "parameters": list(params),
        },
    )


def sketch(name: str, plane: str, entities: list[J], constraints: list[J]) -> J:
    return _p(
        151,
        "BTMSketch",
        {
            "featureType": "newSketch",
            "name": name,
            "suppressed": False,
            "entities": entities,
            "constraints": constraints,
            "parameters": [queries("sketchPlane", plane)],
        },
    )


def midpoint2(pt: str, a: str, b: str) -> J:
    """Point `pt` halfway between points `a` and `b`, as the GUI's midpoint constraint writes."""
    return constraint(
        "MIDPOINT",
        string("localMidpoint", pt),
        string("localEntity1", a),
        string("localEntity2", b),
    )
