#!/bin/sh
# Run the GeoFly test suite with the Python bundled in QGIS (needed for qgis.core).
# Usage: ./run_tests.sh [pytest args]
# Override the QGIS location with QGIS_APP=/path/to/QGIS.app
set -e
cd "$(dirname "$0")"
QGIS_APP="${QGIS_APP:-/Applications/QGIS.app}"
QGIS_CONTENTS="$QGIS_APP/Contents"
PYTHON="$(ls "$QGIS_CONTENTS"/MacOS/python3.* 2>/dev/null | head -n 1)"
SITE="$(ls -d "$QGIS_CONTENTS"/Resources/python3.*/site-packages 2>/dev/null | head -n 1)"
if [ -z "$PYTHON" ] || [ -z "$SITE" ]; then
    echo "QGIS Python not found under $QGIS_APP (set QGIS_APP)." >&2
    exit 1
fi
export PYTHONHOME="$QGIS_CONTENTS/Frameworks"
export PYTHONPATH="$PWD/.test-deps:$SITE"
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"
if ! "$PYTHON" -c "import pytest" 2>/dev/null; then
    echo "Installing pytest into .test-deps/ ..."
    "$PYTHON" -m pip install --quiet --target .test-deps pytest
fi
exec "$PYTHON" -m pytest "$@"
