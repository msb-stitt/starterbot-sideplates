"""Write a simplified copy of goBILDA's StarterBot STEP, quicker to open and move in Onshape.

    python -m starterbot_sideplates.simplify SRC.step DST.step REPORT.json

Each part instance `hardware.dropped` names is removed from the assembly. Each remaining part
loses its holes of up to `HOLE_MAX_DIAMETER_MM`, goBILDA's 4 mm pattern holes and 14 mm bores
among them, by OpenCASCADE's defeaturing; a part whose defeaturing fails is kept whole and named
in the report. The assembly's structure, names and colours are kept. The report gives the solid
and face counts before and after.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
from OCP.BRepLProp import BRepLProp_SLProps
from OCP.collections import Sequence_TDF_Label
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPCAFControl import STEPCAFControl_Reader, STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Face, TopoDS_Shape
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool

from starterbot_sideplates.hardware import dropped, part_number

log = logging.getLogger(__name__)

HOLE_MAX_DIAMETER_MM = 14.2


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


def _is_hole(face: TopoDS_Face) -> bool:
    """Whether a face is a hole's wall: a cylinder no wider than the limit, material outside."""
    surf = BRepAdaptor_Surface(face)
    if surf.GetType() != GeomAbs_Cylinder:
        return False
    cyl = surf.Cylinder()
    if 2 * cyl.Radius() > HOLE_MAX_DIAMETER_MM:
        return False
    u = (surf.FirstUParameter() + surf.LastUParameter()) / 2
    v = (surf.FirstVParameter() + surf.LastVParameter()) / 2
    props = BRepLProp_SLProps(surf, u, v, 1, 1e-6)
    if not props.IsNormalDefined():
        return False
    n = props.Normal()
    if face.Orientation() == TopAbs_REVERSED:
        n.Reverse()
    p, axis = props.Value(), cyl.Axis()
    o, d = axis.Location(), axis.Direction()
    w = (p.X() - o.X(), p.Y() - o.Y(), p.Z() - o.Z())
    along = w[0] * d.X() + w[1] * d.Y() + w[2] * d.Z()
    radial = (w[0] - along * d.X(), w[1] - along * d.Y(), w[2] - along * d.Z())
    return radial[0] * n.X() + radial[1] * n.Y() + radial[2] * n.Z() < 0


def _holes(shape: TopoDS_Shape) -> list[TopoDS_Face]:
    faces = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        if _is_hole(face):
            faces.append(face)
        exp.Next()
    return faces


def _defeature(shape: TopoDS_Shape, faces: list[TopoDS_Face]) -> TopoDS_Shape | None:
    tool = BRepAlgoAPI_Defeaturing()
    tool.SetShape(shape)
    for f in faces:
        tool.AddFaceToRemove(f)
    tool.SetRunParallel(True)
    tool.Build()
    if not tool.IsDone() or tool.HasErrors():
        return None
    return tool.Shape()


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

    removed: Counter[str] = Counter()
    prototypes: dict[int, TDF_Label] = {}

    def prune(label: TDF_Label) -> None:
        for comp, ref in _components(label):
            if dropped(_name(comp)) or dropped(_name(ref)):
                removed[part_number(_name(comp)) or part_number(_name(ref)) or "?"] += 1
                tool.RemoveComponent(comp)
            elif XCAFDoc_ShapeTool.IsAssembly_s(ref):
                prune(ref)
            else:
                prototypes[ref.Tag()] = ref

    for r in roots:
        prune(r)
    log.info("removed %d instances", sum(removed.values()))

    failed: list[str] = []
    holes_removed = 0
    for i, label in enumerate(prototypes.values(), 1):
        shape = XCAFDoc_ShapeTool.GetShape_s(label)
        faces = _holes(shape)
        if not faces:
            continue
        t1 = time.monotonic()
        new = _defeature(shape, faces)
        log.info(
            "%d/%d %s: %d holes, %.1f s, %s",
            i,
            len(prototypes),
            _name(label),
            len(faces),
            time.monotonic() - t1,
            "failed" if new is None else "done",
        )
        if new is None:
            failed.append(_name(label))
            continue
        tool.SetShape(label, new)
        holes_removed += len(faces)
    tool.UpdateAssemblies()
    log.info("defeatured %d parts, %d failed", len(prototypes) - len(failed), len(failed))

    after = {
        "solids": sum(_instances(r) for r in roots),
        "faces": sum(_instance_faces(r) for r in roots),
    }
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    writer.SetColorMode(True)
    writer.Transfer(doc, STEPControl_AsIs)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if writer.Write(str(dst)) != IFSelect_RetDone:
        raise OSError(f"could not write STEP file {dst}")
    return {
        "source": str(src),
        "before": before,
        "after": after,
        "removed_instances": dict(sorted(removed.items())),
        "hole_faces_removed_from_prototypes": holes_removed,
        "defeaturing_failed": sorted(failed),
        "seconds": round(time.monotonic() - t0),
    }


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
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
