import numpy as np
import pytest
from osgeo import gdal, osr
from qgis.core import QgsPointXY, QgsRasterLayer

from geofly_qgis.core import clearance as clearance_module
from geofly_qgis.core.clearance import (
    SurfaceRaster,
    apply_clearance,
    check_flight_starts,
    check_leg,
    home_surface,
    return_height,
)

gdal.UseExceptions()

X0, Y0 = 500000.0, 8000000.0
NODATA = -9999.0
HOME = (X0 + 10.0, Y0 + 10.0)


def write_raster(path, values, pixel=1.0, epsg=32723, origin=None, nodata=NODATA, bands=1):
    """values[0] is the northern row, as in a GeoTIFF."""
    rows, cols = values.shape
    ds = gdal.GetDriverByName("GTiff").Create(str(path), cols, rows, bands, gdal.GDT_Float32)
    west, north = origin or (X0, Y0 + rows * pixel)
    ds.SetGeoTransform((west, pixel, 0, north, 0, -pixel))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    for b in range(1, bands + 1):
        band = ds.GetRasterBand(b)
        if nodata is not None:
            band.SetNoDataValue(nodata)
        band.WriteRaster(0, 0, cols, rows, values.astype(np.float32).tobytes())
    ds = None
    layer = QgsRasterLayer(str(path), "dsm")
    assert layer.isValid()
    return layer


def ground(size=200, height=50.0):
    return np.full((size, size), height)


def put(values, x, y, w, h, top):
    """Place a block of height top with its south-west corner at (x, y) metres."""
    rows = values.shape[0]
    values[rows - y - h:rows - y, x:x + w] = top


@pytest.fixture
def make_surface(tmp_path, utm_crs):
    def make(values, **kwargs):
        return SurfaceRaster(write_raster(tmp_path / "dsm.tif", values, **kwargs), utm_crs)
    return make


def wp(x, y, h=20.0):
    return {"point": QgsPointXY(X0 + x, Y0 + y), "execute_h": h, "agl_check": h, "photo": True}


def line(h=20.0):
    return [wp(20, 100, h), wp(60, 100, h), wp(100, 100, h), wp(140, 100, h), wp(180, 100, h)]


def test_window_reads_exact_cells(make_surface):
    values = ground()
    put(values, 30, 40, 1, 1, 77.0)
    s = make_surface(values)
    assert s.window(X0 + 30.1, Y0 + 40.1, X0 + 30.9, Y0 + 40.9) == (77.0, 77.0, 1.0)
    assert s.window(X0 + 31.1, Y0 + 40.1, X0 + 31.9, Y0 + 40.9) == (50.0, 50.0, 1.0)


def test_window_joins_tiles(make_surface, monkeypatch):
    monkeypatch.setattr(clearance_module, "TILE_PX", 16)
    values = ground()
    put(values, 150, 5, 1, 1, 90.0)
    values[0, 0] = 12.0
    assert make_surface(values).window(X0 + 0.1, Y0 + 0.1, X0 + 199.9, Y0 + 199.9) == (12.0, 90.0, 1.0)


def test_window_outside_and_nodata(make_surface):
    values = ground()
    put(values, 100, 0, 100, 200, NODATA)
    s = make_surface(values)
    assert s.window(X0 + 500, Y0 + 500, X0 + 510, Y0 + 510) == (None, None, 0.0)
    assert s.window(X0 + 150, Y0 + 50, X0 + 160, Y0 + 60) == (None, None, 0.0)
    low, high, coverage = s.window(X0 + 90.1, Y0 + 50.1, X0 + 109.9, Y0 + 59.9)
    assert (low, high) == (50.0, 50.0)
    assert coverage == pytest.approx(0.5)


def test_nan_cells_are_missing(make_surface):
    values = ground()
    put(values, 0, 0, 200, 200, np.nan)
    assert make_surface(values, nodata=None).window(X0 + 5, Y0 + 5, X0 + 9, Y0 + 9)[:2] == (None, None)


def test_raster_in_degrees(tmp_path, utm_crs):
    from geofly_qgis.core.flight import transform_point
    from qgis.core import QgsCoordinateReferenceSystem
    p = transform_point(QgsPointXY(X0 + 100, Y0 + 100), utm_crs, QgsCoordinateReferenceSystem("EPSG:4326"))
    pixel = 0.00001  # about 1 m
    values = ground()
    values[100, 100] = 80.0
    layer = write_raster(tmp_path / "deg.tif", values, pixel=pixel, epsg=4326,
                         origin=(p.x() - 100.5 * pixel, p.y() + 100.5 * pixel))
    s = SurfaceRaster(layer, utm_crs)
    assert s.window(X0 + 98, Y0 + 98, X0 + 102, Y0 + 102)[1] == pytest.approx(80.0)
    assert s.window(X0 + 110, Y0 + 98, X0 + 114, Y0 + 102)[1] == pytest.approx(50.0)


def test_rejects_images_and_missing_layers(tmp_path, utm_crs):
    with pytest.raises(ValueError, match="Invalid surface raster"):
        SurfaceRaster(None, utm_crs)
    image = write_raster(tmp_path / "ortho.tif", ground(20), bands=3)
    with pytest.raises(ValueError, match="looks like an image"):
        SurfaceRaster(image, utm_crs)


def test_nothing_raised_over_open_ground(make_surface):
    wps = line()
    report = apply_clearance(wps, make_surface(ground()), HOME, 10.0)
    assert [w["execute_h"] for w in wps] == [20.0] * 5
    assert report["raised"] == 0 and report["max_raise"] == 0.0
    assert report["min_clearance"] == report["planned_clearance"] == pytest.approx(20.0)
    assert report["unchecked"] == 0.0 and not report["home_suspect"]
    assert all(w["raised_m"] == 0.0 and w["clearance"] == pytest.approx(20.0) for w in wps)


def test_obstacle_between_waypoints_raises_only_that_leg(make_surface):
    values = ground()
    put(values, 78, 99, 2, 2, 68.0)  # 18 m tree midway between two waypoints
    wps = line()
    report = apply_clearance(wps, make_surface(values), HOME, 10.0)
    assert [w["execute_h"] for w in wps] == pytest.approx([20.0, 28.0, 28.0, 20.0, 20.0])
    assert [w["agl_check"] for w in wps] == pytest.approx([20.0, 28.0, 28.0, 20.0, 20.0])
    assert report["raised"] == 2
    assert report["max_raise"] == pytest.approx(8.0)
    assert report["max_height"] == pytest.approx(28.0)
    assert report["planned_clearance"] == pytest.approx(2.0)
    assert report["min_clearance"] == pytest.approx(10.0)


@pytest.mark.parametrize("offset, seen", [(2, True), (6, False)])
def test_side_margin(make_surface, offset, seen):
    values = ground()
    put(values, 78, 100 + offset, 1, 1, 68.0)
    wps = line()
    assert (apply_clearance(wps, make_surface(values), HOME, 10.0)["raised"] > 0) is seen


def test_heights_are_relative_to_home(make_surface):
    """Obstacles are measured from Home's height, whatever the raster's vertical datum."""
    values = ground()
    put(values, 78, 99, 2, 2, 68.0)
    for shift in (0.0, -80.0):
        wps = line()
        apply_clearance(wps, make_surface(values + shift), HOME, 10.0)
        assert max(w["execute_h"] for w in wps) == pytest.approx(28.0, abs=1e-3)


def test_random_missions_always_clear_everything(make_surface):
    rng = np.random.default_rng(3)
    values = ground() + rng.random((200, 200)) * 2
    for _ in range(40):
        put(values, int(rng.integers(30, 190)), int(rng.integers(30, 190)), 3, 3, 50 + rng.random() * 40)
    values[190:, :20] = 50.0
    wps = [wp(*rng.uniform(25, 195, 2), h=float(rng.uniform(5, 40))) for _ in range(30)]
    before = [w["execute_h"] for w in wps]
    report = apply_clearance(wps, make_surface(values), HOME, 10.0)
    assert all(w["execute_h"] >= h for w, h in zip(wps, before))
    # Independent check: walk every leg in 0.25 m steps against the array itself.
    for a, b in zip(wps, wps[1:]):
        for f in np.linspace(0, 1, 1000):
            x = a["point"].x() + f * (b["point"].x() - a["point"].x()) - X0
            y = a["point"].y() + f * (b["point"].y() - a["point"].y()) - Y0
            h = a["execute_h"] + f * (b["execute_h"] - a["execute_h"])
            assert 50.0 + h - values[199 - int(y), int(x)] >= 10.0 - 1e-3
    assert report["min_clearance"] >= 10.0 - 1e-3


def test_unchecked_part_is_reported(make_surface):
    values = ground()
    put(values, 100, 0, 100, 200, NODATA)
    wps = line()
    report = apply_clearance(wps, make_surface(values), HOME, 10.0)
    assert report["unchecked"] == pytest.approx(0.5, abs=0.05)
    assert wps[-1]["clearance"] is None
    assert wps[0]["clearance"] == pytest.approx(20.0)


def test_home_must_be_covered(make_surface):
    with pytest.raises(ValueError, match="no height at Home"):
        apply_clearance(line(), make_surface(ground()), (X0 - 50, Y0), 10.0)


def test_home_on_a_roof_is_flagged(make_surface):
    values = ground()
    put(values, 4, 4, 12, 12, 56.0)
    s = make_surface(values)
    assert home_surface(s, HOME) == (56.0, 6.0)
    assert apply_clearance(line(), s, HOME, 10.0)["home_suspect"]


def test_check_leg_covers_the_whole_leg(make_surface):
    pieces = check_leg(make_surface(ground()), (X0 + 20, Y0 + 20), (X0 + 25, Y0 + 20))
    assert [p[0] for p in pieces] == pytest.approx([0, 1 / 3, 2 / 3])
    assert pieces[-1][1] == pytest.approx(1.0)
    assert len(check_leg(make_surface(ground()), (X0 + 20, Y0 + 20), (X0 + 20, Y0 + 20))) == 1


def test_single_waypoint(make_surface):
    values = ground()
    put(values, 98, 98, 4, 4, 70.0)
    wps = [wp(100, 100)]
    apply_clearance(wps, make_surface(values), HOME, 10.0)
    assert wps[0]["execute_h"] == pytest.approx(30.0)


def test_flight_starts(make_surface):
    values = ground()
    put(values, 98, 30, 4, 60, 65.0)  # wall between Home and the second flight's start only
    s = make_surface(values)
    wps = [wp(20, 60), wp(20, 100), wp(180, 60), wp(180, 100)]
    flights = [{"start": 0, "end": 1}, {"start": 2, "end": 3}]
    problems = check_flight_starts(wps, flights, s, HOME, 10.0)
    assert [p["flight"] for p in problems] == [2]
    assert problems[0]["clearance"] == pytest.approx(5.0)
    assert problems[0]["needed"] == pytest.approx(25.0)


def test_return_height_looks_between_the_lines(make_surface):
    values = ground()
    put(values, 100, 50, 3, 3, 80.4)  # not under the route
    s = make_surface(values)
    assert return_height(line(), s, HOME, 10.0) == (41, True)
    outside = line() + [wp(400, 100)]
    assert return_height(outside, s, HOME, 10.0) == (41, False)
