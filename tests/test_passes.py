import re

import pytest
from qgis.core import QgsGeometry, QgsPointXY

from geofly_qgis.core.cameras import CAMERA_PROFILES, spacing_for_camera
from geofly_qgis.core.dji_exporter import DJI_FLY_PROFILES, export_kmz
from geofly_qgis.core.flight import generate_grid
from geofly_qgis.core.flight_time import FLIGHT_TIME_DEFAULTS as D, line_ranges, plan_flights, route_seconds
from geofly_qgis.core.mission import merge_waypoints
from geofly_qgis.core.passes import pass_label, plan_passes
from test_dji_exporter import fixed_time, read_kmz, sample_waypoints, waylines_text  # noqa: F401

X0, Y0 = 500000.0, 8000000.0
LITO = CAMERA_PROFILES["litox1_12"]
AREA = QgsGeometry.fromWkt(
    f"POLYGON(({X0} {Y0}, {X0 + 100} {Y0}, {X0 + 100} {Y0 + 100}, {X0} {Y0 + 100}, {X0} {Y0}))"
)


def settings(**changes):
    return dict({"altitude": 60.0, "front": 75, "side": 70, "angle": 0.0, "gimbal": -90, "cross": False}, **changes)


# --- planning -----------------------------------------------------------------------


@pytest.mark.parametrize("cross", [False, True])
def test_one_pass_is_the_same_route_as_before(cross):
    segments, wps = plan_passes(AREA, [settings(cross=cross)], LITO)
    calc = spacing_for_camera(60, 75, 70, LITO)
    old_segments, old = generate_grid(AREA, calc["line_spacing_m"], calc["photo_spacing_m"], 0.0, 1)
    if cross:
        s2, w2 = generate_grid(AREA, calc["line_spacing_m"], calc["photo_spacing_m"], 90.0, 2)
        old, old_segments = merge_waypoints(old, w2), old_segments + s2
    strip = [{k: v for k, v in w.items() if k not in ("pass", "gimbal")} for w in wps]
    assert strip == old
    assert len(segments) == len(old_segments)


def test_passes_are_joined_in_order():
    passes = [settings(), settings(altitude=40.0, gimbal=-45, cross=True), settings(angle=45.0)]
    segments, wps = plan_passes(AREA, passes, LITO)
    numbers = [w["pass"] for w in wps]
    assert numbers == sorted(numbers) and set(numbers) == {1, 2, 3}
    assert {w["gimbal"] for w in wps if w["pass"] == 2} == {-45}
    assert {w["gimbal"] for w in wps if w["pass"] != 2} == {-90}
    assert [sorted({w["grid"] for w in wps if w["pass"] == n}) for n in (1, 2, 3)] == [[1], [2, 3], [4]]
    assert {s["pass"] for s in segments} == {1, 2, 3}
    spacing = {n: min_photo_gap(wps, n) for n in (1, 2)}
    assert spacing[2] < spacing[1]  # the lower pass needs closer photos


def min_photo_gap(wps, number):
    photos = [w for w in wps if w["pass"] == number and w["photo"] and w["row"] == 0]
    a, b = photos[0]["point"], photos[1]["point"]
    return a.distance(b)


def test_no_passes():
    with pytest.raises(ValueError, match="at least one pass"):
        plan_passes(AREA, [], LITO)


def test_label():
    assert pass_label(2, settings(altitude=40.5, gimbal=-45, cross=True)) == (
        "2. 40.5 m, camera -45°, direction 0°, cross-grid"
    )


def test_identical_passes_still_split_between_lines():
    _, wps = plan_passes(AREA, [settings(), settings()], LITO)
    for w in wps:
        w["execute_h"] = 60.0
    ranges = line_ranges(wps)
    assert len(ranges) == len({(w["grid"], w["row"]) for w in wps})
    flights = plan_flights(wps, (X0, Y0), 2.0, 0, 400.0)
    assert len(flights) > 1 and not any(f["cut_line"] for f in flights)
    assert {f["end"] for f in flights} <= {end for _, end in ranges}


def test_height_change_between_passes_takes_time():
    def wp(x, h):
        return {"point": QgsPointXY(x, 0), "execute_h": h}
    assert route_seconds([wp(0, 20), wp(10, 20)], 5.0) == pytest.approx(2.0)
    assert route_seconds([wp(0, 20), wp(10, 50)], 5.0) == pytest.approx(30 / D["climb_ms"])
    assert route_seconds([wp(0, 50), wp(10, 20)], 5.0) == pytest.approx(30 / D["descent_ms"])
    assert route_seconds([wp(0, 20), wp(100, 26)], 5.0) == pytest.approx(20.0)  # gentle: no extra


# --- export -------------------------------------------------------------------------


def with_gimbals(gimbals):
    wps = sample_waypoints(len(gimbals))
    return [dict(w, gimbal=g) for w, g in zip(wps, gimbals)]


@pytest.mark.parametrize("profile", sorted(DJI_FLY_PROFILES))
@pytest.mark.parametrize("hover", [0, 3])
def test_same_gimbal_everywhere_is_identical_to_a_single_pass(tmp_path, fixed_time, profile, hover):  # noqa: F811
    a = export_kmz(str(tmp_path / "a"), sample_waypoints(12), 50.0, 5.0, -60, profile, hover)[0]
    b = export_kmz(str(tmp_path / "b"), with_gimbals([-60] * 12), 50.0, 5.0, -60, profile, hover)[0]
    assert read_kmz(a) == read_kmz(b)


def groups(text):
    """(waypoint, first index, last index, action, pitch) of every gimbal action, in file order."""
    found = []
    for idx, placemark in enumerate(re.findall(r"<Placemark>.*?</Placemark>", text, re.S)):
        for group in re.findall(r"<wpml:actionGroup>.*?</wpml:actionGroup>", placemark, re.S):
            first = int(re.search(r"StartIndex>(\d+)<", group).group(1))
            last = int(re.search(r"EndIndex>(\d+)<", group).group(1))
            for action, pitch in re.findall(
                r"ActuatorFunc>(gimbal\w+)<.*?gimbalPitchRotateAngle>(-?\d+)<", group, re.S
            ):
                found.append((idx, first, last, action, int(pitch)))
    return found


def test_native_tilt_changes_like_djifly(tmp_path):
    """DJI Fly turns the gimbal with gimbalEvenlyRotate over the leg from one waypoint to the next."""
    wps = with_gimbals([-90] * 4 + [-45] * 5 + [-90] * 3)
    text = waylines_text(export_kmz(str(tmp_path / "m"), wps, 50.0, 5.0, dji_profile="litox1", hover_s=2)[0])
    assert groups(text) == [
        (0, 0, 0, "gimbalRotate", -90), (0, 0, 3, "gimbalEvenlyRotate", -90),
        (3, 3, 4, "gimbalEvenlyRotate", -45),
        (4, 4, 4, "gimbalRotate", -45), (4, 4, 8, "gimbalEvenlyRotate", -45),
        (8, 8, 9, "gimbalEvenlyRotate", -90),
        (9, 9, 9, "gimbalRotate", -90), (9, 9, 11, "gimbalEvenlyRotate", -90),
    ]
    assert [int(p) for p in re.findall(r"waypointGimbalPitchAngle>(-?\d+)<", text)] == [w["gimbal"] for w in wps]
    for tag in ("actionId", "actionGroupId"):
        ids = re.findall(rf"<wpml:{tag}>(\d+)<", text)
        assert len(ids) == len(set(ids)), tag
    import xml.etree.ElementTree as ET
    ET.fromstring(text)


def test_legacy_sets_gimbal_at_each_pass_start(tmp_path):
    wps = with_gimbals([-90] * 4 + [-45] * 5)
    text = waylines_text(export_kmz(str(tmp_path / "m"), wps, 50.0, 5.0, dji_profile="mini4pro")[0])
    assert groups(text) == [(0, 0, 0, "gimbalRotate", -90), (4, 4, 4, "gimbalRotate", -45)]
    fifth = re.findall(r"<Placemark>.*?</Placemark>", text, re.S)[4]
    funcs = re.findall(r"ActuatorFunc>(\w+)<", fifth)
    assert funcs[:2] == ["gimbalRotate", "hover"]  # settles before any photo


def test_each_split_flight_starts_at_its_own_tilt(tmp_path):
    wps = with_gimbals([-90] * 4 + [-45] * 6)
    outputs = export_kmz(str(tmp_path / "m"), wps, 50.0, 5.0, dji_profile="litox1", chunks=[wps[:6], wps[6:]])
    assert groups(waylines_text(outputs[1])) == [(0, 0, 0, "gimbalRotate", -45), (0, 0, 3, "gimbalEvenlyRotate", -45)]
