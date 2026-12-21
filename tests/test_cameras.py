import pytest

from geofly_qgis.core.cameras import CAMERA_PROFILES, DRONE_MODES, profile_label, spacing_for_camera

REQUIRED_KEYS = ("drone", "mode", "sensor_w_mm", "sensor_h_mm", "focal_mm", "image_w_px", "image_h_px", "note")


def test_every_selectable_mode_has_a_profile():
    for drone, keys in DRONE_MODES.items():
        assert keys, drone
        for key in keys:
            assert key in CAMERA_PROFILES
            assert CAMERA_PROFILES[key]["drone"] == drone


@pytest.mark.parametrize("key", sorted(CAMERA_PROFILES))
def test_profiles_are_complete_and_positive(key):
    profile = CAMERA_PROFILES[key]
    for field in REQUIRED_KEYS:
        assert field in profile, field
    for field in ("sensor_w_mm", "sensor_h_mm", "focal_mm", "image_w_px", "image_h_px"):
        assert profile[field] > 0


def test_selectable_profiles_have_an_export_profile():
    for keys in DRONE_MODES.values():
        for key in keys:
            assert CAMERA_PROFILES[key].get("dji_profile")


def test_profile_label_is_the_mode():
    assert profile_label(CAMERA_PROFILES["litox1_48"]) == "48 MP"


def test_spacing_lito_x1_12mp_hand_worked():
    # 100 m AGL, 9.6 x 7.2 mm sensor, 6.72 mm lens, 4032 x 3024 px, 75 % / 75 %.
    calc = spacing_for_camera(100, 75, 75, CAMERA_PROFILES["litox1_12"])
    assert calc["footprint_cross_m"] == pytest.approx(142.857, abs=1e-3)
    assert calc["footprint_along_m"] == pytest.approx(107.143, abs=1e-3)
    assert calc["line_spacing_m"] == pytest.approx(35.714, abs=1e-3)
    assert calc["photo_spacing_m"] == pytest.approx(26.786, abs=1e-3)
    assert calc["gsd_x_cm_px"] == pytest.approx(3.5431, abs=1e-4)
    assert calc["gsd_y_cm_px"] == pytest.approx(3.5431, abs=1e-4)
    assert calc["gsd_cm_px"] == pytest.approx(3.5431, abs=1e-4)


def test_higher_resolution_mode_halves_gsd_not_footprint():
    low = spacing_for_camera(80, 70, 60, CAMERA_PROFILES["litox1_12"])
    high = spacing_for_camera(80, 70, 60, CAMERA_PROFILES["litox1_48"])
    assert high["footprint_cross_m"] == pytest.approx(low["footprint_cross_m"])
    assert high["line_spacing_m"] == pytest.approx(low["line_spacing_m"])
    assert high["gsd_cm_px"] == pytest.approx(low["gsd_cm_px"] / 2.0)


def test_spacing_scales_with_altitude():
    a = spacing_for_camera(50, 75, 75, CAMERA_PROFILES["mini5pro_12"])
    b = spacing_for_camera(100, 75, 75, CAMERA_PROFILES["mini5pro_12"])
    assert b["line_spacing_m"] == pytest.approx(2 * a["line_spacing_m"])
    assert b["gsd_cm_px"] == pytest.approx(2 * a["gsd_cm_px"])


def test_spacing_has_a_one_metre_floor():
    calc = spacing_for_camera(10, 95, 95, CAMERA_PROFILES["lito1_12"])
    assert calc["line_spacing_m"] == 1.0
    assert calc["photo_spacing_m"] == 1.0


def test_zero_overlap_spacing_equals_footprint():
    calc = spacing_for_camera(60, 0, 0, CAMERA_PROFILES["mini4pro_12"])
    assert calc["line_spacing_m"] == pytest.approx(calc["footprint_cross_m"])
    assert calc["photo_spacing_m"] == pytest.approx(calc["footprint_along_m"])


@pytest.mark.parametrize("field", ["focal_mm", "sensor_w_mm", "sensor_h_mm"])
def test_invalid_physical_parameters(field):
    profile = dict(CAMERA_PROFILES["litox1_12"], **{field: 0})
    with pytest.raises(ValueError, match="Invalid physical camera parameters"):
        spacing_for_camera(100, 75, 75, profile)


@pytest.mark.parametrize("field", ["image_w_px", "image_h_px"])
def test_invalid_resolution(field):
    profile = dict(CAMERA_PROFILES["litox1_12"], **{field: 0})
    with pytest.raises(ValueError, match="Invalid camera resolution"):
        spacing_for_camera(100, 75, 75, profile)


def test_every_profile_is_selectable():
    selectable = {key for keys in DRONE_MODES.values() for key in keys}
    assert set(CAMERA_PROFILES) == selectable
