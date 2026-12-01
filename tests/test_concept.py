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


def test_the_hand_holes_are_the_agreed_slots() -> None:
    for hole in c.hand_holes():
        y0, z0, y1, z1 = hole.bounds
        assert round(y1 - y0, 1) == round(4.5 * c.INCH, 1)
        assert round(z1 - z0, 1) == round(1.25 * c.INCH, 1)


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
