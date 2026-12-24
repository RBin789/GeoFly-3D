"""Tests for the DJI Fly KMZ exporter.

The golden files in tests/golden/ hold the exact text inside every KMZ for each
profile. Any change that alters them must be intentional. To regenerate after an
intended change, run:  UPDATE_GOLDEN=1 ./run_tests.sh tests/test_dji_exporter.py
"""

import math
import os
import re
import zipfile

import pytest

from geofly_qgis.core.dji_exporter import (
    DJI_FLY_PROFILES,
    MAX_WAYPOINTS_PER_KMZ,
    export_kmz,
    separate_global_speed,
    get_dji_fly_profile,
    validate_waypoints,
)

GOLDEN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden")
UPDATE = os.environ.get("UPDATE_GOLDEN") == "1"


def sample_waypoints(n):
    return [
        {
            "lon": -47.9 + i * 1e-4,
            "lat": -15.8 + math.sin(i) * 1e-4,
            "execute_h": 110.0 + (i % 7) * 0.37,
            "photo": i % 3 != 0,
        }
        for i in range(n)
    ]


def read_kmz(path):
    with zipfile.ZipFile(path) as z:
        return {name: z.read(name).decode("utf-8") for name in z.namelist()}


@pytest.mark.parametrize("count", [5, 250])
@pytest.mark.parametrize("profile", sorted(DJI_FLY_PROFILES))
def test_kmz_matches_golden(tmp_path, fixed_time, profile, count):
    outputs = export_kmz(str(tmp_path / "mission"), sample_waypoints(count), 110.0, 6.0, -90, dji_profile=profile)
    case_dir = os.path.join(GOLDEN_DIR, f"{profile}_{count}")
    for part, path in enumerate(outputs, start=1):
        for name, text in read_kmz(path).items():
            golden = os.path.join(case_dir, f"part_{part:02d}", name)
            if UPDATE:
                os.makedirs(os.path.dirname(golden), exist_ok=True)
                with open(golden, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
            with open(golden, encoding="utf-8", newline="") as f:
                assert text == f.read(), f"{profile}_{count} part {part}: {name} differs from golden"
    expected_parts = len([d for d in os.listdir(case_dir) if d.startswith("part_")])
    assert len(outputs) == expected_parts


@pytest.mark.parametrize("profile", sorted(DJI_FLY_PROFILES))
def test_kmz_folder_layout(tmp_path, profile):
    path = export_kmz(str(tmp_path / "m"), sample_waypoints(3), 50.0, 5.0, dji_profile=profile)[0]
    names = set(read_kmz(path))
    if DJI_FLY_PROFILES[profile]["format"] == "native_djifly_102":
        assert names == {"wpmz/template.kml", "wpmz/waylines.wpml"}
    else:
        assert names == {"template.kml", "waylines.wpml"}


def test_single_file_keeps_name(tmp_path):
    outputs = export_kmz(str(tmp_path / "mission.kmz"), sample_waypoints(MAX_WAYPOINTS_PER_KMZ), 50.0, 5.0)
    assert [os.path.basename(p) for p in outputs] == ["mission.kmz"]


def test_split_into_parts(tmp_path):
    outputs = export_kmz(str(tmp_path / "mission"), sample_waypoints(MAX_WAYPOINTS_PER_KMZ * 2 + 1), 50.0, 5.0)
    assert [os.path.basename(p) for p in outputs] == ["mission_part_01.kmz", "mission_part_02.kmz", "mission_part_03.kmz"]
    last = read_kmz(outputs[-1])["waylines.wpml"]
    assert last.count("<Placemark>") == 1


@pytest.mark.parametrize("profile", sorted(DJI_FLY_PROFILES))
def test_photo_actions_match_photo_waypoints(tmp_path, profile):
    wps = sample_waypoints(12)
    path = export_kmz(str(tmp_path / "m"), wps, 50.0, 5.0, dji_profile=profile)[0]
    text = [v for k, v in read_kmz(path).items() if k.endswith("waylines.wpml")][0]
    assert text.count("<wpml:actionActuatorFunc>takePhoto<") == sum(w["photo"] for w in wps)
    assert text.count("<Placemark>") == len(wps)


@pytest.mark.parametrize("profile", sorted(DJI_FLY_PROFILES))
def test_gimbal_pitch_is_written(tmp_path, profile):
    path = export_kmz(str(tmp_path / "m"), sample_waypoints(3), 50.0, 5.0, gimbal_pitch=-45, dji_profile=profile)[0]
    text = [v for k, v in read_kmz(path).items() if k.endswith("waylines.wpml")][0]
    assert "<wpml:gimbalPitchRotateAngle>-45</wpml:gimbalPitchRotateAngle>" in text


def test_drone_enum_values():
    assert get_dji_fly_profile("mini4pro")["drone_enum"] == 67
    for key in ("mini5pro", "mini3pro", "litox1", "lito1"):
        assert get_dji_fly_profile(key)["drone_enum"] == 68


def test_unknown_profile():
    with pytest.raises(ValueError, match="Unknown DJI Fly profile"):
        get_dji_fly_profile("phantom")
    with pytest.raises(ValueError, match="Unknown DJI Fly profile"):
        export_kmz("/nonexistent/x", sample_waypoints(2), 50.0, 5.0, dji_profile="phantom")


def test_validate_accepts_good_waypoints():
    validate_waypoints(sample_waypoints(3))


@pytest.mark.parametrize(
    "change, message",
    [
        ({"lat": None}, "missing field lat"),
        ({"execute_h": float("nan")}, "invalid field execute_h"),
        ({"lon": float("inf")}, "invalid field lon"),
        ({"lat": 91.0}, "invalid coordinates"),
        ({"lon": -181.0}, "invalid coordinates"),
        ({"execute_h": 1.99}, "executeHeight below 2 m"),
    ],
)
def test_validate_rejects_bad_waypoints(change, message):
    wps = sample_waypoints(3)
    wps[1].update(change)
    with pytest.raises(ValueError, match=f"Waypoint 1: {message}"):
        validate_waypoints(wps)


def test_validate_rejects_empty():
    with pytest.raises(ValueError, match="no waypoints"):
        validate_waypoints([])


# --- hover at photo points --------------------------------------------------------


def waylines_text(path):
    return [v for k, v in read_kmz(path).items() if k.endswith("waylines.wpml")][0]


@pytest.mark.parametrize("profile", sorted(DJI_FLY_PROFILES))
def test_hover_zero_is_identical_to_default(tmp_path, fixed_time, profile):
    wps = sample_waypoints(12)
    a = export_kmz(str(tmp_path / "a"), wps, 50.0, 5.0, dji_profile=profile)[0]
    b = export_kmz(str(tmp_path / "b"), wps, 50.0, 5.0, dji_profile=profile, hover_s=0)[0]
    assert read_kmz(a) == read_kmz(b)


@pytest.mark.parametrize("profile", sorted(DJI_FLY_PROFILES))
def test_hover_added_to_every_photo_waypoint(tmp_path, profile):
    wps = sample_waypoints(12)
    text = waylines_text(export_kmz(str(tmp_path / "m"), wps, 50.0, 5.0, dji_profile=profile, hover_s=4)[0])
    photos = sum(w["photo"] for w in wps)
    extra = 1 if DJI_FLY_PROFILES[profile]["format"] == "legacy_geofly" else 0  # legacy first-waypoint hover
    assert text.count("<wpml:hoverTime>4</wpml:hoverTime>") == photos
    assert text.count("<wpml:actionActuatorFunc>hover<") == photos + extra
    for placemark in re.findall(r"<Placemark>.*?</Placemark>", text, re.S):
        assert ("takePhoto" in placemark) == ("<wpml:hoverTime>4<" in placemark)


def test_native_hover_layout_matches_djifly(tmp_path):
    """Lito X1 reference mission made in DJI Fly: hover sits in the photo's parallel group, whole seconds."""
    text = waylines_text(export_kmz(str(tmp_path / "m"), sample_waypoints(6), 50.0, 5.0, dji_profile="litox1", hover_s=3)[0])
    group = re.search(r"<wpml:actionGroup>(?:(?!</wpml:actionGroup>).)*takePhoto.*?</wpml:actionGroup>", text, re.S).group(0)
    assert "<wpml:actionGroupMode>parallel</wpml:actionGroupMode>" in group
    assert re.search(
        r"<wpml:actionActuatorFunc>hover</wpml:actionActuatorFunc>\s*<wpml:actionActuatorFuncParam>\s*"
        r"<wpml:hoverTime>3</wpml:hoverTime>\s*</wpml:actionActuatorFuncParam>", group
    )
    ids = re.findall(r"<wpml:actionId>(\d+)</wpml:actionId>", text)
    assert len(ids) == len(set(ids)), "action ids must be unique"


def test_legacy_hover_follows_photo_in_sequence(tmp_path):
    text = waylines_text(export_kmz(str(tmp_path / "m"), sample_waypoints(6), 50.0, 5.0, dji_profile="mini4pro", hover_s=2)[0])
    for placemark in re.findall(r"<Placemark>.*?</Placemark>", text, re.S):
        if "takePhoto" in placemark:
            funcs = re.findall(r"<wpml:actionActuatorFunc>(\w+)<", placemark)
            assert funcs[-2:] == ["takePhoto", "hover"]
            ids = re.findall(r"<wpml:actionId>(\d+)<", placemark)
            assert len(ids) == len(set(ids))


@pytest.mark.parametrize("hover", [-1, 31, 2.5])
def test_hover_must_be_whole_seconds_in_range(tmp_path, hover):
    with pytest.raises(ValueError, match="Hover time must be a whole number"):
        export_kmz(str(tmp_path / "m"), sample_waypoints(3), 50.0, 5.0, dji_profile="litox1", hover_s=hover)


# --- planned flights as parts --------------------------------------------------------


def test_chunks_are_written_as_separate_flights(tmp_path):
    wps = sample_waypoints(10)
    outputs = export_kmz(str(tmp_path / "m"), wps, 50.0, 5.0, dji_profile="litox1", chunks=[wps[:3], wps[3:]])
    assert [os.path.basename(p) for p in outputs] == ["m_part_01.kmz", "m_part_02.kmz"]
    assert waylines_text(outputs[0]).count("<Placemark>") == 3
    assert waylines_text(outputs[1]).count("<Placemark>") == 7
    # Each flight starts by setting the gimbal, like a mission of its own.
    assert "gimbalRotate" in re.findall(r"<Placemark>.*?</Placemark>", waylines_text(outputs[1]), re.S)[0]


def test_single_chunk_keeps_plain_name(tmp_path):
    wps = sample_waypoints(5)
    outputs = export_kmz(str(tmp_path / "m"), wps, 50.0, 5.0, dji_profile="litox1", chunks=[wps])
    assert [os.path.basename(p) for p in outputs] == ["m.kmz"]


def test_one_chunk_matches_default_export(tmp_path, fixed_time):
    wps = sample_waypoints(50)
    a = export_kmz(str(tmp_path / "a"), wps, 50.0, 5.0, dji_profile="litox1")[0]
    b = export_kmz(str(tmp_path / "b"), wps, 50.0, 5.0, dji_profile="litox1", chunks=[wps])[0]
    assert read_kmz(a) == read_kmz(b)


@pytest.mark.parametrize(
    "chunks, message",
    [
        ([], "no waypoints"),
        ([[]], "Flight 1 has no waypoints"),
        ([sample_waypoints(201)], "Flight 1 has 201 waypoints"),
    ],
)
def test_bad_chunks(tmp_path, chunks, message):
    with pytest.raises(ValueError, match=message):
        export_kmz(str(tmp_path / "m"), sample_waypoints(3), 50.0, 5.0, dji_profile="litox1", chunks=chunks)


# --- speeds of their own -------------------------------------------------------------


def speeds(path):
    files = read_kmz(path)
    values = {name: re.findall(r"<wpml:globalTransitionalSpeed>(.*?)<", text) for name, text in files.items()}
    return values, re.findall(r"<wpml:waypointSpeed>(.*?)<", waylines_text(path))


def test_own_speeds_change_only_the_global_speed(tmp_path, fixed_time):
    wps = sample_waypoints(6)
    wps[4]["speed"] = 2.2
    plain = export_kmz(str(tmp_path / "a"), wps, 50.0, 2.1, dji_profile="litox1")[0]
    own = export_kmz(str(tmp_path / "b"), wps, 50.0, 2.1, dji_profile="litox1", own_speeds=True)[0]
    assert speeds(own)[0] == {"wpmz/template.kml": ["2.3"], "wpmz/waylines.wpml": ["2.3"]}
    assert speeds(own)[1] == ["2.1"] * 4 + ["2.2", "2.1"]
    changed = {name: text.replace("Speed>2.3<", "Speed>2.1<") for name, text in read_kmz(own).items()}
    assert changed == read_kmz(plain)


@pytest.mark.parametrize("speed, expected", [(15.0, 14.9), (0.5, 0.6)])
def test_own_speeds_stay_within_dji_limits(speed, expected):
    assert separate_global_speed(sample_waypoints(3), speed) == expected


def test_own_speeds_not_for_mini4pro(tmp_path):
    with pytest.raises(ValueError, match="Mini 4 Pro"):
        export_kmz(str(tmp_path / "m"), sample_waypoints(3), 50.0, 5.0, dji_profile="mini4pro", own_speeds=True)
