import pytest
from qgis.core import QgsGeometry, QgsPointXY

from geofly_qgis.core.cameras import BATTERY_MINUTES, DRONE_MODES
from geofly_qgis.core.flight import generate_grid
from geofly_qgis.core.flight_time import (
    FLIGHT_TIME_DEFAULTS as D,
    count_turns,
    flight_seconds,
    line_ranges,
    plan_flights,
    route_seconds,
    usable_seconds,
)

X0, Y0 = 500000.0, 8000000.0


def wp(x, y, photo=False, h=20.0, grid=1, row=0):
    return {"point": QgsPointXY(x, y), "photo": photo, "execute_h": h, "grid": grid, "row": row}


def test_every_drone_has_a_battery_time():
    assert set(BATTERY_MINUTES) == set(DRONE_MODES)
    assert BATTERY_MINUTES["DJI Lito X1"] == 36


def test_usable_seconds():
    assert usable_seconds(36, 20) == pytest.approx(36 * 60 * 0.8)
    assert usable_seconds(36, 0) == pytest.approx(36 * 60)


def test_count_turns():
    straight = [wp(0, 0), wp(0, 10), wp(0, 20)]
    assert count_turns(straight) == 0
    u_turn = [wp(0, 0), wp(0, 10), wp(10, 10), wp(10, 0)]
    assert count_turns(u_turn) == 2
    gentle = [wp(0, 0), wp(0, 10), wp(3, 20)]  # ~17° bend
    assert count_turns(gentle) == 0
    tiny_leg = [wp(0, 0), wp(0, 10), wp(0.1, 10), wp(0, 20)]  # sub-0.5 m wiggle ignored
    assert count_turns(tiny_leg) == 0
    assert count_turns([]) == 0 and count_turns([wp(0, 0)]) == 0


def test_route_seconds():
    wps = [wp(0, 0), wp(0, 10, photo=True), wp(10, 10, photo=True), wp(10, 0)]
    # 30 m at 2 m/s + 2 turns × 1 s
    assert route_seconds(wps, 2.0) == pytest.approx(15 + 2 * D["turn_s"])
    assert route_seconds(wps, 2.0, hover_s=3) == pytest.approx(15 + 2 * D["turn_s"] + 2 * 3)


def test_flight_seconds_adds_takeoff_transit_and_return():
    wps = [wp(30, 0, h=20), wp(30, 40, h=20)]
    home = (0.0, 0.0)
    expected = (
        D["takeoff_s"] + 20 / D["climb_ms"] + 30 / 2.0   # take off, climb, fly to start
        + 40 / 2.0                                         # route
        + 50 / D["return_ms"] + 20 / D["descent_ms"] + D["landing_s"]
    )
    assert flight_seconds(wps, home, 2.0) == pytest.approx(expected)
    assert flight_seconds([], home, 2.0) == 0.0


def test_flight_seconds_params_override():
    wps = [wp(0, 0, h=0), wp(0, 10, h=0)]
    quick = dict(takeoff_s=0, landing_s=0, turn_s=0)
    assert flight_seconds(wps, (0.0, 0.0), 1.0, params=quick) == pytest.approx(10 + 10 / D["return_ms"])


def test_line_ranges():
    wps = [wp(0, 0, row=0), wp(0, 1, row=0), wp(1, 0, row=1), wp(2, 0, grid=2, row=0), wp(2, 1, grid=2, row=0)]
    assert line_ranges(wps) == [(0, 1), (2, 2), (3, 4)]
    assert line_ranges([]) == []


def grid_mission(size=400.0, spacing=20.0, photo=10.0):
    poly = QgsGeometry.fromWkt(
        f"POLYGON(({X0} {Y0}, {X0 + size} {Y0}, {X0 + size} {Y0 + size}, {X0} {Y0 + size}, {X0} {Y0}))"
    )
    _, wps = generate_grid(poly, spacing, photo, 0.0)
    for w in wps:
        w["execute_h"] = 60.0
    return wps


HOME = (X0 - 20.0, Y0 - 20.0)


def assert_covers_all(flights, n):
    assert flights[0]["start"] == 0 and flights[-1]["end"] == n - 1
    for a, b in zip(flights, flights[1:]):
        assert b["start"] == a["end"] + 1


def test_one_flight_when_it_fits():
    wps = grid_mission(100.0)
    flights = plan_flights(wps, HOME, 5.0, 0, usable_seconds(36, 20))
    assert len(flights) == 1
    assert flights[0]["fits"] and not flights[0]["cut_line"]
    assert flights[0]["seconds"] == pytest.approx(flight_seconds(wps, HOME, 5.0))


def test_split_by_battery_at_line_ends():
    wps = grid_mission(400.0)  # about 8 km of lines at 2 m/s: several batteries
    usable = usable_seconds(15, 20)
    flights = plan_flights(wps, HOME, 2.0, 0, usable)
    assert len(flights) > 1
    assert_covers_all(flights, len(wps))
    ends = {end for _, end in line_ranges(wps)}
    for f in flights:
        assert f["fits"] and not f["cut_line"]
        assert f["seconds"] <= usable
        assert f["waypoints"] <= 200
        assert f["end"] in ends, "flights must end at the end of a flight line"


def test_split_by_waypoint_limit():
    wps = grid_mission(400.0, spacing=10.0, photo=4.0)  # many waypoints, generous battery
    assert len(wps) > 200
    flights = plan_flights(wps, HOME, 10.0, 0, usable_seconds(600, 0))
    assert len(flights) >= 2
    assert all(f["waypoints"] <= 200 for f in flights)
    assert_covers_all(flights, len(wps))


def test_greedy_uses_few_flights():
    wps = grid_mission(400.0)
    usable = usable_seconds(15, 20)
    flights = plan_flights(wps, HOME, 2.0, 0, usable)
    # No two neighbouring flights could have been joined.
    for a, b in zip(flights, flights[1:]):
        joined = flight_seconds(wps[a["start"]:b["end"] + 1], HOME, 2.0)
        assert joined > usable or b["end"] - a["start"] + 1 > 200


def test_hover_adds_time_and_flights():
    wps = grid_mission(400.0)
    usable = usable_seconds(20, 20)
    plain = plan_flights(wps, HOME, 4.0, 0, usable)
    hovering = plan_flights(wps, HOME, 4.0, 5, usable)
    assert sum(f["seconds"] for f in hovering) > sum(f["seconds"] for f in plain)
    assert len(hovering) >= len(plain)


def test_line_too_long_is_cut_as_last_resort():
    # One 1 km line with Home in the middle: too long for one flight, but each half fits.
    wps = [wp(0, -500.0 + y * 10.0, photo=True, row=0) for y in range(101)]
    usable = 300.0
    assert flight_seconds(wps, (0.0, 0.0), 5.0) > usable
    flights = plan_flights(wps, (0.0, 0.0), 5.0, 0, usable)
    assert len(flights) == 2
    assert all(f["cut_line"] and f["fits"] for f in flights)
    assert all(f["seconds"] <= usable for f in flights)
    assert_covers_all(flights, len(wps))


def test_leftover_of_cut_line_joins_next_lines():
    long_line = [wp(0, -500.0 + y * 10.0, photo=True, row=0) for y in range(101)]
    short_line = [wp(20, 490.0 - y * 10.0, photo=True, row=1) for y in range(3)]
    wps = long_line + short_line
    flights = plan_flights(wps, (0.0, 0.0), 5.0, 0, 300.0)
    assert len(flights) == 2
    assert flights[-1]["end"] == len(wps) - 1
    assert flights[-1]["cut_line"]


def test_waypoint_that_cannot_fit_is_reported():
    wps = [wp(0, 5000.0, row=0)]  # 5 km from Home
    flights = plan_flights(wps, (0.0, 0.0), 2.0, 0, 60.0)
    assert len(flights) == 1 and not flights[0]["fits"]


def test_plan_empty():
    assert plan_flights([], HOME, 2.0, 0, 600.0) == []
