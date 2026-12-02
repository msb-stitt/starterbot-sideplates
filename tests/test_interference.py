"""The overlap check, on boxes that touch and boxes that overlap. Skipped where OCP, the `cad`
group, is not installed, as in CI."""

from __future__ import annotations

import pytest

pytest.importorskip("OCP")

from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # noqa: E402
from OCP.gp import gp_Pnt  # noqa: E402
from OCP.TopoDS import TopoDS_Shape  # noqa: E402

from starterbot_sideplates.interference import overlap  # noqa: E402


def block(x0: float, x1: float) -> TopoDS_Shape:
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, 0, 0), gp_Pnt(x1, 10, 10)).Shape()


def test_blocks_touching_on_a_face_do_not_overlap() -> None:
    assert overlap(block(0, 10), block(10, 20)) == pytest.approx(0.0, abs=1e-6)


def test_blocks_overlapping_by_1_mm_overlap_by_100_mm3() -> None:
    assert overlap(block(0, 10), block(9, 20)) == pytest.approx(100.0)
