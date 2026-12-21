def test_package_imports():
    from geofly_qgis.core import cameras, dji_exporter, flight, layers, mission, terrain, version  # noqa: F401
    import geofly_qgis.dock  # noqa: F401
