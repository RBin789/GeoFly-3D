"""Orbits in the panel, driven headlessly."""

import re
import zipfile

import pytest
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer

import geofly_qgis.dock as dock_module
from test_dock import X0, Y0, add_dsm, dock, load_area, pass_texts, polygon_layer, project, select_camera  # noqa: F401

CENTRE = QgsPointXY(X0 + 100, Y0 + 100)
HOME = QgsPointXY(X0 + 100, Y0 + 20)


@pytest.fixture(autouse=True)
def answers(monkeypatch):
    monkeypatch.setattr(dock_module.QInputDialog, "getDouble", lambda *a: (11.0, True))


def house_layer(crs="EPSG:32723"):
    layer = QgsVectorLayer(f"Polygon?crs={crs}", "house", "memory")
    f = QgsFeature()
    f.setGeometry(QgsGeometry.fromWkt(
        f"POLYGON(({X0 + 94} {Y0 + 95}, {X0 + 106} {Y0 + 95}, {X0 + 106} {Y0 + 105}, {X0 + 94} {Y0 + 105}, {X0 + 94} {Y0 + 95}))"
    ))
    layer.dataProvider().addFeatures([f])
    layer.selectAll()
    return layer


def orbit_only(dock):
    select_camera(dock, "litox1_12")
    dock.add_orbits()
    dock.pass_list.setCurrentRow(0)
    dock.remove_pass()
    dock._building_clicked(CENTRE, None)
    dock._home_clicked(HOME, None)


def test_add_orbits_and_fields(dock):
    assert not dock.grid_fields.isHidden() and dock.orbit_fields.isHidden()
    dock.add_orbits()
    assert pass_texts(dock)[1:] == [
        "2. Orbit 30 m, camera -55°, radius 20 m",
        "3. Orbit 18 m, camera -35°, radius 20 m",
        "4. Orbit 8 m, camera -15°, radius 20 m",
    ]
    assert dock.grid_fields.isHidden() and not dock.orbit_fields.isHidden()
    assert "not chosen" in dock.lbl_building.text()
    dock.orbit_height.setValue(33)
    dock.orbit_step.setValue(15)
    assert pass_texts(dock)[1].startswith("2. Orbit 33 m")
    assert "24 photos" in dock.lbl_spacing.text()
    dock.pass_list.setCurrentRow(0)
    assert not dock.grid_fields.isHidden() and dock.orbit_fields.isHidden()
    assert dock.altitude.value() == 110


def test_cancelling_the_height_question_adds_nothing(dock, monkeypatch):
    monkeypatch.setattr(dock_module.QInputDialog, "getDouble", lambda *a: (0.0, False))
    dock.add_orbits()
    assert len(pass_texts(dock)) == 1


def test_more_orbits_and_grids_stay_in_order(dock):
    dock.add_orbits()
    assert dock.btn_add_orbit.text() == "Add orbit"
    dock.pass_list.setCurrentRow(3)
    dock.add_orbits()
    assert len(dock.passes) == 5 and dock.passes[3] == dock.passes[4]
    dock.add_pass()  # with an orbit selected, a new grid still goes above the orbits
    assert [("radius" in p) for p in dock.passes] == [False, False, True, True, True, True]
    assert dock.pass_list.currentRow() == 1


def test_outline_sets_radius_and_tilt(dock):
    dock.add_orbits()
    dock.passes[1]["radius"] = 40.0
    dock.iface.layer = house_layer()
    dock.use_selected_outline()
    assert {p["radius"] for p in dock.passes[1:]} == {20.0}
    assert dock.passes[1]["gimbal"] == -71  # was -55 at 40 m
    assert "7.8 m" in dock.lbl_building.text()


def test_orbits_only_mission(dock, tmp_path, monkeypatch):
    orbit_only(dock)
    dock.generate()
    assert not dock.shown_messages
    assert len(dock.waypoints) == 108 and "in 1 flight" in dock.lbl_status.text()
    assert "GSD" not in dock.lbl_status.text() and "Obstacles are not checked" in dock.lbl_status.text()
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "m.kmz"), ""))
    monkeypatch.setattr(dock_module.QMessageBox, "question", lambda *a: pytest.fail("nothing to ask"))
    dock.export()
    with zipfile.ZipFile(tmp_path / "m.kmz") as z:
        text = z.read("wpmz/waylines.wpml").decode()
    assert text.count(">towardPOI<") == 108
    assert set(re.findall(r"<wpml:waypointSpeed>(.*?)<", text)) == {"1.2"}


def test_grid_and_orbits_in_one_mission(dock, project):
    load_area(dock)
    dock.home_metric = HOME
    dock.add_orbits()
    dock._building_clicked(CENTRE, None)
    dock.home_metric = QgsPointXY(X0 + 100, Y0 + 20)
    dock.generate()
    assert not dock.shown_messages
    assert [n for n in dict.fromkeys(w["pass"] for w in dock.waypoints)] == [1, 2, 3, 4]
    assert "4 passes" in dock.lbl_status.text()
    lines = [x for x in project.mapLayers().values() if x.name() == "GeoFly - Flight lines"][0]
    assert {f["pass"] for f in lines.getFeatures()} == {1, 2, 3, 4}


def test_speed_changed_after_generating_reaches_the_kmz(dock, tmp_path, monkeypatch):
    orbit_only(dock)
    dock.generate()
    select_camera(dock, "litox1_48")
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "m.kmz"), ""))
    monkeypatch.setattr(dock_module.QMessageBox, "question", lambda *a: dock_module.QMessageBox.StandardButton.Yes)
    dock.export()
    with zipfile.ZipFile(tmp_path / "m.kmz") as z:
        text = z.read("wpmz/waylines.wpml").decode()
    assert set(re.findall(r"<wpml:waypointSpeed>(.*?)<", text)) == {"0.6"}


def test_obstacle_check_raises_a_low_orbit_and_says_so(dock, tmp_path):
    layer = add_dsm(tmp_path / "dsm.tif")
    orbit_only(dock)
    dock.refresh_rasters()
    dock.dsm.setCurrentIndex(dock.dsm.findData(layer.id()))
    dock.obstacles.setChecked(True)
    dock.generate()
    assert not dock.shown_messages
    assert {w["execute_h"] for w in dock.waypoints if w["pass"] == 3} == {10.0}
    assert "Orbit 3 raised by 2.0 m" in dock.lbl_status.text()
    assert "Obstacles are not checked" not in dock.lbl_status.text()


def test_missing_building_and_unsupported_drone(dock):
    load_area(dock)
    dock.add_orbits()
    dock.generate()
    assert "Choose the building" in dock.shown_messages[-1][1]
    dock._building_clicked(CENTRE, None)
    select_camera(dock, "mini4pro_12")
    assert "Mini 4 Pro" in dock.lbl_spacing.text()
    dock.generate()
    assert "Mini 4 Pro" in dock.shown_messages[-1][1]


def test_home_inside_the_orbit_asks_before_export(dock, monkeypatch):
    orbit_only(dock)
    dock._home_clicked(CENTRE, None)
    dock.generate()
    assert "Home is inside" in dock.lbl_status.text()
    asked = []
    monkeypatch.setattr(dock_module.QMessageBox, "question",
                        lambda *a: asked.append(a[2]) or dock_module.QMessageBox.StandardButton.No)
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("must not save"))
    dock.export()
    assert len(asked) == 1


def test_changing_the_building_needs_a_new_mission(dock):
    orbit_only(dock)
    dock.generate()
    assert dock.btn_export.isEnabled()
    dock._building_clicked(HOME, None)
    assert not dock.btn_export.isEnabled() and dock.waypoints == []


def test_radius_is_in_real_metres_on_a_web_map(dock):
    """Web Mercator's metres are too short away from the equator; the orbit must not shrink with them."""
    from qgis.core import QgsDistanceArea
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    layer = QgsVectorLayer("Polygon?crs=EPSG:3857", "area", "memory")
    x, y = -5000000.0, -4000000.0  # about 34° south
    f = QgsFeature()
    f.setGeometry(QgsGeometry.fromWkt(
        f"POLYGON(({x} {y}, {x + 200} {y}, {x + 200} {y + 200}, {x} {y + 200}, {x} {y}))"
    ))
    layer.dataProvider().addFeatures([f])
    layer.selectAll()
    dock.iface.layer = layer
    select_camera(dock, "litox1_12")
    dock.load_selected_polygon()
    dock.add_orbits()
    dock._building_clicked(QgsPointXY(x + 100, y + 100), None)
    dock._home_clicked(QgsPointXY(x + 100, y), None)
    dock.load_selected_polygon()  # loading an area again must not bring the short metres back
    dock.generate()
    assert not dock.shown_messages, dock.shown_messages
    measure = QgsDistanceArea()
    measure.setSourceCrs(dock.metric_crs, QgsProject.instance().transformContext())
    measure.setEllipsoid("WGS84")
    ring = [w for w in dock.waypoints if w["pass"] == 2 and w["photo"]]
    assert measure.measureLine(ring[0]["poi"], ring[0]["point"]) == pytest.approx(20, abs=0.05)


def test_surface_used_as_terrain_is_reported(dock, tmp_path, monkeypatch):
    layer = add_dsm(tmp_path / "dsm.tif", tower_top=9.0)
    orbit_only(dock)
    dock.home_metric = QgsPointXY(X0 + 100, Y0 + 20)
    dock._building_clicked(QgsPointXY(X0 + 150, Y0 + 150), None)
    for p in dock.passes:
        p["radius"] = 35.0  # the building is 40 m wide
    dock.refresh_rasters()
    dock.dem.setCurrentIndex(dock.dem.findData(layer.id()))
    dock.terrain.setChecked(True)
    dock.generate()
    assert not dock.shown_messages
    heights = {w["pass"]: w["execute_h"] for w in dock.waypoints}
    assert heights == {n: p["height"] for n, p in enumerate(dock.passes, start=1)}, "not raised by the roof"
    assert "shows the building 9 m above the ground beside it" in dock.lbl_status.text()
    asked = []
    monkeypatch.setattr(dock_module.QMessageBox, "question",
                        lambda *a: asked.append(a[2]) or dock_module.QMessageBox.StandardButton.No)
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("must not save"))
    dock.export()
    assert len(asked) == 1 and "bare-ground DTM" in asked[0]
    dock.terrain.setChecked(False)
    dock.generate()
    assert "bare-ground DTM" not in dock.lbl_status.text()
