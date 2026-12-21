import math

import pytest
from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY

from geofly_qgis.core.flight import (
    generate_grid,
    metric_crs_for_geometry,
    path_distance_m,
    transform_geometry,
    transform_point,
)

X0, Y0 = 500000.0, 8000000.0


def square(size=100.0, x=X0, y=Y0):
    return QgsGeometry.fromWkt(f"POLYGON(({x} {y}, {x + size} {y}, {x + size} {y + size}, {x} {y + size}, {x} {y}))")


def l_shape():
    return QgsGeometry.fromWkt(
        f"POLYGON(({X0} {Y0}, {X0 + 120} {Y0}, {X0 + 120} {Y0 + 40}, {X0 + 40} {Y0 + 40}, "
        f"{X0 + 40} {Y0 + 120}, {X0} {Y0 + 120}, {X0} {Y0}))"
    )


def with_hole():
    return QgsGeometry.fromWkt(
        f"POLYGON(({X0} {Y0}, {X0 + 120} {Y0}, {X0 + 120} {Y0 + 120}, {X0} {Y0 + 120}, {X0} {Y0}),"
        f"({X0 + 40} {Y0 + 40}, {X0 + 80} {Y0 + 40}, {X0 + 80} {Y0 + 80}, {X0 + 40} {Y0 + 80}, {X0 + 40} {Y0 + 40}))"
    )


def dist(a, b):
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def segment_azimuth(seg):
    pts = seg["geometry"].asPolyline()
    return math.degrees(math.atan2(pts[-1].x() - pts[0].x(), pts[-1].y() - pts[0].y())) % 360.0


@pytest.mark.parametrize("polygon_fn", [square, l_shape, with_hole])
@pytest.mark.parametrize("azimuth", [0.0, 45.0, 90.0])
def test_grid_basic_properties(polygon_fn, azimuth):
    poly = polygon_fn()
    segments, waypoints = generate_grid(poly, 20.0, 10.0, azimuth, grid_id=3)
    assert segments and waypoints
    tolerant = poly.buffer(0.01, 8)
    for wp in waypoints:
        assert tolerant.contains(QgsGeometry.fromPointXY(wp["point"]))
        assert wp["grid"] == 3
        assert wp["kind"] in ("NAV", "PHOTO")
        if wp["kind"] == "PHOTO":
            assert wp["photo"] is True
    for a, b in zip(waypoints, waypoints[1:]):
        assert dist(a["point"], b["point"]) >= 0.05
    for seg in segments:
        assert seg["grid"] == 3
        assert seg["geometry"].length() >= 0.5
        assert segment_azimuth(seg) % 180.0 == pytest.approx(azimuth % 180.0, abs=1e-6)


@pytest.mark.parametrize("azimuth", [0.0, 45.0, 90.0])
def test_rows_alternate_direction(azimuth):
    segments, _ = generate_grid(square(), 20.0, 10.0, azimuth)
    by_row = {}
    for seg in segments:
        by_row.setdefault(seg["row"], segment_azimuth(seg))
    rows = sorted(by_row)
    assert len(rows) >= 3
    for r in rows:
        expected = azimuth if r % 2 == 0 else (azimuth + 180.0) % 360.0
        assert by_row[r] == pytest.approx(expected, abs=1e-6)


def test_square_row_count_and_photo_spacing():
    segments, waypoints = generate_grid(square(100.0), 20.0, 10.0, 0.0)
    rows = sorted({s["row"] for s in segments})
    assert rows == list(range(len(rows)))
    assert 5 <= len(rows) <= 6
    for row in rows:
        photos = [w["point"] for w in waypoints if w["row"] == row and w["photo"]]
        assert len(photos) == 10
        for a, b in zip(photos, photos[1:]):
            assert dist(a, b) == pytest.approx(10.0, abs=1e-6)


def test_each_row_starts_and_ends_with_nav():
    _, waypoints = generate_grid(square(), 20.0, 10.0, 0.0)
    rows = {}
    for wp in waypoints:
        rows.setdefault(wp["row"], []).append(wp)
    for wps in rows.values():
        assert wps[0]["kind"] == "NAV"
        assert wps[-1]["kind"] == "NAV"


def test_short_line_gets_one_centred_photo():
    narrow = QgsGeometry.fromWkt(f"POLYGON(({X0} {Y0}, {X0 + 6} {Y0}, {X0 + 6} {Y0 + 8}, {X0} {Y0 + 8}, {X0} {Y0}))")
    segments, waypoints = generate_grid(narrow, 50.0, 20.0, 0.0)
    assert len(segments) == 1
    photos = [w for w in waypoints if w["photo"]]
    assert len(photos) == 1
    assert photos[0]["point"].y() == pytest.approx(Y0 + 4.0, abs=1e-6)


def test_hole_splits_lines_and_has_no_photos_inside_it():
    _, waypoints = generate_grid(with_hole(), 10.0, 5.0, 0.0)
    hole = QgsGeometry.fromWkt(
        f"POLYGON(({X0 + 40.1} {Y0 + 40.1}, {X0 + 79.9} {Y0 + 40.1}, {X0 + 79.9} {Y0 + 79.9}, "
        f"{X0 + 40.1} {Y0 + 79.9}, {X0 + 40.1} {Y0 + 40.1}))"
    )
    for wp in waypoints:
        assert not hole.contains(QgsGeometry.fromPointXY(wp["point"]))


def test_empty_polygon():
    with pytest.raises(ValueError, match="Empty polygon"):
        generate_grid(QgsGeometry(), 20.0, 10.0, 0.0)
    with pytest.raises(ValueError, match="Empty polygon"):
        generate_grid(None, 20.0, 10.0, 0.0)


@pytest.mark.parametrize("line, photo", [(0.0, 10.0), (20.0, 0.0), (-1.0, 10.0)])
def test_spacing_must_be_positive(line, photo):
    with pytest.raises(ValueError, match="Spacings must be greater than zero"):
        generate_grid(square(), line, photo, 0.0)


def test_tiny_polygon_has_no_flight_line():
    with pytest.raises(ValueError, match="No flight line intersected"):
        generate_grid(square(0.3), 20.0, 10.0, 0.0)


def test_metric_crs_is_kept(utm_crs):
    assert metric_crs_for_geometry(square(), utm_crs) == utm_crs


@pytest.mark.parametrize(
    "lon, lat, epsg",
    [(-47.9, -15.8, 32723), (2.35, 48.85, 32631), (151.2, -33.9, 32756), (-179.9, 10.0, 32601), (179.9, 10.0, 32660)],
)
def test_metric_crs_picks_utm_zone(lon, lat, epsg):
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    d = 0.001
    geom = QgsGeometry.fromWkt(
        f"POLYGON(({lon - d} {lat - d}, {lon + d} {lat - d}, {lon + d} {lat + d}, {lon - d} {lat + d}, {lon - d} {lat - d}))"
    )
    assert metric_crs_for_geometry(geom, wgs84).authid() == f"EPSG:{epsg}"


def test_transform_round_trip(utm_crs):
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    pt = QgsPointXY(X0 + 12.5, Y0 + 7.25)
    back = transform_point(transform_point(pt, utm_crs, wgs84), wgs84, utm_crs)
    assert dist(pt, back) < 1e-6
    assert transform_point(pt, utm_crs, utm_crs) == pt

    geom = square()
    there = transform_geometry(geom, utm_crs, wgs84)
    assert there.boundingBox().width() < 0.01
    again = transform_geometry(there, wgs84, utm_crs)
    assert again.area() == pytest.approx(geom.area(), rel=1e-6)
    same = transform_geometry(geom, utm_crs, utm_crs)
    assert same.equals(geom)


def test_path_distance():
    wps = [{"point": QgsPointXY(0, 0)}, {"point": QgsPointXY(3, 4)}, {"point": QgsPointXY(3, 10)}]
    assert path_distance_m(wps) == pytest.approx(11.0)
    assert path_distance_m(wps[:1]) == 0.0
    assert path_distance_m([]) == 0.0
