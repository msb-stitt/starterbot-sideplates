"""The bolt length chosen for a stack."""

from __future__ import annotations

import pytest

from starterbot_sideplates.bom import bolt


def test_the_shortest_length_reaching_the_pocket_is_chosen() -> None:
    assert bolt(15.35) == 16
    assert bolt(11.5) == 12
    assert bolt(12.0) == 12


def test_a_reach_past_14_mm_skips_to_16_mm() -> None:
    assert bolt(14.85) == 16


def test_no_bolt_longer_than_25_mm_is_chosen() -> None:
    with pytest.raises(ValueError):
        bolt(25.5)
