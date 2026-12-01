"""Write a simplified copy of goBILDA's StarterBot STEP, quicker to open and move in Onshape.

    python -m starterbot_sideplates.simplify SRC.step DST.step REPORT.json

In order:

- each part instance `hardware.dropped` names is removed from the assembly;
- each wheel, `WHEELS`, the mecanum wheels and the hogback wheel, becomes a stack of tubes with
  its mounting holes, as `approx` says;
- each part `ENVELOPED` names, the Gecko wheels, is replaced by its envelope, a plain solid of
  revolution that holds it, as `revolve` says;
- each bearing, `BEARINGS`, becomes one ring, the envelope of its races;
- each motor, `MOTORS`, becomes its gearbox face, its output shaft and one cylinder;
- each part `ROUGH` names becomes a rough stand-in with plain holes: one `LAYERED` names,
  `1805-0043-0001`, a stack of layers of its own outline, as `layered_block` says; the motors'
  gearbox face a rough block, the parts around it cut away, as `approx` says;
- each wheel's stand-in has the parts it is mounted on, and any other it reaches, cut from it;
- inside each purchased assembly, `PURCHASED`, a component `hidden` finds hidden from outside
  that assembly is removed, if it is hidden at every place the robot holds it;
- each part's threads are cut to plain holes at their major diameter, as `threads` and
  `threadcut` say, so every hole keeps its place. Each part is cut in its own process, run as
  `--one IN.brep OUT.brep`, given `PART_SECONDS`. Where a part's cut is refused, each tapped
  hole is filled and drilled plain instead, as `threadcut.fill_and_drill` says; a part where
  neither is valid, or which runs out of time, keeps its threads and is named in the report. A
  part `FILL_THREADS` names, the motors' output shaft, is filled and drilled without a cut.

Each stand-in is checked for overlap with the parts around it, and the report names any.

An assembly a step leaves empty is removed, and so is a part a step leaves unreferenced, so the
writer writes neither as a part of its own.
The assembly's structure, names and colours are kept. The report gives the solid and face counts
before and after, and what each step changed.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_Copy,
    BRepBuilderAPI_MakeEdge,
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_MakeWire,
    BRepBuilderAPI_Transform,
)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakePrism,
    BRepPrimAPI_MakeRevol,
)
from OCP.BRepTools import BRepTools
from OCP.collections import List_TopoDS_Shape, Sequence_TDF_Label
from OCP.GeomAbs import GeomAbs_BSplineSurface, GeomAbs_Plane
from OCP.gp import gp_Ax1, gp_Ax2, gp_Circ, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.Standard import Standard_Failure
from OCP.STEPCAFControl import STEPCAFControl_Reader, STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Controller
from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label, TDF_Tool
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID, TopAbs_WIRE
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound, TopoDS_Face, TopoDS_Shape
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool

from starterbot_sideplates.approx import (
    CELL_MM,
    MARGIN_MM,
    MOUNT_MIN_DIA_MM,
    QUANTUM_MM,
    heightfield,
    levels,
    mounting,
    off_grid_radius,
    one_per_axis,
    rects,
    roundish,
    section_heights,
    stepped_ring,
    steps,
)
from starterbot_sideplates.hardware import dropped, part_number
from starterbot_sideplates.hidden import Mesh, removable, sample, visible
from starterbot_sideplates.revolve import BINS, odd_axis, profile
from starterbot_sideplates.step import _triangulate
from starterbot_sideplates.threadcut import clear_threads, fill_and_drill, holes
from starterbot_sideplates.threads import cutter

log = logging.getLogger(__name__)

PART_SECONDS = 240
ENVELOPED = ("RollerTire", "3613-4008-0048", "3613-0014-0072")
BEARINGS = ("1611-0514",)
PURCHASED = ("5203-", "2000-0025-", "3625-")
MOTORS = ("5203-",)
MOTOR_KEPT = ("5103 Gearbox Face", "5103 Gearbox Shaft")
WHEELS = ("3625-", "3626-0014-0096")  # the mecanum wheels and the hogback wheel
WHEEL_HUBS = ("Core",)  # the part a wheel assembly's axis and mounting holes are read from
WHEEL_BINS = 16
# Each tapped hole filled and drilled plain rather than cut: cut, it failed Onshape's import, though
# OCP found it valid.
FILL_THREADS = ("5103 Gearbox Shaft",)
# Each, its threads cut, failed Onshape's import, though OCP found it valid.
ROUGH = ("1805-0043-0001", "5103 Gearbox Face")
LAYERED = ("1805-0043-0001",)  # a plate of a few levels, made from its own outlines
APPROX_MESH_MM = 0.2
APPROX_MESH_RAD = 0.3
APPROX_SPACING_MM = 0.3
INTERFERE_MM3 = 1.0


def _key(label: TDF_Label) -> str:
    """The label's entry, such as `0:1:1:5:3`, unique in its document; its tag is unique only
    among its siblings."""
    entry = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, entry)
    return str(entry.ToCString())


def write_step(doc: TDocStd_Document, dst: Path) -> None:
    """Write `doc` to `dst` without a 2D curve on each edge's surface, which the writer adds by
    default and which more than doubles the file."""
    STEPControl_Controller.Init_s()
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 0)
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    writer.SetColorMode(True)
    writer.Transfer(doc, STEPControl_AsIs)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if writer.Write(str(dst)) != IFSelect_RetDone:
        raise OSError(f"could not write STEP file {dst}")


def _name(label: TDF_Label) -> str:
    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        return str(attr.Get().ToExtString())
    return "?"


def _count(shape: TopoDS_Shape, kind: Any) -> int:
    n = 0
    exp = TopExp_Explorer(shape, kind)
    while exp.More():
        n += 1
        exp.Next()
    return n


PROFILE_MESH_MM = 0.05  # the fine mesh an envelope's profile is read from
PROFILE_MESH_RAD = 0.1
PROFILE_SPACING_MM = (
    0.5  # points sampled across its triangles, so a long face is read along its length
)


def envelope(shape: TopoDS_Shape) -> TopoDS_Shape | None:
    """A plain solid of revolution holding `shape`, about its axis of symmetry; `revolve` says how.
    None if the solid made is not valid."""
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    pp = props.PrincipalProperties()
    axes = (pp.FirstAxisOfInertia(), pp.SecondAxisOfInertia(), pp.ThirdAxisOfInertia())
    a = axes[odd_axis(pp.Moments())]
    c = props.CentreOfMass()
    origin, axis = np.array([c.X(), c.Y(), c.Z()]), np.array([a.X(), a.Y(), a.Z()])
    axis /= np.linalg.norm(axis)
    BRepTools.Clean_s(shape)
    verts, tris = _triangulate(shape, PROFILE_MESH_MM, PROFILE_MESH_RAD)
    BRepTools.Clean_s(shape)
    prof = profile(sample(verts, tris, PROFILE_SPACING_MM), origin, axis, BINS)
    side = np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0])
    side /= np.linalg.norm(side)
    ring = [(t, r) for t, _, r in prof] + [(t, r) for t, r, _ in reversed(prof)]
    pts: list[tuple[float, float]] = []
    for q in ring:
        if not pts or np.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) > 1e-6:
            pts.append(q)
    poly = BRepBuilderAPI_MakePolygon()
    for t, r in pts:
        x, y, z = origin + t * axis + r * side
        poly.Add(gp_Pnt(float(x), float(y), float(z)))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire()).Face()
    ax1 = gp_Ax1(gp_Pnt(*map(float, origin)), gp_Dir(*map(float, axis)))
    solid = BRepPrimAPI_MakeRevol(face, ax1).Shape()
    unify = ShapeUpgrade_UnifySameDomain(solid, True, True, True)
    unify.Build()
    result = unify.Shape()
    return result if BRepCheck_Analyzer(result).IsValid() else None


def _components(label: TDF_Label) -> list[tuple[TDF_Label, TDF_Label]]:
    comps = Sequence_TDF_Label()
    XCAFDoc_ShapeTool.GetComponents_s(label, comps)
    out = []
    for i in range(1, comps.Length() + 1):
        comp = comps.Value(i)
        ref = TDF_Label()
        XCAFDoc_ShapeTool.GetReferredShape_s(comp, ref)
        out.append((comp, ref))
    return out


def _instances(label: TDF_Label) -> int:
    """How many solids the assembly at `label` places."""
    if XCAFDoc_ShapeTool.IsAssembly_s(label):
        return sum(_instances(ref) for _, ref in _components(label))
    return _count(XCAFDoc_ShapeTool.GetShape_s(label), TopAbs_SOLID)


def _instance_faces(label: TDF_Label) -> int:
    if XCAFDoc_ShapeTool.IsAssembly_s(label):
        return sum(_instance_faces(ref) for _, ref in _components(label))
    return _count(XCAFDoc_ShapeTool.GetShape_s(label), TopAbs_FACE)


def _leaves(
    label: TDF_Label, loc: TopLoc_Location, chain: list[TDF_Label]
) -> Iterator[tuple[list[TDF_Label], TopLoc_Location, TDF_Label]]:
    """Each leaf below `label`: its component chain, placed location and prototype label."""
    for comp, ref in _components(label):
        here = loc.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(comp))
        if XCAFDoc_ShapeTool.IsAssembly_s(ref):
            yield from _leaves(ref, here, [*chain, comp])
        else:
            yield [*chain, comp], here, ref


def _names(comp: TDF_Label, ref: TDF_Label) -> tuple[str, str]:
    return _name(comp), _name(ref)


def _matches(comp: TDF_Label, ref: TDF_Label, prefixes: tuple[str, ...]) -> bool:
    return any(n.startswith(prefixes) for n in _names(comp, ref))


def _drop_hardware(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> Counter[str]:
    removed: Counter[str] = Counter()

    def prune(label: TDF_Label) -> None:
        for comp, ref in _components(label):
            if dropped(_name(comp)) or dropped(_name(ref)):
                removed[part_number(_name(comp)) or part_number(_name(ref)) or "?"] += 1
                tool.RemoveComponent(comp)
            elif XCAFDoc_ShapeTool.IsAssembly_s(ref):
                prune(ref)

    for r in roots:
        prune(r)
    return removed


def _envelop_parts(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> dict[str, list[int]]:
    """Replace each `ENVELOPED` prototype by its envelope; its faces before and after, by name."""
    done: dict[str, TDF_Label] = {}
    for r in roots:
        for chain, _, ref in _leaves(r, TopLoc_Location(), []):
            if _key(ref) not in done and any(
                k in n for n in _names(chain[-1], ref) for k in ENVELOPED
            ):
                done[_key(ref)] = ref
    out: dict[str, list[int]] = {}
    for ref in done.values():
        shape = XCAFDoc_ShapeTool.GetShape_s(ref)
        env = envelope(shape)
        if env is None:
            log.error("no valid envelope for %s; kept as it is", _name(ref))
            continue
        key = f"{_name(ref)} {_key(ref)}"
        out[key] = [_count(shape, TopAbs_FACE), _count(env, TopAbs_FACE)]
        tool.SetShape(ref, env)
        log.info("enveloped %s: faces %s", _name(ref), out[key])
    return out


def _bearings_to_rings(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> dict[str, int]:
    """Replace each bearing assembly's races by one ring, the envelope of them all."""
    found: dict[str, TDF_Label] = {}

    def look(label: TDF_Label) -> None:
        for comp, ref in _components(label):
            if XCAFDoc_ShapeTool.IsAssembly_s(ref):
                if _matches(comp, ref, BEARINGS):
                    found.setdefault(_key(ref), ref)
                else:
                    look(ref)

    for r in roots:
        look(r)
    out = []
    for asm in found.values():
        compound = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(compound)
        comps: dict[str, TDF_Label] = {}
        for chain, loc, ref in _leaves(asm, TopLoc_Location(), []):
            builder.Add(compound, XCAFDoc_ShapeTool.GetShape_s(ref).Moved(loc))
            comps[_key(chain[0])] = chain[0]
        ring = envelope(compound)
        if ring is None:
            log.error("no valid ring for %s; kept as it is", _name(asm))
            continue
        for comp in comps.values():
            tool.RemoveComponent(comp)
        part = tool.AddShape(ring, False)
        TDataStd_Name.Set_s(part, TCollection_ExtendedString(f"{_name(asm)} ring"))
        comp = tool.AddComponent(asm, part, TopLoc_Location())
        TDataStd_Name.Set_s(comp, TCollection_ExtendedString(f"{_name(asm)} ring:1"))
        out.append(_name(asm))
        log.info("%s is one ring", _name(asm))
    return dict(sorted(Counter(out).items()))


def _motors_to_cylinders(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> dict[str, list[float]]:
    """Rebuild each motor as its gearbox face and output shaft, `MOTOR_KEPT`, as they are, and one
    cylinder on the shaft's axis, from the face's back to the motor's far end, as wide as
    the widest point of the parts behind the face; each motor's cylinder diameter and length, mm.

    The three are new parts in the motor's assembly, and its old components are removed. Putting
    a cut face and a cut shaft back into the gearbox's own parts, with the cylinder beside them,
    made the STEP writer fail with `NCollection_Sequence::ChangeValue`; each alone did not."""
    found: dict[str, TDF_Label] = {}

    def look(label: TDF_Label) -> None:
        for comp, ref in _components(label):
            if XCAFDoc_ShapeTool.IsAssembly_s(ref):
                if _matches(comp, ref, MOTORS):
                    found.setdefault(_key(ref), ref)
                else:
                    look(ref)

    for r in roots:
        look(r)
    out: dict[str, list[float]] = {}
    plans: list[tuple[TDF_Label, TopoDS_Shape, list[tuple[TDF_Label, TopLoc_Location]]]] = []
    for key, asm in found.items():
        leaves = list(_leaves(asm, TopLoc_Location(), []))
        kept = [lf for lf in leaves if any(k in _name(lf[0][-1]) for k in MOTOR_KEPT)]
        face = [lf for lf in kept if MOTOR_KEPT[0] in _name(lf[0][-1])]
        shaft = [lf for lf in kept if MOTOR_KEPT[1] in _name(lf[0][-1])]
        if len(face) != 1 or len(shaft) != 1:
            log.error("%s: no single gearbox face and shaft; kept as it is", _name(asm))
            continue
        placed = {id(lf): XCAFDoc_ShapeTool.GetShape_s(lf[2]).Moved(lf[1]) for lf in leaves}
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(placed[id(shaft[0])], props)
        pp = props.PrincipalProperties()
        axes = (pp.FirstAxisOfInertia(), pp.SecondAxisOfInertia(), pp.ThirdAxisOfInertia())
        a = axes[odd_axis(pp.Moments())]
        c = props.CentreOfMass()
        origin, axis = np.array([c.X(), c.Y(), c.Z()]), np.array([a.X(), a.Y(), a.Z()])
        face_pts = _triangulate(placed[id(face[0])])[0]
        rest = [lf for lf in leaves if lf not in kept]
        rest_pts = np.concatenate([_triangulate(placed[id(lf)])[0] for lf in rest])
        if (rest_pts.mean(0) - face_pts.mean(0)) @ axis < 0:
            axis = -axis
        t_rest = (rest_pts - origin) @ axis
        rho = np.linalg.norm((rest_pts - origin) - t_rest[:, None] * axis, axis=1)
        t0 = float(((face_pts - origin) @ axis).max())
        t1, radius = float(t_rest.max()), float(rho.max())
        base = origin + t0 * axis
        body = BRepPrimAPI_MakeCylinder(
            gp_Ax2(gp_Pnt(*map(float, base)), gp_Dir(*map(float, axis))), radius, t1 - t0
        ).Shape()
        plans.append((asm, body, [(lf[2], lf[1]) for lf in (face[0], shaft[0])]))
        out[f"{_name(asm)} {key}"] = [round(2 * radius, 2), round(t1 - t0, 2)]
        log.info("%s: a cylinder %s mm across and long", _name(asm), out[f"{_name(asm)} {key}"])
    # Each motor is measured before any is changed, since motors may share sub-assemblies.
    made: dict[str, TDF_Label] = {}

    def remade(ref: TDF_Label) -> TDF_Label:
        if _key(ref) not in made:
            shape = XCAFDoc_ShapeTool.GetShape_s(ref)
            if any(k in _name(ref) for k in FILL_THREADS):
                drilled, n = fill_and_drill(shape)
                if drilled is None:
                    log.warning("%s: its %d tapped holes could not be filled", _name(ref), n)
                else:
                    shape = drilled
                    log.info("%s: %d tapped holes filled and drilled plain", _name(ref), n)
            part = tool.AddShape(shape, False)
            TDataStd_Name.Set_s(part, TCollection_ExtendedString(_name(ref)))
            made[_key(ref)] = part
        return made[_key(ref)]

    for asm, body, keep in plans:
        old = [comp for comp, _ in _components(asm)]
        for ref, loc in keep:
            part = remade(ref)
            comp = tool.AddComponent(asm, part, loc)
            TDataStd_Name.Set_s(comp, TCollection_ExtendedString(f"{_name(ref)}:1"))
        part = tool.AddShape(body, False)
        TDataStd_Name.Set_s(part, TCollection_ExtendedString(f"{_name(asm)} body"))
        comp = tool.AddComponent(asm, part, TopLoc_Location())
        TDataStd_Name.Set_s(comp, TCollection_ExtendedString(f"{_name(asm)} body:1"))
        for c in old:
            tool.RemoveComponent(c)
    return out


def _axis_of(shape: TopoDS_Shape) -> tuple[np.ndarray, np.ndarray]:
    """A point and unit direction of `shape`'s axis of symmetry, through its centre of mass."""
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    pp = props.PrincipalProperties()
    axes = (pp.FirstAxisOfInertia(), pp.SecondAxisOfInertia(), pp.ThirdAxisOfInertia())
    a = axes[odd_axis(pp.Moments())]
    c = props.CentreOfMass()
    axis = np.array([a.X(), a.Y(), a.Z()])
    return np.array([c.X(), c.Y(), c.Z()]), axis / np.linalg.norm(axis)


def _points(shape: TopoDS_Shape) -> np.ndarray:
    verts, tris = _triangulate(shape, APPROX_MESH_MM, APPROX_MESH_RAD)
    return sample(verts, tris, APPROX_SPACING_MM)


def _cylinder(base: np.ndarray, axis: np.ndarray, radius: float, length: float) -> TopoDS_Shape:
    return BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(*map(float, base)), gp_Dir(*map(float, axis))), radius, length
    ).Shape()


def _boolean(op: Any, shape: TopoDS_Shape, tools: list[TopoDS_Shape]) -> TopoDS_Shape | None:
    """`shape` fused with or cut by `tools`, its faces merged where that leaves it valid; None if
    the result is not valid."""
    if not tools:
        return shape
    args, tls = List_TopoDS_Shape(), List_TopoDS_Shape()
    args.Append(shape)
    for t in tools:
        tls.Append(t)
    b = op()
    b.SetArguments(args)
    b.SetTools(tls)
    b.SetRunParallel(False)
    b.Build()
    if not b.IsDone():
        return None
    tried = [b.Shape()]
    unify = ShapeUpgrade_UnifySameDomain(BRepBuilderAPI_Copy(b.Shape()).Shape(), True, True, True)
    try:
        unify.Build()
        tried.insert(0, unify.Shape())
    except Standard_Failure as e:
        log.warning("its faces could not be merged, so are kept as the cut left them: %s", e)
    for result in tried:
        if BRepCheck_Analyzer(result).IsValid() and _count(result, TopAbs_SOLID):
            return result
    return None


def _revolved(
    ring: list[tuple[float, float]], origin: np.ndarray, axis: np.ndarray
) -> TopoDS_Shape:
    side = np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0])
    side /= np.linalg.norm(side)
    poly = BRepBuilderAPI_MakePolygon()
    for t, r in ring:
        x, y, z = origin + t * axis + r * side
        poly.Add(gp_Pnt(float(x), float(y), float(z)))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire()).Face()
    ax1 = gp_Ax1(gp_Pnt(*map(float, origin)), gp_Dir(*map(float, axis)))
    return BRepPrimAPI_MakeRevol(face, ax1).Shape()


def _plain_holes(shape: TopoDS_Shape) -> list[tuple[np.ndarray, np.ndarray, float, float]]:
    """Each hole of `shape` at least `MOUNT_MIN_DIA_MM` across, as its plain cutter: its base,
    axis, radius at the thread's major diameter, and length."""
    out = []
    for h in holes(shape):
        if not [p for p in h.pieces if not p.thread]:
            continue
        base, axis, r, length = cutter(h)
        if 2 * r >= MOUNT_MIN_DIA_MM:
            out.append((base, axis, r, length))
    return out


def stepped_wheel(parts: list[TopoDS_Shape], hub: TopoDS_Shape) -> TopoDS_Shape | None:
    """A wheel as a stack of tubes holding `parts` about `hub`'s axis, with `hub`'s mounting
    holes, as `approx` says, cut through it; None if it is not valid."""
    origin, axis = _axis_of(hub)
    tubes = steps(np.concatenate([_points(p) for p in parts]), origin, axis, WHEEL_BINS)
    solid = _revolved(stepped_ring(tubes), origin, axis)
    t0, length = tubes[0][0] - 1.0, tubes[-1][1] - tubes[0][0] + 2.0
    found = [(b, a, r) for b, a, r, _ in _plain_holes(hub)]
    cuts = [
        _cylinder(foot + t0 * axis, axis, r, length) for foot, r in mounting(found, origin, axis)
    ]
    return _boolean(BRepAlgoAPI_Cut, solid, cuts)


def _thinnest(shape: TopoDS_Shape) -> int:
    """The axis along which `shape`'s box is thinnest, which `_columns` run along."""
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    return int(np.argmin(np.array(box.CornerMax().Coord()) - np.array(box.CornerMin().Coord())))


def _columns(shape: TopoDS_Shape) -> TopoDS_Shape | None:
    """`shape` as `approx`'s columns along its thinnest direction, fused; it holds `shape`."""
    k = _thinnest(shape)
    perm = [i for i in range(3) if i != k] + [k]
    boxes = []
    for i0, i1, j0, j1, zlo, zhi in rects(heightfield(_points(shape)[:, perm])):
        a, b = np.zeros(3), np.zeros(3)
        a[perm], b[perm] = [i0 * CELL_MM, j0 * CELL_MM, zlo], [i1 * CELL_MM, j1 * CELL_MM, zhi]
        boxes.append(BRepPrimAPI_MakeBox(gp_Pnt(*map(float, a)), gp_Pnt(*map(float, b))).Shape())
    return _boolean(BRepAlgoAPI_Fuse, boxes[0], boxes[1:])


def rough_block(shape: TopoDS_Shape, around: list[TopoDS_Shape]) -> TopoDS_Shape | None:
    """`shape` as `_columns`, its holes cut plain through them, one cutter an axis as
    `one_per_axis` joins them, and each part `around` it cut away; where a part's own cut fails,
    its `_columns`, which hold it, are cut instead. None if it is not valid."""
    block = _columns(shape)
    if block is None:
        return None
    grid = np.full(3, CELL_MM)
    grid[_thinnest(shape)] = QUANTUM_MM
    cuts = [
        _cylinder(base, axis, off_grid_radius(base, axis, r, grid), length)
        for base, axis, r, length in one_per_axis(_plain_holes(shape), CELL_MM)
    ]
    block = _boolean(BRepAlgoAPI_Cut, block, cuts)
    return None if block is None else clear_of(block, around)


def clear_of(shape: TopoDS_Shape, around: list[TopoDS_Shape]) -> TopoDS_Shape | None:
    """`shape` with each part `around` it cut away; where a part's own cut fails, its `_columns`,
    which hold it, are cut instead. None if it is not valid."""
    out: TopoDS_Shape | None = shape
    for other in around:
        if out is None:
            return None
        cut = _boolean(BRepAlgoAPI_Cut, out, [other])
        if cut is None:
            hull = _columns(other)
            cut = None if hull is None else _boolean(BRepAlgoAPI_Cut, out, [hull])
            log.warning("a neighbour's own cut failed; its columns were cut instead")
        out = cut
    return out


def _placed(roots: list[TDF_Label]) -> list[tuple[list[TDF_Label], TopLoc_Location, TDF_Label]]:
    return [leaf for r in roots for leaf in _leaves(r, TopLoc_Location(), [])]


def _box(shape: TopoDS_Shape, gap: float = 0.0) -> Bnd_Box:
    b = Bnd_Box()
    BRepBndLib.Add_s(shape, b)
    b.Enlarge(gap)
    return b


def _wheels_to_cylinders(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> dict[str, list[int]]:
    """Replace each wheel, `WHEELS`, by `stepped_wheel`: an assembly's parts by one new part, a
    part's shape in place. Each wheel's faces before and after, by name and entry."""
    found: dict[str, TDF_Label] = {}

    def look(label: TDF_Label) -> None:
        for comp, ref in _components(label):
            if _matches(comp, ref, WHEELS):
                found.setdefault(_key(ref), ref)
            elif XCAFDoc_ShapeTool.IsAssembly_s(ref):
                look(ref)

    for r in roots:
        look(r)
    out: dict[str, list[int]] = {}
    for key, ref in found.items():
        name = f"{_name(ref)} {key}"
        if XCAFDoc_ShapeTool.IsAssembly_s(ref):
            leaves = list(_leaves(ref, TopLoc_Location(), []))
            parts = [XCAFDoc_ShapeTool.GetShape_s(lf[2]).Moved(lf[1]) for lf in leaves]
            hubs = [
                p
                for p, lf in zip(parts, leaves, strict=True)
                if any(n.split(":")[0] in WHEEL_HUBS for n in _names(lf[0][-1], lf[2]))
            ]
            if len(hubs) != 1:
                log.error("%s: no single hub; kept as it is", name)
                continue
            before = sum(_count(p, TopAbs_FACE) for p in parts)
            wheel = stepped_wheel(parts, hubs[0])
        else:
            shape = XCAFDoc_ShapeTool.GetShape_s(ref)
            before = _count(shape, TopAbs_FACE)
            wheel = stepped_wheel([shape], shape)
        if wheel is None:
            log.error("%s: no valid stand-in; kept as it is", name)
            continue
        if XCAFDoc_ShapeTool.IsAssembly_s(ref):
            old = [comp for comp, _ in _components(ref)]
            part = tool.AddShape(wheel, False)
            TDataStd_Name.Set_s(part, TCollection_ExtendedString(f"{_name(ref)} wheel"))
            comp = tool.AddComponent(ref, part, TopLoc_Location())
            TDataStd_Name.Set_s(comp, TCollection_ExtendedString(f"{_name(ref)} wheel:1"))
            for c in old:
                tool.RemoveComponent(c)
        else:
            tool.SetShape(ref, wheel)
        out[name] = [before, _count(wheel, TopAbs_FACE)]
        log.info("%s: a stack of tubes, faces %s", name, out[name])
    return out


def _wire_points(wire: TopoDS_Shape) -> np.ndarray:
    """Points along each edge of `wire`."""
    pts = []
    exp = TopExp_Explorer(wire, TopAbs_EDGE)
    while exp.More():
        c = BRepAdaptor_Curve(TopoDS.Edge(exp.Current()))
        pts += [c.Value(u).Coord() for u in np.linspace(c.FirstParameter(), c.LastParameter(), 24)]
        exp.Next()
    return np.array(pts)


def _outline(face: TopoDS_Face, k: int, h: float) -> TopoDS_Face | None:
    """`face`, a section across axis `k` at `h`, with each inner outline `roundish` finds made a
    circle at its widest; None if no such face is valid."""
    across = [m for m in range(3) if m != k]
    outer = BRepTools.OuterWire_s(face)
    holes: list[tuple[np.ndarray, float]] = []
    kept = []
    exp = TopExp_Explorer(face, TopAbs_WIRE)
    while exp.More():
        wire = TopoDS.Wire(exp.Current())
        if not wire.IsSame(outer):
            hole = roundish(_wire_points(wire)[:, across])
            if hole is not None:
                holes.append(hole)
            else:
                kept.append(wire)
        exp.Next()
    # A circle wound the wrong way round makes the face invalid, so each way is tried.
    for sign in (-1.0, 1.0):
        make = BRepBuilderAPI_MakeFace(outer, True)
        for wire in kept:
            make.Add(wire)
        for c, r in holes:
            centre, normal = np.zeros(3), np.zeros(3)
            centre[across], centre[k], normal[k] = c, h, sign
            circle = gp_Circ(gp_Ax2(gp_Pnt(*centre), gp_Dir(*normal)), r + MARGIN_MM)
            make.Add(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge()).Wire())
        if BRepCheck_Analyzer(make.Face()).IsValid():
            return make.Face()
    return None


def layered_block(shape: TopoDS_Shape) -> TopoDS_Shape | None:
    """`shape` as layers across its thinnest direction, each from one of its flat faces' heights
    to the next, as `levels` gives them, and each the part's own outline at `section_height`, its
    round holes made plain; the cross holes are then cut plain. None if it is not valid."""
    k = _thinnest(shape)
    normal = np.zeros(3)
    normal[k] = 1.0
    heights = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        surf = BRepAdaptor_Surface(TopoDS.Face(exp.Current()))
        if surf.GetType() == GeomAbs_Plane:
            n = np.array(surf.Plane().Axis().Direction().Coord())
            if abs(abs(n[k]) - 1.0) < 1e-6:
                heights.append(surf.Plane().Location().Coord()[k])
        exp.Next()
    cross = [c for c in one_per_axis(_plain_holes(shape), MARGIN_MM) if abs(c[1][k]) < 0.5]
    skips = [(c[0][k] - c[2] - MARGIN_MM, c[0][k] + c[2] + MARGIN_MM) for c in cross]
    prisms = []
    bounds = levels(heights)
    for z0, z1 in zip(bounds, bounds[1:], strict=False):
        faces: list[TopoDS_Face | None] = []
        for h in section_heights(z0, z1, skips):
            plane = BRepBuilderAPI_MakeFace(
                gp_Pln(gp_Pnt(*(h * normal)), gp_Dir(*normal)), -1e3, 1e3, -1e3, 1e3
            ).Face()
            exp = TopExp_Explorer(BRepAlgoAPI_Common(plane, shape).Shape(), TopAbs_FACE)
            faces = []
            while exp.More():
                faces.append(_outline(TopoDS.Face(exp.Current()), k, h))
                exp.Next()
            if faces and all(f is not None for f in faces):
                break
        else:
            log.warning("no outline of the layer from %.2f mm to %.2f mm", z0, z1)
            return None
        for face in faces:
            move = gp_Trsf()
            move.SetTranslation(gp_Vec(*((z0 - h) * normal)))
            moved = BRepBuilderAPI_Transform(face, move, True).Shape()
            prisms.append(BRepPrimAPI_MakePrism(moved, gp_Vec(*((z1 - z0) * normal))).Shape())
    if not prisms:
        return None
    block = _boolean(BRepAlgoAPI_Fuse, prisms[0], prisms[1:])
    if block is None or not cross:
        return block
    return _boolean(BRepAlgoAPI_Cut, block, [_cylinder(*c) for c in cross])


def _around(
    placed: list[tuple[list[TDF_Label], TopLoc_Location, TDF_Label]], key: str, shape: TopoDS_Shape
) -> list[TopoDS_Shape]:
    """The parts whose boxes come within 1 mm of the part `key`, `shape`, at each place it is held,
    each moved into that part's own frame."""
    others = [XCAFDoc_ShapeTool.GetShape_s(r).Moved(loc) for _, loc, r in placed if _key(r) != key]
    around = []
    for _, loc, r in placed:
        if _key(r) != key:
            continue
        here = _box(shape.Moved(loc), 1.0)
        back = loc.Inverted()
        around += [s.Moved(back) for s in others if not here.IsOut(_box(s))]
    return around


def _clear_wheels(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> dict[str, list[int]]:
    """Cut the parts each wheel's stand-in is mounted on, and any other it reaches, from it, as
    `clear_of` does, so its mounting faces take their shape. Each wheel's faces before and after,
    by name and entry."""
    placed = _placed(roots)
    targets: dict[str, TDF_Label] = {}
    for chain, _, ref in placed:
        if any(k in n for n in _names(chain[-1], ref) for k in (" wheel", WHEELS[1])):
            targets.setdefault(_key(ref), ref)
    out: dict[str, list[int]] = {}
    for key, ref in targets.items():
        shape = XCAFDoc_ShapeTool.GetShape_s(ref)
        cleared = clear_of(shape, _around(placed, key, shape))
        name = f"{_name(ref)} {key}"
        if cleared is None:
            log.error("%s: could not be cut clear of its mounts; kept uncut", name)
            continue
        tool.SetShape(ref, cleared)
        out[name] = [_count(shape, TopAbs_FACE), _count(cleared, TopAbs_FACE)]
        log.info("%s: cut clear of its mounts, faces %s", name, out[name])
    return out


def _rough_parts(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> dict[str, list[int]]:
    """Replace each part `ROUGH` names by `rough_block`, the parts around it at each place it is
    held cut from it. Each part's faces before and after, by name and entry."""
    placed = _placed(roots)
    targets: dict[str, TDF_Label] = {}
    for chain, _, ref in placed:
        if any(k in n for n in _names(chain[-1], ref) for k in ROUGH):
            targets.setdefault(_key(ref), ref)
    out: dict[str, list[int]] = {}
    for key, ref in targets.items():
        shape = XCAFDoc_ShapeTool.GetShape_s(ref)
        around = _around(placed, key, shape)
        layered = any(k in n for n in _names(ref, ref) for k in LAYERED)
        block = layered_block(shape) if layered else rough_block(shape, around)
        name = f"{_name(ref)} {key}"
        if block is None:
            log.error("%s: no valid stand-in; kept as it is", name)
            continue
        tool.SetShape(ref, block)
        out[name] = [_count(shape, TopAbs_FACE), _count(block, TopAbs_FACE)]
        log.info("%s: a rough block clear of %d parts, faces %s", name, len(around), out[name])
    return out


def _interference(roots: list[TDF_Label], names: tuple[str, ...]) -> dict[str, float]:
    """Each place a part named with one of `names` overlaps another part by more than
    `INTERFERE_MM3`: the pair, and the volume they share, mm³."""
    placed = [
        (chain, XCAFDoc_ShapeTool.GetShape_s(ref).Moved(loc), ref)
        for chain, loc, ref in _placed(roots)
    ]
    boxes = [_box(s) for _, s, _ in placed]
    out: dict[str, float] = {}
    for i, (chain, s, ref) in enumerate(placed):
        if not any(k in n for n in _names(chain[-1], ref) for k in names):
            continue
        for j, (chain2, s2, _) in enumerate(placed):
            if j == i or boxes[i].IsOut(boxes[j]):
                continue
            common = BRepAlgoAPI_Common(s, s2)
            if not common.IsDone():
                out[f"{_name(chain[-1])} / {_name(chain2[-1])}"] = -1.0
                continue
            props = GProp_GProps()
            BRepGProp.VolumeProperties_s(common.Shape(), props)
            if props.Mass() > INTERFERE_MM3:
                out[f"{_name(chain[-1])} / {_name(chain2[-1])}"] = round(props.Mass(), 1)
    return out


def _remove_hidden(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> Counter[str]:
    """Remove each component of a `PURCHASED` assembly hidden at every place it is held."""
    occurrences: Counter[str] = Counter()
    reach: Counter[str] = Counter()
    assemblies: dict[str, TDF_Label] = {}

    def count(label: TDF_Label) -> None:
        for comp, ref in _components(label):
            occurrences[_key(comp)] += 1
            if XCAFDoc_ShapeTool.IsAssembly_s(ref):
                if _matches(comp, ref, PURCHASED):
                    reach[_key(ref)] += 1
                    assemblies.setdefault(_key(ref), ref)
                count(ref)

    for r in roots:
        count(r)
    hidden: dict[str, Counter[str]] = {}
    comps: dict[str, TDF_Label] = {}
    for tag, asm in assemblies.items():
        leaves = list(_leaves(asm, TopLoc_Location(), []))
        meshes: list[Mesh] = [
            _triangulate(XCAFDoc_ShapeTool.GetShape_s(ref).Moved(loc)) for _, loc, ref in leaves
        ]
        seen = visible(meshes)
        h: Counter[str] = Counter()
        for i, (chain, _, _) in enumerate(leaves):
            if i not in seen:
                h[_key(chain[-1])] += 1
                comps[_key(chain[-1])] = chain[-1]
        hidden[tag] = h
        log.info("%s: %d of %d solids hidden", _name(asm), sum(h.values()), len(leaves))
    out: Counter[str] = Counter()
    for c in removable(occurrences, hidden, reach):
        out[_name(comps[c]).split(":")[0]] += occurrences[c]
        tool.RemoveComponent(comps[c])
    return out


def _remove_empty(tool: XCAFDoc_ShapeTool, roots: list[TDF_Label]) -> list[str]:
    """Remove each component whose assembly an earlier step left with no components, deepest
    first, so an emptied assembly is not written as an empty part; their names."""
    out: list[str] = []

    def empty(label: TDF_Label) -> bool:
        for comp, ref in _components(label):
            if XCAFDoc_ShapeTool.IsAssembly_s(ref) and empty(ref):
                out.append(_name(comp))
                tool.RemoveComponent(comp)
        return not _components(label)

    for r in roots:
        empty(r)
    return sorted(out)


def _remove_loose(tool: XCAFDoc_ShapeTool, root_tags: set[str]) -> int:
    """Remove each free shape that was not a root of the STEP read; how many were removed."""
    n = 0
    while True:
        free = Sequence_TDF_Label()
        tool.GetFreeShapes(free)
        loose = [free.Value(i) for i in range(1, free.Length() + 1)]
        loose = [lab for lab in loose if _key(lab) not in root_tags]
        if not loose:
            return n
        for lab in loose:
            if not tool.RemoveShape(lab, True):
                raise RuntimeError(f"could not remove the loose part {_name(lab)}")
            n += 1


def _has_spline(shape: TopoDS_Shape) -> bool:
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        if BRepAdaptor_Surface(TopoDS.Face(exp.Current())).GetType() == GeomAbs_BSplineSurface:
            return True
        exp.Next()
    return False


def _clear_part_threads(
    tool: XCAFDoc_ShapeTool, roots: list[TDF_Label], work: Path
) -> tuple[dict[str, int], dict[str, int], dict[str, str]]:
    """Cut each part's threads to plain holes, as `threads` and `threadcut` say, in timed workers.

    Only a part with a B-spline face, which a thread is made of, is tried; the envelopes and
    rings are not; where a part's cut is refused, its threads are filled and drilled. Returns the
    threads cut in each part, those filled, and the parts kept as they are and why, each by name and
    entry."""
    parts: dict[str, TDF_Label] = {}
    for r in roots:
        for chain, _, ref in _leaves(r, TopLoc_Location(), []):
            names = _names(chain[-1], ref)
            if any(k in n for n in names for k in (*ENVELOPED, *BEARINGS, *FILL_THREADS, *ROUGH)):
                continue
            parts.setdefault(_key(ref), ref)
    work.mkdir(parents=True, exist_ok=True)
    jobs = []
    for key, label in parts.items():
        shape = XCAFDoc_ShapeTool.GetShape_s(label)
        if _has_spline(shape):
            src_brep = work / f"{key.replace(':', '-')}.brep"
            BRepTools.Write_s(shape, str(src_brep))
            jobs.append((label, src_brep, work / f"{key.replace(':', '-')}-out.brep"))
    log.info("%d of %d parts have B-spline faces; cutting their threads", len(jobs), len(parts))

    def run(job: tuple[TDF_Label, Path, Path]) -> tuple[str, int]:
        """The worker's result, "cut" or "filled" when it is done, and how many threads."""
        _, a, b = job
        try:
            r = subprocess.run(
                [sys.executable, "-m", "starterbot_sideplates.simplify", "--one", str(a), str(b)],
                timeout=PART_SECONDS,
                capture_output=True,
                text=True,
            )
        except subprocess.TimeoutExpired:
            return "timed out", 0
        if r.returncode != 0:
            return "failed", 0
        n, how = r.stdout.split()
        return how, int(n)

    cleared: dict[str, int] = {}
    filled: dict[str, int] = {}
    kept: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        for i, (job, (result, n)) in enumerate(zip(jobs, pool.map(run, jobs), strict=True), 1):
            label, _, out_brep = job
            name = f"{_name(label)} {_key(label)}"
            log.info("%d/%d %s: %s, %d threads", i, len(jobs), name, result, n)
            if result not in ("cut", "filled"):
                kept[name] = result
                continue
            if n == 0:
                continue
            new = TopoDS_Shape()
            if not BRepTools.Read_s(new, str(out_brep), BRep_Builder()):
                kept[name] = "unreadable"
                continue
            tool.SetShape(label, new)
            (cleared if result == "cut" else filled)[name] = n
    return cleared, filled, kept


def simplify(src: Path, dst: Path) -> dict[str, Any]:
    """Write the simplified copy of `src` to `dst`, and return the report."""
    t0 = time.monotonic()
    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    if reader.ReadFile(str(src)) != IFSelect_RetDone:
        raise OSError(f"could not read STEP file {src}")
    reader.Transfer(doc)
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    free = Sequence_TDF_Label()
    tool.GetFreeShapes(free)
    roots = [free.Value(i) for i in range(1, free.Length() + 1)]
    before = {
        "solids": sum(_instances(r) for r in roots),
        "faces": sum(_instance_faces(r) for r in roots),
    }
    log.info("read %s in %.0f s: %s", src, time.monotonic() - t0, before)

    root_tags = {_key(r) for r in roots}
    removed = _drop_hardware(tool, roots)
    log.info("removed %d hardware instances", sum(removed.values()))
    wheels = _wheels_to_cylinders(tool, roots)
    enveloped = _envelop_parts(tool, roots)
    rings = _bearings_to_rings(tool, roots)
    motors = _motors_to_cylinders(tool, roots)
    rough = _rough_parts(tool, roots)
    mounted = _clear_wheels(tool, roots)
    hidden = _remove_hidden(tool, roots)
    emptied = _remove_empty(tool, roots)
    tool.UpdateAssemblies()
    loose = _remove_loose(tool, root_tags)
    cleared, filled, kept = _clear_part_threads(tool, roots, dst.parent / "parts")
    tool.UpdateAssemblies()
    log.info(
        "cut %d threads in %d parts, filled %d in %d; %d kept as they are",
        sum(cleared.values()),
        len(cleared),
        sum(filled.values()),
        len(filled),
        len(kept),
    )

    clashes = _interference(roots, (*ROUGH, " wheel", WHEELS[1]))
    log.info("%d overlaps of a stand-in with another part", len(clashes))
    after = {
        "solids": sum(_instances(r) for r in roots),
        "faces": sum(_instance_faces(r) for r in roots),
    }
    write_step(doc, dst)
    return {
        "source": str(src),
        "before": before,
        "after": after,
        "removed_instances": dict(sorted(removed.items())),
        "enveloped": enveloped,
        "bearings_as_rings": rings,
        "motors_as_cylinders": motors,
        "wheels_as_tubes": wheels,
        "rough_blocks": rough,
        "wheels_cut_clear_of_mounts": mounted,
        "stand_in_overlaps_mm3": clashes,
        "hidden_removed": dict(sorted(hidden.items())),
        "emptied_assemblies_removed": emptied,
        "loose_parts_removed": loose,
        "threads_cut": dict(sorted(cleared.items())),
        "threads_filled": dict(sorted(filled.items())),
        "kept_with_threads": dict(sorted(kept.items())),
        "part_seconds": PART_SECONDS,
        "seconds": round(time.monotonic() - t0),
    }


def one(src: Path, dst: Path) -> int:
    """Cut the threads of the part in `src`, a BRep file, into `dst`, or where the cut is refused
    fill and drill them, and print how many and which; non-zero if neither is valid."""
    shape = TopoDS_Shape()
    if not BRepTools.Read_s(shape, str(src), BRep_Builder()):
        log.critical("could not read %s", src)
        return 1
    how = "cut"
    new, n = clear_threads(shape)
    if new is None:
        log.warning("cutting %d threads failed for %s; filling and drilling them", n, src)
        how = "filled"
        new, n = fill_and_drill(shape)
    if new is None:
        log.error("filling and drilling %d threads failed for %s", n, src)
        return 1
    BRepTools.Write_s(new, str(dst))
    print(n, how)  # noqa: T201 - the count is this mode's data, read by the parent
    return 0


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(argv) == 3 and argv[0] == "--one":
        return one(Path(argv[1]), Path(argv[2]))
    if len(argv) != 3:
        log.critical(
            "usage: python -m starterbot_sideplates.simplify SRC.step DST.step REPORT.json"
        )
        return 2
    src, dst, report = (Path(a) for a in argv)
    if not src.exists():
        log.critical("no STEP file at %s", src)
        return 1
    result = simplify(src, dst)
    report.write_text(json.dumps(result, indent=1) + "\n")
    log.info("wrote %s and %s", dst, report)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
