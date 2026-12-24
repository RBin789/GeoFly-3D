# GeoFly QGIS

**GeoFly QGIS** is a plugin for planning photogrammetric missions directly in QGIS.

It generates flight lines and waypoints from a selected polygon, calculates photogrammetric parameters for each camera profile, can follow the terrain using a DEM/DTM loaded in the project, and exports missions as **DJI Fly-compatible KMZ** files for the enabled export profiles.

## Native DJI Fly profiles

Since v1.2.1, GeoFly QGIS includes a dedicated exporter based on KMZ files produced by DJI Fly itself for the **DJI Mini 5 Pro**, **DJI Mini 3 Pro**, **DJI Lito X1** and **DJI Lito 1**. These models use `wpmz/template.kml` and `wpmz/waylines.wpml`, the `http://www.uav.com/wpmz/1.0.2` namespace and `droneEnumValue=68`.

The **DJI Mini 4 Pro profile has not been changed**, as it has already been field-validated with GeoFly. The new profiles should first be tested with a short mission in an open area.


## Author

**Pítolas Armini B. da Silva**  
Contact: **arminipitolas@gmail.com**

## Main features

- Planning from **a single selected polygon feature** in QGIS.
- **Home Point** set on the map or at the centroid.
- Configurable:
  - AGL flight altitude;
  - front overlap;
  - side overlap;
  - flight line direction;
  - speed;
  - gimbal pitch.
- Single-grid or **cross-grid (+90°)** flight.
- **Orbits** around a building, with the camera facing its centre.
- **Plan for 3D:** works out all the passes from the polygon and the detail you want.
- Calculation of **camera footprint, line spacing, photo spacing and estimated GSD**, for **4:3 or 16:9** photos.
- **Photo timing check:** warns when photos are planned closer together than the camera can take them, and offers to slow down or hover at each photo.
- Profiles available in the selector:
  - DJI Mini 5 Pro — 12 MP / 50 MP;
  - DJI Mini 4 Pro — 12 MP / 48 MP;
  - DJI Mini 3 Pro — 12 MP / 48 MP;
  - DJI Lito X1 — 12 MP / 48 MP.
- Terrain following using **any DEM/DTM raster loaded in QGIS**.
- **Obstacle clearance** using a surface raster (DSM): raises the route over roofs and trees, checked along the whole path.
- Temporary layers created in the **GeoFly** group:
  - Flight lines;
  - Waypoints;
  - Home.
- Waypoints with terrain-check attributes, including `ground_msl`, `execute_h`, `agl_check`, `clearance`, `raised_m`, `pass` and `gimbal`.
- **Whole-flight time estimate** (take-off, climb, transit, route, return and landing) and **splitting into battery-sized flights** at the ends of flight lines, also respecting DJI Fly's 200-waypoint limit.
- **DJI Fly KMZ** export for the enabled export profiles.

## Terrain following

When terrain following is enabled, GeoFly samples the raster elevation at the Home Point and at each waypoint.

For DJI missions in `relativeToStartPoint` mode, the execution height is calculated as:

```text
executeHeight = target_AGL + (waypoint_ground_elevation - home_ground_elevation)
```

The `agl_check` field lets you verify that the resulting height stays consistent with the planned AGL.

> **Warning:** a DTM represents the bare terrain, whereas a DSM may include buildings and vegetation. The pilot is responsible for choosing the appropriate surface and checking for real obstacles.

Choose a **DTM** here. With a DSM, the grids rise and dip over roofs and trees. The panel warns when the same raster is also chosen as the DSM, or when it shows the roof of the building to orbit; the orbits then count from the ground beside the building. Without a DTM, turn terrain following off if the ground is nearly flat.

## Obstacle clearance

Load a **DSM** (a surface raster that includes roofs and trees), choose it in **4. Terrain and obstacles**, tick **Clear obstacles by** and set the clearance (default 10 m). It works with or without terrain following, and is off by default.

- Every leg is checked along its whole length and 3 m to each side, using every raster cell in that strip. Where the route passes too close, the waypoints at both ends of the leg are raised. Nothing is lowered or moved sideways.
- Heights are measured from the DSM's own height at Home, because DJI heights are relative to the take-off point. The DSM can use any vertical datum in metres, but it must cover Home, and **Home must be your real take-off point, on open ground**.
- The panel warns, and Export asks first, when part of the route is not covered by the DSM, when Home looks like it is on a roof or tree, or when the way from Home to a flight's first waypoint passes too close to something.
- It also gives a minimum **return-to-home altitude** to set in DJI Fly. The exported KMZ does not set this.

A DSM can come from an earlier flight processed in WebODM (with `dsm` enabled), from government LiDAR, or from Copernicus GLO-30 (nearly worldwide, but at 30 m per pixel too coarse for single trees or houses).

> **Warning:** a DSM can miss power lines and thin branches, and shows nothing built or grown since it was made. Always look over the site before flying.

## Plan for 3D

**Plan for 3D…** in **3. Passes** works out a whole mission for a 3D model. Select or load a polygon, set Home, and choose what to model:

- **The whole area:** a straight-down grid and a cross-grid with the camera at -45°, both with 80% front and 70% side overlap.
- **The area and one building in it:** the same, plus three orbits around a building. If no building has been chosen yet, the panel asks you to click it.
- **One building:** the polygon is the building's outline. The grids fly over it, and three orbits pass 12 m from its corners.

**Detail** is the size on the ground of one photo pixel in the straight-down photos, and sets the altitude. The tilted photos are coarser, because the ground is further away. The altitude stays between 10 and 120 m, and at least 10 m above the building; the panel says when that changes the detail.

**Building height** is read from the DSM chosen in **4. Terrain and obstacles** when there is one: the highest point inside the outline, above the ground beside it. Check it, because a tree over the roof makes it too high. Without a DSM, type it in.

The button replaces the passes in the list, sets the direction along the polygon's longest side, turns on **Fly past the edges**, and lowers the speed when the camera needs at least 2.75 s between photos (5 s in 48/50 MP). It then generates the mission and shows photos, time and number of flights. Everything can still be changed afterwards. It does not turn on terrain following or the obstacle check: tick those yourself when you have the rasters.

> Fine detail over a large area takes many flights: a 200 × 200 m area at 1 cm/px in 12 MP is about 2,200 photos in 14 flights, against 5 flights at 2 cm/px.

## Several passes in one mission

**3. Passes** lists the passes the drone flies, in order, as one mission. Each has its own altitude, gimbal tilt, overlaps, direction and optional cross-grid; the fields below the list belong to the selected pass. **Add pass** copies the selected pass so you can change it. For a house, a good start is one pass straight down and one cross-grid at -45° for the walls.

Speed, hover, photo format and **Fly past the edges** apply to every pass. The photo timing check uses the pass whose photos are closest together. The mission is still split only when it does not fit the battery or 200 waypoints. After changing a pass, generate again before exporting.

In the KMZ, the camera turns to its new tilt on the way to the next pass, written the way DJI Fly writes a gimbal change. A mission with one pass is exported exactly as before.

> Try a new multi-pass mission somewhere open first, and check that the camera tilts between passes.

## Orbits around a building

Orbits are level circles around one building, with the camera always facing its centre, so that the walls are photographed properly. They are flown in the same mission as the grid passes, or on their own without a polygon.

1. In **3. Passes**, click **Add orbits** and give the building's height. Three orbits are added, for example at 30, 18 and 8 m for an 11 m house. After that, the button adds one more at a time.
2. Select an orbit, then **Click building** (its centre) or **Use selected outline**. An outline also sets every radius to pass 12 m from the building's corners. The radius counts from the centre, not from the walls.
3. Adjust height, radius, gimbal and photo angle (10° gives 36 photos per orbit).

- **Order:** grids first, then orbits from the highest to the lowest, each starting at the point nearest Home. After the grids, the drone comes down beside the building, not across it. Keep Home outside the circles.
- **Heights** are above Home, or above the ground at the building when terrain following is on.
- **Speed:** photos on an orbit are close together, so orbits fly slower than the grids when the camera needs it (about 1.2 m/s for 20 m and 12 MP).
- **Obstacles:** the check covers orbits too. An orbit stays level, so one tall tree raises the whole circle, and the camera is tilted to face the same spot. The clearance also counts from bare ground: with 10 m, nothing flies below 10 m. The panel says which orbits were raised, and warns when two end up at the same height.
- **Drones:** not available for the Mini 4 Pro, because how its file format faces a point has not been confirmed.

In the KMZ, "face a point" is written the way DJI Fly writes it, except for the point's height, which is set so that facing it gives the planned tilt. Missions without orbits are exported exactly as before.

> **Flown on a Lito X1:** the circles, the direction and the camera tilt all matched the plan. On another drone, try one orbit in the open first and check that the photos look down at the building. Before every flight, check that DJI Fly shows the same number of waypoints as the plugin.

## Tilted camera and edges

**Photo spacing allows for the gimbal tilt.** The bottom of a tilted photo sees nearby ground that moves past quickly, so spacing is set there: consecutive photos share at least the front overlap across the whole frame. Line spacing does not change with tilt. Neighbouring lines face opposite ways, so photos looking the same way are two lines apart; for angled flights, use a higher side overlap or a cross-grid. The footprint and GSD shown for a tilted camera are those at the photo's centre. Above -30° the camera sees mostly horizon, so spacing is calculated as if it looked straight down.

**Fly past the edges** (off by default) extends the flight outside the polygon so its edges are photographed about as well as the middle: by half the short side of a straight-down photo and, with a tilted camera, by starting each line further back, because the photos land ahead of the drone. The panel shows how far outside the polygon it flies; check that you may fly there. Holes in the polygon are never entered by a flight line.

## Photo timing

The drone flies through waypoints without stopping (DJI Fly's default hover time is 0 s), and the camera needs a few seconds between photos: about **5 s in 48/50 MP** (measured on a DJI Lito X1) and an estimated **2 s in 12 MP**. If photos are planned closer together in time than that, they are taken late, land in the wrong places, and overlap drops.

The panel shows the planned time between photos and warns when it is too short. It offers two fixes:

- **Slow down** to the fastest speed that leaves the camera enough time.
- **Hover at photos:** the drone hovers a few whole seconds at every photo waypoint (written into the KMZ the same way DJI Fly writes a waypoint hover). It is off by default, and with it off the exported KMZ is unchanged.

**Fix the speed at every waypoint** (under Speed) keeps the planned speeds when the global speed is changed in DJI Fly. Without it, DJI Fly makes grid waypoints follow its global speed. It is off by default and not available for the Mini 4 Pro. Checked with a Lito X1 mission: DJI Fly shows the planned speed at the waypoints.

Set **Photo format** to the format chosen in DJI Fly. 16:9 photos cover about 25% less ground along the flight line than 4:3, so 4:3 is recommended for mapping.

## Flight time and batteries

After **Generate mission**, the panel shows the estimated time of each flight. A flight is: take off, climb to the first waypoint, fly to it, fly the route (including any hover at photos and a short slow-down at each sharp turn), return home, descend and land.

In **5. Battery**, set the flight time of one battery (defaults: Lito X1 36 min, Mini 4 Pro and Mini 3 Pro 34 min; Mini 5 Pro and Lito 1 use a cautious 30 min until confirmed) and a **reserve** (default 20%). The mission stays a single flight whenever it fits. Otherwise it is split into as few flights as possible, each ending at the end of a flight line and each within the battery time less the reserve and within 200 waypoints. Each flight is exported as its own KMZ (`…_part_01.kmz`, `…_part_02.kmz`, …) and starts and ends at Home.

The timing defaults come from one short Lito X1 test flight, so treat the estimate as a guide and keep the reserve.

## Installing from the ZIP file

1. Open QGIS.
2. Go to **Plugins → Manage and Install Plugins**.
3. Open **Install from ZIP**.
4. Select the GeoFly QGIS distribution file.
5. Confirm the installation and enable **GeoFly QGIS**.

Once published in the official QGIS repository, the plugin can be installed directly from the **All** tab of the Plugin Manager.

## Basic workflow

1. Load or create a polygon layer.
2. Select **a single feature** covering the mission area.
3. Open the **GeoFly QGIS** panel.
4. Click **Use selected polygon**.
5. Set the Home Point.
6. Choose the drone and camera mode.
7. Click **Plan for 3D…** for a 3D model, or adjust altitude, overlaps, direction, speed and gimbal yourself.
8. If needed, enable **Keep constant AGL using raster** and choose the DEM/DTM.
9. Click **Generate mission**.
10. Check the generated lines, waypoints, altitudes and attributes.
11. Click **Export DJI KMZ** when export is enabled for the selected profile.

# IMPORTANT — how to use the exported KMZ in DJI Fly

**DJI Fly has no generic button for importing KMZ missions.** So, after exporting the mission from GeoFly QGIS, you need to **replace the KMZ of a mission previously created in DJI Fly itself**.

## Recommended procedure

1. In **DJI Fly**, create a simple waypoint mission with at least two points and **save it**. This mission acts as a *placeholder*.
2. Fully close DJI Fly before replacing the file.
3. Make a backup copy of that mission's original KMZ.
4. Locate the `.kmz` file for the saved mission.
5. Rename the KMZ exported by GeoFly to **exactly the same name as the original KMZ**.
6. Replace the original KMZ with the file exported by GeoFly, keeping the same folder and the same name.
7. Reopen DJI Fly.
8. Open the replaced mission and **review the whole route, altitudes, waypoints, camera actions and Home Point before flying**.

### DJI RC / RC 2 and Android devices

On Android controllers/devices, missions are usually stored in a structure similar to:

```text
Android/data/dji.go.v5/files/waypoint/<UUID>/<UUID>.kmz
```

The path may vary with the DJI Fly version, controller and operating system. On recent Android versions you may need to connect the controller to a computer to access `Android/data`.

### iPhone / iPad

On iOS devices, the mission can be found in the DJI Fly files area, usually in a structure similar to:

```text
DJI Fly/wayline_mission/<UUID>/<UUID>.kmz
```

> **Essential rule:** the file exported by GeoFly must take **the same name as the KMZ created by DJI Fly** and replace that file inside the same mission folder.

## Export compatibility

The plugin's KMZ generation and execution was **field-validated with the DJI Mini 4 Pro / DJI Fly** during the development of GeoFly QGIS.

All drones in the selector can export a DJI Fly KMZ. Profiles other than the Mini 4 Pro were built from native DJI Fly KMZ files, so test each new model with a short mission first.

## Safety and responsibility

GeoFly QGIS is a planning tool. Before any real flight:

- visually check the whole mission in QGIS and in DJI Fly;
- check the Home Point, altitude, line direction and return-to-home;
- check for obstacles, buildings, trees, cables, towers and other hazards;
- confirm that the raster used adequately represents the terrain/surface;
- confirm battery endurance and the equipment's operating limits;
- follow aviation law and the rules that apply to the operation;
- run controlled tests before using new settings in complex areas.

The author and the GeoFly project are not affiliated with or endorsed by DJI.

## Requirements

- QGIS **3.34 or later**, within the QGIS 3.x series supported by the plugin.
- Python/PyQGIS as shipped with QGIS.
- For terrain following: a DEM/DTM raster loaded in the project.

## Reporting issues

Bugs, suggestions and feature requests can be filed at:

**https://github.com/pitolas/GeoFly-QGIS/issues**

When reporting an issue, please include, where possible:

- QGIS version;
- GeoFly QGIS version;
- operating system;
- drone model;
- camera mode;
- mission parameters;
- error message;
- a sample file that reproduces the problem, provided it contains no sensitive data.

## Development

Tests run with the Python bundled in QGIS, because the plugin needs `qgis.core`:

```sh
./run_tests.sh
```

The first run installs pytest into `.test-deps/` (ignored by git). Set `QGIS_APP` if QGIS is not at `/Applications/QGIS.app`. `tests/golden/` holds the exact contents of the exported KMZ files; a change that alters them makes the tests fail. If the change is intended, regenerate them with `UPDATE_GOLDEN=1 ./run_tests.sh tests/test_dji_exporter.py`.

## Licence

GeoFly QGIS is distributed under the **GNU General Public License v2.0**.

## DJI Fly export profiles

- **DJI Mini 4 Pro:** field-validated profile in GeoFly QGIS.
- **DJI Mini 5 Pro:** DJI Fly export based on a native KMZ from that model.
- **DJI Lito X1:** DJI Fly export based on a native KMZ from that model.
- **DJI Mini 3 Pro:** native DJI Fly format confirmed by a reference KMZ; GeoFly execution should still be validated with a short mission before operational use.

Export runs without an extra confirmation for every profile. The Mini 4 Pro profile has not been changed.
