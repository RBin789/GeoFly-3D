"""The GeoFly panel: reads the settings, plans the mission and exports it.

The calculations live in core/, where they can be tested without the panel.
"""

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
    path_distance_m,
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
from .core.dji_exporter import MAX_HOVER_S, ORBITS_UNSUPPORTED, export_kmz, supports_orbits, supports_own_speeds
from .core.layers import build_mission_layers
from .core.flight_time import DEFAULT_RESERVE_PCT, plan_flights, usable_seconds
from .core.mission import export_points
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
from .core.photo_timing import MIN_SPEED_MS, check_mission, check_spacing
from .core.version import plugin_version
from .plan_dialog import PlanDialog

WEB_MERCATOR = ("EPSG:3857", "EPSG:900913")


# Small makers for the panel's widgets, so that every one gets its hover text.

def _button(text, tip):
    button = QPushButton(text)
    button.setToolTip(tip)
    return button


def _check(text, tip):
    box = QCheckBox(text)
    box.setToolTip(tip)
    return box


def _combo(tip):
    combo = QComboBox()
    combo.setToolTip(tip)
    return combo


def _whole(low, high, value, suffix, tip):
    """A field for a whole number."""
    return _set_up_number(QSpinBox(), low, high, value, suffix, tip)


def _decimal(low, high, value, suffix, tip, decimals=2):
    """A field for a number with decimals."""
    field = QDoubleSpinBox()
    field.setDecimals(decimals)
    return _set_up_number(field, low, high, value, suffix, tip)


def _set_up_number(field, low, high, value, suffix, tip):
    field.setRange(low, high)
    field.setValue(value)
    field.setSuffix(suffix)
    field.setToolTip(tip)
    return field


def _text(text, tip):
    """Text that wraps to the panel's width."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setToolTip(tip)
    return label


def _label_for(field, text, side=Qt.AlignmentFlag.AlignRight):
    """The name beside a field. It shows the field's own hover text."""
    label = QLabel(text)
    label.setToolTip(field.toolTip())
    label.setAlignment(side | Qt.AlignmentFlag.AlignVCenter)
    return label


def _share_width(grid):
    """Give both field columns of a label/field, label/field grid the spare width."""
    grid.setColumnStretch(1, 1)
    grid.setColumnStretch(3, 1)


def _field_grid():
    """(widget, its layout) for a group of fields that can be hidden as one."""
    widget = QWidget()
    grid = QGridLayout(widget)
    grid.setContentsMargins(0, 0, 0, 0)
    _share_width(grid)
    return widget, grid


class GeoFlyDock(QDockWidget):
    def __init__(self, iface, parent=None):
        super().__init__("GeoFly QGIS", parent)
        self.iface = iface
        self.canvas = iface.mapCanvas()
        # The area, as selected and in the metric CRS everything is planned in
        self.source_geom = None
        self.source_crs = None
        self.metric_crs = None
        self.polygon_metric = None
        # Home, in the project's CRS and in the metric one
        self.home_project = None
        self.home_metric = None
        # What to fly: the passes in the list, and the building the orbits circle
        self.passes = []
        self.building = None         # (point or outline geometry, its CRS)
        self.building_height = None
        # The generated mission. mission_passes are the settings it was made with.
        self.waypoints = []
        self.segments = []
        self.mission_passes = []
        self.obstacle_report = None
        self.terrain_warnings = []
        self.raised_orbits = []
        self.generated_layers = []
        # Clicking a point on the map
        self._map_tool = None
        self._previous_map_tool = None
        # Speeds and hover offered or set by the panel
        self._suggested_speed = None
        self._suggested_hover = None
        self._planned_speed = None   # (speed set by Plan for 3D, speed before it)
        self._build_ui()
        self.refresh_rasters()

    def _build_ui(self):
        root = QWidget()
        lay = QVBoxLayout(root)
        version = plugin_version()
        prefix = f"v{version} — " if version else ""
        lay.addWidget(_text(
            f"{prefix}selected polygon → grid → terrain → DJI KMZ",
            "The order of work: choose the area, plan the passes, check the terrain, then export the files for DJI Fly.",
        ))
        lay.addWidget(self._build_area_box())
        lay.addWidget(self._build_camera_box())
        lay.addWidget(self._build_passes_box())
        lay.addWidget(self._build_terrain_box())
        lay.addWidget(self._build_battery_box())
        self._build_results(lay)
        lay.addStretch(1)

        # Scroll when the dock is shorter than the panel, so nothing is ever out of reach.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(root)
        self.setWidget(scroll)

        # Everything below works on the list of passes, so it needs the first one.
        self.passes = [self._pass_from_controls()]
        self._connect_signals()
        self._show_passes(0)
        self._update_building_label()
        self._refresh_camera_modes()
        self._update_usable_label()

    def _build_area_box(self):
        box = QGroupBox("1. Area and Home")
        box.setToolTip("Where to fly, and where the drone takes off.")
        grid = QGridLayout(box)
        self.lbl_area = _text(
            "No polygon loaded", "The polygon to photograph, and the coordinate system used to measure it in metres."
        )
        self.btn_area = _button(
            "Use selected polygon", "Photograph the area of the one polygon selected in the active layer."
        )
        self.btn_home = _button(
            "Set Home on map",
            "Click the real take-off point on the map. All heights in the exported mission count from it.",
        )
        self.btn_home_centroid = _button(
            "Home = centroid", "Put Home in the middle of the polygon. Only right if you will take off there."
        )
        self.lbl_home = _text("Home: not set", "Take-off point, in the coordinates of the QGIS project.")
        grid.addWidget(self.btn_area, 0, 0)
        grid.addWidget(self.lbl_area, 0, 1)
        grid.addWidget(self.btn_home, 1, 0)
        grid.addWidget(self.btn_home_centroid, 1, 1)
        grid.addWidget(self.lbl_home, 2, 0, 1, 2)
        return box

    def _build_camera_box(self):
        box = QGroupBox("2. Drone and camera")
        box.setToolTip("The drone, its camera and the settings shared by all passes.")
        self.drone = _combo(
            "The drone you will fly. It sets the cameras to choose from, the battery time and the export format."
        )
        for drone_name in DRONE_MODES:
            self.drone.addItem(drone_name, drone_name)
        self.camera_mode = _combo(
            "Camera and photo resolution: must match DJI Fly. "
            "It sets the photo spacing and the shortest time between photos."
        )
        self.lbl_camera_info = _text("", "About the chosen camera, and the size of its photos in pixels.")
        self.aspect = _combo(
            "Photo format: must match the one set in DJI Fly. 4:3 covers more ground per photo."
        )
        for aspect in ASPECT_RATIOS:
            self.aspect.addItem(aspect, aspect)
        self.aspect.setCurrentIndex(self.aspect.findData(DEFAULT_ASPECT))
        self.speed = _decimal(
            MIN_SPEED_MS, 15, 6, " m/s",
            "Flight speed. Orbits fly slower than this when the camera needs more time between photos.", decimals=1,
        )
        self.hover = _whole(
            0, MAX_HOVER_S, 0, " s",
            "Hover this long at every photo waypoint, so the camera is ready for the next photo. Off = fly through.",
        )
        self.hover.setSpecialValueText("Off")
        self.own_speeds = _check(
            "Fix the speed at every waypoint",
            "Every waypoint keeps the planned speed, whatever global speed is set in DJI Fly. "
            "Not available for the Mini 4 Pro.",
        )

        # Two label/field pairs per row keep the panel short.
        grid = QGridLayout(box)
        grid.addWidget(_label_for(self.drone, "Drone:"), 0, 0)
        grid.addWidget(self.drone, 0, 1, 1, 3)
        grid.addWidget(_label_for(self.camera_mode, "Camera:"), 1, 0)
        grid.addWidget(self.camera_mode, 1, 1)
        grid.addWidget(_label_for(self.aspect, "Format:"), 1, 2)
        grid.addWidget(self.aspect, 1, 3)
        grid.addWidget(self.lbl_camera_info, 2, 0, 1, 4)
        grid.addWidget(_label_for(self.speed, "Speed:"), 3, 0)
        grid.addWidget(self.speed, 3, 1)
        grid.addWidget(_label_for(self.hover, "Hover:"), 3, 2)
        grid.addWidget(self.hover, 3, 3)
        grid.addWidget(self.own_speeds, 4, 1, 1, 3)
        _share_width(grid)
        return box

    def _build_passes_box(self):
        box = QGroupBox("3. Passes")
        box.setToolTip("The grids and orbits that make up the mission.")
        self.pass_list = QListWidget()
        self.pass_list.setToolTip(
            "All passes are flown in one mission: grids in this order, then orbits from the highest to the lowest. "
            "The settings below are those of the selected pass."
        )
        self.pass_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.btn_plan = _button(
            "Plan for 3D…",
            "Work out the passes for a 3D model of the polygon or a building, from the detail you want. "
            "You can change them afterwards.",
        )
        self.btn_add_pass = _button(
            "Add pass", "Add a copy of the selected grid pass, then change its settings below."
        )
        self.btn_add_orbit = _button(
            "Add orbits", "Circle a building with the camera facing its centre, to photograph its walls."
        )
        self.btn_remove_pass = _button("Remove", "Remove the selected pass. A mission needs at least one.")
        grid = QGridLayout(box)
        grid.addWidget(self.btn_plan, 0, 0, 1, 6)
        grid.addWidget(self.pass_list, 1, 0, 1, 6)
        grid.addWidget(self.btn_add_pass, 2, 0, 1, 2)
        grid.addWidget(self.btn_add_orbit, 2, 2, 1, 2)
        grid.addWidget(self.btn_remove_pass, 2, 4, 1, 2)
        # The fields below the list always show, and change, the selected pass. Only the ones
        # for its kind, grid or orbit, are visible, so the panel stays short.
        self.grid_fields = self._build_grid_fields()
        self.orbit_fields = self._build_orbit_fields()
        self.orbit_fields.hide()
        grid.addWidget(self.grid_fields, 3, 0, 1, 6)
        grid.addWidget(self.orbit_fields, 4, 0, 1, 6)
        return box

    def _build_grid_fields(self):
        # These names must match PASS_KEYS: _pass_selected finds the fields by them.
        self.altitude = _decimal(
            10, 500, 110, " m", "Height above Home, or above the ground (AGL) when terrain following is on."
        )
        self.front = _whole(
            0, 95, 75, " %",
            "How much each photo overlaps the next one along a flight line. More overlap means more photos.",
        )
        self.side = _whole(
            0, 95, 75, " %",
            "How much the photos of neighbouring flight lines overlap. "
            "More overlap means more lines and a longer flight.",
        )
        self.angle = _decimal(0, 359.9, 0, "°", "Direction of the flight lines, clockwise from north (N = 0°).")
        self.gimbal = _whole(
            -90, 60, -90, "°",
            "Camera tilt: -90° looks straight down, -45° looks ahead and down. Photo spacing allows for it.",
        )
        self.cross = _check(
            "Cross-grid flight (+90°)",
            "Fly this pass a second time with its lines at 90° to the first, for better 3D detail. "
            "Takes about twice as long.",
        )
        self.margin = _check(
            "Fly past the edges (all passes)",
            "Extend the flight outside the polygon so its edges are photographed about as well as the middle. "
            "With a tilted camera, lines also start further back, because the photos land ahead of the drone.",
        )
        widget, grid = _field_grid()
        grid.addWidget(_label_for(self.altitude, "Altitude:"), 0, 0)
        grid.addWidget(self.altitude, 0, 1)
        grid.addWidget(_label_for(self.gimbal, "Gimbal:"), 0, 2)
        grid.addWidget(self.gimbal, 0, 3)
        grid.addWidget(_label_for(self.front, "Front overlap:"), 1, 0)
        grid.addWidget(self.front, 1, 1)
        grid.addWidget(_label_for(self.side, "Side overlap:"), 1, 2)
        grid.addWidget(self.side, 1, 3)
        grid.addWidget(_label_for(self.angle, "Direction:"), 2, 0)
        grid.addWidget(self.angle, 2, 1)
        grid.addWidget(self.cross, 2, 2, 1, 2)
        grid.addWidget(self.margin, 3, 0, 1, 4)
        return widget

    def _build_orbit_fields(self):
        # These names must match ORBIT_KEYS, with "orbit_" in front.
        self.orbit_height = _decimal(
            3, 500, 3, " m",
            "Height above Home, or above the ground at the building when terrain following is on. Orbits are level.",
        )
        self.orbit_radius = _decimal(3, 500, 3, " m", "Distance from the building's centre, not from its walls.")
        self.orbit_gimbal = _whole(
            -90, 30, 0, "°", "Camera tilt: 0° looks level at the walls, -90° straight down."
        )
        self.orbit_step = _whole(
            3, 45, 3, "°", "Angle between photos: 10° gives 36 photos per orbit. Smaller means more overlap."
        )
        self.lbl_building = _text("", "The building that all orbits circle.")
        self.btn_building = _button(
            "Click building", "Click the building's centre on the map. All orbits circle the same building."
        )
        self.btn_outline = _button(
            "Use selected outline",
            "Use the selected polygon as the building's outline. Sets every orbit's radius to pass "
            f"{WALL_DISTANCE_M:.0f} m from its corners, and tilts the cameras to match.",
        )
        widget, grid = _field_grid()
        grid.addWidget(self.lbl_building, 0, 0, 1, 4)
        grid.addWidget(self.btn_building, 1, 0, 1, 2)
        grid.addWidget(self.btn_outline, 1, 2, 1, 2)
        grid.addWidget(_label_for(self.orbit_height, "Height:"), 2, 0)
        grid.addWidget(self.orbit_height, 2, 1)
        grid.addWidget(_label_for(self.orbit_gimbal, "Gimbal:"), 2, 2)
        grid.addWidget(self.orbit_gimbal, 2, 3)
        grid.addWidget(_label_for(self.orbit_radius, "Radius:"), 3, 0)
        grid.addWidget(self.orbit_radius, 3, 1)
        grid.addWidget(_label_for(self.orbit_step, "Photo every:"), 3, 2)
        grid.addWidget(self.orbit_step, 3, 3)
        return widget

    def _build_terrain_box(self):
        box = QGroupBox("4. Terrain and obstacles")
        box.setToolTip("Optional: use height rasters to follow the ground and to stay clear of roofs and trees.")
        self.terrain = _check(
            "Keep constant AGL using raster",
            "Follow the ground in the raster below, so the drone keeps the same height above it (AGL) on slopes.",
        )
        self.dem = _combo(
            "Bare-ground raster (DTM) used for terrain following. A DSM would count roofs and trees as ground."
        )
        self.btn_refresh = _button("Refresh", "Refresh the list of raster layers.")
        self.obstacles = _check(
            "Clear obstacles by:",
            f"Raise the route wherever it passes closer than this to anything in the surface raster, "
            f"checked along the whole path and {SIDE_MARGIN_M:.0f} m to each side.",
        )
        self.clearance = _decimal(
            3, 100, DEFAULT_CLEARANCE_M, " m",
            "Smallest distance to keep above roofs, trees and anything else in the DSM.", decimals=1,
        )
        self.dsm = _combo("Surface raster (DSM) that includes roofs and trees. It must also cover Home.")
        left = Qt.AlignmentFlag.AlignLeft
        grid = QGridLayout(box)
        grid.addWidget(self.terrain, 0, 0, 1, 3)
        grid.addWidget(_label_for(self.dem, "DEM/DTM:", left), 1, 0)
        grid.addWidget(self.dem, 1, 1)
        grid.addWidget(self.btn_refresh, 1, 2)
        grid.addWidget(self.obstacles, 2, 0, 1, 2)
        grid.addWidget(self.clearance, 2, 2)
        grid.addWidget(_label_for(self.dsm, "DSM:", left), 3, 0)
        grid.addWidget(self.dsm, 3, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        return box

    def _build_battery_box(self):
        box = QGroupBox("5. Battery")
        box.setToolTip("Used to split long missions into flights, with one file for each.")
        self.battery = _whole(  # set for the chosen drone by _refresh_camera_modes
            5, 60, 5, " min", "Flight time of one full battery. Missions are split into flights that fit."
        )
        self.reserve = _whole(
            0, 50, DEFAULT_RESERVE_PCT, " %", "Battery kept back for safety: wind, a go-around or a slow landing."
        )
        self.lbl_usable = _text("", "Longest flight planned on one battery, after the reserve is taken off.")
        grid = QGridLayout(box)
        grid.addWidget(_label_for(self.battery, "Per battery:"), 0, 0)
        grid.addWidget(self.battery, 0, 1)
        grid.addWidget(_label_for(self.reserve, "Reserve:"), 0, 2)
        grid.addWidget(self.reserve, 0, 3)
        grid.addWidget(self.lbl_usable, 1, 0, 1, 4)
        _share_width(grid)
        return box

    def _build_results(self, lay):
        """The figures and buttons below the numbered boxes."""
        self.lbl_spacing = _text(
            "",
            "For the selected pass: the ground covered by a photo, the distances between lines and photos, "
            "and the detail (GSD). For an orbit: its photos, speed and time.",
        )
        self.lbl_timing = _text(
            "", "Whether the camera has enough time between photos, in the pass where they follow each other fastest."
        )
        # Shown, with their text, only while the photos are too close together: see _show_timing.
        self.btn_fix_speed = _button(
            "", "Set the speed to the fastest one that gives the camera enough time between photos."
        )
        self.btn_fix_hover = _button(
            "", "Keep the speed, but wait at every photo so the camera is ready. Makes the flight longer."
        )
        self.btn_generate = _button(
            "Generate mission",
            "Work out the route from these settings and draw it on the map. Replaces the mission drawn before.",
        )
        self.btn_export = _button(
            "Export DJI KMZ",
            "Save the generated mission as KMZ files for DJI Fly, one per flight. Generate the mission first.",
        )
        self.btn_export.setEnabled(False)
        self.lbl_status = _text(
            "Ready.", "What to do next, or a summary of the generated mission with its warnings (⚠)."
        )
        fixes = QHBoxLayout()
        fixes.addWidget(self.btn_fix_speed)
        fixes.addWidget(self.btn_fix_hover)
        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_generate)
        buttons.addWidget(self.btn_export)
        lay.addWidget(self.lbl_spacing)
        lay.addWidget(self.lbl_timing)
        lay.addLayout(fixes)
        lay.addLayout(buttons)
        lay.addWidget(self.lbl_status)

    def _connect_signals(self):
        for button, action in (
            (self.btn_area, self.load_selected_polygon),
            (self.btn_home, self.start_home_capture),
            (self.btn_home_centroid, self.set_home_centroid),
            (self.btn_plan, self.plan_for_3d),
            (self.btn_add_pass, self.add_pass),
            (self.btn_add_orbit, self.add_orbits),
            (self.btn_remove_pass, self.remove_pass),
            (self.btn_building, self.start_building_capture),
            (self.btn_outline, self.use_selected_outline),
            (self.btn_refresh, self.refresh_rasters),
            (self.btn_fix_speed, self.apply_suggested_speed),
            (self.btn_fix_hover, self.apply_suggested_hover),
            (self.btn_generate, self.generate),
            (self.btn_export, self.export),
        ):
            button.clicked.connect(action)

        self.drone.currentIndexChanged.connect(self._refresh_camera_modes)
        self.drone.currentIndexChanged.connect(self._refresh_own_speeds)
        self.pass_list.currentRowChanged.connect(self._pass_selected)
        # Fields of the selected pass
        for field in (
            self.altitude, self.front, self.side, self.angle, self.gimbal,
            self.orbit_height, self.orbit_radius, self.orbit_gimbal, self.orbit_step,
        ):
            field.valueChanged.connect(self._pass_edited)
        self.cross.toggled.connect(self._pass_edited)
        # Fields shared by the whole mission
        for combo in (self.camera_mode, self.aspect):
            combo.currentIndexChanged.connect(self.update_spacing_label)
        for field in (self.speed, self.hover):
            field.valueChanged.connect(self.update_spacing_label)
        self.margin.toggled.connect(self.update_spacing_label)
        for field in (self.battery, self.reserve):
            field.valueChanged.connect(self._update_usable_label)

    def refresh_rasters(self):
        """List the project's raster layers, keeping the ones already chosen."""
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
        """List the chosen drone's cameras, keeping the selected one if it has it, and set its battery time."""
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
            # Only while the panel is being built and no camera is listed yet.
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
        layer = self._chosen_raster(self.dsm)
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
        """Choose the building to orbit: its outline or a point."""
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
        """What a tilted camera and the edge margin mean for the selected grid."""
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
        """Refresh the figures that follow from the settings: camera, spacing and photo timing."""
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
        """Say whether the camera keeps up, and offer the fixes that would help when it does not."""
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

    @staticmethod
    def _chosen_raster(combo):
        """The raster layer picked in a list, or None."""
        layer_id = combo.currentData()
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
        layer = self._chosen_raster(self.dsm)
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
        """Plan the mission from the settings, draw it and describe it."""
        try:
            self._check_ready_to_generate()
            passes = [dict(p) for p in self.passes]
            segments, waypoints = plan_passes(
                self.polygon_metric, passes, self._camera_profile(), self._aspect(), self.margin.isChecked(),
                building=self._building_metric()[0], home=self.home_metric,
            )
            dem = self._chosen_raster(self.dem) if self.terrain.isChecked() else None
            if self.terrain.isChecked() and dem is None:
                raise ValueError("Select a DEM/DTM raster for terrain following.")
            home_ground = self._set_heights(waypoints, passes, dem)
            orbits = any(is_orbit(p) for p in passes)
            if orbits:
                self._set_orbit_speeds(waypoints, passes)
            terrain_warnings = self._check_terrain_raster(dem, orbits)
            obstacle_report = self._apply_obstacles(waypoints)
            self.raised_orbits = reaim_raised_orbits(waypoints, passes) if orbits and obstacle_report else []

            # Kept only now, so that an error above leaves the previous mission as it was.
            self.obstacle_report = obstacle_report
            self.terrain_warnings = terrain_warnings
            self.segments = segments
            self.waypoints = waypoints
            self.mission_passes = passes
            self._create_layers(home_ground)
            self.lbl_status.setText(self._mission_text(home_ground))
            self.btn_export.setEnabled(True)
        except Exception as exc:
            QMessageBox.critical(self, "GeoFly — error", str(exc))
            self.lbl_status.setText(f"Error: {exc}")

    def _check_ready_to_generate(self):
        """Raise ValueError, saying what to do, when something the mission needs is missing."""
        if self.polygon_metric is None and not all(is_orbit(p) for p in self.passes):
            raise ValueError("Select and load a polygon first.")
        if self._has_orbits():
            if self.building is None:
                raise ValueError("Choose the building to orbit: select an orbit, then click the building or use its outline.")
            if not supports_orbits(self._camera_profile()["dji_profile"]):
                raise ValueError(ORBITS_UNSUPPORTED)
            self._use_true_metres()
        if self.home_metric is None:
            raise ValueError("Set the Home point.")

    def _set_heights(self, waypoints, passes, dem):
        """Set every waypoint's height. Returns the ground height at Home, or None without a raster."""
        home_ground = None
        for number, settings in enumerate(passes, start=1):
            if is_orbit(settings):
                continue
            in_pass = [wp for wp in waypoints if wp["pass"] == number]
            if dem is not None:
                home_ground = apply_terrain(in_pass, dem, self.metric_crs, self.home_metric, settings["altitude"])
            else:
                apply_constant_height(in_pass, settings["altitude"])
        if any(is_orbit(p) for p in passes):  # after the grids, because the way to an orbit starts at their height
            orbit_ground = apply_orbit_heights(
                waypoints, passes, dem, self.metric_crs, self.home_metric, self._building_geometry(),
                obstacles_checked=self.obstacles.isChecked(),
            )
            home_ground = orbit_ground if home_ground is None else home_ground
        return home_ground

    def _mission_text(self, home_ground):
        """The summary of the generated mission, with its warnings."""
        profile = self._camera_profile()
        flights = self._plan_flights()
        photos = sum(1 for wp in self.waypoints if wp.get("photo"))
        parts = [
            f"{len(self.waypoints)} waypoints",
            f"{photos} photos",
            f"{path_distance_m(self.waypoints) / 1000:.2f} km",
        ]
        grids = [p for p in self.mission_passes if not is_orbit(p)]
        if grids:
            gsd = " / ".join(f'{pass_spacing(p, profile, self._aspect())["gsd_cm_px"]:.2f}' for p in grids)
            parts.append(f"GSD {gsd} cm/px")
        if home_ground is not None:
            parts.append(f"Home MSL {home_ground:.1f} m")
        if len(self.mission_passes) > 1:
            parts.insert(0, f"{len(self.mission_passes)} passes")
        return (
            f'{profile["drone"]} / {profile["mode"]} | Mission: {" | ".join(parts)}\n'
            f"{self._flights_text(flights)}{self._mission_timing_text()}{self._terrain_text()}"
            f"{self._obstacles_text()}{self._orbits_text(flights)}"
        )

    def _set_orbit_speeds(self, waypoints, passes):
        set_orbit_speeds(
            waypoints, passes, self.speed.value(), self.hover.value(), self._camera_profile()["min_photo_interval_s"]
        )

    def _orbit_warnings(self, flights):
        """Dangers of the mission's orbits, or [] when it has none."""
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
        """Write the generated mission as KMZ files, after asking about anything that looks wrong."""
        try:
            if not self.waypoints:
                raise ValueError("Generate a mission before exporting.")
            if self.passes != self.mission_passes:
                raise ValueError("The passes changed after the mission was generated. Generate it again before exporting.")
            self._set_orbit_speeds(self.waypoints, self.mission_passes)  # speed, hover or camera may have changed
            flights = self._plan_flights()
            if not self._confirm_export(flights):
                return
            path, _ = QFileDialog.getSaveFileName(self, "Save DJI KMZ", "GeoFly_QGIS_Mission.kmz", "KMZ (*.kmz)")
            if not path:
                return
            outputs = self._write_kmz(path, flights)
            QMessageBox.information(self, "GeoFly", "KMZ created:\n" + "\n".join(outputs))
            self.lbl_status.setText(f"Export complete: {len(outputs)} KMZ file(s).")
        except Exception as exc:
            QMessageBox.critical(self, "GeoFly — export error", str(exc))

    def _confirm_export(self, flights):
        """Ask about each problem in turn. Returns whether to go on."""
        timing = self._mission_timing()
        if not timing["ok"] and not self._ask_export_anyway(
            "GeoFly — photos too close together",
            f'{timing["too_short"]} of {timing["pairs"]} photo gaps are shorter than the '
            f'{timing["min_interval_s"]:.0f} s the camera needs, so some photos will be taken late '
            f'and overlap will be lower than planned.',
        ):
            return False
        too_long = [i for i, f in enumerate(flights, start=1) if not f["fits"]]
        if too_long and not self._ask_export_anyway(
            "GeoFly — flight longer than the battery",
            f'Flight {", ".join(map(str, too_long))} is estimated to take longer than '
            f'{self._usable_s() / 60.0:.1f} min (battery less reserve).',
        ):
            return False
        # The way from Home was checked for the flights as they were split when generating.
        if self.obstacle_report and self.obstacle_report["flight_starts"] != [f["start"] for f in flights]:
            raise ValueError(
                "The settings changed how the mission is split into flights. "
                "Generate the mission again so each flight is checked for obstacles."
            )
        warnings = self.terrain_warnings + self._obstacle_warnings() + self._orbit_warnings(flights)
        return not warnings or self._ask_export_anyway("GeoFly — check before flying", "\n\n".join(warnings))

    def _ask_export_anyway(self, title, problem):
        """Whether the user wants to export despite a problem. No is the default."""
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        return QMessageBox.question(self, title, f"{problem}\n\nExport anyway?", yes | no, no) == yes

    def _write_kmz(self, path, flights):
        """Write one file per flight and return their paths."""
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        to_wgs84 = QgsCoordinateTransform(self.metric_crs, wgs84, QgsProject.instance())
        data = export_points(self.waypoints, to_wgs84)
        first = self.mission_passes[0]
        return export_kmz(
            path, data, first.get("altitude", first.get("height")), self.speed.value(), first["gimbal"],
            dji_profile=self._camera_profile()["dji_profile"], hover_s=self.hover.value(),
            chunks=[data[f["start"]:f["end"] + 1] for f in flights],
            own_speeds=self.own_speeds.isEnabled() and self.own_speeds.isChecked(),
        )
