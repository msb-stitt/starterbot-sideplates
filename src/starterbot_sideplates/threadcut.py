"""The OCP half of `threads`: a part's holes read from its faces, and its threads cut away."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepLProp import BRepLProp_SLProps
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepTools import BRepTools
from OCP.collections import List_TopoDS_Shape
from OCP.GeomAbs import GeomAbs_BSplineSurface, GeomAbs_Cylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Face, TopoDS_Shape

from starterbot_sideplates.threads import (
    CUT_OVER_MM,
    FILL_OVER_MM,
    HOLE_MAX_RADIUS_MM,
    MESH_MM,
    Hole,
    axis_key,
    cutter,
    lies_around,
    segments,
)


def _points(face: TopoDS_Face) -> NDArray[np.float64]:
    loc = TopLoc_Location()
    tri = BRep_Tool.Triangulation_s(face, loc)
    if tri is None:
        return np.zeros((0, 3))
    trsf = loc.Transformation()
    pts = (tri.Node(i).Transformed(trsf) for i in range(1, tri.NbNodes() + 1))
    return np.array([[p.X(), p.Y(), p.Z()] for p in pts]).reshape(-1, 3)


def is_hole_wall(face: TopoDS_Face) -> bool:
    """Whether a cylinder face is a hole's wall, its material outside it: the face's normal,
    pointing out of the material, points toward the axis. A shaft's or a screw's is not."""
    surf = BRepAdaptor_Surface(face)
    u = (surf.FirstUParameter() + surf.LastUParameter()) / 2
    v = (surf.FirstVParameter() + surf.LastVParameter()) / 2
    props = BRepLProp_SLProps(surf, u, v, 1, 1e-6)
    if not props.IsNormalDefined():
        return False
    n = props.Normal()
    if face.Orientation() == TopAbs_REVERSED:
        n.Reverse()
    p, ax = props.Value(), surf.Cylinder().Axis()
    o, d = ax.Location(), ax.Direction()
    w = np.array([p.X() - o.X(), p.Y() - o.Y(), p.Z() - o.Z()])
    dd = np.array([d.X(), d.Y(), d.Z()])
    radial = w - (w @ dd) * dd
    return float(radial @ np.array([n.X(), n.Y(), n.Z()])) < 0


def _solids(shape: TopoDS_Shape) -> int:
    n = 0
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    while exp.More():
        n += 1
        exp.Next()
    return n


def holes(shape: TopoDS_Shape) -> list[Hole]:
    """Each hole of a part: its small cylinder hole walls sharing an axis and a run along it,
    with the B-spline faces lying around them."""
    BRepTools.Clean_s(shape)
    BRepMesh_IncrementalMesh(shape, MESH_MM, False, 0.1, True)
    axes: dict[tuple[float, ...], Hole] = {}
    splines: list[NDArray[np.float64]] = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        surf = BRepAdaptor_Surface(face)
        kind = surf.GetType()
        pts = _points(face)
        if (
            len(pts)
            and kind == GeomAbs_Cylinder
            and surf.Cylinder().Radius() <= HOLE_MAX_RADIUS_MM
            and is_hole_wall(face)
        ):
            ax = surf.Cylinder().Axis()
            o, d = ax.Location(), ax.Direction()
            origin, axis = np.array([o.X(), o.Y(), o.Z()]), np.array([d.X(), d.Y(), d.Z()])
            on = axes.setdefault(
                axis_key(origin, axis), Hole(origin - (origin @ axis) * axis, axis)
            )
            on.pieces.append(on.piece(pts, thread=False))
        elif len(pts) and kind == GeomAbs_BSplineSurface:
            splines.append(pts)
        exp.Next()
    for pts in splines:
        for on in axes.values():
            p = on.piece(pts, thread=True)
            rings = [r for r in on.pieces if not r.thread]
            if lies_around(p, rings):
                on.pieces.append(p)
                break
    out = []
    for on in axes.values():
        for run in segments([(p.t0, p.t1) for p in on.pieces]):
            out.append(Hole(on.origin, on.axis, [on.pieces[i] for i in run]))
    return out


def clear_threads(shape: TopoDS_Shape) -> tuple[TopoDS_Shape | None, int]:
    """The part with each thread cut away, and how many; None if the cut is not valid or changes
    how many solids the part has, and the part itself if it has no thread."""
    threaded = [h for h in holes(shape) if h.threaded]
    if not threaded:
        return shape, 0
    tools = List_TopoDS_Shape()
    for h in threaded:
        base, axis, radius, length = cutter(h)
        ax2 = gp_Ax2(gp_Pnt(*map(float, base)), gp_Dir(*map(float, axis)))
        tools.Append(BRepPrimAPI_MakeCylinder(ax2, radius, length).Shape())
    args = List_TopoDS_Shape()
    args.Append(shape)
    cut = BRepAlgoAPI_Cut()
    cut.SetArguments(args)
    cut.SetTools(tools)
    cut.SetRunParallel(False)
    cut.Build()
    if not cut.IsDone():
        return None, len(threaded)
    # Merging the faces a cut leaves is tried on a copy, since it can change the shapes it is
    # given, and dropped where it makes the part invalid, as it does on the gearbox face.
    unify = ShapeUpgrade_UnifySameDomain(BRepBuilderAPI_Copy(cut.Shape()).Shape(), True, True, True)
    unify.Build()
    for result in (unify.Shape(), cut.Shape()):
        if BRepCheck_Analyzer(result).IsValid() and _solids(result) == _solids(shape):
            return result, len(threaded)
    return None, len(threaded)


OUTSIDE_MM3 = 0.01  # more of a fill than this outside the part and its hole breaks through


def _cylinder(
    base: NDArray[np.float64], axis: NDArray[np.float64], r: float, length: float
) -> TopoDS_Shape:
    ax2 = gp_Ax2(gp_Pnt(*map(float, base)), gp_Dir(*map(float, axis)))
    return BRepPrimAPI_MakeCylinder(ax2, r, length).Shape()


def _volume(shape: TopoDS_Shape) -> float:
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return float(props.Mass())


def _boolean(op: type, shape: TopoDS_Shape, tools: list[TopoDS_Shape]) -> TopoDS_Shape | None:
    args, tl = List_TopoDS_Shape(), List_TopoDS_Shape()
    args.Append(shape)
    for t in tools:
        tl.Append(t)
    b = op()
    b.SetArguments(args)
    b.SetTools(tl)
    b.SetRunParallel(False)
    b.Build()
    return b.Shape() if b.IsDone() else None


def fill_and_drill(shape: TopoDS_Shape) -> tuple[TopoDS_Shape | None, int]:
    """The part with each threaded hole filled solid and drilled plain at its thread's major
    diameter, and how many; None if the result is not valid, changes how many solids the part
    has, or reaches outside it, and the part itself if it has no thread.

    The fill is `FILL_OVER_MM` wider than the thread and as long as its rings, so it holds the
    thread; where a wall beside the hole is thinner than that, the fill breaks through it, and
    is refused."""
    threaded = [h for h in holes(shape) if h.threaded]
    if not threaded:
        return shape, 0
    fills, drills, holds = [], [], []
    for h in threaded:
        base, axis, radius, length = cutter(h)
        major = radius - CUT_OVER_MM
        fills.append(
            _cylinder(
                base + CUT_OVER_MM * axis, axis, major + FILL_OVER_MM, length - 2 * CUT_OVER_MM
            )
        )
        drills.append(_cylinder(base, axis, major, length))
        holds.append(_cylinder(base, axis, radius, length))
    for fill, hold in zip(fills, holds, strict=True):
        outside = _boolean(BRepAlgoAPI_Cut, fill, [shape, hold])
        if outside is None or _volume(outside) > OUTSIDE_MM3:
            return None, len(threaded)
    filled = _boolean(BRepAlgoAPI_Fuse, shape, fills)
    out = None if filled is None else _boolean(BRepAlgoAPI_Cut, filled, drills)
    if out is None:
        return None, len(threaded)
    unify = ShapeUpgrade_UnifySameDomain(BRepBuilderAPI_Copy(out).Shape(), True, True, True)
    unify.Build()
    for result in (unify.Shape(), out):
        if BRepCheck_Analyzer(result).IsValid() and _solids(result) == _solids(shape):
            return result, len(threaded)
    return None, len(threaded)
