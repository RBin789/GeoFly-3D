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
