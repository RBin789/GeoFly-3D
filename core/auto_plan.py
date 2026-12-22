"""Plan for 3D: work out all passes from the area and the detail wanted.

An area gets a straight-down grid and a cross-grid tilted at 45 degrees, which together
see the ground, roofs and walls from five directions. A building gets orbits as well.
The result is an ordinary list of passes, which can be changed before generating.
"""

import math

from qgis.core import Qgis, QgsGeometry, QgsPointXY, QgsRectangle

from .cameras import DEFAULT_ASPECT, STRAIGHT_DOWN_DEG, spacing_for_camera
from .clearance import DEFAULT_CLEARANCE_M
from .orbits import DEFAULT_RADIUS_M, PROVEN_INTERVAL_S, default_orbits, is_orbit
from .passes import pass_spacing
from .photo_timing import MIN_SPEED_MS, suggested_speed_ms

AREA = "area"                    # grids over the polygon
AREA_AND_BUILDING = "both"       # the same, and orbits around one building in it
BUILDING = "building"            # the polygon is a building's outline: grids over it and orbits around it
DEFAULT_DETAIL_CM = {AREA: 2.0, AREA_AND_BUILDING: 2.0, BUILDING: 1.0}

FRONT_OVERLAP_PCT = 80
SIDE_OVERLAP_PCT = 70
OBLIQUE_GIMBAL_DEG = -45
MIN_ALTITUDE_M = 10
MAX_ALTITUDE_M = 120             # the usual legal limit; the pass can still be set higher by hand
MIN_BUILDING_HEIGHT_M = 2.0      # a lower reading is not a building
ROOF_CELLS = 20                  # the outline is read in at most this many squares each way
GROUND_POINTS = 8
GROUND_WINDOW_M = 2.0


def altitude_for_detail(detail_cm, profile, aspect=DEFAULT_ASPECT, building_height=None):
    """Whole-metre altitude whose straight-down photos have at least this detail.

    Returns (altitude, limit): limit is "low", "high" or "building" when the altitude is
    not the one the detail asks for, else None.
    """
    per_metre = spacing_for_camera(100.0, 0, 0, profile, aspect, STRAIGHT_DOWN_DEG)["gsd_cm_px"] / 100.0
    altitude, limit = math.floor(detail_cm / per_metre + 1e-9), None
    if altitude > MAX_ALTITUDE_M:
        altitude, limit = MAX_ALTITUDE_M, "high"
    if altitude < MIN_ALTITUDE_M:
        altitude, limit = MIN_ALTITUDE_M, "low"
    if building_height is not None:
        lowest = math.ceil(building_height + DEFAULT_CLEARANCE_M)
        if altitude < lowest:
            altitude, limit = lowest, "building"
    return float(altitude), limit


def longest_direction(polygon_metric):
    """Direction of the polygon's longest side (degrees from north, 0-180): it needs the fewest turns."""
    ring = polygon_metric.orientedMinimumBoundingBox()[0].asPolygon()[0]
    a, b = max(zip(ring, ring[1:]), key=lambda side: side[0].distance(side[1]))
    return round(math.degrees(math.atan2(b.x() - a.x(), b.y() - a.y())), 1) % 180.0


def plan_for_3d(polygon_metric, altitude, building_height=None, radius=DEFAULT_RADIUS_M):
    """The passes to fly: two grids, and three orbits when a building height is given."""
    grid = {
        "altitude": altitude, "front": FRONT_OVERLAP_PCT, "side": SIDE_OVERLAP_PCT,
        "angle": longest_direction(polygon_metric), "gimbal": STRAIGHT_DOWN_DEG, "cross": False,
    }
    passes = [grid, dict(grid, gimbal=OBLIQUE_GIMBAL_DEG, cross=True)]
    if building_height is not None:
        passes += default_orbits(building_height, radius)
    return passes


def grid_speed_ms(passes, profile, aspect, wanted_ms, hover_s=0):
    """Speed for the grids: wanted_ms, or slower where the camera needs it. Orbits set their own."""
    interval = max(profile["min_photo_interval_s"], PROVEN_INTERVAL_S)
    if hover_s >= interval:
        return wanted_ms
    gap = min(pass_spacing(p, profile, aspect)["photo_spacing_m"] for p in passes if not is_orbit(p))
    return min(wanted_ms, suggested_speed_ms(gap, interval, hover_s) or MIN_SPEED_MS)


def building_height_from_surface(surface, building_metric):
    """Height of a building, read from a surface raster (DSM) alone, or None if it cannot be read.

    building_metric is its outline, or a point on its roof. The ground is taken beside the
    building from the same raster, because a DSM and a DTM often count heights from
    different levels. Trees over the roof or no open ground nearby make this wrong, so
    show it to the user before relying on it.
    """
    if building_metric.type() == Qgis.GeometryType.Point:
        centre, reach = QgsPointXY(building_metric.asPoint()), DEFAULT_RADIUS_M
        cells = [QgsRectangle(centre.x() - 1, centre.y() - 1, centre.x() + 1, centre.y() + 1)]
        ring = QgsGeometry.fromPointXY(centre).buffer(reach, 16)
    else:
        cells = _cells_inside(building_metric)
        ring = building_metric.convexHull().buffer(2 * GROUND_WINDOW_M, 4)
    tops = [surface.window(c.xMinimum(), c.yMinimum(), c.xMaximum(), c.yMaximum())[1] for c in cells]
    tops = [t for t in tops if t is not None]
    edge = QgsGeometry.fromPolylineXY(ring.asPolygon()[0])
    grounds = []
    for i in range(GROUND_POINTS):
        p = edge.interpolate(edge.length() * i / GROUND_POINTS).asPoint()
        low = surface.window(p.x() - GROUND_WINDOW_M, p.y() - GROUND_WINDOW_M,
                             p.x() + GROUND_WINDOW_M, p.y() + GROUND_WINDOW_M)[0]
        if low is not None:
            grounds.append(low)
    if not tops or not grounds:
        return None
    grounds.sort()
    height = max(tops) - grounds[(len(grounds) - 1) // 2]
    return height if height >= MIN_BUILDING_HEIGHT_M else None


def _cells_inside(outline):
    """Squares that lie wholly inside the outline, so that trees beside the building are not read."""
    box = outline.boundingBox()
    size = max(1.0, max(box.width(), box.height()) / ROOF_CELLS)
    cells = []
    for row in range(int(box.height() / size)):
        for col in range(int(box.width() / size)):
            x, y = box.xMinimum() + col * size, box.yMinimum() + row * size
            cell = QgsRectangle(x, y, x + size, y + size)
            if outline.contains(QgsGeometry.fromRect(cell)):
                cells.append(cell)
    return cells
