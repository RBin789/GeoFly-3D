"""Shared test setup: a headless QGIS and the plugin importable as `geofly_qgis`."""

import atexit
import importlib.util
import os
import shutil
import sys
import tempfile

import pytest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = "geofly_qgis"

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import QgsApplication  # noqa: E402

# A throwaway QGIS profile, so tests never touch the user's settings or write files into the repo.
_PROFILE_DIR = tempfile.mkdtemp(prefix="geofly-tests-")
atexit.register(shutil.rmtree, _PROFILE_DIR, True)
_QGIS_APP = QgsApplication([], True, _PROFILE_DIR)
_QGIS_APP.initQgis()


def _load_plugin_package():
    if PACKAGE in sys.modules:
        return sys.modules[PACKAGE]
    spec = importlib.util.spec_from_file_location(
        PACKAGE, os.path.join(REPO_DIR, "__init__.py"), submodule_search_locations=[REPO_DIR]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = module
    spec.loader.exec_module(module)
    return module


_load_plugin_package()


@pytest.fixture(scope="session")
def qgis_app():
    return _QGIS_APP


@pytest.fixture
def utm_crs():
    from qgis.core import QgsCoordinateReferenceSystem
    return QgsCoordinateReferenceSystem("EPSG:32723")


FIXED_TIME = 1700000000.123


@pytest.fixture
def fixed_time(monkeypatch):
    from geofly_qgis.core import dji_exporter
    monkeypatch.setattr(dji_exporter.time, "time", lambda: FIXED_TIME)
