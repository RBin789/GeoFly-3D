# Changelog

## Unreleased

- **Hover text everywhere:** every button, field and text in the panel and in "Plan for 3D" now explains itself when you hover over it.
- **Orbit heights with a DSM as terrain:** when the raster used for terrain following holds the building's roof, orbits now count from the ground beside the building. Before, the roof was taken for the ground, and the orbits flew too high by the building's height. The panel also warns, and Export asks first, when the terrain raster looks like a DSM. With a bare-ground DTM nothing changes, unless the building stands on a knoll at least 2 m above the ground around it, which looks the same as a roof.
- **Fix the speed at every waypoint:** optional. DJI Fly makes waypoints whose speed equals the global speed follow it, so changing the global speed in the app changed the planned speed too. With this on, the global speed is written 0.1 m/s away from the planned ones. Off by default; with it off, exports are unchanged. Not available for the Mini 4 Pro. Checked with a Lito X1 mission: DJI Fly shows the planned speed at the waypoints.
- **Orbit camera tilt:** on the first flight the camera stayed level on orbits, because the point it faces was exported at the drone's own height. That height is now worked out from the orbit's tilt and radius. Confirmed on a Lito X1: 36 photos at -50°, as planned. Missions without orbits are exported exactly as before.
- **Plan for 3D:** a button that works out all the passes from the polygon and the detail wanted: a straight-down grid, a -45° cross-grid and, for a building, three orbits. It picks the altitude, direction and speed, reads the building's height from the DSM when one is chosen, and generates the mission. The passes can be changed afterwards. Missions planned by hand are exported exactly as before.
- **Orbits around a building:** level circles with the camera always facing the building's centre, added to the pass list with their own height, radius, gimbal tilt and photo angle. Choose the building by clicking it or from its outline. Orbits use the obstacle check, photo timing, battery split and waypoint limit, and slow down on their own when the camera needs it. Not available for the Mini 4 Pro. Missions without orbits are exported exactly as before.
- **Several passes in one mission:** a list of passes, each with its own altitude, gimbal tilt, overlaps, direction and cross-grid, flown one after another. The camera turns to its new tilt between passes, written the way DJI Fly writes it. One-pass exports are unchanged. The waypoint layer gains `pass` and `gimbal`, and the lines layer `pass`.
- Export now asks you to generate again if a pass changed after the mission was generated, instead of exporting the old route.
- The flight-time estimate allows for steep height changes between waypoints.
- **Tilted camera:** photo spacing, footprint and GSD now allow for the gimbal tilt, so the front overlap holds at any tilt from -90° to -30°. This slightly changes missions planned with a tilted camera; straight-down missions are unchanged.
- **Fly past the edges:** optional margin outside the polygon so its edges are photographed about as well as the middle, including the extra run-up a tilted camera needs. Off by default.
- **Obstacle clearance:** choose a DSM and a minimum clearance, and the route is raised wherever it passes too close to a roof, tree or other obstacle, checked along the whole path. Warns about areas the DSM does not cover, a Home that looks like a roof or tree, and unsafe ways from Home to the first waypoint, and suggests a return-to-home altitude. Off by default; with it off, exports are unchanged. The waypoint layer gains `clearance` and `raised_m`.
- **Compact panel:** settings sit two to a row, and the panel scrolls when the window is shorter than it, so the bottom buttons are always reachable. Text size is unchanged.
- **Photo format:** choose 4:3 or 16:9 to match DJI Fly; 16:9 shortens the footprint along the flight line, and spacing, overlap and GSD now follow it.
- **Photo timing check:** each camera mode has a minimum time between photos (48/50 MP: 5 s, measured on the Lito X1; 12 MP: 2 s, estimated). The panel warns when photos are planned closer together, offers "Slow to …" and "Hover … s at each photo" fixes, flags short gaps after generating, and asks before exporting such a mission.
- **Hover at photos:** optional whole-second hover at every photo waypoint (0–30 s, off by default), written like DJI Fly's own waypoint hover. With hover off, exported KMZ files are byte-for-byte unchanged.
- Speed can now go down to 0.5 m/s, in 0.1 m/s steps.
- The flight-time estimate includes hover time.
- **Whole-flight time estimate:** take-off, climb, flying to the start, the route (with hover and turns), return home, descent and landing, instead of distance ÷ speed alone. On the first Lito X1 test flight it gives about 2.4–2.9 min against DJI Fly's recorded 3 min (the old estimate was 1.3 min).
- **Battery split:** set flight time per battery (Lito X1 36 min by default) and a reserve (20%). The mission stays one flight when it fits; otherwise it is split into as few flights as possible at the ends of flight lines, each within battery less reserve and 200 waypoints. A line that is too long on its own is cut as a last resort, with a warning. Export writes one KMZ per flight, and asks first if any flight is still too long.

## English translation

- Translated the plugin to English: UI text, messages, errors, comments, layer names, README, changelog and metadata.
- Waypoint layer fields renamed: `tipo` → `type`, `foto` → `photo`.
- Split KMZ files are now named `*_part_NN.kmz` (was `*_parte_NN.kmz`); the default save name is `GeoFly_QGIS_Mission.kmz`.
- The panel now reads its version from `metadata.txt` instead of a hard-coded `v1.1.0`.
- No change to flight maths or to the content of exported KMZ files.
- Added a test suite (`./run_tests.sh`), including golden copies of the exported KMZ files.
- Moved mission statistics, layer building and export preparation out of the panel into `core/` (same behaviour).
- Fixed: setting Home on the map before loading a polygon left Home unusable ("Set the Home point").
- Removed the Mavic 3 Enterprise and Matrice 4E camera profiles, which could not be selected.

## 1.2.2 — 2026-10-14

- Qt6/QGIS compatibility: enums updated to the scoped syntax required by the official checker.
- Fixed uses of `Qgis.GeometryType`, `Qgis.DistanceUnit`, `Qgis.RasterIdentifyFormat` and `Qt.DockWidgetArea`.
- Removed the "experimental profile" confirmation on export for models whose native KMZ format has been confirmed by DJI Fly.
- DJI Fly compatibility messages and documentation revised.
- No change to grid geometry, GSD, terrain following, waypoint splitting, photo actions or the structure of the DJI Fly exporters.

## 1.2.1

- Analysed a native KMZ generated by DJI Fly for the DJI Mini 3 Pro.
- Confirmed `droneEnumValue=68`, `droneSubEnumValue=0`, namespace `http://www.uav.com/wpmz/1.0.2`, `wpmz/` folder and no `payloadInfo`.
- Mini 3 Pro now uses the same native DJI Fly 1.0.2 exporter as the Mini 5 Pro, Lito X1 and Lito 1.
- Mini 4 Pro profile unchanged; it remains the field-validated profile.
- No change to grid, GSD, terrain, waypoint or photo-action logic.

## 1.2.0 — 2026-10-13

- Analysed native KMZ files generated by DJI Fly for the DJI Mini 5 Pro, DJI Lito X1 and DJI Lito 1.
- All three models use the same native envelope: `wpmz/template.kml` + `wpmz/waylines.wpml`, namespace `http://www.uav.com/wpmz/1.0.2`, `droneEnumValue=68`, `droneSubEnumValue=0` and no `payloadInfo` in `missionConfig`.
- Added a dedicated native exporter for the Mini 5 Pro, Lito X1 and Lito 1.
- DJI Lito 1 added to the selector with 12 MP and 48 MP modes.
- Mini 4 Pro stays exactly on the legacy, field-validated profile; its export has not been changed.
- Mini 3 Pro stays experimental on the previous profile, as no native KMZ for this model had been provided yet.
- Safety confirmation kept before exporting profiles not yet flight-validated by GeoFly.

## 1.1.0

- Experimental DJI Fly export enabled for the DJI Mini 5 Pro.
- Experimental DJI Fly export enabled for the DJI Lito X1.
- Experimental DJI Fly export enabled for the DJI Mini 3 Pro.
- Mini 4 Pro keeps the same field-validated export profile.
- Experimental profiles show a confirmation before generating the KMZ.
- No change to grid, GSD, terrain, waypoint splitting, gimbal or flight logic for the Mini 4 Pro profile.

## 1.0.1 — 2026-10-10

- Security fix for publication in the official QGIS repository.
- Removed the unused `xml.sax.saxutils.escape` import flagged by Bandit.
- No functional change to flight planning, terrain following, calculations, interface or DJI Fly KMZ export.

## 1.0.0 — 2026-10-10

First stable public release prepared for distribution through the official QGIS plugin repository.

- Planning from a selected polygon.
- Home Point on the map or at the centroid.
- Configurable AGL altitude, overlaps, direction, speed and gimbal.
- Single and cross-grid flight.
- DJI Mini 5 Pro, Mini 4 Pro, Mini 3 Pro and Lito X1 profiles.
- Camera resolution modes according to the available profiles.
- Footprint, spacing and GSD calculation.
- Terrain following from a DEM/DTM raster.
- Temporary flight line, waypoint and Home layers.
- DJI Fly KMZ export field-validated for the DJI Mini 4 Pro.
- Documented the procedure for replacing the KMZ of a mission previously created in DJI Fly.
