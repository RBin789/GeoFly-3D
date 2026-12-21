import pytest
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject

from geofly_qgis.core.mission import export_points, merge_waypoints, mission_stats

X0, Y0 = 500000.0, 8000000.0


def wp(x, y, photo=False, h=50.0):
    return {"point": QgsPointXY(X0 + x, Y0 + y), "photo": photo, "execute_h": h}


def test_merge_drops_duplicate_at_transition():
    first = [wp(0, 0), wp(10, 0)]
    second = [wp(10.01, 0), wp(10, 10)]
    merged = merge_waypoints(first, second)
    assert len(merged) == 3
    assert merged[-1] is second[1]


def test_merge_keeps_distinct_transition():
    first = [wp(0, 0), wp(10, 0)]
    second = [wp(10.1, 0), wp(10, 10)]
    assert len(merge_waypoints(first, second)) == 4


def test_merge_does_not_modify_inputs():
    first = [wp(0, 0)]
    second = [wp(0, 0), wp(5, 5)]
    merge_waypoints(first, second)
    assert len(first) == 1 and len(second) == 2


@pytest.mark.parametrize("first, second, count", [([], [], 0), ([wp(0, 0)], [], 1), ([], [wp(0, 0)], 1)])
def test_merge_empty(first, second, count):
    assert len(merge_waypoints(first, second)) == count


def test_mission_stats():
    wps = [wp(0, 0), wp(300, 0, photo=True), wp(300, 400, photo=True)]
    stats = mission_stats(wps, 5.0)
    assert stats["waypoints"] == 3
    assert stats["photos"] == 2
    assert stats["distance_m"] == pytest.approx(700.0)
    assert stats["minutes"] == pytest.approx(700.0 / 5.0 / 60.0)
    assert stats["kmz_parts"] == 1


@pytest.mark.parametrize("count, parts", [(0, 0), (1, 1), (200, 1), (201, 2), (400, 2), (401, 3)])
def test_mission_stats_kmz_parts(count, parts):
    wps = [wp(i, 0) for i in range(count)]
    assert mission_stats(wps, 5.0)["kmz_parts"] == parts


def test_mission_stats_guards_zero_speed():
    stats = mission_stats([wp(0, 0), wp(6, 0)], 0.0)
    assert stats["minutes"] == pytest.approx(6.0 / 0.1 / 60.0)


def test_export_points(utm_crs):
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    to_wgs = QgsCoordinateTransform(utm_crs, wgs84, QgsProject.instance())
    data = export_points([wp(0, 0, photo=True, h=61), wp(100, 0)], to_wgs)
    assert data[0]["photo"] is True and data[1]["photo"] is False
    assert data[0]["execute_h"] == 61.0
    # Easting 500000 is the central meridian of UTM zone 23 (45° W); 2000 km south of the equator ≈ 18.1° S.
    assert data[0]["lon"] == pytest.approx(-45.0, abs=1e-9)
    assert -18.2 < data[0]["lat"] < -18.0
    assert data[1]["lon"] > data[0]["lon"]
    assert set(data[0]) == {"lon", "lat", "execute_h", "photo"}


def test_mission_stats_adds_hover_per_photo():
    wps = [wp(0, 0), wp(300, 0, photo=True), wp(300, 400, photo=True)]
    stats = mission_stats(wps, 5.0, hover_s=3)
    assert stats["minutes"] == pytest.approx((700.0 / 5.0 + 2 * 3) / 60.0)
