"""Orbits: level rings around a building, with the camera always facing its centre.

An orbit is a pass with its own settings: height, radius, gimbal and step (degrees
between photos). All orbits of a mission circle the same building. They are flown after
the grids, from the highest to the lowest, and each starts at the point nearest Home, so
that the way to an orbit does not cross the building at low height.

Heights are above the ground at the building when a DEM/DTM is used, else above Home.
Where that raster holds the roof (a DSM), the ground beside the building counts.
An orbit is always level. Its waypoints carry "poi" (the building's centre), "level"
(waypoints with the same value keep the same height) and "speed".
"""

import math

from qgis.core import Qgis, QgsGeometry, QgsPointXY

from .clearance import SurfaceRaster
from .photo_timing import MIN_SPEED_MS, suggested_speed_ms
from .terrain import sample_raster

ORBIT_KEYS = ("height", "radius", "gimbal", "step")
DEFAULT_RADIUS_M = 20.0
DEFAULT_STEP_DEG = 10
WALL_DISTANCE_M = 12.0       # default distance from the building's corners to the orbit
CLOSE_TO_BUILDING_M = 5.0    # nearer than this to the building's outline gives a warning
SAME_ORBIT_M = 3.0           # orbits closer than this in both height and radius see the same thing
MIN_HEIGHT_M = 5.0           # lowest default orbit
MIN_AGL_M = 2.0              # an orbit closer to the ground than this is refused
MIN_BUILDING_HEIGHT_M = 2.0  # less than this above the ground beside it is not a roof
GROUND_POINTS = 8            # places around the building where the ground is read
GROUND_WINDOW_M = 2.0        # each reads the lowest cell within this distance
STEEPEST_AIM_DEG = -85       # straight down never meets the building's middle axis
# Shortest gap between photos flown without late photos on the Lito X1 (12 MP). Orbits set
# their own speed, so they use this rather than the camera profile's 2 s estimate.
PROVEN_INTERVAL_S = 2.75


def is_orbit(settings):
    """Whether a pass is an orbit rather than a grid."""
    return "radius" in settings


def _numbered_orbits(passes):
    """(pass number from 1, settings) of the orbits among the passes."""
    return [(number, p) for number, p in enumerate(passes, start=1) if is_orbit(p)]


def default_orbits(building_height_m, radius_m=DEFAULT_RADIUS_M):
    """Three orbits, highest first, each aimed at the building's middle axis."""
    heights = (
        building_height_m + 19.0,                    # looking down on the roof
        building_height_m + 7.0,                     # just above the roof
        max(MIN_HEIGHT_M, building_height_m * 0.7),  # beside the walls
    )
    aim = building_height_m * 0.25  # a quarter of the way up the building
    orbits = []
    for height in heights:
        height = float(round(height))
        tilt = math.degrees(math.atan2(max(0.0, height - aim), radius_m))
        orbits.append({
            "height": height, "radius": float(radius_m), "gimbal": -int(5 * round(tilt / 5.0)),
            "step": DEFAULT_STEP_DEG,
        })
    return orbits


def outline_centre_and_reach(polygon_metric):
    """Centre of a building outline, and the distance from there to its farthest corner."""
    centre = QgsPointXY(polygon_metric.centroid().asPoint())
    return centre, max(math.hypot(v.x() - centre.x(), v.y() - centre.y()) for v in polygon_metric.vertices())


def reaimed_gimbal(gimbal, radius, rise=0.0, new_radius=None):
    """Tilt that keeps the camera on the same spot of the building's middle axis after a move."""
    if gimbal <= -90:
        return -90
    drop = radius * math.tan(math.radians(-gimbal)) + rise
    return -int(round(math.degrees(math.atan2(drop, new_radius or radius))))


def aim_height(wp):
    """Height above Home at which the camera, at its planned tilt, meets the building's middle axis.

    The drone points the camera at this height itself. DJI Fly drops the gimbal actions of
    waypoints that face a point, so the tilt has to come from here.
    """
    distance = math.hypot(wp["point"].x() - wp["poi"].x(), wp["point"].y() - wp["poi"].y())
    return float(wp["execute_h"]) + distance * math.tan(math.radians(max(STEEPEST_AIM_DEG, wp["gimbal"])))


def photo_count(step_deg):
    """Photos in one orbit."""
    return max(3, int(round(360.0 / step_deg)))


def photo_gap_m(settings):
    """Straight distance between two neighbouring photos."""
    return 2.0 * settings["radius"] * math.sin(math.pi / photo_count(settings["step"]))


def orbit_speed_ms(settings, speed_ms, hover_s, min_interval_s):
    """Mission speed, or slower where the camera needs it."""
    interval = max(min_interval_s, PROVEN_INTERVAL_S)
    if hover_s >= interval:
        return speed_ms
    fastest = suggested_speed_ms(photo_gap_m(settings), interval, hover_s)
    return min(speed_ms, fastest if fastest is not None else MIN_SPEED_MS)


def set_orbit_speeds(waypoints, passes, speed_ms, hover_s, min_interval_s):
    """Give the orbits' waypoints their own speed. The grids keep the mission's."""
    for wp in waypoints:
        settings = passes[wp["pass"] - 1]
        if is_orbit(settings):
            wp["speed"] = orbit_speed_ms(settings, speed_ms, hover_s, min_interval_s)


def generate_orbit(centre, settings, home, number, grid_id, entry=False):
    """One ring, clockwise from the point nearest Home. Returns (segment, waypoints).

    entry adds a waypoint without a photo where the ring will end. The drone arrives there
    at the height of the pass before, and comes down beside the building, not across it.
    """
    count = photo_count(settings["step"])
    start = math.atan2(home.x() - centre.x(), home.y() - centre.y())

    def at(index):
        bearing = start + 2.0 * math.pi * index / count
        return QgsPointXY(
            centre.x() + settings["radius"] * math.sin(bearing),
            centre.y() + settings["radius"] * math.cos(bearing),
        )

    shared = {
        "grid": grid_id, "row": 0, "pass": number, "gimbal": settings["gimbal"], "poi": QgsPointXY(centre),
    }
    waypoints = [dict(shared, point=at(i), photo=True, kind="PHOTO", level=number) for i in range(count)]
    line = QgsGeometry.fromPolylineXY([w["point"] for w in waypoints])
    if entry:
        waypoints.insert(0, dict(shared, point=at(-1), photo=False, kind="NAV"))
    return {"geometry": line, "grid": grid_id, "row": 0, "pass": number}, waypoints


def plan_orbits(passes, centre, home, first_grid_id, after_grids):
    """Plan the orbits among the passes, highest first. Returns (segments, waypoints)."""
    orbits = sorted(_numbered_orbits(passes), key=lambda item: -item[1]["height"])
    segments, waypoints = [], []
    for i, (number, settings) in enumerate(orbits):
        segment, ring = generate_orbit(
            centre, settings, home, number, first_grid_id + i, entry=after_grids and i == 0
        )
        segments.append(segment)
        waypoints.extend(ring)
    return segments, waypoints


def ground_beside(surface, building_metric):
    """Height of the ground around a building (its outline or a point on it), or None."""
    if building_metric.type() == Qgis.GeometryType.Point:
        ring = building_metric.buffer(DEFAULT_RADIUS_M, 16)
    else:
        ring = building_metric.convexHull().buffer(2 * GROUND_WINDOW_M, 4)
    edge = QgsGeometry.fromPolylineXY(ring.asPolygon()[0])
    grounds = []
    for i in range(GROUND_POINTS):
        p = edge.interpolate(edge.length() * i / GROUND_POINTS).asPoint()
        low = surface.window(p.x() - GROUND_WINDOW_M, p.y() - GROUND_WINDOW_M,
                             p.x() + GROUND_WINDOW_M, p.y() + GROUND_WINDOW_M)[0]
        if low is not None:
            grounds.append(low)
    # The middle value (the lower of two), so that a tree or wall beside the building does not count.
    grounds.sort()
    return grounds[(len(grounds) - 1) // 2] if grounds else None


def building_ground(raster_layer, metric_crs, centre, building=None):
    """(ground height at the building, height of the roof found in the raster or 0).

    A bare-ground raster gives its height at the centre. A raster that holds the roof
    gives the ground beside the building.
    """
    at_centre = sample_raster(raster_layer, centre, metric_crs)
    try:
        beside = ground_beside(SurfaceRaster(raster_layer, metric_crs), building or QgsGeometry.fromPointXY(centre))
    except ValueError:  # not a plain raster file
        beside = None
    if beside is None or at_centre - beside < MIN_BUILDING_HEIGHT_M:
        return at_centre, 0.0
    return beside, at_centre - beside


def apply_orbit_heights(waypoints, passes, raster_layer=None, metric_crs=None, home=None, building=None,
                        obstacles_checked=False):
    """Set the orbits' heights. Call it after the grids have theirs.

    With a raster, heights count from the ground at the building (its outline or a point,
    in metric_crs). Returns the ground height at Home, or None without a raster.
    obstacles_checked: the obstacle check comes next, so an orbit may start out below the
    treetops of a raster that holds them; the check raises it.
    """
    home_ground, base, roof = None, 0.0, 0.0
    for i, wp in enumerate(waypoints):
        settings = passes[wp["pass"] - 1]
        if not is_orbit(settings):
            continue
        if raster_layer is not None and home_ground is None:
            home_ground = sample_raster(raster_layer, home, metric_crs)
            ground, roof = building_ground(raster_layer, metric_crs, wp["poi"], building)
            base = ground - home_ground
        height = settings["height"] + base
        if "level" not in wp and i > 0:  # the entry keeps the height of the pass before
            height = max(height, float(waypoints[i - 1]["execute_h"]))
        ground = sample_raster(raster_layer, wp["point"], metric_crs) if raster_layer is not None else None
        above_ground = height if ground is None else home_ground + height - ground
        too_low = above_ground < MIN_AGL_M and not (roof and obstacles_checked)
        if height < MIN_AGL_M or too_low:
            raise ValueError(
                f'Orbit {wp["pass"]} comes within {MIN_AGL_M:.0f} m of the ground. Raise it or change its radius.'
                + (" The terrain raster includes roofs and trees: use a bare-ground DTM instead." if roof else "")
            )
        wp["ground_msl"] = ground
        wp["execute_h"] = height
        wp["agl_check"] = above_ground
    return home_ground


def reaim_raised_orbits(waypoints, passes):
    """Tilt the camera of every orbit raised over obstacles so that it still faces the same spot.

    Returns a list of dicts: number, raised_m, gimbal (the new tilt).
    """
    raised = []
    for number, settings in _numbered_orbits(passes):
        ring = [wp for wp in waypoints if wp["pass"] == number]
        rise = next(wp["raised_m"] for wp in ring if "level" in wp)
        if rise <= 0:
            continue
        gimbal = reaimed_gimbal(settings["gimbal"], settings["radius"], rise)
        for wp in ring:
            wp["gimbal"] = gimbal
        raised.append({"number": number, "raised_m": rise, "gimbal": gimbal})
    return raised


def _distance_to_segment(p, a, b):
    """Shortest distance from p to the straight line between a and b, all (x, y)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1])


def _home_warnings(waypoints, passes, orbits, flights, centre, home):
    """Ways from Home to a flight's first waypoint that lead across the building."""
    centre_xy, home_xy = (centre.x(), centre.y()), (home.x(), home.y())
    if math.hypot(home_xy[0] - centre_xy[0], home_xy[1] - centre_xy[1]) < max(p["radius"] for _, p in orbits):
        return ["Home is inside an orbit, next to or on the building. Set Home outside the circle."]
    warnings = []
    for number, flight in enumerate(flights, start=1):
        start = waypoints[flight["start"]]
        if "level" not in start:  # not on an orbit
            continue
        point = (start["point"].x(), start["point"].y())
        # An orbit starts at the point nearest Home, so only a flight that starts partway round crosses it.
        if _distance_to_segment(centre_xy, home_xy, point) < passes[start["pass"] - 1]["radius"] - 1.0:
            warnings.append(
                f"Flight {number} starts partway round an orbit, and the way there from Home crosses the circle. "
                f"Use a larger battery time or fewer photos so that the orbit fits in one flight."
            )
    return warnings


def _repeated_orbit_warnings(waypoints, orbits):
    """Orbits that end up in nearly the same place, often because obstacles raised them."""
    flown = {wp["pass"]: float(wp["execute_h"]) for wp in waypoints if "level" in wp}
    alike = [
        (a, b) for i, (a, pa) in enumerate(orbits) for b, pb in orbits[i + 1:]
        if a in flown and b in flown
        and abs(flown[a] - flown[b]) < SAME_ORBIT_M and abs(pa["radius"] - pb["radius"]) < SAME_ORBIT_M
    ]
    if not alike:
        return []
    numbers = sorted({n for pair in alike for n in pair})
    return [
        f"Orbits {', '.join(map(str, numbers))} fly at almost the same height, so they repeat the same photos. "
        f"Remove one, or change its height or radius. If obstacles raised them, a smaller radius may avoid the trees."
    ]


def _close_orbit_warnings(orbits, building_reach, building_height):
    """Orbits that cut through the building's outline or pass close to it, unless they fly well above it."""
    if building_reach is None:
        return []
    warnings = []
    for number, p in orbits:
        above = building_height is not None and p["height"] >= building_height + CLOSE_TO_BUILDING_M
        gap = p["radius"] - building_reach
        if gap < CLOSE_TO_BUILDING_M and not above:
            where = "crosses the building's outline" if gap <= 0 else f"passes {gap:.0f} m from the building"
            warnings.append(f"Orbit {number} {where}. Use a larger radius.")
    return warnings


def orbit_warnings(waypoints, passes, flights, centre, home, building_reach=None, building_height=None):
    """Dangers that can be seen without a surface raster, as a list of sentences."""
    orbits = _numbered_orbits(passes)
    if not orbits:
        return []
    return (
        _home_warnings(waypoints, passes, orbits, flights, centre, home)
        + _repeated_orbit_warnings(waypoints, orbits)
        + _close_orbit_warnings(orbits, building_reach, building_height)
    )
