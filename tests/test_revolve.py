import numpy as np

from starterbot_sideplates.revolve import odd_axis, profile


def _tube(r_in: float, r_out: float, length: float) -> np.ndarray:
    a = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    t = np.linspace(0, length, 21)
    ring = lambda r: np.array([[r * np.cos(x), r * np.sin(x), z] for x in a for z in t])  # noqa: E731
    return np.concatenate([ring(r_in), ring(r_out)])


def test_a_tubes_profile_is_its_radii_along_its_length() -> None:
    p = profile(_tube(5.0, 20.0, 30.0), np.zeros(3), np.array([0.0, 0.0, 1.0]), 6)
    assert abs(p[0][0]) < 1e-9 and abs(p[-1][0] - 30.0) < 1e-9
    for _, r_in, r_out in p:
        assert abs(r_in - 5.0) < 1e-6 and abs(r_out - 20.0) < 1e-6


def test_a_solid_part_is_solid_to_its_axis() -> None:
    pts = np.concatenate([_tube(0.0, 10.0, 5.0)])
    assert all(r_in == 0.0 for _, r_in, _ in profile(pts, np.zeros(3), np.array([0, 0, 1.0]), 4))


def test_a_barrel_keeps_its_bulge_and_holds_every_point() -> None:
    z = np.linspace(-10, 10, 41)
    a = np.linspace(0, 2 * np.pi, 36, endpoint=False)
    r = 8.0 + 2.0 * np.cos(z / 10 * np.pi / 2)
    pts = np.array(
        [[ri * np.cos(x), ri * np.sin(x), zi] for zi, ri in zip(z, r, strict=True) for x in a]
    )
    p = profile(pts, np.zeros(3), np.array([0, 0, 1.0]), 8)
    outer = [ro for _, _, ro in p]
    assert outer[4] > outer[0] + 1.0
    for zi, ri in zip(z, r, strict=True):
        e = min(range(len(p) - 1), key=lambda k: abs((p[k][0] + p[k + 1][0]) / 2 - zi))
        assert ri <= max(p[e][2], p[e + 1][2]) + 1e-9


def test_the_axis_of_symmetry_is_the_odd_moment() -> None:
    assert odd_axis((10.0, 10.0, 18.0)) == 2  # a disc
    assert odd_axis((30.0, 4.0, 30.0)) == 1  # a long roller
