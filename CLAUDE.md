# CLAUDE.md

Working rules for this repository (a fork of GeoFly-QGIS, a QGIS plugin).

## Git

- Do the work on a feature branch, never directly on `main`.
- Commit after each logical step, and only once the checks for that step pass. Use clear, descriptive commit messages.
- Push only to `origin` (this fork). Never push to `upstream` (the original GeoFly-QGIS repository).
- Never force-push.

## Code style

- Use a single space on each side of `=` in assignments, e.g. `var1 = var2`. Do not align `=` across lines with extra spaces.

## Plugin symlink (macOS)

- QGIS loads the plugin from a symlink to this repository:
  `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/geofly_qgis` → this repo.
- If a real folder already exists at that path, move it to `~/Desktop` as a backup before creating the symlink. Never delete it.

## Behaviour to preserve

- Do not change flight maths (grid, spacing, GSD, terrain following) or the structure/content of the exported DJI Fly KMZ files.
- Keep the GPL-2.0 licence and the original author credit.

## Tests

- Run `./run_tests.sh` (add `-q` for short output). It uses the Python inside QGIS, so QGIS must be installed.
- `tests/golden/` holds reference KMZ files. They must keep passing unchanged. Only regenerate them (`UPDATE_GOLDEN=1`) when a change is meant to alter the KMZ.
- New options are off by default, so that default exports stay byte-for-byte the same.

## Code map

- `dock.py`: the panel. Keep logic in `core/`, where it can be tested without the panel.
- `core/cameras.py`: camera profiles, spacing, footprint, GSD, tilt.
- `core/flight.py`: one grid of flight lines. `core/passes.py`: several passes joined into one route.
- `core/orbits.py`: level circles around a building, facing its centre.
- `core/auto_plan.py`: the passes chosen by "Plan for 3D". `plan_dialog.py`: the question it asks.
- `core/terrain.py`: terrain following from a DEM/DTM. `core/clearance.py`: raising the route over obstacles in a DSM.
- `core/photo_timing.py`: time between photos. `core/flight_time.py`: flight time and battery-sized flights.
- `core/dji_exporter.py`: the KMZ files. `core/layers.py`: the QGIS layers.

## Facts that are easy to get wrong

- KMZ heights (`executeHeight`) are relative to the take-off point, not the ground. Everything is measured from Home, so Home must be the real take-off point.
- Waypoints carry `point` (metric CRS), `execute_h`, `photo`, `grid`, `row`, `pass` and `gimbal`. Flights are split only where `grid` or `row` changes, so every flight line needs its own pair.
- Orbit waypoints also carry `poi`, `speed` (for the leg that leaves the waypoint) and `level` (the obstacle check raises waypoints that share it together).
- On orbits the camera tilt comes from the height of `waypointPoiPoint` (`aim_height`), because DJI Fly drops gimbal actions on waypoints that face a point. Confirmed in flight on the Lito X1.
- DJI Fly makes a waypoint whose `waypointSpeed` equals `globalTransitionalSpeed` follow the global speed.
- The terrain raster may be a DSM. `building_ground` spots a roof at the orbits' centre and uses the ground beside it instead.
- DJI Fly allows 200 waypoints per file.
- The Lito X1 flies through waypoints without stopping, even though the KMZ asks it to stop. Use hover to make it wait.
- In the native KMZ, `<coordinates>` is longitude,latitude but `waypointPoiPoint` is latitude,longitude,altitude.
- The camera needs about 5 s between photos in 48 MP (measured). 12 MP kept up at 2.75 s; the 2 s in the profile is an estimate.
