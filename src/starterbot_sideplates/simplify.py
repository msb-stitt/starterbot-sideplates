"""Write a simplified copy of goBILDA's StarterBot STEP, quicker to open and move in Onshape.

    python -m starterbot_sideplates.simplify SRC.step DST.step REPORT.json

In order:

- each part instance `hardware.dropped` names is removed from the assembly;
- each part `ENVELOPED` names, the mecanum rollers' tires and the Gecko wheels, is replaced by
  its envelope, a plain solid of revolution that holds it, as `revolve` says;
- each bearing, `BEARINGS`, becomes one ring, the envelope of its races;
- each motor, `MOTORS`, becomes its gearbox face, its output shaft and one cylinder;
- inside each purchased assembly, `PURCHASED`, a component `hidden` finds hidden from outside
  that assembly is removed, if it is hidden at every place the robot holds it;
- each part's threads are cut to plain holes at their major diameter, as `threads` and
  `threadcut` say, so every hole keeps its place. Each part is cut in its own process, run as
  `--one IN.brep OUT.brep`, given `PART_SECONDS`; a part whose cut fails or runs out of time
  keeps its threads and is named in the report.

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
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeRevol
from OCP.BRepTools import BRepTools
from OCP.collections import Sequence_TDF_Label
from OCP.GeomAbs import GeomAbs_BSplineSurface
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.STEPCAFControl import STEPCAFControl_Reader, STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Controller
from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label, TDF_Tool
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound, TopoDS_Shape
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool

from starterbot_sideplates.hardware import dropped, part_number
from starterbot_sideplates.hidden import Mesh, removable, sample, visible
from starterbot_sideplates.revolve import BINS, odd_axis, profile
from starterbot_sideplates.step import _triangulate
from starterbot_sideplates.threadcut import clear_threads

log = logging.getLogger(__name__)

PART_SECONDS = 240
ENVELOPED = ("RollerTire", "3613-4008-0048", "3613-0014-0072")
BEARINGS = ("1611-0514",)
PURCHASED = ("5203-", "2000-0025-", "3625-")
MOTORS = ("5203-",)
MOTOR_KEPT = ("5103 Gearbox Face", "5103 Gearbox Shaft")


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
    """Rebuild each motor as its gearbox face and output shaft, `MOTOR_KEPT`, their threads cut,
    and one cylinder on the shaft's axis, from the face's back to the motor's far end, as wide as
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
            cut, n = clear_threads(shape)
            if cut is None:
                log.error("%s: its threads could not be cut; kept with them", _name(ref))
                cut = shape
            part = tool.AddShape(cut, False)
            TDataStd_Name.Set_s(part, TCollection_ExtendedString(_name(ref)))
            made[_key(ref)] = part
            log.info("%s: %d threads cut", _name(ref), n)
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
) -> tuple[dict[str, int], dict[str, str]]:
    """Cut each part's threads to plain holes, as `threads` and `threadcut` say, in timed workers.

    Only a part with a B-spline face, which a thread is made of, is tried; the envelopes and
    rings are not. Returns the threads cut in each part, and the parts kept as they are and why,
    each by name and entry."""
    parts: dict[str, TDF_Label] = {}
    for r in roots:
        for chain, _, ref in _leaves(r, TopLoc_Location(), []):
            if any(k in n for n in _names(chain[-1], ref) for k in (*ENVELOPED, *BEARINGS)):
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
        return "done", int(r.stdout.strip() or 0)

    cleared: dict[str, int] = {}
    kept: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        for i, (job, (result, n)) in enumerate(zip(jobs, pool.map(run, jobs), strict=True), 1):
            label, _, out_brep = job
            name = f"{_name(label)} {_key(label)}"
            log.info("%d/%d %s: %s, %d threads", i, len(jobs), name, result, n)
            if result != "done":
                kept[name] = result
                continue
            if n == 0:
                continue
            new = TopoDS_Shape()
            if not BRepTools.Read_s(new, str(out_brep), BRep_Builder()):
                kept[name] = "unreadable"
                continue
            tool.SetShape(label, new)
            cleared[name] = n
    return cleared, kept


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
    enveloped = _envelop_parts(tool, roots)
    rings = _bearings_to_rings(tool, roots)
    motors = _motors_to_cylinders(tool, roots)
    hidden = _remove_hidden(tool, roots)
    emptied = _remove_empty(tool, roots)
    tool.UpdateAssemblies()
    loose = _remove_loose(tool, root_tags)
    cleared, kept = _clear_part_threads(tool, roots, dst.parent / "parts")
    tool.UpdateAssemblies()
    log.info(
        "cut %d threads in %d parts; %d kept as they are",
        sum(cleared.values()),
        len(cleared),
        len(kept),
    )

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
        "hidden_removed": dict(sorted(hidden.items())),
        "emptied_assemblies_removed": emptied,
        "loose_parts_removed": loose,
        "threads_cut": dict(sorted(cleared.items())),
        "kept_with_threads": dict(sorted(kept.items())),
        "part_seconds": PART_SECONDS,
        "seconds": round(time.monotonic() - t0),
    }


def one(src: Path, dst: Path) -> int:
    """Cut the threads of the part in `src`, a BRep file, into `dst`, and print how many were
    cut; non-zero if the cut is not valid."""
    shape = TopoDS_Shape()
    if not BRepTools.Read_s(shape, str(src), BRep_Builder()):
        log.critical("could not read %s", src)
        return 1
    new, n = clear_threads(shape)
    if new is None:
        log.error("cutting %d threads failed for %s", n, src)
        return 1
    BRepTools.Write_s(new, str(dst))
    print(n)  # noqa: T201 - the count is this mode's data, read by the parent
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
