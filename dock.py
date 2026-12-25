import math

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsMapToolEmitPoint

from .core.flight import (
    metric_crs_for_geometry,
    transform_geometry,
    transform_point,
)
from .core.cameras import (
    ASPECT_RATIOS,
    BATTERY_MINUTES,
    CAMERA_PROFILES,
    DEFAULT_ASPECT,
    DRONE_MODES,
    SHALLOWEST_GROUND_DEG,
    image_size_px,
    profile_label,
    spacing_for_camera,
)
from .core.auto_plan import (
    AREA,
    BUILDING,
    altitude_for_detail,
    building_height_from_surface,
    grid_speed_ms,
    plan_for_3d,
)
from .core.terrain import apply_constant_height, apply_terrain
from .core.clearance import (
    DEFAULT_CLEARANCE_M,
    SIDE_MARGIN_M,
    SurfaceRaster,
    apply_clearance,
    check_flight_starts,
    return_height,
)
from .core.dji_exporter import ORBITS_UNSUPPORTED, export_kmz, supports_orbits, supports_own_speeds
from .core.layers import build_mission_layers
from .core.flight_time import DEFAULT_RESERVE_PCT, plan_flights, usable_seconds
from .core.mission import export_points, mission_stats
from .core.orbits import (
    DEFAULT_RADIUS_M,
    ORBIT_KEYS,
    WALL_DISTANCE_M,
    apply_orbit_heights,
    building_ground,
    default_orbits,
    is_orbit,
    orbit_speed_ms,
    orbit_warnings,
    outline_centre_and_reach,
    photo_count,
    photo_gap_m,
    reaim_raised_orbits,
    reaimed_gimbal,
    set_orbit_speeds,
)
from .core.passes import PASS_KEYS, pass_label, pass_spacing, plan_passes
from .core.photo_timing import MAX_HOVER_S, MIN_SPEED_MS, check_mission, check_spacing
from .core.version import plugin_version
from .plan_dialog import PlanDialog

WEB_MERCATOR = ("EPSG:3857", "EPSG:900913")


class GeoFlyDock(QDockWidget):
    def __init__(self, iface, parent=None):
        super().__init__("GeoFly QGIS", parent)
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.source_geom = None
        self.source_crs = None
        self.metric_crs = None
        self.polygon_metric = None
        self.home_project = None
        self.home_metric = None
        self.waypoints = []
        self.segments = []
        self._map_tool = None
        self._previous_map_tool = None
        self.generated_layers = []
        self._suggested_speed = None
        self._suggested_hover = None
        self.obstacle_report = None
        self.terrain_warnings = []
        self.passes = []
        self.mission_passes = []
        self.building = None         # (point or outline geometry, its CRS)
        self.building_height = None
        self.raised_orbits = []
        self._planned_speed = None   # (speed set by Plan for 3D, speed before it)
        self._build_ui()
        self.refresh_rasters()

    def _build_ui(self):
        root = QWidget()
        lay = QVBoxLayout(root)

        version = plugin_version()
        prefix = f"v{version} — " if version else ""
        intro = QLabel(f"{prefix}selected polygon → grid → terrain → DJI KMZ")
        intro.setWordWrap(True)
        intro.setToolTip(
            "The order of work: choose the area, plan the passes, check the terrain, then export the files for DJI Fly."
        )
        lay.addWidget(intro)

        area_box = QGroupBox("1. Area and Home")
        area_box.setToolTip("Where to fly, and where the drone takes off.")
        area_lay = QGridLayout(area_box)
        self.lbl_area = QLabel("No polygon loaded")
        self.lbl_area.setWordWrap(True)
        self.lbl_area.setToolTip("The polygon to photograph, and the coordinate system used to measure it in metres.")
        self.btn_area = QPushButton("Use selected polygon")
        self.btn_area.setToolTip("Photograph the area of the one polygon selected in the active layer.")
        self.btn_home = QPushButton("Set Home on map")
        self.btn_home.setToolTip(
            "Click the real take-off point on the map. All heights in the exported mission count from it."
        )
        self.btn_home_centroid = QPushButton("Home = centroid")
        self.btn_home_centroid.setToolTip("Put Home in the middle of the polygon. Only right if you will take off there.")
        self.lbl_home = QLabel("Home: not set")
        self.lbl_home.setWordWrap(True)
        self.lbl_home.setToolTip("Take-off point, in the coordinates of the QGIS project.")
        area_lay.addWidget(self.btn_area, 0, 0)
        area_lay.addWidget(self.lbl_area, 0, 1)
        area_lay.addWidget(self.btn_home, 1, 0)
        area_lay.addWidget(self.btn_home_centroid, 1, 1)
        area_lay.addWidget(self.lbl_home, 2, 0, 1, 2)
        lay.addWidget(area_box)

        param_box = QGroupBox("2. Drone and camera")
        param_box.setToolTip("The drone, its camera and the settings shared by all passes.")
        grid = QGridLayout(param_box)
        self.drone = QComboBox()
        for drone_name in DRONE_MODES.keys():
            self.drone.addItem(drone_name, drone_name)
        self.drone.setToolTip("The drone you will fly. It sets the cameras to choose from, the battery time and the export format.")
        self.camera_mode = QComboBox()
        self.camera_mode.setToolTip(
            "Camera and photo resolution: must match DJI Fly. It sets the photo spacing and the shortest time between photos."
        )
        self.lbl_camera_info = QLabel("")
        self.lbl_camera_info.setWordWrap(True)
        self.lbl_camera_info.setToolTip("About the chosen camera, and the size of its photos in pixels.")
        self.aspect = QComboBox()
        for aspect in ASPECT_RATIOS:
            self.aspect.addItem(aspect, aspect)
        self.aspect.setCurrentIndex(self.aspect.findData(DEFAULT_ASPECT))
        self.aspect.setToolTip("Photo format: must match the one set in DJI Fly. 4:3 covers more ground per photo.")
        self.altitude = QDoubleSpinBox(); self.altitude.setRange(10, 500); self.altitude.setValue(110); self.altitude.setSuffix(" m")
        self.altitude.setToolTip("Height above Home, or above the ground (AGL) when terrain following is on.")
        self.front = QSpinBox(); self.front.setRange(0, 95); self.front.setValue(75); self.front.setSuffix(" %")
        self.front.setToolTip(
            "How much each photo overlaps the next one along a flight line. More overlap means more photos."
        )
        self.side = QSpinBox(); self.side.setRange(0, 95); self.side.setValue(75); self.side.setSuffix(" %")
        self.side.setToolTip(
            "How much the photos of neighbouring flight lines overlap. More overlap means more lines and a longer flight."
        )
        self.angle = QDoubleSpinBox(); self.angle.setRange(0, 359.9); self.angle.setValue(0); self.angle.setSuffix("°")
        self.angle.setToolTip("Direction of the flight lines, clockwise from north (N = 0°).")
        self.speed = QDoubleSpinBox(); self.speed.setDecimals(1); self.speed.setRange(MIN_SPEED_MS, 15); self.speed.setValue(6); self.speed.setSuffix(" m/s")
        self.speed.setToolTip("Flight speed. Orbits fly slower than this when the camera needs more time between photos.")
        self.hover = QSpinBox(); self.hover.setRange(0, MAX_HOVER_S); self.hover.setValue(0); self.hover.setSuffix(" s")
        self.hover.setSpecialValueText("Off")
        self.hover.setToolTip("Hover this long at every photo waypoint, so the camera is ready for the next photo. Off = fly through.")
        self.own_speeds = QCheckBox("Fix the speed at every waypoint")
        self.own_speeds.setToolTip(
            "Every waypoint keeps the planned speed, whatever global speed is set in DJI Fly. "
            "Not available for the Mini 4 Pro."
        )
        self.gimbal = QSpinBox(); self.gimbal.setRange(-90, 60); self.gimbal.setValue(-90); self.gimbal.setSuffix("°")
        self.gimbal.setToolTip("Camera tilt: -90° looks straight down, -45° looks ahead and down. Photo spacing allows for it.")
        self.cross = QCheckBox("Cross-grid flight (+90°)")
        self.cross.setToolTip(
            "Fly this pass a second time with its lines at 90° to the first, for better 3D detail. Takes about twice as long."
        )
        self.margin = QCheckBox("Fly past the edges (all passes)")
        self.margin.setToolTip(
            "Extend the flight outside the polygon so its edges are photographed about as well as the middle. "
            "With a tilted camera, lines also start further back, because the photos land ahead of the drone."
        )

        def label(text, field):
            lbl = QLabel(text)
            lbl.setToolTip(field.toolTip())
            lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return lbl

        # Two label/field pairs per row keep the panel short.
        grid.addWidget(label("Drone:", self.drone), 0, 0)
        grid.addWidget(self.drone, 0, 1, 1, 3)
        grid.addWidget(label("Camera:", self.camera_mode), 1, 0)
        grid.addWidget(self.camera_mode, 1, 1)
        grid.addWidget(label("Format:", self.aspect), 1, 2)
        grid.addWidget(self.aspect, 1, 3)
        grid.addWidget(self.lbl_camera_info, 2, 0, 1, 4)
        grid.addWidget(label("Speed:", self.speed), 3, 0)
        grid.addWidget(self.speed, 3, 1)
        grid.addWidget(label("Hover:", self.hover), 3, 2)
        grid.addWidget(self.hover, 3, 3)
        grid.addWidget(self.own_speeds, 4, 1, 1, 3)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        lay.addWidget(param_box)

        # The fields below the list always show, and change, the selected pass.
        pass_box = QGroupBox("3. Passes")
        pass_box.setToolTip("The grids and orbits that make up the mission.")
        pass_grid = QGridLayout(pass_box)
        self.pass_list = QListWidget()
        self.pass_list.setToolTip(
            "All passes are flown in one mission: grids in this order, then orbits from the highest to the lowest. "
            "The settings below are those of the selected pass."
        )
        self.pass_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.btn_plan = QPushButton("Plan for 3D…")
        self.btn_plan.setToolTip(
            "Work out the passes for a 3D model of the polygon or a building, from the detail you want. "
            "You can change them afterwards."
        )
        self.btn_add_pass = QPushButton("Add pass")
        self.btn_add_pass.setToolTip("Add a copy of the selected grid pass, then change its settings below.")
        self.btn_add_orbit = QPushButton("Add orbits")
        self.btn_add_orbit.setToolTip("Circle a building with the camera facing its centre, to photograph its walls.")
        self.btn_remove_pass = QPushButton("Remove")
        self.btn_remove_pass.setToolTip("Remove the selected pass. A mission needs at least one.")
        pass_grid.addWidget(self.btn_plan, 0, 0, 1, 6)
        pass_grid.addWidget(self.pass_list, 1, 0, 1, 6)
        pass_grid.addWidget(self.btn_add_pass, 2, 0, 1, 2)
        pass_grid.addWidget(self.btn_add_orbit, 2, 2, 1, 2)
        pass_grid.addWidget(self.btn_remove_pass, 2, 4, 1, 2)

        def field_grid():
            # Shown for one kind of pass and hidden for the other, so the panel stays short.
            widget = QWidget()
            fields = QGridLayout(widget)
            fields.setContentsMargins(0, 0, 0, 0)
            fields.setColumnStretch(1, 1)
            fields.setColumnStretch(3, 1)
            return widget, fields

        self.grid_fields, fields = field_grid()
        fields.addWidget(label("Altitude:", self.altitude), 0, 0)
        fields.addWidget(self.altitude, 0, 1)
        fields.addWidget(label("Gimbal:", self.gimbal), 0, 2)
        fields.addWidget(self.gimbal, 0, 3)
        fields.addWidget(label("Front overlap:", self.front), 1, 0)
        fields.addWidget(self.front, 1, 1)
        fields.addWidget(label("Side overlap:", self.side), 1, 2)
        fields.addWidget(self.side, 1, 3)
        fields.addWidget(label("Direction:", self.angle), 2, 0)
        fields.addWidget(self.angle, 2, 1)
        fields.addWidget(self.cross, 2, 2, 1, 2)
        fields.addWidget(self.margin, 3, 0, 1, 4)
        pass_grid.addWidget(self.grid_fields, 3, 0, 1, 6)

        self.orbit_height = QDoubleSpinBox(); self.orbit_height.setRange(3, 500); self.orbit_height.setSuffix(" m")
        self.orbit_height.setToolTip(
            "Height above Home, or above the ground at the building when terrain following is on. Orbits are level."
        )
        self.orbit_radius = QDoubleSpinBox(); self.orbit_radius.setRange(3, 500); self.orbit_radius.setSuffix(" m")
        self.orbit_radius.setToolTip("Distance from the building's centre, not from its walls.")
        self.orbit_gimbal = QSpinBox(); self.orbit_gimbal.setRange(-90, 30); self.orbit_gimbal.setSuffix("°")
        self.orbit_gimbal.setToolTip("Camera tilt: 0° looks level at the walls, -90° straight down.")
        self.orbit_step = QSpinBox(); self.orbit_step.setRange(3, 45); self.orbit_step.setSuffix("°")
        self.orbit_step.setToolTip("Angle between photos: 10° gives 36 photos per orbit. Smaller means more overlap.")
        self.lbl_building = QLabel("")
        self.lbl_building.setWordWrap(True)
        self.lbl_building.setToolTip("The building that all orbits circle.")
        self.btn_building = QPushButton("Click building")
        self.btn_building.setToolTip("Click the building's centre on the map. All orbits circle the same building.")
        self.btn_outline = QPushButton("Use selected outline")
        self.btn_outline.setToolTip(
            "Use the selected polygon as the building's outline. Sets every orbit's radius to pass "
            f"{WALL_DISTANCE_M:.0f} m from its corners, and tilts the cameras to match."
        )
        self.orbit_fields, fields = field_grid()
        fields.addWidget(self.lbl_building, 0, 0, 1, 4)
        fields.addWidget(self.btn_building, 1, 0, 1, 2)
        fields.addWidget(self.btn_outline, 1, 2, 1, 2)
        fields.addWidget(label("Height:", self.orbit_height), 2, 0)
        fields.addWidget(self.orbit_height, 2, 1)
        fields.addWidget(label("Gimbal:", self.orbit_gimbal), 2, 2)
        fields.addWidget(self.orbit_gimbal, 2, 3)
        fields.addWidget(label("Radius:", self.orbit_radius), 3, 0)
        fields.addWidget(self.orbit_radius, 3, 1)
        fields.addWidget(label("Photo every:", self.orbit_step), 3, 2)
        fields.addWidget(self.orbit_step, 3, 3)
        self.orbit_fields.hide()
        pass_grid.addWidget(self.orbit_fields, 4, 0, 1, 6)
        lay.addWidget(pass_box)

        terrain_box = QGroupBox("4. Terrain and obstacles")
        terrain_box.setToolTip("Optional: use height rasters to follow the ground and to stay clear of roofs and trees.")
        terrain_lay = QGridLayout(terrain_box)
        self.terrain = QCheckBox("Keep constant AGL using raster")
        self.terrain.setToolTip(
            "Follow the ground in the raster below, so the drone keeps the same height above it (AGL) on slopes."
        )
        self.dem = QComboBox()
        self.dem.setToolTip("Bare-ground raster (DTM) used for terrain following. A DSM would count roofs and trees as ground.")
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.setToolTip("Refresh the list of raster layers.")
        terrain_lay.addWidget(self.terrain, 0, 0, 1, 3)
        lbl_dem = QLabel("DEM/DTM:")
        lbl_dem.setToolTip(self.dem.toolTip())
        terrain_lay.addWidget(lbl_dem, 1, 0)
        terrain_lay.addWidget(self.dem, 1, 1)
        terrain_lay.addWidget(self.btn_refresh, 1, 2)
        self.obstacles = QCheckBox("Clear obstacles by:")
        self.obstacles.setToolTip(
            f"Raise the route wherever it passes closer than this to anything in the surface raster, "
            f"checked along the whole path and {SIDE_MARGIN_M:.0f} m to each side."
        )
        self.clearance = QDoubleSpinBox(); self.clearance.setDecimals(1); self.clearance.setRange(3, 100); self.clearance.setValue(DEFAULT_CLEARANCE_M); self.clearance.setSuffix(" m")
        self.clearance.setToolTip("Smallest distance to keep above roofs, trees and anything else in the DSM.")
        self.dsm = QComboBox()
        self.dsm.setToolTip("Surface raster (DSM) that includes roofs and trees. It must also cover Home.")
        terrain_lay.addWidget(self.obstacles, 2, 0, 1, 2)
        terrain_lay.addWidget(self.clearance, 2, 2)
        lbl_dsm = QLabel("DSM:")
        lbl_dsm.setToolTip(self.dsm.toolTip())
        terrain_lay.addWidget(lbl_dsm, 3, 0)
        terrain_lay.addWidget(self.dsm, 3, 1, 1, 2)
        terrain_lay.setColumnStretch(1, 1)
        lay.addWidget(terrain_box)

        battery_box = QGroupBox("5. Battery")
        battery_box.setToolTip("Used to split long missions into flights, with one file for each.")
        battery_lay = QGridLayout(battery_box)
        self.battery = QSpinBox(); self.battery.setRange(5, 60); self.battery.setSuffix(" min")
        self.battery.setToolTip("Flight time of one full battery. Missions are split into flights that fit.")
        self.reserve = QSpinBox(); self.reserve.setRange(0, 50); self.reserve.setValue(DEFAULT_RESERVE_PCT); self.reserve.setSuffix(" %")
        self.reserve.setToolTip("Battery kept back for safety: wind, a go-around or a slow landing.")
        self.lbl_usable = QLabel("")
        self.lbl_usable.setWordWrap(True)
        self.lbl_usable.setToolTip("Longest flight planned on one battery, after the reserve is taken off.")
        battery_lay.addWidget(label("Per battery:", self.battery), 0, 0)
        battery_lay.addWidget(self.battery, 0, 1)
        battery_lay.addWidget(label("Reserve:", self.reserve), 0, 2)
        battery_lay.addWidget(self.reserve, 0, 3)
        battery_lay.addWidget(self.lbl_usable, 1, 0, 1, 4)
        battery_lay.setColumnStretch(1, 1)
        battery_lay.setColumnStretch(3, 1)
        lay.addWidget(battery_box)

        self.lbl_spacing = QLabel("")
        self.lbl_spacing.setWordWrap(True)
        self.lbl_spacing.setToolTip(
            "For the selected pass: the ground covered by a photo, the distances between lines and photos, "
            "and the detail (GSD). For an orbit: its photos, speed and time."
        )
        lay.addWidget(self.lbl_spacing)

        self.lbl_timing = QLabel("")
        self.lbl_timing.setWordWrap(True)
        self.lbl_timing.setToolTip(
            "Whether the camera has enough time between photos, in the pass where they follow each other fastest."
        )
        lay.addWidget(self.lbl_timing)
        fixes = QHBoxLayout()
        self.btn_fix_speed = QPushButton("")
        self.btn_fix_speed.setToolTip("Set the speed to the fastest one that gives the camera enough time between photos.")
        self.btn_fix_hover = QPushButton("")
        self.btn_fix_hover.setToolTip(
            "Keep the speed, but wait at every photo so the camera is ready. Makes the flight longer."
        )
        fixes.addWidget(self.btn_fix_speed)
        fixes.addWidget(self.btn_fix_hover)
        lay.addLayout(fixes)

        buttons = QHBoxLayout()
        self.btn_generate = QPushButton("Generate mission")
        self.btn_generate.setToolTip(
            "Work out the route from these settings and draw it on the map. Replaces the mission drawn before."
        )
        self.btn_export = QPushButton("Export DJI KMZ")
        self.btn_export.setEnabled(False)
        self.btn_export.setToolTip(
            "Save the generated mission as KMZ files for DJI Fly, one per flight. Generate the mission first."
        )
        buttons.addWidget(self.btn_generate)
        buttons.addWidget(self.btn_export)
        lay.addLayout(buttons)

        self.lbl_status = QLabel("Ready.")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setToolTip("What to do next, or a summary of the generated mission with its warnings (⚠).")
        lay.addWidget(self.lbl_status)
        lay.addStretch(1)
        # Scroll when the dock is shorter than the panel, so nothing is ever out of reach.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(root)
        self.setWidget(scroll)

        self.btn_area.clicked.connect(self.load_selected_polygon)
        self.btn_home.clicked.connect(self.start_home_capture)
        self.btn_home_centroid.clicked.connect(self.set_home_centroid)
        self.btn_refresh.clicked.connect(self.refresh_rasters)
        self.btn_generate.clicked.connect(self.generate)
        self.btn_export.clicked.connect(self.export)
        self.drone.currentIndexChanged.connect(self._refresh_camera_modes)
        self.drone.currentIndexChanged.connect(self._refresh_own_speeds)
        self.camera_mode.currentIndexChanged.connect(self.update_spacing_label)
        self.aspect.currentIndexChanged.connect(self.update_spacing_label)
        for w in (self.speed, self.hover):
            w.valueChanged.connect(self.update_spacing_label)
        for w in (self.altitude, self.front, self.side, self.angle, self.gimbal):
            w.valueChanged.connect(self._pass_edited)
        self.cross.toggled.connect(self._pass_edited)
        self.pass_list.currentRowChanged.connect(self._pass_selected)
        for w in (self.orbit_height, self.orbit_radius, self.orbit_gimbal, self.orbit_step):
            w.valueChanged.connect(self._pass_edited)
        self.btn_add_orbit.clicked.connect(self.add_orbits)
        self.btn_building.clicked.connect(self.start_building_capture)
        self.btn_outline.clicked.connect(self.use_selected_outline)
        self._update_building_label()
        self.btn_plan.clicked.connect(self.plan_for_3d)
        self.btn_add_pass.clicked.connect(self.add_pass)
        self.btn_remove_pass.clicked.connect(self.remove_pass)
        self.passes = [self._pass_from_controls()]
        self._show_passes(0)
        self.margin.toggled.connect(self.update_spacing_label)
        self.btn_fix_speed.clicked.connect(self.apply_suggested_speed)
        self.battery.valueChanged.connect(self._update_usable_label)
        self.reserve.valueChanged.connect(self._update_usable_label)
        self.btn_fix_hover.clicked.connect(self.apply_suggested_hover)
        self._refresh_camera_modes()
        self.update_spacing_label()
        self._update_usable_label()

    def refresh_rasters(self):
        for combo in (self.dem, self.dsm):
            current = combo.currentData() if combo.count() else None
            combo.clear()
            combo.addItem("— select —", None)
            for layer in QgsProject.instance().mapLayers().values():
                if isinstance(layer, QgsRasterLayer):
                    combo.addItem(layer.name(), layer.id())
            if current:
                idx = combo.findData(current)
                if idx >= 0:
                    combo.setCurrentIndex(idx)

    def _refresh_camera_modes(self):
        drone_name = self.drone.currentData() or self.drone.currentText()
        if drone_name in BATTERY_MINUTES:
            self.battery.setValue(BATTERY_MINUTES[drone_name])
        previous = self.camera_mode.currentData() if self.camera_mode.count() else None
        self.camera_mode.blockSignals(True)
        self.camera_mode.clear()
        for key in DRONE_MODES.get(drone_name, []):
            profile = CAMERA_PROFILES[key]
            self.camera_mode.addItem(profile_label(profile), key)
        if previous:
            idx = self.camera_mode.findData(previous)
            if idx >= 0:
                self.camera_mode.setCurrentIndex(idx)
        self.camera_mode.blockSignals(False)
        self.update_spacing_label()

    def _camera_profile(self):
        key = self.camera_mode.currentData()
        if not key or key not in CAMERA_PROFILES:
            # Safe fallback used only while UI is being populated.
            key = "mini4pro_12"
        return CAMERA_PROFILES[key]

    def _aspect(self):
        return self.aspect.currentData() or DEFAULT_ASPECT

    def _pass_from_controls(self):
        return {
            "altitude": self.altitude.value(), "front": self.front.value(), "side": self.side.value(),
            "angle": self.angle.value(), "gimbal": self.gimbal.value(), "cross": self.cross.isChecked(),
        }

    def _show_passes(self, row):
        """Rebuild the list, select a row and load that pass into the fields."""
        self.pass_list.blockSignals(True)
        self.pass_list.clear()
        self.pass_list.addItems([pass_label(i, p) for i, p in enumerate(self.passes, start=1)])
        self.pass_list.setCurrentRow(row)
        self.pass_list.blockSignals(False)
        lines = min(5, len(self.passes))
        self.pass_list.setFixedHeight(lines * self.pass_list.sizeHintForRow(0) + 2 * self.pass_list.frameWidth() + 2)
        self.btn_remove_pass.setEnabled(len(self.passes) > 1)
        self.btn_add_orbit.setText("Add orbit" if self._has_orbits() else "Add orbits")
        self._pass_selected(row)

    def _pass_selected(self, row):
        if not 0 <= row < len(self.passes):
            return
        settings = dict(self.passes[row])
        orbit = is_orbit(settings)
        self.grid_fields.setVisible(not orbit)
        self.orbit_fields.setVisible(orbit)
        for key in ORBIT_KEYS if orbit else PASS_KEYS:
            widget = getattr(self, f"orbit_{key}" if orbit else key)
            widget.blockSignals(True)
            if key == "cross":
                widget.setChecked(settings[key])
            else:
                widget.setValue(settings[key])
            widget.blockSignals(False)
        self.update_spacing_label()

    def _pass_edited(self, *_):
        row = self.pass_list.currentRow()
        if 0 <= row < len(self.passes):
            orbit = is_orbit(self.passes[row])
            self.passes[row] = self._orbit_from_controls() if orbit else self._pass_from_controls()
            self.pass_list.item(row).setText(pass_label(row + 1, self.passes[row]))
        self.update_spacing_label()

    def add_pass(self):
        # Grids stay above orbits in the list, because they are flown first.
        row = max(0, self.pass_list.currentRow())
        if is_orbit(self.passes[row]):
            row = sum(1 for p in self.passes if not is_orbit(p)) - 1
        new = dict(self.passes[row]) if row >= 0 else self._pass_from_controls()
        self.passes.insert(row + 1, new)
        self._show_passes(row + 1)

    def _has_orbits(self):
        return any(is_orbit(p) for p in self.passes)

    def _orbit_from_controls(self):
        return {key: getattr(self, f"orbit_{key}").value() for key in ORBIT_KEYS}

    def add_orbits(self):
        """Add the first three orbits, sized for the building; after that, a copy of one at a time."""
        if self._has_orbits():
            row = self.pass_list.currentRow()
            if not (0 <= row < len(self.passes) and is_orbit(self.passes[row])):
                row = len(self.passes) - 1
            self.passes.insert(row + 1, dict(self.passes[row]))
            self._show_passes(row + 1)
            return
        height, ok = QInputDialog.getDouble(
            self, "GeoFly — orbits", "Height of the building, up to the top of its roof (m):",
            self.building_height or 8.0, 2.0, 200.0, 1,
        )
        if not ok:
            return
        self.building_height = height
        _, reach = self._building_metric()
        first = len(self.passes)
        self.passes.extend(default_orbits(height, self._outline_radius(reach) if reach else DEFAULT_RADIUS_M))
        self._show_passes(first)
        text = "Three orbits added."
        if self.building is None:
            text += " Now choose the building."
        if height > 15:
            text += " For a building this tall, add another orbit lower down to see the foot of the walls."
        self.lbl_status.setText(text)

    def plan_for_3d(self):
        """Ask what to model, replace the passes with ones worked out for it, and generate the mission."""
        if self.polygon_metric is None:
            self.load_selected_polygon()
            if self.polygon_metric is None:
                return
        answer = self._ask_plan()
        if answer is None:
            return
        self._use_true_metres()  # only now: a mission generated earlier must survive Cancel
        target, detail, height = answer
        profile, aspect = self._camera_profile(), self._aspect()
        if target == BUILDING:
            self._set_building(self.source_geom, self.source_crs)
        if height is not None:
            self.building_height = height
        reach = self._building_metric()[1] if height is not None else None
        altitude, _ = altitude_for_detail(detail, profile, aspect, height)
        self.passes = plan_for_3d(
            self.polygon_metric, altitude, height, self._outline_radius(reach) if reach else DEFAULT_RADIUS_M
        )
        self.margin.setChecked(True)
        wanted = self.speed.value()
        if self._planned_speed is not None and self._planned_speed[0] == wanted:
            wanted = self._planned_speed[1]  # planning again: start from the user's speed, not the last plan's
        self.speed.setValue(grid_speed_ms(self.passes, profile, aspect, wanted, self.hover.value()))
        self._planned_speed = (self.speed.value(), wanted)
        self._forget_mission()

        planned = f"Planned for 3D. {self._altitude_text(detail, height)}\nSpeed {self.speed.value():.1f} m/s"
        planned += f" (was {wanted:.1f}), so the camera keeps up." if self.speed.value() < wanted else "."
        if target != AREA and self.building is None:
            self._show_passes(2)
            self.lbl_status.setText(f'{planned}\nNow click "Click building", choose the building, then generate the mission.')
            return
        self._show_passes(0)
        self.generate()
        if self.waypoints:
            if target == AREA and not self.obstacles.isChecked():
                planned += (
                    '\n⚠ Obstacles are not checked. Tick "Clear obstacles by" if you have a DSM; '
                    'otherwise make sure nothing nearby reaches this height.'
                )
            self.lbl_status.setText(f"{planned}\n{self.lbl_status.text()}")

    def _refresh_own_speeds(self):
        self.own_speeds.setEnabled(supports_own_speeds(self._camera_profile()["dji_profile"]))

    def _ask_plan(self):
        """(target, detail in cm/px, building height or None), or None when cancelled."""
        unsupported = "" if supports_orbits(self._camera_profile()["dji_profile"]) else ORBITS_UNSUPPORTED
        dialog = PlanDialog(self, self._altitude_text, self._measured_height, self.building_height, unsupported)
        return dialog.values() if dialog.exec() else None

    def _altitude_text(self, detail, height=None):
        profile, aspect = self._camera_profile(), self._aspect()
        altitude, limit = altitude_for_detail(detail, profile, aspect, height)
        text = f"Grids at {altitude:.0f} m"
        if limit is None:
            return f"{text} for {detail:.1f} cm/px."
        gsd = spacing_for_camera(altitude, 0, 0, profile, aspect)["gsd_cm_px"]
        reason = {
            "low": "the lowest altitude allowed here",
            "high": "the usual legal limit",
            "building": "to clear the building",
        }[limit]
        return f"{text} ({reason}), which gives {gsd:.1f} cm/px instead of {detail:.1f}."

    def _measured_height(self, target):
        """Height of the building read from the chosen DSM, or None."""
        layer_id = self.dsm.currentData()
        layer = QgsProject.instance().mapLayer(layer_id) if layer_id else None
        geom, crs = (self.source_geom, self.source_crs) if target == BUILDING else (self.building or (None, None))
        if layer is None or geom is None:
            return None
        try:
            surface = SurfaceRaster(layer, self.metric_crs)
            height = building_height_from_surface(surface, transform_geometry(geom, crs, self.metric_crs))
        except ValueError:  # not a surface raster: the height is asked for instead
            return None
        return None if height is None else round(height, 1)

    @staticmethod
    def _outline_radius(reach):
        return float(math.ceil(reach + WALL_DISTANCE_M))

    def _building_metric(self):
        """(centre, distance to the farthest corner) in the metric CRS; the distance is None for a clicked point."""
        if self.building is None or self.metric_crs is None:
            return None, None
        geom = self._building_geometry()
        if geom.type() == Qgis.GeometryType.Point:
            return QgsPointXY(geom.asPoint()), None
        return outline_centre_and_reach(geom)

    def _building_geometry(self):
        geom, crs = self.building
        return transform_geometry(geom, crs, self.metric_crs)

    def _set_building(self, geom, crs):
        self.building = (QgsGeometry(geom), crs)
        self._use_true_metres()
        self._forget_mission()
        self._update_building_label()
        self.lbl_status.setText("Building set.")

    def _update_building_label(self):
        centre, reach = self._building_metric()
        if centre is None:
            self.lbl_building.setText("Building: not chosen")
        elif reach is None:
            self.lbl_building.setText("Building: centre clicked on the map")
        else:
            self.lbl_building.setText(f"Building: outline, corners up to {reach:.1f} m from its centre")

    def _forget_mission(self):
        """The generated mission no longer matches the settings: it must be generated again before export."""
        self.waypoints = []
        self.btn_export.setEnabled(False)

    def _use_true_metres(self):
        """Give orbits, and missions planned for 3D, a CRS whose metres are real.

        Web Mercator counts as metric, but its metres shrink away from the equator, which
        would bring an orbit closer to the walls than the radius asked for.
        """
        if self.metric_crs is not None and self.metric_crs.authid() not in WEB_MERCATOR:
            return
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        geom, crs = self.building or (self.source_geom, self.source_crs)
        old, self.metric_crs = self.metric_crs, metric_crs_for_geometry(transform_geometry(geom, crs, wgs84), wgs84)
        if self.source_geom is not None:
            self.polygon_metric = transform_geometry(self.source_geom, self.source_crs, self.metric_crs)
        if self.home_metric is not None:
            self.home_metric = transform_point(self.home_metric, old, self.metric_crs)
        elif self.home_project is not None:
            self.home_metric = transform_point(self.home_project, QgsProject.instance().crs(), self.metric_crs)

    def use_selected_outline(self):
        selected = self._selected_polygon()
        if selected is None:
            return
        geom, layer, _ = selected
        self._set_building(geom, layer.crs())
        radius = self._outline_radius(self._building_metric()[1])
        for p in self.passes:
            if is_orbit(p):
                p["gimbal"] = reaimed_gimbal(p["gimbal"], p["radius"], new_radius=radius)
                p["radius"] = radius
        self._show_passes(max(0, self.pass_list.currentRow()))

    def start_building_capture(self):
        self._capture_point(self._building_clicked, "Click the centre of the building on the map.")

    def _building_clicked(self, point, button):
        self._restore_map_tool()
        self._set_building(QgsGeometry.fromPointXY(QgsPointXY(point)), QgsProject.instance().crs())

    def remove_pass(self):
        row = self.pass_list.currentRow()
        if len(self.passes) > 1 and row >= 0:
            del self.passes[row]
            self._show_passes(min(row, len(self.passes) - 1))

    def _spacing(self, profile):
        """Spacing of the selected pass."""
        return pass_spacing(self._pass_from_controls(), profile, self._aspect())

    def _tilt_text(self, calc):
        text = ""
        if self.gimbal.value() > SHALLOWEST_GROUND_DEG:
            text += (
                f"\n⚠ Above {SHALLOWEST_GROUND_DEG}° the camera sees mostly horizon, so spacing is "
                f"calculated as if it looked straight down."
            )
        elif calc["look_ahead_m"] > 0:
            text += f'\nTilted camera: photos land {calc["look_ahead_m"]:.0f} m ahead of the drone.'
            if not self.margin.isChecked():
                text += ' Tick "Fly past the edges" to cover the start of each line.'
        if self.margin.isChecked():
            grids = [p for p in self.passes if not is_orbit(p)]
            spacings = [pass_spacing(p, self._camera_profile(), self._aspect()) for p in grids]
            reach = max(s["margin_m"] + s["look_ahead_m"] for s in spacings)
            text += f"\nFlies up to {reach:.0f} m outside the polygon. Check you may fly there."
        return text

    def _spacing_check(self, profile, calc):
        """Photo timing for the given spacing."""
        return check_spacing(
            calc["photo_spacing_m"], self.speed.value(), self.hover.value(), profile["min_photo_interval_s"]
        )

    def _tightest_pass(self, profile):
        """(number, photo timing) of the pass whose photos follow each other fastest."""
        timings = [
            self._orbit_timing(profile, p) if is_orbit(p)
            else self._spacing_check(profile, pass_spacing(p, profile, self._aspect()))
            for p in self.passes
        ]
        index = min(range(len(timings)), key=lambda i: timings[i]["interval_s"])
        return index + 1, timings[index]

    def _orbit_speed(self, profile, orbit):
        return orbit_speed_ms(orbit, self.speed.value(), self.hover.value(), profile["min_photo_interval_s"])

    def _orbit_timing(self, profile, orbit):
        return check_spacing(
            photo_gap_m(orbit), self._orbit_speed(profile, orbit), self.hover.value(), profile["min_photo_interval_s"]
        )

    def _orbit_text(self, profile, orbit):
        photos, gap = photo_count(orbit["step"]), photo_gap_m(orbit)
        speed = self._orbit_speed(profile, orbit)
        minutes = photos * (gap / speed + self.hover.value()) / 60.0
        slowed = " (slowed for the camera)" if speed < self.speed.value() else ""
        text = f"Orbit: {photos} photos, {gap:.1f} m apart | flown at {speed:.1f} m/s{slowed} | ~{minutes:.1f} min"
        if not supports_orbits(profile["dji_profile"]):
            text += f"\n⚠ {ORBITS_UNSUPPORTED}"
        return text

    def update_spacing_label(self):
        profile = self._camera_profile()
        width, height = image_size_px(profile, self._aspect())
        self.lbl_camera_info.setText(f'{profile["note"]} | {width}×{height} px ({self._aspect()})')
        row = self.pass_list.currentRow()
        if 0 <= row < len(self.passes) and is_orbit(self.passes[row]):
            self.lbl_spacing.setText(self._orbit_text(profile, self.passes[row]))
        else:
            calc = self._spacing(profile)
            timing = self._spacing_check(profile, calc)
            self.lbl_spacing.setText(
                f'{profile["drone"]} — {profile["mode"]}: footprint '
                f'{calc["footprint_cross_m"]:.1f} × {calc["footprint_along_m"]:.1f} m | '
                f'lines {calc["line_spacing_m"]:.1f} m | photos {calc["photo_spacing_m"]:.1f} m | '
                f'geom. GSD {calc["gsd_cm_px"]:.2f} cm/px | photo Δt ~{timing["interval_s"]:.1f} s'
                f'{self._tilt_text(calc)}'
            )
        number, tightest = self._tightest_pass(profile)
        where = f" in pass {number}" if len(self.passes) > 1 else ""
        self._show_timing(profile, tightest, where)

    def _show_timing(self, profile, timing, where=""):
        self._suggested_speed = timing["suggested_speed_ms"]
        self._suggested_hover = timing["suggested_hover_s"]
        if timing["ok"]:
            self.lbl_timing.setText(
                f'Camera OK: a photo every ~{timing["interval_s"]:.1f} s{where}; '
                f'{profile["mode"]} needs at least {timing["min_interval_s"]:.0f} s.'
            )
            self.lbl_timing.setStyleSheet("")
            self.btn_fix_speed.hide()
            self.btn_fix_hover.hide()
            return
        self.lbl_timing.setText(
            f'⚠ Photos planned every ~{timing["interval_s"]:.1f} s{where}, but {profile["mode"]} needs at least '
            f'{timing["min_interval_s"]:.0f} s between photos. They would fire late and land in the wrong places.'
        )
        self.lbl_timing.setStyleSheet("color: #b35c00;")
        can_slow = self._suggested_speed is not None and self._suggested_speed < self.speed.value()
        self.btn_fix_speed.setVisible(can_slow)
        if can_slow:
            self.btn_fix_speed.setText(f"Slow to {self._suggested_speed:.1f} m/s")
        can_hover = self._suggested_hover is not None and self._suggested_hover > self.hover.value()
        self.btn_fix_hover.setVisible(can_hover)
        if can_hover:
            self.btn_fix_hover.setText(f"Hover {self._suggested_hover} s at each photo")

    def apply_suggested_speed(self):
        if self._suggested_speed is not None:
            self.speed.setValue(self._suggested_speed)

    def apply_suggested_hover(self):
        if self._suggested_hover is not None:
            self.hover.setValue(self._suggested_hover)

    def _usable_s(self):
        return usable_seconds(self.battery.value(), self.reserve.value())

    def _update_usable_label(self):
        self.lbl_usable.setText(f"Plan with up to {self._usable_s() / 60.0:.1f} min per flight.")

    def _plan_flights(self, waypoints=None):
        waypoints = self.waypoints if waypoints is None else waypoints
        home = (self.home_metric.x(), self.home_metric.y())
        return plan_flights(waypoints, home, self.speed.value(), self.hover.value(), self._usable_s())

    def _flights_text(self, flights):
        total = sum(f["seconds"] for f in flights) / 60.0
        parts = ", ".join(f'{i}) {f["seconds"] / 60.0:.1f} min' for i, f in enumerate(flights, start=1))
        text = f"~{total:.1f} min in {len(flights)} flight{'s' if len(flights) != 1 else ''}"
        if len(flights) > 1:
            text += f" ({parts})"
        if any(not f["fits"] for f in flights):
            text += "\n⚠ A single flight line is longer than one battery allows; reduce the area or raise the speed."
        elif any(f["cut_line"] for f in flights):
            text += "\n⚠ One flight line had to be split between batteries."
        return text

    def _mission_timing(self):
        profile = self._camera_profile()
        return check_mission(self.waypoints, self.speed.value(), self.hover.value(), profile["min_photo_interval_s"])

    def _selected_polygon(self):
        """(geometry, layer, feature id) of the one selected polygon, or None after telling the user why not."""
        layer = self.iface.activeLayer()
        problem = None
        if layer is None or not isinstance(layer, QgsVectorLayer):
            problem = "Activate a polygon vector layer."
        elif QgsWkbTypes.geometryType(layer.wkbType()) != Qgis.GeometryType.Polygon:
            problem = "The active layer must be a polygon layer."
        elif layer.selectedFeatureCount() != 1:
            problem = "Select exactly 1 polygon in the active layer."
        if problem is None:
            feature = layer.selectedFeatures()[0]
            geom = feature.geometry()
            if geom is not None and not geom.isEmpty():
                return (geom if geom.isGeosValid() else geom.makeValid()), layer, feature.id()
            problem = "The selected feature has no valid geometry."
        QMessageBox.warning(self, "GeoFly", problem)
        return None

    def load_selected_polygon(self):
        selected = self._selected_polygon()
        if selected is None:
            return
        geom, layer, feature_id = selected
        self.source_geom = QgsGeometry(geom)
        self.source_crs = layer.crs()
        self.metric_crs = metric_crs_for_geometry(self.source_geom, self.source_crs)
        self.polygon_metric = transform_geometry(self.source_geom, self.source_crs, self.metric_crs)
        self.lbl_area.setText(f"{layer.name()} — feature {feature_id} | metric CRS: {self.metric_crs.authid()}")
        self.lbl_status.setText("Polygon loaded. Set the Home point and generate the mission.")
        if self.home_project is None:
            self.set_home_centroid()
        else:
            # Home was set on the map earlier: express it in the new polygon's metric CRS.
            self.home_metric = transform_point(self.home_project, QgsProject.instance().crs(), self.metric_crs)

    def start_home_capture(self):
        self._capture_point(self._home_clicked, "Click on the map to set the take-off point (Home).")

    def _capture_point(self, clicked, prompt):
        """Let the user click one point on the map."""
        current = self.canvas.mapTool()
        if current is None or current is not self._map_tool:  # not when a capture is already waiting
            self._previous_map_tool = current
        self._map_tool = QgsMapToolEmitPoint(self.canvas)
        self._map_tool.canvasClicked.connect(clicked)
        self.canvas.setMapTool(self._map_tool)
        self.lbl_status.setText(prompt)

    def _restore_map_tool(self):
        if self._previous_map_tool is not None:
            self.canvas.setMapTool(self._previous_map_tool)

    def _home_clicked(self, point, button):
        self.home_project = QgsPointXY(point)
        project_crs = QgsProject.instance().crs()
        if self.metric_crs is not None:
            self.home_metric = transform_point(self.home_project, project_crs, self.metric_crs)
        else:
            self.home_metric = None
        self._update_home_label()
        self._restore_map_tool()
        self.lbl_status.setText("Home set.")

    def set_home_centroid(self):
        if self.source_geom is None:
            QMessageBox.information(self, "GeoFly", "Load a selected polygon first.")
            return
        project_crs = QgsProject.instance().crs()
        c_src = QgsPointXY(self.source_geom.centroid().asPoint())
        self.home_project = transform_point(c_src, self.source_crs, project_crs)
        self.home_metric = transform_point(c_src, self.source_crs, self.metric_crs)
        self._update_home_label()

    def _update_home_label(self):
        if self.home_project is None:
            self.lbl_home.setText("Home: not set")
        else:
            self.lbl_home.setText(f"Home: X={self.home_project.x():.3f}, Y={self.home_project.y():.3f} ({QgsProject.instance().crs().authid()})")

    def _selected_dem(self):
        layer_id = self.dem.currentData()
        return QgsProject.instance().mapLayer(layer_id) if layer_id else None

    def _check_terrain_raster(self, dem, orbits):
        """Warn when the raster to follow holds roofs and trees instead of bare ground."""
        if dem is None:
            return []
        roof = building_ground(
            dem, self.metric_crs, self._building_metric()[0], self._building_geometry()
        )[1] if orbits else 0.0
        if roof:
            found = f'"{dem.name()}" shows the building {roof:.0f} m above the ground beside it'
        elif dem.id() == self.dsm.currentData():
            found = f'"{dem.name()}" is also chosen as the DSM'
        else:
            return []
        text = (
            f"{found}, so terrain following uses roofs and trees as ground, and the grids rise and dip over them. "
            f"Choose a bare-ground DTM, or turn terrain following off if the ground is nearly flat."
        )
        return [text + (" The orbits use the ground beside the building." if roof else "")]

    def _terrain_text(self):
        return "".join(f"\n⚠ {w}" for w in self.terrain_warnings)

    def _apply_obstacles(self, waypoints):
        """Raise the route over obstacles. Returns the check's results, or None when it is off."""
        if not self.obstacles.isChecked():
            return None
        layer_id = self.dsm.currentData()
        layer = QgsProject.instance().mapLayer(layer_id) if layer_id else None
        if layer is None:
            raise ValueError("Select a DSM raster for the obstacle check.")
        surface = SurfaceRaster(layer, self.metric_crs)
        home = (self.home_metric.x(), self.home_metric.y())
        clearance = self.clearance.value()
        report = apply_clearance(waypoints, surface, home, clearance)
        flights = self._plan_flights(waypoints)
        report["flight_starts"] = [f["start"] for f in flights]
        report["starts"] = check_flight_starts(waypoints, flights, surface, home, clearance)
        report["return_height"], report["return_covered"] = return_height(waypoints, surface, home, clearance)
        return report

    def _obstacle_warnings(self):
        report = self.obstacle_report
        if report is None:
            return []
        warnings = []
        if report["home_suspect"]:
            warnings.append(
                f'Home is {report["home_step"]:.1f} m above the lowest ground around it. If that is a roof or a tree, '
                f'the real clearance is that much smaller: set Home to your take-off point on open ground.'
            )
        if report["unchecked"] > 0:
            warnings.append(
                f'{max(1, round(report["unchecked"] * 100))}% of the route is outside the DSM or in a gap in it, '
                f'so it is not fully checked for obstacles.'
            )
        for start in report["starts"]:
            warnings.append(
                f'Flight {start["flight"]}: the way from Home to the first waypoint comes within '
                f'{start["clearance"]:.1f} m of an obstacle. Move Home, or fly at {start["needed"]:.0f} m or higher.'
            )
        return warnings

    def _obstacles_text(self):
        report = self.obstacle_report
        if report is None:
            return ""
        if report["min_clearance"] is None:
            text = "\nObstacles: the DSM has no heights along the route."
        elif report["raised"]:
            text = (
                f'\nObstacles: raised {report["raised"]} waypoints by up to {report["max_raise"]:.1f} m; '
                f'closest pass is now {report["min_clearance"]:.1f} m (was {report["planned_clearance"]:.1f} m). '
                f'Highest point {report["max_height"]:.0f} m above Home.'
            )
        else:
            text = f'\nObstacles: nothing to raise; closest pass is {report["min_clearance"]:.1f} m.'
        at_least = "" if report["return_covered"] else " (the DSM does not cover the whole area, so check by eye)"
        text += f'\nSet DJI Fly\'s return-to-home altitude to at least {report["return_height"]} m{at_least}.'
        return text + "".join(f"\n⚠ {w}" for w in self._obstacle_warnings())

    def generate(self):
        try:
            orbits = self._has_orbits()
            if self.polygon_metric is None and not all(is_orbit(p) for p in self.passes):
                raise ValueError("Select and load a polygon first.")
            if orbits:
                if self.building is None:
                    raise ValueError("Choose the building to orbit: select an orbit, then click the building or use its outline.")
                if not supports_orbits(self._camera_profile()["dji_profile"]):
                    raise ValueError(ORBITS_UNSUPPORTED)
                self._use_true_metres()
            if self.home_metric is None:
                raise ValueError("Set the Home point.")

            profile = self._camera_profile()
            passes = [dict(p) for p in self.passes]
            segments, waypoints = plan_passes(
                self.polygon_metric, passes, profile, self._aspect(), self.margin.isChecked(),
                building=self._building_metric()[0], home=self.home_metric,
            )

            dem = self._selected_dem() if self.terrain.isChecked() else None
            if self.terrain.isChecked() and dem is None:
                raise ValueError("Select a DEM/DTM raster for terrain following.")
            home_ground = None
            for number, settings in enumerate(passes, start=1):
                if is_orbit(settings):
                    continue
                in_pass = [wp for wp in waypoints if wp["pass"] == number]
                if dem is not None:
                    home_ground = apply_terrain(in_pass, dem, self.metric_crs, self.home_metric, settings["altitude"])
                else:
                    apply_constant_height(in_pass, settings["altitude"])
            if orbits:
                orbit_ground = apply_orbit_heights(
                    waypoints, passes, dem, self.metric_crs, self.home_metric, self._building_geometry(),
                    obstacles_checked=self.obstacles.isChecked(),
                )
                home_ground = orbit_ground if home_ground is None else home_ground
                self._set_orbit_speeds(waypoints, passes)
            terrain_warnings = self._check_terrain_raster(dem, orbits)
            obstacle_report = self._apply_obstacles(waypoints)
            self.raised_orbits = reaim_raised_orbits(waypoints, passes) if orbits and obstacle_report else []

            self.obstacle_report = obstacle_report
            self.terrain_warnings = terrain_warnings
            self.segments = segments
            self.waypoints = waypoints
            self.mission_passes = passes
            self._create_layers(home_ground)
            stats = mission_stats(waypoints, self.speed.value(), self.hover.value())
            photos = stats["photos"]
            dist = stats["distance_m"]
            flights = self._plan_flights()
            grids = [p for p in passes if not is_orbit(p)]
            gsd = " / ".join(f'{pass_spacing(p, profile, self._aspect())["gsd_cm_px"]:.2f}' for p in grids)
            gsd = f" | GSD {gsd} cm/px" if grids else ""
            passes_txt = f"{len(passes)} passes | " if len(passes) > 1 else ""
            terrain_txt = f" | Home MSL {home_ground:.1f} m" if home_ground is not None else ""
            self.lbl_status.setText(
                f'{profile["drone"]} / {profile["mode"]} | Mission: {passes_txt}{len(waypoints)} waypoints | '
                f'{photos} photos | {dist/1000:.2f} km{gsd}{terrain_txt}\n'
                f'{self._flights_text(flights)}{self._mission_timing_text()}{self._terrain_text()}{self._obstacles_text()}{self._orbits_text(flights)}'
            )
            self.btn_export.setEnabled(True)
        except Exception as exc:
            QMessageBox.critical(self, "GeoFly — error", str(exc))
            self.lbl_status.setText(f"Error: {exc}")

    def _set_orbit_speeds(self, waypoints, passes):
        set_orbit_speeds(
            waypoints, passes, self.speed.value(), self.hover.value(), self._camera_profile()["min_photo_interval_s"]
        )

    def _orbit_warnings(self, flights):
        if not any(is_orbit(p) for p in self.mission_passes):
            return []
        centre, reach = self._building_metric()
        return orbit_warnings(
            self.waypoints, self.mission_passes, flights, centre, self.home_metric, reach, self.building_height
        )

    def _orbits_text(self, flights):
        if not any(is_orbit(p) for p in self.mission_passes):
            return ""
        text = "".join(
            f'\nOrbit {r["number"]} raised by {r["raised_m"]:.1f} m to clear obstacles; '
            f'its camera now tilts {r["gimbal"]}° to face the same spot.'
            for r in self.raised_orbits
        )
        warnings = self._orbit_warnings(flights)
        if self.obstacle_report is None:
            warnings.append(
                "Obstacles are not checked. Look for trees and wires around the orbits, and set DJI Fly's "
                "return-to-home altitude above the building and everything near it."
            )
        return text + "".join(f"\n⚠ {w}" for w in warnings)

    def _mission_timing_text(self):
        timing = self._mission_timing()
        if timing["ok"]:
            return ""
        return (
            f'\n⚠ {timing["too_short"]} of {timing["pairs"]} photo gaps are shorter than the camera\'s '
            f'{timing["min_interval_s"]:.0f} s (shortest ~{timing["shortest_s"]:.1f} s). '
            f'Slow down or add hover before exporting.'
        )

    def _remove_old_layers(self):
        project = QgsProject.instance()
        for layer_id in self.generated_layers:
            if project.mapLayer(layer_id):
                project.removeMapLayer(layer_id)
        self.generated_layers = []

    def _create_layers(self, home_ground):
        self._remove_old_layers()
        project = QgsProject.instance()
        project_crs = project.crs()
        to_project = QgsCoordinateTransform(self.metric_crs, project_crs, project)

        group = project.layerTreeRoot().findGroup("GeoFly")
        if group is None:
            group = project.layerTreeRoot().addGroup("GeoFly")

        layers = build_mission_layers(
            self.segments, self.waypoints, self.home_metric, home_ground, to_project, project_crs
        )
        for layer in layers:
            project.addMapLayer(layer, False)
            group.addLayer(layer)
            self.generated_layers.append(layer.id())

        self.canvas.refresh()

    def export(self):
        try:
            if not self.waypoints:
                raise ValueError("Generate a mission before exporting.")
            if self.passes != self.mission_passes:
                raise ValueError("The passes changed after the mission was generated. Generate it again before exporting.")
            profile = self._camera_profile()
            dji_profile = profile.get("dji_profile")
            if not dji_profile:
                QMessageBox.warning(
                    self,
                    "GeoFly — export unavailable",
                    f'No DJI Fly export profile is configured for {profile["drone"]}.'
                )
                return
            self._set_orbit_speeds(self.waypoints, self.mission_passes)  # speed, hover or camera may have changed
            timing = self._mission_timing()
            if not timing["ok"]:
                answer = QMessageBox.question(
                    self,
                    "GeoFly — photos too close together",
                    f'{timing["too_short"]} of {timing["pairs"]} photo gaps are shorter than the '
                    f'{timing["min_interval_s"]:.0f} s the camera needs, so some photos will be taken late '
                    f'and overlap will be lower than planned.\n\nExport anyway?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            flights = self._plan_flights()
            too_long = [i for i, f in enumerate(flights, start=1) if not f["fits"]]
            if too_long:
                answer = QMessageBox.question(
                    self,
                    "GeoFly — flight longer than the battery",
                    f'Flight {", ".join(map(str, too_long))} is estimated to take longer than '
                    f'{self._usable_s() / 60.0:.1f} min (battery less reserve).\n\nExport anyway?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            if self.obstacle_report and self.obstacle_report["flight_starts"] != [f["start"] for f in flights]:
                raise ValueError(
                    "The settings changed how the mission is split into flights. "
                    "Generate the mission again so each flight is checked for obstacles."
                )
            warnings = self.terrain_warnings + self._obstacle_warnings() + self._orbit_warnings(flights)
            if warnings:
                answer = QMessageBox.question(
                    self,
                    "GeoFly — check before flying",
                    "\n\n".join(warnings) + "\n\nExport anyway?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            path, _ = QFileDialog.getSaveFileName(self, "Save DJI KMZ", "GeoFly_QGIS_Mission.kmz", "KMZ (*.kmz)")
            if not path:
                return
            if path.lower().endswith(".kmz"):
                path = path[:-4]

            wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
            to_wgs = QgsCoordinateTransform(self.metric_crs, wgs84, QgsProject.instance())
            data = export_points(self.waypoints, to_wgs)
            chunks = [data[f["start"]:f["end"] + 1] for f in flights]
            first = self.mission_passes[0]
            outputs = export_kmz(
                path, data, first.get("altitude", first.get("height")), self.speed.value(), first["gimbal"],
                dji_profile=dji_profile, hover_s=self.hover.value(), chunks=chunks,
                own_speeds=self.own_speeds.isEnabled() and self.own_speeds.isChecked(),
            )
            QMessageBox.information(self, "GeoFly", "KMZ created:\n" + "\n".join(outputs))
            self.lbl_status.setText(f"Export complete: {len(outputs)} KMZ file(s).")
        except Exception as exc:
            QMessageBox.critical(self, "GeoFly — export error", str(exc))
