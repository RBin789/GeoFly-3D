import array

import pytest
from osgeo import gdal, osr
from qgis.core import QgsCoordinateReferenceSystem, QgsPointXY, QgsRasterLayer

from geofly_qgis.core.terrain import apply_constant_height, apply_terrain, sample_raster

gdal.UseExceptions()

X0, Y0 = 500000.0, 8000000.0
PIXEL = 10.0
SIZE = 20  # 200 m x 200 m


def make_raster(path, epsg=32723, nodata=None):
    """Ground is 100 m at the west edge, rising 2 m per 10 m pixel eastwards."""
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(str(path), SIZE, SIZE, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((X0, PIXEL, 0, Y0 + SIZE * PIXEL, 0, -PIXEL))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    rows = [[100.0 + col * 2.0 for col in range(SIZE)] for _ in range(SIZE)]
    if nodata is not None:
        band.SetNoDataValue(nodata)
        rows[0][0] = nodata
    band.WriteRaster(0, 0, SIZE, SIZE, array.array("f", [v for row in rows for v in row]).tobytes())
    ds.FlushCache()
    ds = None
    layer = QgsRasterLayer(str(path), "dem")
    assert layer.isValid()
    return layer


@pytest.fixture
def dem(tmp_path):
    return make_raster(tmp_path / "dem.tif")


def pt(dx, dy):
    return QgsPointXY(X0 + dx, Y0 + dy)


def test_sample_raster_reads_pixel_value(dem, utm_crs):
    assert sample_raster(dem, pt(5, 5), utm_crs) == pytest.approx(100.0)
    assert sample_raster(dem, pt(55, 105), utm_crs) == pytest.approx(110.0)
    assert sample_raster(dem, pt(195, 5), utm_crs) == pytest.approx(138.0)


def test_sample_raster_transforms_point_crs(dem, utm_crs):
    from geofly_qgis.core.flight import transform_point
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    p = transform_point(pt(55, 105), utm_crs, wgs84)
    assert sample_raster(dem, p, wgs84) == pytest.approx(110.0)


def test_sample_raster_invalid_layer(utm_crs):
    with pytest.raises(ValueError, match="Invalid elevation raster"):
        sample_raster(None, pt(5, 5), utm_crs)
    bad = QgsRasterLayer("/nonexistent/dem.tif", "missing")
    with pytest.raises(ValueError, match="Invalid elevation raster"):
        sample_raster(bad, pt(5, 5), utm_crs)


def test_sample_raster_outside_extent(dem, utm_crs):
    with pytest.raises(ValueError, match="Raster has no"):
        sample_raster(dem, pt(-500, -500), utm_crs)


def test_sample_raster_nodata(tmp_path, utm_crs):
    layer = make_raster(tmp_path / "nodata.tif", nodata=-9999.0)
    # Top-left pixel holds the nodata value.
    with pytest.raises(ValueError, match="Raster has no"):
        sample_raster(layer, pt(5, SIZE * PIXEL - 5), utm_crs)


def test_apply_terrain_keeps_agl(dem, utm_crs):
    home = pt(5, 5)  # ground 100 m
    wps = [{"point": pt(5, 50)}, {"point": pt(105, 50)}, {"point": pt(195, 50)}]
    home_ground = apply_terrain(wps, dem, utm_crs, home, 60.0)
    assert home_ground == pytest.approx(100.0)
    for wp, ground in zip(wps, (100.0, 120.0, 138.0)):
        assert wp["ground_msl"] == pytest.approx(ground)
        assert wp["execute_h"] == pytest.approx(60.0 + ground - 100.0)
        assert wp["agl_check"] == pytest.approx(60.0)


def test_apply_terrain_rejects_heights_below_two_metres(dem, utm_crs):
    home = pt(195, 5)  # ground 138 m; a waypoint at 100 m ground with 30 m AGL → -8 m relative
    wps = [{"point": pt(5, 50)}]
    with pytest.raises(ValueError, match="below 2 m"):
        apply_terrain(wps, dem, utm_crs, home, 30.0)


def test_apply_constant_height():
    wps = [{"point": pt(0, 0), "ground_msl": 5.0}, {"point": pt(1, 1)}]
    apply_constant_height(wps, 75)
    for wp in wps:
        assert wp["ground_msl"] is None
        assert wp["execute_h"] == 75.0
        assert wp["agl_check"] == 75.0
