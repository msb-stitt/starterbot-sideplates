"""The simplified robot, as `ninja robot` writes it. Slow: it needs the downloaded STEP."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from starterbot_sideplates.hardware import dropped

BUILD = Path(__file__).parents[1] / "build"
REPORT = BUILD / "simplify-report.json"
MESH = BUILD / "robot-mesh.npz"

pytestmark = pytest.mark.slow


def _needs(path: Path) -> None:
    if not path.exists():
        pytest.skip(f"{path} is made by ninja robot")


def test_the_simplified_robot_has_fewer_solids_and_faces() -> None:
    _needs(REPORT)
    r = json.loads(REPORT.read_text())
    assert r["after"]["solids"] < r["before"]["solids"]
    assert r["after"]["faces"] < r["before"]["faces"]


def test_no_dropped_part_is_left_in_the_simplified_robot() -> None:
    _needs(MESH)
    names = [str(n) for n in np.load(MESH)["names"]]
    assert names
    assert [n for n in names if any(dropped(p) for p in n.split("/"))] == []
