"""The Plan for 3D button, driven headlessly."""

import zipfile

import pytest
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer

import geofly_qgis.dock as dock_module
from geofly_qgis.core.auto_plan import AREA, AREA_AND_BUILDING, BUILDING
from geofly_qgis.plan_dialog import PlanDialog
from test_dock import X0, Y0, add_dsm, dock, pass_texts, polygon_layer, project, select_camera  # noqa: F401
from test_dock_orbits import house_layer

HOME = QgsPointXY(X0 - 35, Y0 - 30)


@pytest.fixture
def answer(monkeypatch):
    """Answer the dialog with these values, or press Cancel for None."""
    def set_answer(*values):
        monkeypatch.setattr(dock_module.GeoFlyDock, "_ask_plan", lambda self: values if values[0] else None)
    return set_answer


@pytest.fixture
def ready(dock):
    select_camera(dock, "litox1_12")
    dock.iface.layer = polygon_layer(100.0)
    dock._home_clicked(HOME, None)
    return dock


def test_area(ready, answer):
    answer(AREA, 2.0, None)
    ready.plan_for_3d()  # loads the selected polygon by itself
    down, tilted = pass_texts(ready)  # the area is square, so either direction will do
    assert down.startswith("1. 56 m, camera -90°") and "cross-grid" not in down
    assert tilted.startswith("2. 56 m, camera -45°") and "cross-grid" in tilted
    assert ready.margin.isChecked()
    assert ready.btn_export.isEnabled()
    text = ready.lbl_status.text()
    assert "Grids at 56 m for 2.0 cm/px" in text and "(was 6.0)" in text
    assert "Mission: 2 passes" in text and "flight" in text
    assert "Obstacles are not checked" in text
    assert ready._mission_timing()["shortest_s"] >= 2.75


def test_planning_again_starts_from_the_users_speed(ready, answer):
    answer(AREA, 1.0, None)
    ready.plan_for_3d()
    slow = ready.speed.value()
    answer(AREA, 4.0, None)
    ready.plan_for_3d()
    assert slow < ready.speed.value() == 6.0
    ready.speed.setValue(3.0)
    ready.plan_for_3d()
    assert ready.speed.value() == 3.0


def test_cancel_changes_nothing(ready, answer):
    answer(None)
    before = pass_texts(ready)
    ready.plan_for_3d()
    assert pass_texts(ready) == before and not ready.margin.isChecked() and ready.speed.value() == 6.0


def test_no_polygon_selected(dock, answer):
    answer(AREA, 2.0, None)
    dock.plan_for_3d()
    assert dock.shown_messages and len(dock.passes) == 1


def test_one_building_exports_with_orbits(ready, answer, tmp_path, monkeypatch):
    ready.iface.layer = house_layer()
    answer(BUILDING, 1.0, 11.0)
    ready.plan_for_3d()
    assert [t.split(",")[0] for t in pass_texts(ready)] == [
        "1. 28 m", "2. 28 m", "3. Orbit 30 m", "4. Orbit 18 m", "5. Orbit 8 m"]
    assert ready.passes[2]["radius"] == 20.0
    assert "Mission: 5 passes" in ready.lbl_status.text()
    out = tmp_path / "plan.kmz"
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: (str(out), ""))
    ready.export()
    kinds = [k for k, _ in ready.shown_messages]
    assert kinds == ["information"], ready.shown_messages
    parts = sorted(tmp_path.glob("*.kmz"))
    wpml = "".join(zipfile.ZipFile(p).read("wpmz/waylines.wpml").decode() for p in parts)
    assert wpml.count("towardPOI") >= 108


def test_building_in_the_area_is_asked_for(ready, answer):
    answer(AREA_AND_BUILDING, 2.0, 11.0)
    ready.plan_for_3d()
    assert len(ready.passes) == 5 and not ready.btn_export.isEnabled()
    assert "Click building" in ready.lbl_status.text() and not ready.orbit_fields.isHidden()
    ready._building_clicked(QgsPointXY(X0 + 50, Y0 + 50), None)
    ready.generate()
    assert ready.btn_export.isEnabled()
    ready.plan_for_3d()  # the building is known now, so the mission is generated at once
    assert ready.btn_export.isEnabled()


def test_grids_clear_a_tall_building(ready, answer):
    ready.iface.layer = house_layer()
    answer(BUILDING, 1.0, 40.0)
    ready.plan_for_3d()
    assert ready.passes[0]["altitude"] == 50.0
    assert "to clear the building" in ready.lbl_status.text()


def test_web_mercator_area_is_planned_in_true_metres(ready, answer):
    mercator = QgsCoordinateReferenceSystem("EPSG:3857")
    layer = QgsVectorLayer("Polygon?crs=EPSG:3857", "web", "memory")
    geom = polygon_layer(100.0).getFeature(1).geometry()
    geom.transform(dock_module.QgsCoordinateTransform(
        QgsCoordinateReferenceSystem("EPSG:32723"), mercator, QgsProject.instance()))
    f = QgsFeature()
    f.setGeometry(QgsGeometry(geom))
    layer.dataProvider().addFeatures([f])
    layer.selectAll()
    ready.iface.layer = layer
    ready.load_selected_polygon()
    ready.generate()
    answer(None)
    ready.plan_for_3d()
    assert ready.metric_crs == mercator and ready.btn_export.isEnabled()  # Cancel leaves the old mission alone
    answer(AREA, 2.0, None)
    ready.plan_for_3d()
    assert ready.metric_crs.authid() == "EPSG:32723"
    assert ready.home_metric.x() == pytest.approx(HOME.x(), abs=0.01)
    assert ready.btn_export.isEnabled()


def test_dialog(dock):
    heights = {AREA_AND_BUILDING: None, BUILDING: 11.4}
    d = PlanDialog(dock, dock._altitude_text, heights.get, 9.0)
    assert d.values() == (AREA, 2.0, None) and d.height.isHidden()
    d.target.setCurrentIndex(d.target.findData(BUILDING))
    assert d.values() == (BUILDING, 1.0, 11.4) and not d.height.isHidden()
    assert "DSM gives a height of 11.4 m" in d.lbl_info.text()
    d.target.setCurrentIndex(d.target.findData(AREA_AND_BUILDING))
    assert d.values() == (AREA_AND_BUILDING, 2.0, 9.0)
    assert "Enter the building's height" in d.lbl_info.text()
    d.detail.setValue(0.3)
    assert "instead of 0.3" in d.lbl_info.text()


def test_dialog_without_orbits(dock):
    d = PlanDialog(dock, dock._altitude_text, lambda t: None, None, "No orbits on this drone.")
    assert d.target.count() == 1


def test_height_is_read_from_the_chosen_dsm(ready, tmp_path):
    layer = add_dsm(tmp_path / "dsm.tif", tower_top=14.0)
    ready.load_selected_polygon()
    ready.refresh_rasters()
    ready.building = (QgsGeometry.fromPointXY(QgsPointXY(X0 + 150, Y0 + 150)), QgsCoordinateReferenceSystem("EPSG:32723"))
    assert ready._measured_height(AREA_AND_BUILDING) is None  # no DSM chosen
    ready.dsm.setCurrentIndex(ready.dsm.findData(layer.id()))
    assert ready._measured_height(AREA_AND_BUILDING) == 14.0
