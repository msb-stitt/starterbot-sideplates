import numpy as np

from starterbot_sideplates.hidden import Mesh, directions, sample, visible


def _box(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> Mesh:
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    v = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], float)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    t = np.array([tri for a, b, c, d in quads for tri in ((a, b, c), (a, c, d))], np.int64)
    return v, t


def test_the_directions_are_26_unit_vectors() -> None:
    d = directions()
    assert d.shape == (26, 3)
    assert np.allclose(np.linalg.norm(d, axis=1), 1.0)


def test_samples_cover_a_triangle_no_more_than_the_spacing_apart() -> None:
    v = np.array([[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 10.0, 0.0]])
    p = sample(v, np.array([[0, 1, 2]]), 0.5)
    probe = np.array(
        [
            [x, y, 0.0]
            for x in np.linspace(0, 9.9, 34)
            for y in np.linspace(0, 9.9, 34)
            if x + y <= 9.9
        ]
    )
    nearest = np.min(np.linalg.norm(probe[:, None] - p[None], axis=2), axis=1)
    assert nearest.max() <= 0.5


def test_a_solid_inside_a_closed_shell_is_hidden() -> None:
    shell = _box((0, 0, 0), (20, 20, 20))
    inner = _box((8, 8, 8), (12, 12, 12))
    assert visible([shell, inner]) == {0}


def test_two_solids_side_by_side_are_both_seen() -> None:
    assert visible([_box((0, 0, 0), (10, 10, 10)), _box((20, 0, 0), (30, 10, 10))]) == {0, 1}


def test_a_solid_seen_through_an_open_side_is_kept() -> None:
    shell = _box((0, 0, 0), (20, 20, 20))
    v, t = shell
    open_top = (v, t[[i for i in range(len(t)) if not (v[t[i]][:, 2] == 20).all()]])
    inner = _box((8, 8, 8), (12, 12, 12))
    assert visible([open_top, inner]) == {0, 1}


def test_a_long_thin_triangle_takes_points_for_its_area_not_its_length() -> None:
    v = np.array([[0.0, 0.0, 0.0], [300.0, 0.0, 0.0], [300.0, 0.5, 0.0]])
    assert len(sample(v, np.array([[0, 1, 2]]), 0.3)) < 3 * 1000 * 2


def test_a_component_is_removable_only_where_every_copy_is_hidden() -> None:
    from collections import Counter

    from starterbot_sideplates.hidden import removable

    # a wheel is held twice; its roller's race is hidden in 15 of its 22 places, its shim in
    # all 22; a motor is held 5 times, its shaft hidden in each.
    occurrences = Counter({"race": 44, "shim": 44, "shaft": 5})
    hidden = {"wheel": Counter({"race": 15, "shim": 22}), "motor": Counter({"shaft": 1})}
    reach = Counter({"wheel": 2, "motor": 5})
    assert removable(occurrences, hidden, reach) == {"shim", "shaft"}
    # the shaft also used outside the motor stays
    assert removable(Counter({"race": 44, "shim": 44, "shaft": 6}), hidden, reach) == {"shim"}
