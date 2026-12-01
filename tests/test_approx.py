import math

import numpy as np

from starterbot_sideplates.approx import (
    MOUNT_RADII_MM,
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

Z = np.array([0.0, 0.0, 1.0])


def _tube(r_in: float, r_out: float, t0: float, t1: float) -> np.ndarray:
    a = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    t = np.linspace(t0, t1, 11)
    ring = lambda r: np.array([[r * np.cos(x), r * np.sin(x), z] for x in a for z in t])  # noqa: E731
    return np.concatenate([ring(r_in), ring(r_out)])


def test_a_wheel_of_two_widths_is_two_tubes_holding_it() -> None:
    pts = np.concatenate([_tube(7.0, 50.0, 0.0, 10.0), _tube(7.0, 30.0, 10.0, 20.0)])
    got = steps(pts, np.zeros(3), Z, 8, margin=0.2)
    assert len(got) == 2
    (a0, a1, alo, ahi), (b0, b1, blo, bhi) = got
    assert a0 == 0.0 and b1 == 20.0 and a1 == b0
    assert abs(ahi - 50.2) < 1e-6 and abs(alo - 6.8) < 1e-6
    assert bhi < ahi and bhi >= 30.2 - 1e-6


def test_the_stepped_outline_runs_out_along_the_outside_and_back_inside() -> None:
    ring = stepped_ring([(0.0, 10.0, 5.0, 50.0), (10.0, 20.0, 5.0, 30.0)])
    assert ring == [
        (0.0, 5.0),
        (0.0, 50.0),
        (10.0, 50.0),
        (10.0, 30.0),
        (20.0, 30.0),
        (20.0, 5.0),
        (10.0, 5.0),
    ]


def test_mounting_holes_are_the_bore_and_gobildas_patterns_parallel_to_the_axis() -> None:
    r16, r32 = MOUNT_RADII_MM[1], MOUNT_RADII_MM[2]
    c = math.sqrt(0.5)
    holes = [
        (np.array([0.0, 0.0, 3.0]), Z, 7.05),  # the bore
        (np.array([r16 * c, r16 * c, -2.0]), Z, 2.05),  # the 16 mm pattern
        (np.array([0.0, r32, 0.0]), -Z, 2.05),  # the 32 mm pattern, pointing the other way
        (np.array([0.0, 26.5, 0.0]), Z, 2.05),  # off the patterns
        (np.array([0.0, r16, 0.0]), np.array([1.0, 0.0, 0.0]), 2.05),  # across the axis
        (np.array([0.0, r16, 0.0]), Z, 0.55),  # a fillet
    ]
    got = mounting(holes, np.zeros(3), Z)
    assert [round(r, 2) for _, r in got] == [7.05, 2.05, 2.05]
    assert all(abs(p[2]) < 1e-9 for p, _ in got)


def test_a_heightfield_rounds_each_column_outward() -> None:
    pts = np.array([[0.5, 0.5, 0.2], [0.7, 1.9, 3.1], [2.5, 0.5, -1.2]])
    assert heightfield(pts, cell=2.0, quantum=0.5) == {(0, 0): (0.0, 3.5), (1, 0): (-1.5, -1.0)}


def test_rects_cover_every_cell_once() -> None:
    field = {(i, j): (0.0, 2.0) for i in range(4) for j in range(3)}
    field.update({(1, 1): (0.0, 5.0), (2, 1): (0.0, 5.0)})
    del field[(3, 2)]
    got = rects(field)
    covered: dict[tuple[int, int], tuple[float, float]] = {}
    for i0, i1, j0, j1, lo, hi in got:
        for i in range(i0, i1):
            for j in range(j0, j1):
                assert (i, j) not in covered
                covered[(i, j)] = (lo, hi)
    assert covered == field
    assert len(got) < len(field)


def test_holes_on_one_axis_become_one_cutter_over_them_all() -> None:
    x = np.array([1.0, 0.0, 0.0])
    p = np.array([0.0, 5.0, 2.0])
    got = one_per_axis(
        [(p, x, 2.05, 4.0), (p + 6.0 * x, x, 3.0, 2.0), (p + 9.0 * x, -x, 2.05, 1.0)], 2.0
    )
    assert len(got) == 1
    base, axis, r, length = got[0]
    assert r == 2.05 and abs(length - 13.0) < 1e-9
    assert np.allclose(base, p - 2.0 * x) and np.allclose(axis, x)
    other = one_per_axis([(p, x, 2.05, 4.0), (p + np.array([0, 8.0, 0]), x, 2.05, 4.0)], 0.0)
    assert len(other) == 2


def test_a_hole_near_its_blocks_grid_is_widened_until_its_walls_clear_it() -> None:
    grid = np.array([2.0, 2.0, 0.5])
    # Ø4.1 mm on an 8 mm pitch: its walls at 5.95 mm and 10.05 mm, 0.05 mm off the grid
    r = off_grid_radius(np.array([8.0, 3.0, 0.0]), Z, 2.05, grid)
    walls = [8.0 - r, 8.0 + r, 3.0 - r, 3.0 + r]
    assert 2.05 < r <= 2.55
    assert all(abs(w / 2.0 - round(w / 2.0)) * 2.0 >= 0.25 - 1e-9 for w in walls)
    # across the columns, the 0.5 mm heights: no radius clears more than 0.25 mm
    x = np.array([1.0, 0.0, 0.0])
    r = off_grid_radius(np.array([0.0, -16.0, -5.5]), x, 2.05, grid)
    assert abs(r - 2.25) < 1e-9
    # a hole already clear is left as it is
    assert off_grid_radius(np.array([5.0, 5.0, 0.0]), Z, 2.0, grid) == 2.0


def test_flat_faces_heights_become_the_layers_boundaries() -> None:
    assert levels([0.0, 5.0, 0.01, -9.0, 1.5, 5.04]) == [-9.0, 0.0, 1.5, 5.0]


def test_a_layers_outline_is_taken_clear_of_its_cross_holes() -> None:
    assert section_heights(0.0, 4.0, [])[0] == 2.0
    got = section_heights(-9.0, -2.5, [(-7.6, -3.4)])
    assert got and not any(-7.6 < h < -3.4 for h in got)
    assert got[0] < -8.5 or got[0] > -3.0
    assert section_heights(-2.5, -1.5, [(-7.6, -3.4)])[0] == -2.0


def test_a_round_or_hexagonal_inner_outline_is_a_hole_and_a_slot_is_not() -> None:
    a = np.linspace(0, 2 * np.pi, 7)[:-1]
    hexagon = np.c_[5.0 + 4.04 * np.cos(a), 3.0 + 4.04 * np.sin(a)]
    got = roundish(hexagon)
    assert got is not None and np.allclose(got[0], [5.0, 3.0], atol=0.4) and got[1] >= 4.04 - 1e-9
    s = np.linspace(0.0, 1.0, 20)[:, None]
    corners = np.array([[0.0, 0.0], [20.0, 0.0], [20.0, 4.0], [0.0, 4.0], [0.0, 0.0]])
    slot = np.concatenate([a + s * (b - a) for a, b in zip(corners, corners[1:], strict=False)])
    assert roundish(slot) is None
