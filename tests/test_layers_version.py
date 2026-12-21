import pytest
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProject

from geofly_qgis.core.layers import (
    HOME_LAYER_NAME,
    LINES_LAYER_NAME,
    WAYPOINTS_LAYER_NAME,
    build_mission_layers,
)
from geofly_qgis.core.version import plugin_version

X0, Y0 = 500000.0, 8000000.0


def mission():
    segments = [
        {"geometry": QgsGeometry.fromPolylineXY([QgsPointXY(X0, Y0), QgsPointXY(X0, Y0 + 50)]), "grid": 1, "row": 0},
        {"geometry": QgsGeometry.fromPolylineXY([QgsPointXY(X0 + 20, Y0 + 50), QgsPointXY(X0 + 20, Y0)]), "grid": 2, "row": 1},
    ]
    waypoints = [
        {"point": QgsPointXY(X0, Y0), "kind": "NAV", "photo": False, "grid": 1,
         "ground_msl": 101.5, "execute_h": 60.0, "agl_check": 60.0},
        {"point": QgsPointXY(X0, Y0 + 25), "kind": "PHOTO", "photo": True, "grid": 2,
         "ground_msl": None, "execute_h": 62.5, "agl_check": 60.0},
    ]
    return segments, waypoints


@pytest.mark.parametrize("project_epsg", ["EPSG:32723", "EPSG:3857"])
def test_build_mission_layers(utm_crs, project_epsg):
    project_crs = QgsCoordinateReferenceSystem(project_epsg)
    to_project = QgsCoordinateTransform(utm_crs, project_crs, QgsProject.instance())
    segments, waypoints = mission()
    lines, pts, home = build_mission_layers(segments, waypoints, QgsPointXY(X0 + 5, Y0 + 5), 99.0, to_project, project_crs)

    assert (lines.name(), pts.name(), home.name()) == (LINES_LAYER_NAME, WAYPOINTS_LAYER_NAME, HOME_LAYER_NAME)
    for layer in (lines, pts, home):
        assert layer.isValid()
        assert layer.crs() == project_crs

    assert [f.name() for f in lines.fields()] == ["grid", "row", "pass"]
    assert [(f["grid"], f["row"]) for f in lines.getFeatures()] == [(1, 0), (2, 1)]

    assert [f.name() for f in pts.fields()] == ["id", "type", "photo", "grid", "ground_msl", "execute_h", "agl_check",
                                                "clearance", "raised_m", "pass", "gimbal"]
    feats = list(pts.getFeatures())
    assert [f["id"] for f in feats] == [0, 1]
    assert [f["type"] for f in feats] == ["NAV", "PHOTO"]
    assert [f["photo"] for f in feats] == [0, 1]
    assert [f["grid"] for f in feats] == [1, 2]
    assert feats[0]["ground_msl"] == pytest.approx(101.5)
    assert feats[1]["ground_msl"] is None or str(feats[1]["ground_msl"]) == "NULL"
    assert [f["execute_h"] for f in feats] == [60.0, 62.5]

    expected = to_project.transform(QgsPointXY(X0, Y0 + 25))
    got = feats[1].geometry().asPoint()
    assert got.x() == pytest.approx(expected.x()) and got.y() == pytest.approx(expected.y())

    home_feats = list(home.getFeatures())
    assert len(home_feats) == 1
    assert home_feats[0]["ground_msl"] == pytest.approx(99.0)


def test_home_without_ground(utm_crs):
    to_project = QgsCoordinateTransform(utm_crs, utm_crs, QgsProject.instance())
    segments, waypoints = mission()
    home = build_mission_layers(segments, waypoints, QgsPointXY(X0, Y0), None, to_project, utm_crs)[2]
    value = next(home.getFeatures())["ground_msl"]
    assert value is None or str(value) == "NULL"


def test_plugin_version_reads_metadata():
    import configparser
    import os
    import geofly_qgis
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(os.path.join(os.path.dirname(geofly_qgis.__file__), "metadata.txt"), encoding="utf-8")
    assert plugin_version() == parser["general"]["version"]
    assert plugin_version()


def test_plugin_version_missing_or_broken(tmp_path):
    assert plugin_version(str(tmp_path / "missing.txt")) == ""
    no_version = tmp_path / "no_version.txt"
    no_version.write_text("[general]\nname=x\n", encoding="utf-8")
    assert plugin_version(str(no_version)) == ""
    broken = tmp_path / "broken.txt"
    broken.write_text("not an ini file", encoding="utf-8")
    assert plugin_version(str(broken)) == ""
    good = tmp_path / "good.txt"
    good.write_text("[general]\nversion = 9.8.7 \n", encoding="utf-8")
    assert plugin_version(str(good)) == "9.8.7"
