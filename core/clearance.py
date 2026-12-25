"""Keep the route a minimum height above roofs, trees and other obstacles.

Obstacle heights come from a surface raster (DSM) loaded in QGIS. Every leg is
checked along its whole length, not just at its waypoints, using the highest
raster cell within SIDE_MARGIN_M of the path. Waypoints are only ever raised,
never lowered or moved sideways.

DJI heights are relative to the take-off point, so everything here is measured
from the DSM's own height at Home. The DSM therefore needs no particular
vertical datum, but it must cover Home, and Home must be on open ground.
"""

import math

import numpy as np
from qgis.core import Qgis, QgsCoordinateTransform, QgsProject, QgsRectangle

DEFAULT_CLEARANCE_M = 10.0
SIDE_MARGIN_M = 3.0          # GPS error, wind drift and corners cut at waypoints
STEP_M = 2.0                 # longest piece of a leg checked at once
MIN_COVERAGE = 0.9           # below this share of valid cells, a piece counts as unchecked
HOME_RADIUS_M = 2.0          # Home's height is the lowest cell within this distance
HOME_SURROUNDINGS_M = 10.0   # and is compared with the lowest within this one
HOME_STEP_WARNING_M = 2.0    # Home this far above its surroundings is probably on a roof or tree
TILE_PX = 1024               # large areas are read in squares of this size, to save memory


class SurfaceRaster:
    """Reads highest and lowest values from a raster layer, at its full resolution."""

    def __init__(self, layer, metric_crs):
        if layer is None or not layer.isValid():
            raise ValueError("Invalid surface raster.")
        self.layer = layer  # keeps the layer, and so its provider, alive
        self.provider = layer.dataProvider()
        self.cols, self.rows = self.provider.xSize(), self.provider.ySize()
        if self.cols <= 0 or self.rows <= 0:
            raise ValueError("The surface raster must be a raster file, not an online map.")
        if layer.bandCount() >= 3:
            raise ValueError(f'"{layer.name()}" looks like an image, not a surface model (DSM).')
        self.extent = self.provider.extent()
        self.px = self.extent.width() / self.cols
        self.py = self.extent.height() / self.rows
        self.to_raster = None
        if metric_crs != layer.crs():
            self.to_raster = QgsCoordinateTransform(metric_crs, layer.crs(), QgsProject.instance())

    def window(self, x0, y0, x1, y1):
        """Return (lowest, highest, coverage) in a metric rectangle.

        coverage is the share of cells holding a value; cells outside the raster count
        as missing. The heights are None when there are no values at all.
        """
        rect = QgsRectangle(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        if self.to_raster is not None:
            rect = self.to_raster.transformBoundingBox(rect)
        # Columns count from the west edge, rows from the north edge.
        c0 = math.floor((rect.xMinimum() - self.extent.xMinimum()) / self.px)
        c1 = math.floor((rect.xMaximum() - self.extent.xMinimum()) / self.px)
        r0 = math.floor((self.extent.yMaximum() - rect.yMaximum()) / self.py)
        r1 = math.floor((self.extent.yMaximum() - rect.yMinimum()) / self.py)
        wanted = (c1 - c0 + 1) * (r1 - r0 + 1)
        c0, c1 = max(c0, 0), min(c1, self.cols - 1)
        r0, r1 = max(r0, 0), min(r1, self.rows - 1)
        low, high, found = None, None, 0
        for r in range(r0, r1 + 1, TILE_PX):
            for c in range(c0, c1 + 1, TILE_PX):
                values = self._read(c, r, min(TILE_PX, c1 - c + 1), min(TILE_PX, r1 - r + 1))
                if values.size:
                    found += values.size
                    tile_low, tile_high = float(values.min()), float(values.max())
                    low = tile_low if low is None else min(low, tile_low)
                    high = tile_high if high is None else max(high, tile_high)
        return low, high, found / wanted

    def _read(self, col, row, width, height):
        """The valid values in a block of cells, as a flat array."""
        x = self.extent.xMinimum() + col * self.px
        y = self.extent.yMaximum() - row * self.py
        rect = QgsRectangle(x, y - height * self.py, x + width * self.px, y)
        block = self.provider.block(1, rect, width, height)
        if block is None or not block.isValid():
            raise ValueError("Could not read the surface raster.")
        # Checked before convert(), which can drop a separate "no data" mask.
        mask = None
        if block.hasNoData() and not block.hasNoDataValue():
            mask = np.array([block.isNoData(i) for i in range(width * height)])
        nodata = block.noDataValue() if block.hasNoDataValue() else None
        if not block.convert(Qgis.DataType.Float64):
            raise ValueError("Could not read the surface raster's values.")
        values = np.frombuffer(bytes(block.data()), dtype=np.float64)
        keep = np.isfinite(values)
        if nodata is not None:
            keep &= values != nodata
        if mask is not None:
            keep &= ~mask
        return values[keep]


def _xy(point):
    return point.x(), point.y()


def _around(surface, xy, radius):
    """surface.window for the square reaching radius to each side of a point."""
    x, y = xy
    return surface.window(x - radius, y - radius, x + radius, y + radius)


def home_surface(surface, home_xy):
    """Return (surface height at Home, height of Home above its surroundings).

    The lowest value near Home is used: assuming Home is lower than it is can only
    make the route higher.
    """
    low, _, _ = _around(surface, home_xy, HOME_RADIUS_M)
    if low is None:
        raise ValueError("The surface raster (DSM) has no height at Home. Move Home inside the area it covers.")
    lowest_nearby, _, _ = _around(surface, home_xy, HOME_SURROUNDINGS_M)
    return low, low - lowest_nearby


def check_leg(surface, a_xy, b_xy):
    """Check a straight leg piece by piece.

    Returns a list of (start, end, highest, covered): start and end are fractions of
    the leg, highest is the top of the surface beside that piece (None if unknown).
    """
    (ax, ay), (bx, by) = a_xy, b_xy
    pieces = max(1, math.ceil(math.hypot(bx - ax, by - ay) / STEP_M))
    result = []
    for i in range(pieces):
        f0, f1 = i / pieces, (i + 1) / pieces
        x0, x1 = ax + f0 * (bx - ax), ax + f1 * (bx - ax)
        y0, y1 = ay + f0 * (by - ay), ay + f1 * (by - ay)
        _, high, coverage = surface.window(
            min(x0, x1) - SIDE_MARGIN_M, min(y0, y1) - SIDE_MARGIN_M,
            max(x0, x1) + SIDE_MARGIN_M, max(y0, y1) + SIDE_MARGIN_M,
        )
        result.append((f0, f1, high, coverage >= MIN_COVERAGE))
    return result


def _leg_clearance(pieces, h0, h1, home_height):
    """Smallest height above the surface along a leg flown from h0 to h1 (None if unknown)."""
    gaps = [
        home_height + min(h0 + f0 * (h1 - h0), h0 + f1 * (h1 - h0)) - high
        for f0, f1, high, _ in pieces if high is not None
    ]
    return min(gaps) if gaps else None


def apply_clearance(waypoints, surface, home_xy, clearance_m):
    """Raise waypoints until the whole route is clearance_m above the surface raster.

    Both ends of a leg are raised to clear the highest thing beside that leg. Sets
    "clearance" (smallest height above the surface on the legs touching the waypoint)
    and "raised_m" on every waypoint, and returns a summary dict.
    """
    home_height, home_step = home_surface(surface, home_xy)
    legs = [
        check_leg(surface, _xy(a["point"]), _xy(b["point"]))
        for a, b in zip(waypoints, waypoints[1:])
    ]
    if len(waypoints) == 1:  # no legs, so check the spot itself
        legs = [check_leg(surface, _xy(waypoints[0]["point"]), _xy(waypoints[0]["point"]))]

    before = [float(wp["execute_h"]) for wp in waypoints]
    heights = list(before)
    for i, pieces in enumerate(legs):
        tops = [high for _, _, high, _ in pieces if high is not None]
        if tops:
            needed = max(tops) - home_height + clearance_m
            for j in (i, min(i + 1, len(waypoints) - 1)):
                heights[j] = max(heights[j], needed)

    # Raising a waypoint only ever adds clearance on both its legs, so one round is enough.
    # Waypoints that share a "level" (an orbit) stay level: all rise as far as the highest.
    levels = {}
    for wp, height in zip(waypoints, heights):
        if "level" in wp:
            levels[wp["level"]] = max(height, levels.get(wp["level"], height))
    heights = [max(h, levels.get(wp.get("level"), h)) for wp, h in zip(waypoints, heights)]

    def clearances(h):
        """Clearance of every leg when the waypoints fly at heights h."""
        return [
            _leg_clearance(pieces, h[i], h[min(i + 1, len(h) - 1)], home_height)
            for i, pieces in enumerate(legs)
        ]

    planned = [c for c in clearances(before) if c is not None]
    final = clearances(heights)
    for i, wp in enumerate(waypoints):
        raised = heights[i] - before[i]
        touching = [c for c in final[max(0, i - 1):i + 1] if c is not None]
        wp["execute_h"] = heights[i]
        wp["raised_m"] = raised
        wp["clearance"] = min(touching) if touching else None
        if wp.get("agl_check") is not None:
            wp["agl_check"] = float(wp["agl_check"]) + raised

    pieces = [piece for leg in legs for piece in leg]
    known = [c for c in final if c is not None]
    return {
        "home_step": home_step,
        "home_suspect": home_step > HOME_STEP_WARNING_M,
        "planned_clearance": min(planned) if planned else None,
        "min_clearance": min(known) if known else None,
        "raised": sum(1 for h0, h1 in zip(before, heights) if h1 > h0),
        "max_raise": max((h1 - h0 for h0, h1 in zip(before, heights)), default=0.0),
        "max_height": max(heights, default=0.0),
        "unchecked": sum(1 for _, _, _, covered in pieces if not covered) / len(pieces) if pieces else 0.0,
    }


def check_flight_starts(waypoints, flights, surface, home_xy, clearance_m):
    """Check the way from Home to each flight's first waypoint, flown at that waypoint's height.

    Returns a list of dicts for the flights that would pass too close: flight (from 1),
    clearance and needed (height above Home that would clear it).
    """
    home_height, _ = home_surface(surface, home_xy)
    problems = []
    for number, flight in enumerate(flights, start=1):
        start = waypoints[flight["start"]]
        height = float(start["execute_h"])
        gap = _leg_clearance(check_leg(surface, home_xy, _xy(start["point"])), height, height, home_height)
        if gap is not None and gap < clearance_m - 0.01:
            problems.append({"flight": number, "clearance": gap, "needed": height + clearance_m - gap})
    return problems


def return_height(waypoints, surface, home_xy, clearance_m):
    """Height above Home that clears everything between the route and Home.

    DJI Fly returns home in a straight line from wherever the drone is, so this looks at
    the whole rectangle around the route and Home. Returns (height, fully_covered).
    """
    home_height, _ = home_surface(surface, home_xy)
    xs = [home_xy[0]] + [wp["point"].x() for wp in waypoints]
    ys = [home_xy[1]] + [wp["point"].y() for wp in waypoints]
    m = SIDE_MARGIN_M
    _, high, coverage = surface.window(min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m)
    return math.ceil(high - home_height + clearance_m), coverage >= MIN_COVERAGE
