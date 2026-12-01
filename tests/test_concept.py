from shapely.geometry import Point, box

from starterbot_sideplates import concept as c


def test_a_plate_stays_inside_the_robots_box_and_under_the_height_limit() -> None:
    for side in (1, -1):
        y0, z0, y1, z1 = c.plate(side).bounds
        assert y0 >= c.ROBOT.front_y and y1 <= c.ROBOT.rear_y
        assert z1 - c.ROBOT.floor_z <= c.MAX_HEIGHT


def test_a_plate_clears_each_wheel_by_the_clearance() -> None:
    for side in (1, -1):
        p = c.plate(side)
        for y in (c.ROBOT.wheel_front_y, c.ROBOT.wheel_rear_y):
            wheel = Point(y, 0.0).buffer(c.ROBOT.wheel_r, quad_segs=64)
            assert p.distance(wheel) >= c.CLEARANCE - 0.05


def test_only_the_battery_side_is_cut_for_the_battery() -> None:
    (y0, y1), (z0, z1) = c.ROBOT.battery_y, c.ROBOT.battery_z
    battery = box(y0, z0, y1, z1)
    assert c.plate(1).distance(battery) >= c.CLEARANCE - 0.05
    assert c.plate(-1).intersects(battery)


def test_one_hand_hold_a_plate_halfway_along_it_sized_for_a_large_hand() -> None:
    (hole,) = c.hand_holes()
    y0, z0, y1, z1 = hole.bounds
    assert round(y1 - y0, 1) == round(5.0 * c.INCH, 1)
    assert round(z1 - z0, 1) == round(1.5 * c.INCH, 1)
    py0, _, py1, _ = c.plate(1).bounds
    assert abs((y0 + y1) / 2 - (py0 + py1) / 2) < 0.1


def test_a_plates_front_edge_is_at_the_intake_wheels_centres() -> None:
    for side in (1, -1):
        assert abs(c.plate(side).bounds[0] - c.ROBOT.intake_wheel_y) < 0.1


def test_a_bolt_head_on_a_plate_stays_inside_the_robots_box() -> None:
    assert c.plate_outer_x() + c.HEAD_ALLOWANCE <= c.ROBOT.wheel_outer_x


def test_the_battery_has_20_mm_more_access_at_its_front_and_rear_and_40_mm_above() -> None:
    (y0, y1), (z0, z1) = c.ROBOT.battery_y, c.ROBOT.battery_z
    cy0, cz0, cy1, cz1 = c.battery_cutout().bounds
    a = c.CLEARANCE + 20.0
    assert abs((y0 - cy0) - a) < 0.1 and abs((cy1 - y1) - a) < 0.1
    assert abs((cz1 - z1) - (c.CLEARANCE + 40.0)) < 0.1
    assert abs((z0 - cz0) - c.CLEARANCE) < 0.1


def test_the_lower_rail_standoff_bolts_to_the_rails_bottom_row() -> None:
    (lower,) = [b for b in c.blocks() if b.name == "lower rail standoff"]
    assert {z for _, z in lower.bolts_robot} == {-16.0}


def test_each_shaft_ends_inside_a_plate_with_its_bolt_hole() -> None:
    corner = c.HEX / 2 / 0.8660254
    for side in (1, -1):
        p = c.plate(side)
        for s in c.shafts():
            end = Point(s.y, s.z).buffer(corner, quad_segs=6)
            assert p.buffer(0.01).contains(
                end.difference(Point(s.y, s.z).buffer(c.SHAFT_BOLT_HOLE))
            )
            assert not p.contains(Point(s.y, s.z))


def test_the_holder_sits_above_the_battery_cutout_and_below_the_hand_holes() -> None:
    _, _, (z0, z1) = c.holder_box()
    assert z0 > c.battery_cutout().bounds[3]
    assert z1 < min(h.bounds[1] for h in c.hand_holes())


def test_each_block_reaches_the_plates_inner_face_and_clears_the_wheels() -> None:
    for b in c.blocks():
        assert b.x[1] == c.plate_inner_x()
        over_wheel = b.y[1] > c.ROBOT.wheel_front_y - 60 and b.y[0] < c.ROBOT.wheel_front_y + 60
        if over_wheel:
            assert b.z[0] >= c.ROBOT.wheel_r + c.CLEARANCE - 0.05


def test_every_inside_corner_of_a_plate_takes_the_end_mill() -> None:
    r = c.INSIDE_RADIUS_MIN
    for side in (1, -1):
        p = c.plate(side)
        closed = p.buffer(r, quad_segs=32).buffer(-r, quad_segs=32)
        assert closed.symmetric_difference(p).area < 0.1


def test_the_inside_corner_check_catches_a_sharp_corner() -> None:
    r = c.INSIDE_RADIUS_MIN
    sharp = box(0, 0, 100, 100).difference(box(50, 50, 100, 100))
    closed = sharp.buffer(r, quad_segs=32).buffer(-r, quad_segs=32)
    assert closed.symmetric_difference(sharp).area > 0.1


def test_no_web_of_a_plate_is_narrower_than_the_minimum() -> None:
    w = c.MIN_WEB / 2
    for side in (1, -1):
        p = c.plate(side)
        opened = p.buffer(-w, quad_segs=32).buffer(w, quad_segs=32)
        assert opened.symmetric_difference(p).area < 5.0


def test_the_web_check_catches_a_thin_web() -> None:
    w = c.MIN_WEB / 2
    thin = box(0, 0, 100, 100).union(box(100, 45, 150, 50)).union(box(150, 0, 250, 100))
    opened = thin.buffer(-w, quad_segs=32).buffer(w, quad_segs=32)
    assert opened.symmetric_difference(thin).area > 5.0


def _parts() -> list[tuple[str, tuple[tuple[float, float], ...]]]:
    r = c.HEX / 2 / 0.8660254
    xi = c.plate_inner_x()
    out: list[tuple[str, tuple[tuple[float, float], ...]]] = [("sign holder", c.holder_box())]
    out += [(b.name, (b.x, b.y, b.z)) for b in c.blocks()]
    out += [(s.name, ((-xi, xi), (s.y - r, s.y + r), (s.z - r, s.z + r))) for s in c.shafts()]
    return out


def test_no_two_new_parts_overlap() -> None:
    parts = _parts()
    for i, (na, a) in enumerate(parts):
        for nb, b in parts[i + 1 :]:
            apart = any(a[k][1] <= b[k][0] or b[k][1] <= a[k][0] for k in range(3))
            assert apart, f"{na} overlaps {nb}"


def test_the_holders_bolts_and_nuts_sit_in_its_end_walls_clear_of_the_slot() -> None:
    _, (y0, y1), (z0, z1) = c.holder_box()
    corners = c.M4_NUT_FLATS / 2 / 0.8660254
    bolts = c.holder_bolts()
    assert len(bolts) == 4
    for y, z in bolts:
        assert y0 + corners < y < y0 + c.HOLDER_END - corners or (
            y1 - c.HOLDER_END + corners < y < y1 - corners
        )
        assert z0 + corners < z < z1 - corners


def test_the_nut_check_catches_the_holder_in_uses_5_mm_end_wall() -> None:
    assert not c.nut_fits(5.0)
    assert c.nut_fits(c.HOLDER_END)


def test_each_plate_has_a_hole_at_each_holder_bolt() -> None:
    for side in (1, -1):
        p = c.plate(side)
        for y, z in c.holder_bolts():
            assert not p.contains(Point(y, z))
            assert p.contains(Point(y, z).buffer(c.M4_HOLE / 2 + 1.0).exterior)


def test_the_holders_window_and_slot_are_the_holder_in_uses() -> None:
    assert abs(c.HOLDER[0] - 2 * c.HOLDER_END - 186.8) < 1e-9
    assert abs(c.HOLDER[0] - 2 * c.window_inset() - 177.8) < 1e-9
