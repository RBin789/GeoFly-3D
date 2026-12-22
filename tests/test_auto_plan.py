"""Plan for 3D: passes worked out from the area and the detail wanted."""

import numpy as np
import pytest
from qgis.core import QgsGeometry, QgsPointXY

from geofly_qgis.core.auto_plan import (
    altitude_for_detail,
    building_height_from_surface,
    grid_speed_ms,
    longest_direction,
    plan_for_3d,
)
from geofly_qgis.core.cameras import CAMERA_PROFILES
from geofly_qgis.core.clearance import SurfaceRaster
from geofly_qgis.core.orbits import default_orbits
from geofly_qgis.core.passes import pass_spacing, plan_passes
from test_clearance import X0, Y0, ground, put, write_raster

LITO = CAMERA_PROFILES["litox1_12"]


def box(x, y, w, h, turn=0.0):
    geom = QgsGeometry.fromWkt(f"POLYGON(({x} {y}, {x + w} {y}, {x + w} {y + h}, {x} {y + h}, {x} {y}))")
    geom.rotate(turn, QgsPointXY(x, y))  # clockwise
    return geom


@pytest.mark.parametrize("detail, building, expected", [
    (2.0, None, (56.0, None)),
    (1.0, None, (28.0, None)),
    (1.0, 11.0, (28.0, None)),
    (1.0, 25.5, (36.0, "building")),
    (0.2, None, (10.0, "low")),
    (10.0, None, (120.0, "high")),
])
def test_altitude(detail, building, expected):
    assert altitude_for_detail(detail, LITO, building_height=building) == expected


@pytest.mark.parametrize("key", CAMERA_PROFILES)
@pytest.mark.parametrize("aspect", ["4:3", "16:9"])
def test_altitude_gives_the_detail(key, aspect):
    profile = CAMERA_PROFILES[key]
    altitude, limit = altitude_for_detail(1.5, profile, aspect)
    gsd = pass_spacing(plan_for_3d(box(0, 0, 50, 90), altitude)[0], profile, aspect)["gsd_cm_px"]
    assert limit is None and 1.4 < gsd <= 1.5


@pytest.mark.parametrize("turn, expected", [(0, 0), (30, 30), (90, 90), (150, 150), (180, 0)])
def test_direction_follows_the_longest_side(turn, expected):
    direction = longest_direction(box(X0, Y0, 60, 200, turn))
    assert min(abs(direction - expected), 180 - abs(direction - expected)) < 0.11
    assert 0 <= direction < 180


def test_direction_gives_the_fewest_lines():
    area = box(X0, Y0, 60, 200, 30)
    passes = plan_for_3d(area, 56.0)[:1]

    def lines(angle):
        return len(plan_passes(area, [dict(passes[0], angle=angle)], LITO)[0])
    assert lines(passes[0]["angle"]) < lines(passes[0]["angle"] + 90)


def test_area_gets_two_grids():
    down, tilted = plan_for_3d(box(X0, Y0, 60, 200), 56.0)
    assert (down["gimbal"], down["cross"]) == (-90, False)
    assert (tilted["gimbal"], tilted["cross"]) == (-45, True)
    assert down["altitude"] == tilted["altitude"] == 56.0
    assert (down["front"], down["side"]) == (80, 70)


def test_building_gets_orbits_too():
    passes = plan_for_3d(box(X0, Y0, 12, 10), 28.0, 11.0, 24.0)
    assert passes[2:] == default_orbits(11.0, 24.0)


def test_speed_leaves_the_camera_time():
    passes = plan_for_3d(box(X0, Y0, 60, 200), 56.0, 11.0)
    speed = grid_speed_ms(passes, LITO, "4:3", 6.0)
    gap = min(pass_spacing(p, LITO)["photo_spacing_m"] for p in passes[:2])
    assert 2.75 <= gap / speed < 2.85
    assert grid_speed_ms(passes, LITO, "4:3", 3.0) == 3.0           # never faster than asked
    assert grid_speed_ms(passes, LITO, "4:3", 6.0, hover_s=3) == 6.0  # the hover is enough
    assert grid_speed_ms(passes, CAMERA_PROFILES["litox1_48"], "4:3", 6.0) < speed


@pytest.fixture
def surface(tmp_path, utm_crs):
    def make(values, **kwargs):
        return SurfaceRaster(write_raster(tmp_path / "dsm.tif", values, **kwargs), utm_crs)
    return make


def test_height_from_dsm(surface):
    values = ground()
    put(values, 90, 90, 20, 14, 57.0)
    put(values, 99, 90, 2, 14, 61.0)      # ridge
    put(values, 112, 90, 4, 6, 75.0)      # a tree beside the house: neither roof nor ground
    s = surface(values)
    house = box(X0 + 90, Y0 + 90, 20, 14)
    assert building_height_from_surface(s, house) == pytest.approx(11.0)
    ridge = QgsGeometry.fromPointXY(QgsPointXY(X0 + 100, Y0 + 97))
    assert building_height_from_surface(s, ridge) == pytest.approx(11.0)


def test_height_is_not_guessed(surface):
    s = surface(ground())
    assert building_height_from_surface(s, box(X0 + 90, Y0 + 90, 20, 14)) is None        # flat: no building
    assert building_height_from_surface(s, box(X0 + 900, Y0 + 900, 20, 14)) is None      # outside the DSM
    assert building_height_from_surface(s, box(X0 + 90, Y0 + 90, 0.5, 0.5)) is None      # too small to read
    empty = surface(np.full((200, 200), -9999.0))
    assert building_height_from_surface(empty, box(X0 + 90, Y0 + 90, 20, 14)) is None
