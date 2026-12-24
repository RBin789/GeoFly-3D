import math
import re

import pytest
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProject

from geofly_qgis.core.cameras import CAMERA_PROFILES
from geofly_qgis.core.clearance import SurfaceRaster, apply_clearance
from geofly_qgis.core.dji_exporter import export_kmz
from geofly_qgis.core.flight_time import plan_flights, route_seconds
from geofly_qgis.core.mission import export_points
from geofly_qgis.core.orbits import (
    aim_height,
    apply_orbit_heights,
    building_ground,
    default_orbits,
    orbit_speed_ms,
    orbit_warnings,
    outline_centre_and_reach,
    photo_gap_m,
    reaim_raised_orbits,
    reaimed_gimbal,
    set_orbit_speeds,
)
from geofly_qgis.core.passes import pass_label, plan_passes
from geofly_qgis.core.photo_timing import check_mission
from geofly_qgis.core.terrain import apply_constant_height
from test_clearance import ground, put, write_raster
from test_dji_exporter import read_kmz

X0, Y0 = 500000.0, 8000000.0
LITO = CAMERA_PROFILES["litox1_12"]
CENTRE = QgsPointXY(X0 + 100, Y0 + 100)
HOME = QgsPointXY(X0 + 100, Y0 + 20)  # due south of the building
AREA = QgsGeometry.fromWkt(
    f"POLYGON(({X0 + 60} {Y0 + 60}, {X0 + 140} {Y0 + 60}, {X0 + 140} {Y0 + 140}, {X0 + 60} {Y0 + 140}, {X0 + 60} {Y0 + 60}))"
)
GRID = {"altitude": 40.0, "front": 75, "side": 70, "angle": 0.0, "gimbal": -90, "cross": False}


def mission(passes, home=HOME, speed=4.0):
    _, wps = plan_passes(AREA, passes, LITO, building=CENTRE, home=home)
    for number, p in enumerate(passes, start=1):
        if "altitude" in p:
            apply_constant_height([w for w in wps if w["pass"] == number], p["altitude"])
    apply_orbit_heights(wps, passes)
    set_orbit_speeds(wps, passes, speed, 0, LITO["min_photo_interval_s"])
    return wps


def from_centre(wp):
    return wp["point"].x() - CENTRE.x(), wp["point"].y() - CENTRE.y()


# --- defaults -----------------------------------------------------------------------


def test_defaults_for_a_house():
    orbits = default_orbits(11.0, 20.0)
    assert [(o["height"], o["gimbal"], o["radius"], o["step"]) for o in orbits] == [
        (30.0, -55, 20.0, 10), (18.0, -35, 20.0, 10), (8.0, -15, 20.0, 10),
    ]
    assert pass_label(2, orbits[0]) == "2. Orbit 30 m, camera -55°, radius 20 m"


def test_outline_gives_centre_and_reach():
    centre, reach = outline_centre_and_reach(QgsGeometry.fromWkt("POLYGON((0 0, 12 0, 12 10, 0 10, 0 0))"))
    assert (centre.x(), centre.y()) == pytest.approx((6, 5))
    assert reach == pytest.approx(math.hypot(6, 5))


# --- route --------------------------------------------------------------------------


def test_ring_shape_start_and_direction():
    wps = mission([default_orbits(11.0)[0]])
    assert len(wps) == 36 and all(w["photo"] for w in wps)
    assert all(math.hypot(*from_centre(w)) == pytest.approx(20) for w in wps)
    assert from_centre(wps[0]) == pytest.approx((0, -20)), "starts at the point nearest Home"
    assert from_centre(wps[9]) == pytest.approx((-20, 0)), "a quarter later it is west: clockwise"
    assert {(w["poi"].x(), w["poi"].y()) for w in wps} == {(CENTRE.x(), CENTRE.y())}


def test_grids_come_first_then_orbits_from_the_top():
    low, high = dict(default_orbits(11.0)[2]), default_orbits(11.0)[0]
    wps = mission([low, GRID, high])
    order = list(dict.fromkeys(w["pass"] for w in wps))
    assert order == [2, 3, 1]
    assert len({(w["grid"], w["row"]) for w in wps if w["pass"] != 2}) == 2


def test_drone_comes_down_beside_the_building_not_across_it():
    wps = mission([GRID, dict(default_orbits(11.0)[2])])
    first = next(i for i, w in enumerate(wps) if w["pass"] == 2)
    entry, start = wps[first], wps[first + 1]
    assert not entry["photo"] and entry["execute_h"] == 40.0 == wps[first - 1]["execute_h"]
    assert start["execute_h"] == 8.0
    assert entry["point"].distance(start["point"]) == pytest.approx(photo_gap_m(default_orbits(11.0)[2]))


def test_orbits_need_a_building_and_a_grid_needs_an_area():
    orbit = default_orbits(11.0)[0]
    with pytest.raises(ValueError, match="building"):
        plan_passes(None, [orbit], LITO)
    with pytest.raises(ValueError, match="polygon"):
        plan_passes(None, [GRID, orbit], LITO, building=CENTRE, home=HOME)
    assert plan_passes(None, [orbit], LITO, building=CENTRE, home=HOME)[1]


def test_heights_follow_the_ground_at_the_building(tmp_path, utm_crs):
    values = ground()
    put(values, 60, 60, 80, 80, 56.0)  # the building stands 6 m above Home
    raster = write_raster(tmp_path / "dtm.tif", values)
    orbit = default_orbits(11.0)[1]
    _, wps = plan_passes(None, [orbit], LITO, building=CENTRE, home=HOME)
    assert apply_orbit_heights(wps, [orbit], raster, utm_crs, HOME) == pytest.approx(50.0)
    assert {w["execute_h"] for w in wps} == {24.0}
    put(values, 118, 95, 5, 10, 75.0)  # a bank on the east side, higher than the orbit
    raster = write_raster(tmp_path / "bank.tif", values)
    with pytest.raises(ValueError, match="ground"):
        apply_orbit_heights(wps, [orbit], raster, utm_crs, HOME)


def test_roof_in_the_raster_does_not_raise_the_orbits(tmp_path, utm_crs):
    values = ground()
    put(values, 94, 95, 12, 10, 59.0)  # a 9 m house on ground level with Home
    dsm = write_raster(tmp_path / "dsm.tif", values)
    outline = QgsGeometry.fromWkt(
        f"POLYGON(({X0 + 94} {Y0 + 95}, {X0 + 106} {Y0 + 95}, {X0 + 106} {Y0 + 105}, {X0 + 94} {Y0 + 105}, {X0 + 94} {Y0 + 95}))"
    )
    orbits = default_orbits(9.0)
    for building in (None, QgsGeometry.fromPointXY(CENTRE), outline):
        assert building_ground(dsm, utm_crs, CENTRE, building) == pytest.approx((50.0, 9.0))
        _, wps = plan_passes(None, orbits, LITO, building=CENTRE, home=HOME)
        apply_orbit_heights(wps, orbits, dsm, utm_crs, HOME, building)
        assert sorted({w["execute_h"] for w in wps}) == [6.0, 16.0, 28.0]


def test_bare_ground_is_read_at_the_centre(tmp_path, utm_crs):
    values = ground()
    put(values, 90, 90, 20, 20, 51.5)  # a low mound under the house
    dtm = write_raster(tmp_path / "dtm.tif", values)
    assert building_ground(dtm, utm_crs, CENTRE) == (51.5, 0.0)


def test_treetops_in_the_raster_are_left_to_the_obstacle_check(tmp_path, utm_crs):
    values = ground()
    put(values, 94, 95, 12, 10, 59.0)
    put(values, 118, 98, 4, 4, 58.0)  # an 8 m tree on the lowest orbit
    layer = write_raster(tmp_path / "dsm.tif", values)
    orbits = default_orbits(9.0)
    _, wps = plan_passes(None, orbits, LITO, building=CENTRE, home=HOME)
    with pytest.raises(ValueError, match="bare-ground DTM"):
        apply_orbit_heights(wps, orbits, layer, utm_crs, HOME)
    apply_orbit_heights(wps, orbits, layer, utm_crs, HOME, obstacles_checked=True)
    report = apply_clearance(wps, SurfaceRaster(layer, utm_crs), (HOME.x(), HOME.y()), 10.0)
    assert report["min_clearance"] >= 10.0


# --- speed, timing, battery -----------------------------------------------------------


def test_orbits_slow_down_only_when_needed():
    orbit = default_orbits(11.0)[0]
    assert orbit_speed_ms(orbit, 6.0, 0, 2.0) == 1.2
    assert orbit_speed_ms(orbit, 6.0, 0, 5.0) == 0.6
    assert orbit_speed_ms(orbit, 1.0, 0, 2.0) == 1.0
    assert orbit_speed_ms(orbit, 6.0, 3, 2.0) == 6.0  # hovering already gives the camera its time


def test_orbit_photos_keep_up_and_time_uses_the_slower_speed():
    orbits = default_orbits(11.0)
    wps = mission([GRID] + orbits, speed=3.0)
    assert check_mission(wps, 3.0, 0, LITO["min_photo_interval_s"])["ok"]
    ring = [w for w in wps if w["pass"] == 2 and w["photo"]]
    assert route_seconds(ring, 3.0) == pytest.approx(35 * photo_gap_m(orbits[0]) / 1.2, abs=1)
    assert {w.get("speed") for w in wps if w["pass"] == 1} == {None}


def test_split_happens_between_rings():
    wps = mission(default_orbits(11.0))
    whole = plan_flights(wps, (HOME.x(), HOME.y()), 4.0, 0, 3600)
    assert len(whole) == 1
    split = plan_flights(wps, (HOME.x(), HOME.y()), 4.0, 0, 330)
    assert [f["start"] for f in split] == [0, 72] and not any(f["cut_line"] for f in split)
    many = [dict(o, step=4) for o in default_orbits(11.0)]  # 90 photos per ring
    by_count = plan_flights(mission(many), (HOME.x(), HOME.y()), 4.0, 0, 36000)
    assert [f["waypoints"] for f in by_count] == [180, 90]


# --- obstacles ----------------------------------------------------------------------


def test_raised_ring_stays_level_and_keeps_its_aim(tmp_path, utm_crs):
    values = ground()
    put(values, 94, 95, 12, 10, 61.0)     # the house, 11 m
    put(values, 118, 98, 4, 4, 65.0)      # a 15 m tree on the ring's east side
    surface = SurfaceRaster(write_raster(tmp_path / "dsm.tif", values), utm_crs)
    passes = default_orbits(11.0)
    wps = mission(passes)
    report = apply_clearance(wps, surface, (HOME.x(), HOME.y()), 10.0)
    heights = {n: {w["execute_h"] for w in wps if w["pass"] == n} for n in (1, 2, 3)}
    assert heights == {1: {30.0}, 2: {25.0}, 3: {25.0}}
    assert report["min_clearance"] >= 10.0
    raised = reaim_raised_orbits(wps, passes)
    assert [(r["number"], r["raised_m"]) for r in raised] == [(2, 7.0), (3, 17.0)]
    gimbal = {w["gimbal"] for w in wps if w["pass"] == 3}
    assert gimbal == {raised[1]["gimbal"]}
    # The camera still meets the building's middle axis at the same height.
    before = 8.0 - 20 * math.tan(math.radians(15))
    after = 25.0 - 20 * math.tan(math.radians(-gimbal.pop()))
    assert after == pytest.approx(before, abs=0.6)


def test_orbits_raised_to_the_same_height_are_reported():
    passes = default_orbits(11.0)
    wps = mission(passes)
    for wp in wps:
        wp["execute_h"] = max(wp["execute_h"], 17.0)
    found = orbit_warnings(wps, passes, [{"start": 0}], CENTRE, HOME)
    assert len(found) == 1 and found[0].startswith("Orbits 2, 3 fly at almost the same height")


def test_reaiming_for_a_new_radius():
    assert reaimed_gimbal(-45, 20, new_radius=40) == -27
    assert reaimed_gimbal(-90, 20, rise=5) == -90


def test_warnings():
    passes = default_orbits(11.0)
    wps = mission(passes)
    flights = plan_flights(wps, (HOME.x(), HOME.y()), 4.0, 0, 3600)
    assert orbit_warnings(wps, passes, flights, CENTRE, HOME, 7.8, 11.0) == []
    assert "Home is inside" in orbit_warnings(wps, passes, flights, CENTRE, CENTRE)[0]
    half_way = [{"start": 0}, {"start": 18}]
    assert "partway" in orbit_warnings(wps, passes, half_way, CENTRE, HOME)[0]
    close = orbit_warnings(wps, passes, flights, CENTRE, HOME, 18.0, 11.0)
    assert len(close) == 1 and close[0].startswith("Orbit 3 passes 2 m"), "higher rings are above the roof"
    assert "crosses" in orbit_warnings(wps, passes, flights, CENTRE, HOME, 25.0, 11.0)[0]


# --- KMZ ----------------------------------------------------------------------------


def exported(tmp_path, wps, profile="litox1"):
    to_wgs = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem("EPSG:32723"), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance()
    )
    data = export_points(wps, to_wgs)
    path = export_kmz(str(tmp_path / "m"), data, 40.0, 4.0, dji_profile=profile)[0]
    return data, read_kmz(path)["wpmz/waylines.wpml"]


def test_kmz_faces_the_building_as_dji_fly_writes_it(tmp_path):
    wps = mission([GRID, default_orbits(11.0)[0]])
    data, text = exported(tmp_path, wps)
    placemarks = re.findall(r"<Placemark>.*?</Placemark>", text, re.S)
    assert len(placemarks) == len(wps)
    to_wgs = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem("EPSG:32723"), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance()
    )
    building = to_wgs.transform(CENTRE)
    for wp, mark in zip(wps, placemarks):
        block = re.search(r"<wpml:waypointHeadingParam>(.*?)</wpml:waypointHeadingParam>", mark, re.S).group(1)
        values = dict(re.findall(r"<wpml:(\w+)>(.*?)</wpml", block))
        speed = re.search(r"<wpml:waypointSpeed>(.*?)<", mark).group(1)
        if wp["pass"] == 1:
            assert values["waypointHeadingMode"] == "followWayline"
            assert values["waypointPoiPoint"] == "0.000000,0.000000,0.000000"
            assert speed == "4.0"
        else:
            assert values == {
                "waypointHeadingMode": "towardPOI", "waypointHeadingAngle": "0",
                "waypointPoiPoint": f'{building.y():.6f},{building.x():.6f},{wp["execute_h"] - 20 * math.tan(math.radians(55)):.6f}',
                "waypointHeadingAngleEnable": "1", "waypointHeadingPathMode": "followBadArc",
                "waypointHeadingPoiIndex": "0",
            }
            assert speed == "1.2"
    assert "<wpml:gimbalPitchRotateAngle>-55<" in text


def test_point_to_face_gives_the_planned_tilt(tmp_path):
    passes = default_orbits(11.0)
    wps = mission(passes)
    data, _ = exported(tmp_path, wps)
    for wp, item in zip(wps, data):
        tilt = math.degrees(math.atan2(item["poi"]["h"] - item["execute_h"], 20.0))
        assert tilt == pytest.approx(passes[wp["pass"] - 1]["gimbal"], abs=0.01)


def test_raised_orbit_faces_the_same_spot(tmp_path):
    passes = default_orbits(11.0)[:1]
    wps = mission(passes)
    before = aim_height(wps[0])
    for wp in wps:
        wp["execute_h"] += 7.0
        wp["raised_m"] = 7.0
    reaim_raised_orbits(wps, passes)
    assert aim_height(wps[0]) == pytest.approx(before, abs=0.6)


def test_aim_height_for_level_and_straight_down_cameras():
    wp = dict(mission(default_orbits(11.0))[0])
    assert aim_height(dict(wp, gimbal=0)) == pytest.approx(wp["execute_h"])
    assert aim_height(dict(wp, gimbal=-90)) == aim_height(dict(wp, gimbal=-85))


def test_grid_part_is_written_the_same_with_and_without_an_orbit(tmp_path, fixed_time):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    _, alone = exported(tmp_path / "a", mission([GRID]))
    _, both = exported(tmp_path / "b", mission([GRID, default_orbits(11.0)[0]]))
    strip = lambda t: [re.sub(r"\s*<wpml:actionGroup>.*</wpml:actionGroup>", "", m, flags=re.S)
                       for m in re.findall(r"<Placemark>.*?</Placemark>", t, re.S)]
    grid_marks = strip(alone)
    assert strip(both)[:len(grid_marks)] == grid_marks


def test_mini4pro_refuses_orbits(tmp_path):
    with pytest.raises(ValueError, match="Mini 4 Pro"):
        exported(tmp_path, mission([default_orbits(11.0)[0]]), "mini4pro")
