"""Light checks on the panel, driven headlessly with a stub QGIS interface."""

import pytest
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapCanvas

from geofly_qgis.core.cameras import CAMERA_PROFILES, DRONE_MODES
from geofly_qgis.core.version import plugin_version
from geofly_qgis.dock import GeoFlyDock

X0, Y0 = 500000.0, 8000000.0


class StubIface:
    def __init__(self):
        self.canvas = QgsMapCanvas()
        self.layer = None

    def mapCanvas(self):
        return self.canvas

    def activeLayer(self):
        return self.layer


@pytest.fixture
def project():
    p = QgsProject.instance()
    p.clear()
    p.setCrs(QgsCoordinateReferenceSystem("EPSG:32723"))
    yield p
    p.clear()


@pytest.fixture
def dock(qgis_app, project, monkeypatch):
    # Message boxes are modal and would block a headless run; record them instead.
    import geofly_qgis.dock as dock_module
    shown = []
    for kind in ("warning", "information", "critical"):
        monkeypatch.setattr(dock_module.QMessageBox, kind, lambda *a, _k=kind: shown.append((_k, a[-1])))
    iface = StubIface()
    d = GeoFlyDock(iface)
    d.shown_messages = shown
    yield d
    d.deleteLater()


def polygon_layer(size=200.0):
    layer = QgsVectorLayer("Polygon?crs=EPSG:32723", "area", "memory")
    f = QgsFeature()
    f.setGeometry(QgsGeometry.fromWkt(
        f"POLYGON(({X0} {Y0}, {X0 + size} {Y0}, {X0 + size} {Y0 + size}, {X0} {Y0 + size}, {X0} {Y0}))"
    ))
    layer.dataProvider().addFeatures([f])
    layer.selectAll()
    return layer


def labels(widget):
    from qgis.PyQt.QtWidgets import QLabel
    return [w.text() for w in widget.findChildren(QLabel)]


def test_panel_builds_and_shows_version(dock):
    assert any(t.startswith(f"v{plugin_version()} — ") for t in labels(dock))
    assert dock.lbl_status.text() == "Ready."
    assert not dock.btn_export.isEnabled()


def test_drone_change_updates_camera_list(dock):
    for i in range(dock.drone.count()):
        dock.drone.setCurrentIndex(i)
        drone = dock.drone.currentData()
        keys = [dock.camera_mode.itemData(j) for j in range(dock.camera_mode.count())]
        assert keys == DRONE_MODES[drone]
        shown = [dock.camera_mode.itemText(j) for j in range(dock.camera_mode.count())]
        assert shown == [CAMERA_PROFILES[key]["mode"] for key in keys]
        assert dock._camera_profile() is CAMERA_PROFILES[keys[0]]


def test_generate_creates_layers_and_enables_export(dock, project):
    dock.iface.layer = polygon_layer()
    dock.load_selected_polygon()
    assert dock.home_metric is not None
    dock.altitude.setValue(60)
    dock.generate()
    assert dock.btn_export.isEnabled(), dock.lbl_status.text()
    assert dock.waypoints
    names = sorted(layer.name() for layer in project.mapLayers().values())
    assert names == ["GeoFly - Flight lines", "GeoFly - Home", "GeoFly - Waypoints"]
    assert "Mission:" in dock.lbl_status.text()

    count_single = len(dock.waypoints)
    dock.cross.setChecked(True)
    dock.generate()
    assert len(dock.waypoints) > count_single
    assert len(project.mapLayers()) == 3  # old layers replaced, not duplicated


def test_home_set_on_map_before_polygon_is_usable(dock):
    """Regression: clicking Home before loading a polygon used to leave Home without a metric position."""
    dock._home_clicked(QgsPointXY(X0 + 10, Y0 + 10), None)
    dock.iface.layer = polygon_layer()
    dock.load_selected_polygon()
    assert dock.home_metric is not None
    assert dock.home_metric.x() == pytest.approx(X0 + 10)
    dock.generate()
    assert dock.btn_export.isEnabled(), dock.lbl_status.text()


def select_camera(dock, key):
    profile = CAMERA_PROFILES[key]
    dock.drone.setCurrentIndex(dock.drone.findData(profile["drone"]))
    dock.camera_mode.setCurrentIndex(dock.camera_mode.findData(key))


def lito_test_flight_settings(dock):
    """The first Lito X1 test flight: 48 MP, 16:9, 20 m, 80 % / 70 %, 2 m/s, no hover."""
    select_camera(dock, "litox1_48")
    dock.aspect.setCurrentIndex(dock.aspect.findData("16:9"))
    dock.altitude.setValue(20)
    dock.front.setValue(80)
    dock.side.setValue(70)
    dock.speed.setValue(2.0)
    dock.hover.setValue(0)


def test_default_settings_have_no_timing_warning(dock):
    assert dock.lbl_timing.text().startswith("Camera OK")
    assert dock.btn_fix_speed.isHidden() and dock.btn_fix_hover.isHidden()
    assert dock.aspect.currentData() == "4:3"
    assert dock.hover.value() == 0


def test_photo_format_changes_image_size_label(dock):
    select_camera(dock, "litox1_48")
    assert "8064×6048 px (4:3)" in dock.lbl_camera_info.text()
    dock.aspect.setCurrentIndex(dock.aspect.findData("16:9"))
    assert "8064×4536 px (16:9)" in dock.lbl_camera_info.text()


def test_too_close_photos_show_warning_and_fixes(dock):
    lito_test_flight_settings(dock)
    assert dock.lbl_timing.text().startswith("⚠")
    assert "48 MP needs at least 5 s" in dock.lbl_timing.text()
    assert not dock.btn_fix_speed.isHidden()
    assert dock.btn_fix_speed.text() == "Slow to 0.6 m/s"
    assert dock.btn_fix_hover.text() == "Hover 4 s at each photo"


def test_slow_down_fix(dock):
    lito_test_flight_settings(dock)
    dock.btn_fix_speed.click()
    assert dock.speed.value() == pytest.approx(0.6)
    assert dock.lbl_timing.text().startswith("Camera OK")


def test_hover_fix(dock):
    lito_test_flight_settings(dock)
    dock.btn_fix_hover.click()
    assert dock.hover.value() == 4
    assert dock.speed.value() == pytest.approx(2.0)
    assert dock.lbl_timing.text().startswith("Camera OK")


def test_generate_warns_and_export_asks_first(dock, monkeypatch, tmp_path):
    import geofly_qgis.dock as dock_module
    lito_test_flight_settings(dock)
    dock.iface.layer = polygon_layer(60.0)
    dock.load_selected_polygon()
    dock.generate()
    assert "⚠" in dock.lbl_status.text() and "photo gaps are shorter" in dock.lbl_status.text()

    asked = []
    dialogs = []
    monkeypatch.setattr(dock_module.QMessageBox, "question",
                        lambda *a: asked.append(a[2]) or dock_module.QMessageBox.StandardButton.No)
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName",
                        lambda *a: dialogs.append(a) or (str(tmp_path / "m.kmz"), ""))
    dock.export()
    assert asked and not dialogs, "declining must stop before the save dialog"

    dock.btn_fix_hover.click()
    asked.clear()
    dock.export()
    assert not asked and dialogs
    kmz = [p for p in tmp_path.iterdir() if p.suffix == ".kmz"]
    assert kmz
    import zipfile
    with zipfile.ZipFile(kmz[0]) as z:
        assert "<wpml:hoverTime>4</wpml:hoverTime>" in z.read("wpmz/waylines.wpml").decode()


def test_battery_defaults_follow_drone(dock):
    from geofly_qgis.core.cameras import BATTERY_MINUTES
    select_camera(dock, "litox1_12")
    assert dock.battery.value() == BATTERY_MINUTES["DJI Lito X1"] == 36
    assert dock.reserve.value() == 20
    assert "28.8 min per flight" in dock.lbl_usable.text()
    dock.reserve.setValue(10)
    assert "32.4 min per flight" in dock.lbl_usable.text()
    select_camera(dock, "mini4pro_12")
    assert dock.battery.value() == BATTERY_MINUTES["DJI Mini 4 Pro"]


def test_small_mission_is_one_flight(dock):
    select_camera(dock, "litox1_12")
    dock.iface.layer = polygon_layer(100.0)
    dock.load_selected_polygon()
    dock.altitude.setValue(40)
    dock.speed.setValue(5)
    dock.generate()
    assert "in 1 flight" in dock.lbl_status.text()


def test_large_mission_is_split_and_exported_per_flight(dock, tmp_path, monkeypatch):
    import zipfile
    import geofly_qgis.dock as dock_module
    select_camera(dock, "litox1_12")
    dock.iface.layer = polygon_layer(600.0)
    dock.load_selected_polygon()
    dock.altitude.setValue(40)
    dock.front.setValue(70)
    dock.side.setValue(70)
    dock.speed.setValue(3)
    dock.battery.setValue(10)
    dock.generate()
    flights = dock._plan_flights()
    assert len(flights) > 1
    assert f"in {len(flights)} flights" in dock.lbl_status.text()
    assert all(f["fits"] for f in flights)

    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "m.kmz"), ""))
    monkeypatch.setattr(dock_module.QMessageBox, "question", lambda *a: dock_module.QMessageBox.StandardButton.Yes)
    dock.export()
    files = sorted(p.name for p in tmp_path.iterdir())
    assert files == [f"m_part_{i:02d}.kmz" for i in range(1, len(flights) + 1)]
    counts = []
    for name in files:
        with zipfile.ZipFile(tmp_path / name) as z:
            counts.append(z.read("wpmz/waylines.wpml").decode().count("<Placemark>"))
    assert counts == [f["waypoints"] for f in flights]


def add_dsm(path, tower_top=0.0, home_roof=0.0):
    """Flat 1 m DSM over the 200 m test polygon plus a margin, with a building in the north-east."""
    import numpy as np
    from qgis.core import QgsRasterLayer
    from test_clearance import write_raster
    values = np.zeros((300, 300))
    values[80:120, 180:220] = tower_top
    values[270:290, 5:25] = home_roof  # around Home, set at (-35, -30) from the polygon's corner
    write_raster(path, values, origin=(X0 - 50, Y0 + 250))
    layer = QgsRasterLayer(str(path), "site dsm")
    QgsProject.instance().addMapLayer(layer)
    return layer


def obstacle_mission(dock, tmp_path, **kwargs):
    layer = add_dsm(tmp_path / "dsm.tif", **kwargs)
    select_camera(dock, "litox1_12")
    dock.iface.layer = polygon_layer()
    dock.load_selected_polygon()
    dock.home_metric = QgsPointXY(X0 - 35, Y0 - 30)
    dock.altitude.setValue(60)
    dock.speed.setValue(4)
    dock.refresh_rasters()
    dock.dsm.setCurrentIndex(dock.dsm.findData(layer.id()))
    dock.obstacles.setChecked(True)


def test_obstacle_check_is_off_by_default(dock):
    assert not dock.obstacles.isChecked()
    dock.iface.layer = polygon_layer()
    dock.load_selected_polygon()
    dock.generate()
    assert dock.obstacle_report is None
    assert "Obstacles" not in dock.lbl_status.text()


def test_obstacle_check_raises_route(dock, tmp_path):
    obstacle_mission(dock, tmp_path, tower_top=65.0)
    dock.generate()
    assert not dock.shown_messages
    heights = [w["execute_h"] for w in dock.waypoints]
    assert max(heights) == pytest.approx(75.0) and min(heights) == pytest.approx(60.0)
    assert "Obstacles: raised" in dock.lbl_status.text()
    assert "return-to-home altitude to at least 75 m" in dock.lbl_status.text()
    layer = [x for x in QgsProject.instance().mapLayers().values() if x.name() == "GeoFly - Waypoints"][0]
    assert max(f["raised_m"] for f in layer.getFeatures()) == pytest.approx(15.0)
    assert min(f["clearance"] for f in layer.getFeatures()) == pytest.approx(10.0)


def test_obstacle_check_needs_a_dsm(dock, tmp_path):
    obstacle_mission(dock, tmp_path)
    dock.dsm.setCurrentIndex(0)
    dock.generate()
    assert dock.shown_messages == [("critical", "Select a DSM raster for the obstacle check.")]


def test_export_asks_when_home_looks_like_a_roof(dock, tmp_path, monkeypatch):
    import geofly_qgis.dock as dock_module
    obstacle_mission(dock, tmp_path, home_roof=5.0)
    # Close enough to the roof's edge for open ground to be within reach of the check.
    dock.home_metric = QgsPointXY(X0 - 40, Y0 - 25)
    dock.generate()
    assert "set Home to your take-off point" in dock.lbl_status.text()
    asked = []
    monkeypatch.setattr(dock_module.QMessageBox, "question",
                        lambda *a: asked.append(a[2]) or dock_module.QMessageBox.StandardButton.No)
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("must not save"))
    dock.export()
    assert len(asked) == 1 and "roof or a tree" in asked[0]


def test_changed_split_needs_a_new_check(dock, tmp_path, monkeypatch):
    import geofly_qgis.dock as dock_module
    obstacle_mission(dock, tmp_path)
    dock.generate()
    assert len(dock._plan_flights()) == 1
    dock.battery.setValue(6)
    assert len(dock._plan_flights()) > 1
    monkeypatch.setattr(dock_module.QMessageBox, "question", lambda *a: dock_module.QMessageBox.StandardButton.Yes)
    dock.export()
    assert dock.shown_messages and "Generate the mission again" in dock.shown_messages[-1][1]


def load_area(dock, altitude=40):
    select_camera(dock, "litox1_12")
    dock.iface.layer = polygon_layer()
    dock.load_selected_polygon()
    dock.altitude.setValue(altitude)
    dock.speed.setValue(4)


def flown_extent(dock):
    ys = [w["point"].y() - Y0 for w in dock.waypoints]
    return min(ys), max(ys)


def test_edge_margin_is_off_by_default(dock):
    load_area(dock)
    dock.generate()
    assert not dock.margin.isChecked()
    assert flown_extent(dock) == pytest.approx((0, 200))
    assert "outside the polygon" not in dock.lbl_spacing.text()


def test_edge_margin_and_tilt(dock):
    load_area(dock)
    dock.gimbal.setValue(-45)
    assert "photos land 40 m ahead" in dock.lbl_spacing.text()
    assert 'Tick "Fly past the edges"' in dock.lbl_spacing.text()
    dock.margin.setChecked(True)
    assert "Flies up to 61 m outside the polygon" in dock.lbl_spacing.text()
    assert 'Tick "Fly past' not in dock.lbl_spacing.text()
    dock.generate()
    assert not dock.shown_messages
    low, high = flown_extent(dock)
    assert low == pytest.approx(-61.4, abs=0.5) and high == pytest.approx(261.4, abs=0.5)


def test_near_horizon_tilt_is_explained(dock):
    dock.gimbal.setValue(-20)
    assert "mostly horizon" in dock.lbl_spacing.text()


def pass_texts(dock):
    return [dock.pass_list.item(i).text() for i in range(dock.pass_list.count())]


def test_panel_starts_with_one_pass(dock):
    assert pass_texts(dock) == ["1. 110 m, camera -90°, direction 0°"]
    assert not dock.btn_remove_pass.isEnabled()


def test_fields_follow_the_selected_pass(dock):
    dock.altitude.setValue(60)
    dock.add_pass()
    dock.altitude.setValue(40)
    dock.gimbal.setValue(-45)
    dock.cross.setChecked(True)
    assert pass_texts(dock) == ["1. 60 m, camera -90°, direction 0°", "2. 40 m, camera -45°, direction 0°, cross-grid"]
    dock.pass_list.setCurrentRow(0)
    assert (dock.altitude.value(), dock.gimbal.value(), dock.cross.isChecked()) == (60, -90, False)
    dock.pass_list.setCurrentRow(1)
    assert (dock.altitude.value(), dock.gimbal.value(), dock.cross.isChecked()) == (40, -45, True)
    dock.remove_pass()
    assert pass_texts(dock) == ["1. 60 m, camera -90°, direction 0°"]
    assert dock.altitude.value() == 60 and dock.gimbal.value() == -90
    dock.remove_pass()
    assert dock.pass_list.count() == 1, "the last pass cannot be removed"


def test_timing_checks_the_tightest_pass(dock):
    select_camera(dock, "litox1_12")
    dock.altitude.setValue(100)
    dock.speed.setValue(4)
    assert dock.lbl_timing.text().startswith("Camera OK")
    dock.add_pass()
    dock.altitude.setValue(20)
    dock.pass_list.setCurrentRow(0)  # the problem is reported whichever pass is selected
    assert dock.lbl_timing.text().startswith("⚠") and "in pass 2" in dock.lbl_timing.text()
    dock.btn_fix_speed.click()
    assert dock.lbl_timing.text().startswith("Camera OK")


def test_two_passes_generate_and_export_as_one_mission(dock, tmp_path, monkeypatch):
    import zipfile
    import geofly_qgis.dock as dock_module
    load_area(dock, altitude=100)
    dock.add_pass()
    dock.altitude.setValue(80)
    dock.gimbal.setValue(-45)
    dock.generate()
    assert not dock.shown_messages
    assert "2 passes" in dock.lbl_status.text() and "in 1 flight" in dock.lbl_status.text()
    assert {(w["pass"], w["execute_h"], w["gimbal"]) for w in dock.waypoints} == {(1, 100.0, -90), (2, 80.0, -45)}
    layer = [x for x in QgsProject.instance().mapLayers().values() if x.name() == "GeoFly - Waypoints"][0]
    assert {(f["pass"], f["gimbal"]) for f in layer.getFeatures()} == {(1, -90), (2, -45)}

    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "m.kmz"), ""))
    monkeypatch.setattr(dock_module.QMessageBox, "question", lambda *a: dock_module.QMessageBox.StandardButton.Yes)
    dock.export()
    with zipfile.ZipFile(tmp_path / "m.kmz") as z:
        text = z.read("wpmz/waylines.wpml").decode()
    assert "<wpml:gimbalPitchRotateAngle>-90<" in text and "<wpml:gimbalPitchRotateAngle>-45<" in text


def test_export_refuses_after_a_pass_changed(dock, monkeypatch):
    import geofly_qgis.dock as dock_module
    load_area(dock)
    dock.generate()
    dock.altitude.setValue(45)
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("must not save"))
    dock.export()
    assert "passes changed" in dock.shown_messages[-1][1]


def test_own_speeds_option_reaches_the_export(dock, tmp_path, monkeypatch):
    import geofly_qgis.dock as dock_module
    assert not dock.own_speeds.isChecked(), "off by default"
    seen = []
    monkeypatch.setattr(dock_module, "export_kmz", lambda *a, **k: seen.append(k["own_speeds"]) or ["m.kmz"])
    monkeypatch.setattr(dock_module.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "m.kmz"), ""))
    yes = dock_module.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(dock_module.QMessageBox, "question", lambda *a: yes)
    dock.drone.setCurrentIndex(dock.drone.findText("DJI Lito X1"))
    dock.iface.layer = polygon_layer()
    dock.load_selected_polygon()
    dock.generate()
    dock.export()
    dock.own_speeds.setChecked(True)
    dock.export()
    assert seen == [False, True], dock.shown_messages
    dock.drone.setCurrentIndex(dock.drone.findText("DJI Mini 4 Pro"))
    assert not dock.own_speeds.isEnabled()


def test_same_raster_for_terrain_and_obstacles_is_reported(dock, tmp_path):
    obstacle_mission(dock, tmp_path)
    dock.dem.setCurrentIndex(dock.dem.findData(dock.dsm.currentData()))
    dock.generate()
    assert "bare-ground DTM" not in dock.lbl_status.text(), "terrain following is off"
    dock.terrain.setChecked(True)
    dock.generate()
    assert not dock.shown_messages
    assert "is also chosen as the DSM" in dock.lbl_status.text()


def without_hover_text(widget):
    from qgis.PyQt.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QGroupBox, QLabel, QListWidget
    kinds = (QAbstractButton, QAbstractSpinBox, QComboBox, QGroupBox, QLabel, QListWidget)
    found = [w for kind in kinds for w in widget.findChildren(kind)]
    assert found
    return [f"{type(w).__name__} {getattr(w, 'text', getattr(w, 'title', str))()!r}" for w in found if not w.toolTip()]


def test_everything_in_the_panel_has_hover_text(dock):
    assert without_hover_text(dock.widget()) == []


@pytest.mark.parametrize("no_orbits", ["", "Not available."])
def test_everything_in_the_plan_dialog_has_hover_text(qgis_app, no_orbits):
    from geofly_qgis.plan_dialog import PlanDialog
    dialog = PlanDialog(None, lambda detail, height: "", lambda target: None, no_orbits=no_orbits)
    assert without_hover_text(dialog) == []
