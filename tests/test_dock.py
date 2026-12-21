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
