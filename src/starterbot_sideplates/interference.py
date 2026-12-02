"""Each exported new part's overlap with each of the simplified robot's solids.

    python -m starterbot_sideplates.interference build/starterbot-simplified.step build/export

**Status: controlling**, written 2026-12-02. The overlap is the volume of OCCT's Common of the
two solids, with a fuzzy value of `FUZZY_MM`: without it, Common gave 0.47 mm³ for an upper
standoff moved 2 mm into its post's inner leg, where the fuzzy Common gave 685.83 mm³. Only pairs
whose boxes meet are compared. Exits 1 if any pair overlaps by more than `LEAST_MM3`.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from OCP.Bnd import Bnd_Box
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.collections import List_TopoDS_Shape, Sequence_TDF_Label
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.STEPControl import STEPControl_Reader
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label
from OCP.TDocStd import TDocStd_Document
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool

log = logging.getLogger("starterbot_sideplates.interference")

FUZZY_MM = 1e-3
LEAST_MM3 = 0.01
Box = tuple[tuple[float, float, float], tuple[float, float, float]]


def box(s: TopoDS_Shape) -> Box:
    b = Bnd_Box()
    BRepBndLib.Add_s(s, b)
    lo, hi = b.CornerMin(), b.CornerMax()
    return (lo.X(), lo.Y(), lo.Z()), (hi.X(), hi.Y(), hi.Z())


def meet(a: Box, b: Box, margin: float = 0.5) -> bool:
    return all(a[0][i] - margin < b[1][i] and b[0][i] - margin < a[1][i] for i in range(3))


def overlap(a: TopoDS_Shape, b: TopoDS_Shape) -> float:
    """The volume, mm³, common to `a` and `b`."""
    args, tools = List_TopoDS_Shape(), List_TopoDS_Shape()
    args.Append(a)
    tools.Append(b)
    common = BRepAlgoAPI_Common()
    common.SetArguments(args)
    common.SetTools(tools)
    common.SetFuzzyValue(FUZZY_MM)
    common.Build()
    if not common.IsDone():
        raise RuntimeError("OCCT's Common failed")
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(common.Shape(), props)
    return float(props.Mass())


def read_part(path: Path) -> TopoDS_Shape:
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise OSError(f"could not read STEP file {path}")
    reader.TransferRoots()
    return reader.OneShape()


def _name(label: TDF_Label) -> str:
    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        return str(attr.Get().ToExtString())
    return "?"


def robot_solids(path: Path) -> list[tuple[str, TopoDS_Shape]]:
    """Each placed solid of the assembly at `path`, named by its instance."""
    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise OSError(f"could not read STEP file {path}")
    reader.Transfer(doc)
    out: list[tuple[str, TopoDS_Shape]] = []

    def walk(label: TDF_Label, loc: TopLoc_Location, name: str) -> None:
        if XCAFDoc_ShapeTool.IsAssembly_s(label):
            comps = Sequence_TDF_Label()
            XCAFDoc_ShapeTool.GetComponents_s(label, comps)
            for i in range(1, comps.Length() + 1):
                comp = comps.Value(i)
                ref = TDF_Label()
                XCAFDoc_ShapeTool.GetReferredShape_s(comp, ref)
                walk(ref, loc.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(comp)), _name(comp))
            return
        out.append((name, XCAFDoc_ShapeTool.GetShape_s(label).Moved(loc)))

    free = Sequence_TDF_Label()
    XCAFDoc_DocumentTool.ShapeTool_s(doc.Main()).GetFreeShapes(free)
    for i in range(1, free.Length() + 1):
        walk(free.Value(i), TopLoc_Location(), _name(free.Value(i)))
    return out


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    robot, export = Path(argv[0]), Path(argv[1])
    parts = [(p.stem, read_part(p)) for p in sorted(export.glob("*.step"))]
    boxes = [(name, shape, box(shape)) for name, shape in parts]
    found = 0
    for rname, rshape in robot_solids(robot):
        rbox = box(rshape)
        for pname, pshape, pbox in boxes:
            if not meet(rbox, pbox):
                continue
            v = overlap(rshape, pshape)
            log.info("%s against %s: %.2f mm³", pname, rname, v)
            if v > LEAST_MM3:
                log.error("%s overlaps %s by %.2f mm³", pname, rname, v)
                found += 1
    log.info("%d overlaps among %d parts", found, len(parts))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
