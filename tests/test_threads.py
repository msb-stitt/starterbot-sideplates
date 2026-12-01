import numpy as np

from starterbot_sideplates.threads import Hole, Piece, axis_key, cutter, lies_around, segments

Z = np.array([0.0, 0.0, 1.0])


def _ring(t0: float, t1: float, r: float) -> Piece:
    return Piece(t0, t1, r, r, False, np.zeros((0, 3)))


def _thread(t0: float, t1: float, r0: float, r1: float) -> Piece:
    return Piece(t0, t1, r0, r1, True, np.zeros((0, 3)))


def _m4(t0: float, t1: float) -> list[Piece]:
    """An M4 tapped hole's rings, Ø3.3 mm and Ø4.0 mm alternating, and its thread."""
    rings = [
        _ring(t, t + 0.35, 1.65 if i % 2 else 2.0) for i, t in enumerate(np.arange(t0, t1, 0.35))
    ]
    return [*rings, _thread(t0, t1, 1.65, 2.0)]


def test_two_cylinders_on_one_axis_share_a_key_whichever_way_they_point() -> None:
    a = axis_key(np.array([3.0, 4.0, 10.0]), Z)
    b = axis_key(np.array([3.0, 4.0, -5.0]), -Z)
    assert a == b
    assert a != axis_key(np.array([3.0, 4.5, 0.0]), Z)


def test_faces_on_one_axis_split_into_holes_where_a_gap_lies_between() -> None:
    spans = [(0.0, 1.0), (0.9, 2.0), (5.0, 6.0), (2.05, 3.0)]
    assert segments(spans) == [[0, 1, 3], [2]]


def test_a_thread_face_lies_around_its_rings_and_a_far_face_does_not() -> None:
    rings = [_ring(0.0, 5.0, 1.65), _ring(0.0, 5.0, 2.0)]
    assert lies_around(_thread(0.0, 5.0, 1.65, 2.0), rings)
    assert not lies_around(_thread(0.0, 5.0, 4.0, 6.0), rings)
    assert not lies_around(_thread(8.0, 9.0, 1.65, 2.0), rings)


def test_the_cutter_is_the_threads_major_diameter_and_its_length() -> None:
    base, axis, radius, length = cutter(Hole(np.zeros(3), Z, _m4(0.0, 7.0)))
    assert abs(radius - 2.05) < 1e-9
    assert abs(base[2] + 0.05) < 1e-9 and abs(length - 7.1) < 0.36


def test_a_thread_face_reaching_into_a_crossing_hole_does_not_widen_the_cutter() -> None:
    pieces = [*_m4(0.0, 7.0), _thread(3.0, 4.0, 1.65, 2.28)]
    assert abs(cutter(Hole(np.zeros(3), Z, pieces))[2] - 2.05) < 1e-9


def test_a_counterbore_on_the_same_axis_is_not_cut() -> None:
    pieces = [*_m4(0.0, 7.0), _ring(7.0, 10.0, 4.0)]
    base, _, radius, length = cutter(Hole(np.zeros(3), Z, pieces))
    assert abs(radius - 2.05) < 1e-9
    assert base[2] + length < 7.5


def test_a_plain_hole_beside_a_blend_is_not_threaded() -> None:
    assert Hole(np.zeros(3), Z, _m4(0.0, 7.0)).threaded
    blend = [_ring(0.0, 11.0, 2.0), _thread(0.0, 1.0, 2.0, 2.3), _thread(10.0, 11.0, 2.0, 2.3)]
    assert not Hole(np.zeros(3), Z, blend).threaded
