"""QGIS starts the plugin through classFactory."""


def test_class_factory_returns_plugin():
    import geofly_qgis
    from geofly_qgis.plugin import GeoFlyPlugin
    assert isinstance(geofly_qgis.classFactory(object()), GeoFlyPlugin)
