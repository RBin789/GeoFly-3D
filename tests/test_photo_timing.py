import pytest
from qgis.core import QgsPointXY

from geofly_qgis.core.cameras import CAMERA_PROFILES, image_size_px, spacing_for_camera
from geofly_qgis.core.photo_timing import (
    MAX_HOVER_S,
    check_mission,
    check_spacing,
    mission_photo_intervals,
    photo_interval_s,
    suggested_hover_s,
    suggested_speed_ms,
)

# --- photo format -------------------------------------------------------------


def test_4_3_is_unchanged_default():
    profile = CAMERA_PROFILES["litox1_48"]
    assert spacing_for_camera(100, 75, 75, profile) == spacing_for_camera(100, 75, 75, profile, "4:3")
    assert image_size_px(profile) == (8064, 6048)


def test_16_9_matches_lito_x1_48mp_test_photos():
    # The Lito X1 test flight's 48 MP 16:9 photos were 8064 x 4536 px.
    assert image_size_px(CAMERA_PROFILES["litox1_48"], "16:9") == (8064, 4536)
    assert image_size_px(CAMERA_PROFILES["litox1_12"], "16:9") == (4032, 2268)


def test_16_9_shortens_along_track_footprint_only():
    profile = CAMERA_PROFILES["litox1_12"]
    full = spacing_for_camera(100, 75, 75, profile, "4:3")
    wide = spacing_for_camera(100, 75, 75, profile, "16:9")
    assert wide["footprint_cross_m"] == pytest.approx(full["footprint_cross_m"])
    assert wide["line_spacing_m"] == pytest.approx(full["line_spacing_m"])
    assert wide["footprint_along_m"] == pytest.approx(full["footprint_along_m"] * 0.75)  # 9/16 vs 3/4
    assert wide["photo_spacing_m"] == pytest.approx(full["photo_spacing_m"] * 0.75)
    assert wide["gsd_cm_px"] == pytest.approx(full["gsd_cm_px"])  # cropping keeps pixel size
    assert (wide["image_w_px"], wide["image_h_px"]) == (4032, 2268)


def test_unknown_aspect():
    with pytest.raises(ValueError, match="Unknown photo format"):
        spacing_for_camera(100, 75, 75, CAMERA_PROFILES["litox1_12"], "1:1")


def test_every_profile_has_a_photo_interval():
    for key, profile in CAMERA_PROFILES.items():
        expected = 2.0 if profile["mode"] == "12 MP" else 5.0
        assert profile["min_photo_interval_s"] == expected, key


# --- spacing check ------------------------------------------------------------


def test_photo_interval():
    assert photo_interval_s(10.0, 2.0) == pytest.approx(5.0)
    assert photo_interval_s(10.0, 2.0, hover_s=3) == pytest.approx(8.0)
    assert photo_interval_s(1.0, 0.0) == pytest.approx(10.0)  # speed guard


def test_suggested_speed_rounds_down():
    assert suggested_speed_ms(10.0, 5.0) == 2.0
    assert suggested_speed_ms(4.3, 5.0) == 0.8  # 0.86 → 0.8, never rounded up
    assert suggested_speed_ms(10.0, 5.0, hover_s=3) == 5.0
    assert suggested_speed_ms(2.0, 5.0) is None  # would need 0.4 m/s, below the 0.5 m/s minimum
    assert suggested_speed_ms(10.0, 5.0, hover_s=5) is None  # hover alone already covers it


def test_suggested_hover_rounds_up():
    assert suggested_hover_s(4.3, 2.0, 5.0) == 3  # 2.15 s flying → needs 2.85 s more
    assert suggested_hover_s(10.0, 2.0, 5.0) == 0
    assert suggested_hover_s(1.0, 15.0, 40.0) is None  # over DJI Fly's 30 s limit
    assert suggested_hover_s(0.0, 2.0, MAX_HOVER_S) == MAX_HOVER_S


def test_lito_x1_test_flight_settings_are_flagged():
    """The first Lito X1 flight: 48 MP 16:9, 20 m, 80 % front overlap, 2 m/s → photos fired late."""
    profile = CAMERA_PROFILES["litox1_48"]
    calc = spacing_for_camera(20, 80, 70, profile, "16:9")
    check = check_spacing(calc["photo_spacing_m"], 2.0, 0, profile["min_photo_interval_s"])
    assert not check["ok"]
    assert check["interval_s"] == pytest.approx(1.6, abs=0.05)
    assert check["suggested_speed_ms"] == 0.6
    assert check["suggested_hover_s"] == 4
    fixed = check_spacing(calc["photo_spacing_m"], 2.0, check["suggested_hover_s"], 5.0)
    assert fixed["ok"]
    slowed = check_spacing(calc["photo_spacing_m"], check["suggested_speed_ms"], 0, 5.0)
    assert slowed["ok"]


def test_exact_minimum_is_ok():
    assert check_spacing(10.0, 2.0, 0, 5.0)["ok"]


# --- generated missions -------------------------------------------------------


def wp(x, photo):
    return {"point": QgsPointXY(x, 0.0), "photo": photo}


def test_mission_intervals_follow_route_between_photos():
    # NAV at 0, photos at 2 and 12, NAV at 20, photo at 30.
    wps = [wp(0, False), wp(2, True), wp(12, True), wp(20, False), wp(30, True)]
    assert mission_photo_intervals(wps, 2.0) == pytest.approx([5.0, 9.0])
    assert mission_photo_intervals(wps, 2.0, hover_s=1) == pytest.approx([6.0, 10.0])
    assert mission_photo_intervals([wp(0, True)], 2.0) == []


def test_check_mission_counts_short_gaps():
    wps = [wp(0, True), wp(4, True), wp(14, True), wp(16, True)]
    result = check_mission(wps, 2.0, 0, 5.0)
    assert result["pairs"] == 3
    assert result["too_short"] == 2
    assert result["shortest_s"] == pytest.approx(1.0)
    assert not result["ok"]
    assert check_mission(wps, 2.0, 4, 5.0)["ok"]
    empty = check_mission([], 2.0, 0, 5.0)
    assert empty["ok"] and empty["shortest_s"] is None
