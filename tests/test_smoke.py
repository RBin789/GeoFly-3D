import importlib

import pytest

MODULES = [
    "geofly_qgis.plugin",
    "geofly_qgis.dock",
    "geofly_qgis.core.cameras",
    "geofly_qgis.core.dji_exporter",
    "geofly_qgis.core.flight",
    "geofly_qgis.core.layers",
    "geofly_qgis.core.mission",
    "geofly_qgis.core.terrain",
    "geofly_qgis.core.version",
]


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name):
    importlib.import_module(name)


def test_class_factory_returns_plugin():
    import geofly_qgis
    from geofly_qgis.plugin import GeoFlyPlugin
    assert isinstance(geofly_qgis.classFactory(object()), GeoFlyPlugin)
