"""A side plate's DXF, in millimetres, made from Onshape's STEP of the plate.

**Status: controlling**, written 2026-12-01. Onshape's translation of a Part Studio part to DXF
failed that day with no reason given, in its notifications panel or over REST; its DXF is made
from a planar face in the GUI. This reads the plate's STEP, as Onshape exports it, and draws the
loops of the plate's inner face, the through profile the CNC cuts, on layer `CUT`. A loop of the
outer face that the inner face lacks is the hand hold's fillet, cut from the outer face only, and
is drawn on layer `FILLET_EDGE`. The plate is drawn as seen from its outer face, so it is cut
with the outer face up.

`inside_corners` reads a DXF's loops back and names every inside corner tighter than the end
mill can cut.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import ezdxf
from ezdxf import units

P = tuple[float, float]
TOL = 1e-3  # mm, for joining two ends
TURN = math.radians(0.5)  # a turn smaller than this is no corner


@dataclass(frozen=True)
class Line:
    a: P
    b: P


@dataclass(frozen=True)
class Arc:
    """From `a` to `b` about `centre`, counter-clockwise when `ccw`; a full circle when the two
    ends are one point."""

    centre: P
    radius: float
    a: P
    b: P
    ccw: bool


Segment = Line | Arc
Loop = list[Segment]


def _sub(p: P, q: P) -> P:
    return (p[0] - q[0], p[1] - q[1])


def _cross(p: P, q: P) -> float:
    return p[0] * q[1] - p[1] * q[0]


def _same(p: P, q: P) -> bool:
    return math.dist(p, q) < TOL


def _unit(p: P) -> P:
    n = math.hypot(*p)
    return (p[0] / n, p[1] / n)


def full(s: Arc) -> bool:
    return _same(s.a, s.b)


def sweep(s: Arc) -> float:
    """The angle an arc turns through, positive."""
    if full(s):
        return 2 * math.pi
    a0 = math.atan2(s.a[1] - s.centre[1], s.a[0] - s.centre[0])
    a1 = math.atan2(s.b[1] - s.centre[1], s.b[0] - s.centre[0])
    d = (a1 - a0) % (2 * math.pi) if s.ccw else (a0 - a1) % (2 * math.pi)
    return d


def start_tangent(s: Segment) -> P:
    if isinstance(s, Line):
        return _unit(_sub(s.b, s.a))
    r = _sub(s.a, s.centre)
    return _unit((-r[1], r[0]) if s.ccw else (r[1], -r[0]))


def end_tangent(s: Segment) -> P:
    if isinstance(s, Line):
        return _unit(_sub(s.b, s.a))
    r = _sub(s.b, s.centre)
    return _unit((-r[1], r[0]) if s.ccw else (r[1], -r[0]))


def reverse(s: Segment) -> Segment:
    if isinstance(s, Line):
        return Line(s.b, s.a)
    return Arc(s.centre, s.radius, s.b, s.a, not s.ccw)


def area(loop: Loop) -> float:
    """The loop's signed area, positive when it runs counter-clockwise."""
    total = 0.0
    for s in loop:
        if isinstance(s, Arc) and full(s):
            return (1 if s.ccw else -1) * math.pi * s.radius**2
        total += _cross(s.a, s.b) / 2
        if isinstance(s, Arc):
            th = sweep(s)
            seg = s.radius**2 / 2 * (th - math.sin(th))
            total += seg if s.ccw else -seg
    return total


def orient(loops: list[Loop]) -> list[Loop]:
    """The loops with the material on each one's left: the largest counter-clockwise, the
    others, the holes in it, clockwise."""
    outer = max(range(len(loops)), key=lambda i: abs(area(loops[i])))
    out = []
    for i, loop in enumerate(loops):
        want_ccw = i == outer
        if (area(loop) > 0) != want_ccw:
            loop = [reverse(s) for s in reversed(loop)]
        out.append(loop)
    return out


def corners(loops: list[Loop]) -> list[tuple[P, float]]:
    """Each inside corner of the plate, with its radius: a sharp turn the cutter cannot follow
    has radius 0 mm, and an arc the cutter runs inside has its own. The loops are oriented
    first, so a right turn is an inside corner, on the outline and on a hole alike."""
    found: list[tuple[P, float]] = []
    for loop in orient(loops):
        for i, s in enumerate(loop):
            if isinstance(s, Arc) and not s.ccw:
                found.append((s.a, s.radius))
            nxt = loop[(i + 1) % len(loop)]
            t0, t1 = end_tangent(s), start_tangent(nxt)
            turn = math.atan2(_cross(t0, t1), t0[0] * t1[0] + t0[1] * t1[1])
            if turn < -TURN:
                found.append((s.b, 0.0))
    return found


def inside_corners(loops: list[Loop], least: float) -> list[tuple[P, float]]:
    """The inside corners tighter than `least`."""
    return [(p, r) for p, r in corners(loops) if r < least - TOL]


def write(path: Path, layers: dict[str, list[Loop]]) -> None:
    doc = ezdxf.new("R2010")
    doc.units = units.MM
    doc.header["$INSUNITS"] = units.MM
    doc.header["$MEASUREMENT"] = 1
    msp = doc.modelspace()
    for layer, loops in layers.items():
        doc.layers.add(layer)
        for loop in loops:
            for s in loop:
                if isinstance(s, Line):
                    msp.add_line(s.a, s.b, dxfattribs={"layer": layer})
                elif full(s):
                    msp.add_circle(s.centre, s.radius, dxfattribs={"layer": layer})
                else:
                    a, b = (s.a, s.b) if s.ccw else (s.b, s.a)
                    msp.add_arc(
                        s.centre,
                        s.radius,
                        math.degrees(math.atan2(a[1] - s.centre[1], a[0] - s.centre[0])),
                        math.degrees(math.atan2(b[1] - s.centre[1], b[0] - s.centre[0])),
                        dxfattribs={"layer": layer},
                    )
    doc.saveas(path)


def read(path: Path, layer: str) -> list[Loop]:
    """A layer's loops, joined end to end from its lines, arcs and circles."""
    doc = ezdxf.readfile(path)
    if doc.header.get("$INSUNITS") != units.MM:
        raise ValueError(f"{path} is not in millimetres")
    segs: list[Segment] = []
    loops: list[Loop] = []
    for e in doc.modelspace().query(f'LINE ARC CIRCLE[layer=="{layer}"]'):
        if e.dxftype() == "LINE":
            segs.append(Line(tuple(e.dxf.start)[:2], tuple(e.dxf.end)[:2]))
        elif e.dxftype() == "CIRCLE":
            c = tuple(e.dxf.center)[:2]
            p = (c[0] + e.dxf.radius, c[1])
            loops.append([Arc(c, e.dxf.radius, p, p, True)])
        else:
            c = tuple(e.dxf.center)[:2]
            ends = [
                (
                    c[0] + e.dxf.radius * math.cos(math.radians(t)),
                    c[1] + e.dxf.radius * math.sin(math.radians(t)),
                )
                for t in (e.dxf.start_angle, e.dxf.end_angle)
            ]
            segs.append(Arc(c, e.dxf.radius, ends[0], ends[1], True))
    while segs:
        loop = [segs.pop()]
        while not _same(loop[-1].b, loop[0].a):
            k = next((i for i, s in enumerate(segs) if _same(s.a, loop[-1].b)), None)
            if k is None:
                k = next((i for i, s in enumerate(segs) if _same(s.b, loop[-1].b)), None)
                if k is None:
                    raise ValueError(f"{path} layer {layer}: an open loop at {loop[-1].b}")
                segs[k] = reverse(segs[k])
            loop.append(segs.pop(k))
        loops.append(loop)
    return loops


def bounds(loops: list[Loop]) -> tuple[float, float, float, float]:
    pts = [p for loop in loops for s in loop for p in (s.a, s.b)]
    pts += [
        (s.centre[0] + dx * s.radius, s.centre[1] + dy * s.radius)
        for loop in loops
        for s in loop
        if isinstance(s, Arc)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        if _on_arc(s, (s.centre[0] + dx * s.radius, s.centre[1] + dy * s.radius))
    ]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _on_arc(s: Arc, p: P) -> bool:
    if full(s):
        return True
    a, b = (s.a, s.b) if s.ccw else (s.b, s.a)
    a0 = math.atan2(a[1] - s.centre[1], a[0] - s.centre[0])
    t = (math.atan2(p[1] - s.centre[1], p[0] - s.centre[0]) - a0) % (2 * math.pi)
    return t <= (math.atan2(b[1] - s.centre[1], b[0] - s.centre[0]) - a0) % (2 * math.pi)


def shift(loops: list[Loop], du: float, dv: float) -> list[Loop]:
    def m(p: P) -> P:
        return (p[0] + du, p[1] + dv)

    return [
        [
            Line(m(s.a), m(s.b))
            if isinstance(s, Line)
            else Arc(m(s.centre), s.radius, m(s.a), m(s.b), s.ccw)
            for s in loop
        ]
        for loop in loops
    ]


def face_loops(step: Path, x: float, u_sign: float) -> list[Loop]:
    """The loops of the plate's planar face at `x`, in (u, v) = (`u_sign` · y, z) millimetres."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_VERTEX, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    reader = STEPControl_Reader()
    if reader.ReadFile(str(step)) != IFSelect_RetDone:
        raise ValueError(f"{step} could not be read")
    reader.TransferRoots()
    shape = reader.OneShape()

    def uv(p: object) -> P:
        return (u_sign * p.Y(), p.Z())  # type: ignore[attr-defined]

    faces = []
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        f = TopoDS.Face(ex.Current())
        vx = TopExp_Explorer(f, TopAbs_VERTEX)
        xs = []
        while vx.More():
            xs.append(BRep_Tool.Pnt_s(TopoDS.Vertex(vx.Current())).X())
            vx.Next()
        if xs and all(abs(v - x) < 0.01 for v in xs):
            faces.append(f)
        ex.Next()
    if len(faces) != 1:
        raise ValueError(f"{len(faces)} faces at x {x} mm in {step}")
    face = faces[0]
    loops: list[Loop] = []
    wx = TopExp_Explorer(face, TopAbs_WIRE)
    while wx.More():
        we = BRepTools_WireExplorer(TopoDS.Wire(wx.Current()), face)
        loop: Loop = []
        while we.More():
            edge = we.Current()
            c = BRepAdaptor_Curve(edge)
            t0, t1 = c.FirstParameter(), c.LastParameter()
            if we.Orientation() == TopAbs_REVERSED:
                t0, t1 = t1, t0
            a, m, b = (uv(c.Value(t)) for t in (t0, (t0 + t1) / 2, t1))
            if c.GetType() == GeomAbs_Line:
                loop.append(Line(a, b))
            elif c.GetType() == GeomAbs_Circle:
                centre = uv(c.Circle().Location())
                if _same(a, b):
                    q = uv(c.Value(t0 + (t1 - t0) / 4))
                    ccw = _cross(_sub(q, centre), _sub(m, centre)) > 0
                else:
                    ccw = _cross(_sub(m, a), _sub(b, m)) > 0
                loop.append(Arc(centre, c.Circle().Radius(), a, b, ccw))
            else:
                raise ValueError(f"an edge of type {c.GetType()} on the face at x {x} mm")
            we.Next()
        for s, n in zip(loop, loop[1:] + loop[:1], strict=True):
            if not _same(s.b, n.a):
                raise ValueError(f"a loop at x {x} mm breaks at {s.b}")
        loops.append(loop)
        wx.Next()
    return loops


def same_loop(a: Loop, b: Loop) -> bool:
    return all(abs(p - q) < 0.01 for p, q in zip(bounds([a]), bounds([b]), strict=True))
