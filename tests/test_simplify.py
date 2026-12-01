"""The simplifier's writer. Skipped where OCP, the `cad` group, is not installed, as in CI."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("OCP")

from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder  # noqa: E402
from OCP.TCollection import TCollection_ExtendedString  # noqa: E402
from OCP.TDocStd import TDocStd_Document  # noqa: E402
from OCP.XCAFDoc import XCAFDoc_DocumentTool  # noqa: E402

from starterbot_sideplates.simplify import write_step  # noqa: E402


def test_the_step_is_written_without_a_2d_curve_on_each_edge(tmp_path: Path) -> None:
    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    tool.AddShape(BRepPrimAPI_MakeCylinder(5.0, 10.0).Shape(), False)
    out = tmp_path / "part.step"
    write_step(doc, out)
    text = out.read_text()
    assert "CYLINDRICAL_SURFACE" in text
    assert "PCURVE" not in text


def test_an_assembly_left_empty_is_removed_up_the_tree() -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.TopLoc import TopLoc_Location

    from starterbot_sideplates.simplify import _components, _remove_empty

    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    robot, hardware, bag = tool.NewShape(), tool.NewShape(), tool.NewShape()
    part = tool.AddShape(BRepPrimAPI_MakeBox(1.0, 1.0, 1.0).Shape(), False)
    tool.AddComponent(robot, part, TopLoc_Location())
    tool.AddComponent(robot, hardware, TopLoc_Location())
    screw = tool.AddComponent(bag, part, TopLoc_Location())
    tool.AddComponent(hardware, bag, TopLoc_Location())
    tool.RemoveComponent(screw)  # the bag is empty, so the hardware holding it is too
    _remove_empty(tool, [robot])
    assert len(_components(robot)) == 1


def test_a_holes_wall_is_told_from_a_shafts() -> None:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Shape

    from starterbot_sideplates.threadcut import is_hole_wall

    def walls(shape: TopoDS_Shape) -> list[bool]:
        out, exp = [], TopExp_Explorer(shape, TopAbs_FACE)
        while exp.More():
            face = TopoDS.Face(exp.Current())
            if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder:
                out.append(is_hole_wall(face))
            exp.Next()
        return out

    shaft = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(5, 5, -1), gp_Dir(0, 0, 1)), 2.0, 12.0).Shape()
    block = BRepAlgoAPI_Cut(BRepPrimAPI_MakeBox(10.0, 10.0, 10.0).Shape(), shaft).Shape()
    assert walls(block) == [True]
    assert walls(shaft) == [False]


def _tapped_block(x: float) -> object:
    """A 10 mm block with a tapped hole at (x, 5) down from its top: rings at 1.65 mm and 2.0 mm,
    one of them a B-spline face, as goBILDA's threads are."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    block = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), gp_Pnt(10, 10, 10)).Shape()
    for i in range(8):
        ax = gp_Ax2(gp_Pnt(x, 5, 4 + 0.75 * i), gp_Dir(0, 0, 1))
        ring = BRepPrimAPI_MakeCylinder(ax, 2.0 if i % 2 else 1.65, 0.75).Shape()
        if i == 3:
            ring = BRepBuilderAPI_NurbsConvert(ring).Shape()
        block = BRepAlgoAPI_Cut(block, ring).Shape()
    return block


def test_a_tapped_hole_is_filled_and_drilled_plain_at_its_major_diameter() -> None:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BSplineSurface, GeomAbs_Cylinder
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    from starterbot_sideplates.threadcut import fill_and_drill

    out, n = fill_and_drill(_tapped_block(5.0))
    assert out is not None and n == 1
    kinds, radii, exp = [], [], TopExp_Explorer(out, TopAbs_FACE)
    while exp.More():
        surf = BRepAdaptor_Surface(TopoDS.Face(exp.Current()))
        kinds.append(surf.GetType())
        if surf.GetType() == GeomAbs_Cylinder:
            radii.append(round(surf.Cylinder().Radius(), 3))
        exp.Next()
    assert GeomAbs_BSplineSurface not in kinds
    assert radii == [2.0]


def test_a_fill_that_breaks_through_a_thin_wall_is_refused() -> None:
    from starterbot_sideplates.threadcut import fill_and_drill

    out, n = fill_and_drill(_tapped_block(7.7))  # 2.3 mm of wall, the fill 2.5 mm across its axis
    assert out is None and n == 1
