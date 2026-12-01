from starterbot_sideplates.hardware import dropped, part_number


def test_part_number_is_read_from_the_start_of_a_name() -> None:
    assert part_number("2800-0004-0010:3") == "2800-0004-0010"
    assert part_number("1120-0015-0384:1") == "1120-0015-0384"
    assert part_number("Hardware:1") is None


def test_fasteners_zip_ties_and_roller_bearings_are_dropped() -> None:
    assert dropped("2800-0004-0010:3")
    assert dropped("2822-0004-0010:41")
    assert dropped("2812-0004-0007 (BLACK):1")
    assert dropped("2909-0101-0100 (3200-2627-0004_A):2")
    assert dropped("1600-0307-0003 (Dont Have):1")


def test_structure_motors_wheels_and_the_battery_strap_are_kept() -> None:
    assert not dropped("1120-0015-0384:1")
    assert not dropped("5203-2402-0019:1")
    assert not dropped("3625-0100-0104:1")
    assert not dropped("3100-0012-0020:1")
    assert not dropped("2909-0102-0250 (Installed_1209-0001-0001):1")
    assert not dropped("Hardware:1")
    assert not dropped("RollerCore:3")
    assert not dropped("H25T Spline:1")
    assert not dropped("5103 Gearbox Shaft (Simple):1")


def test_other_makers_pins_and_screws_are_dropped_by_name() -> None:
    assert dropped("Pin:7")
    assert dropped("Pin (1):2")
    assert dropped("Screw:3")
    assert dropped("5103 Gearbox Barrel Screw (M3 x 8mm length Flat Head)_92010A118:4")
    assert dropped("99461A915_Phillips Rounded Head Thread-Forming Screws (1):1")
    assert dropped("screw:2")
