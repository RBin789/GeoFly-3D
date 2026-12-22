"""Mission-level helpers: joining grids, statistics and export data."""

import math

from .dji_exporter import MAX_WAYPOINTS_PER_KMZ
from .flight import path_distance_m, path_seconds

DUPLICATE_TOLERANCE_M = 0.05


def merge_waypoints(first, second):
    """Append the second grid's waypoints to the first.

    The second grid's first waypoint is dropped when it sits on the first grid's
    last waypoint, to avoid an exact duplicate at the transition.
    """
    merged = list(first)
    second = list(second)
    if merged and second:
        p0, p1 = merged[-1]["point"], second[0]["point"]
        if math.hypot(p1.x() - p0.x(), p1.y() - p0.y()) < DUPLICATE_TOLERANCE_M:
            second = second[1:]
    merged.extend(second)
    return merged


def mission_stats(waypoints, speed_ms, hover_s=0):
    """Return photo count, path length, flight time and number of KMZ files.

    hover_s is the hover time added at every photo waypoint.
    """
    photos = sum(1 for w in waypoints if w.get("photo"))
    distance_m = path_distance_m(waypoints)
    seconds = path_seconds(waypoints, speed_ms) + photos * max(0, hover_s)
    return {
        "waypoints": len(waypoints),
        "photos": photos,
        "distance_m": distance_m,
        "minutes": seconds / 60.0,
        "kmz_parts": math.ceil(len(waypoints) / float(MAX_WAYPOINTS_PER_KMZ)),
    }


def export_points(waypoints, to_wgs84):
    """Convert planned waypoints to the dicts expected by export_kmz.

    to_wgs84 is any object with a transform(point) method, normally a
    QgsCoordinateTransform from the mission's metric CRS to EPSG:4326.
    """
    data = []
    for wp in waypoints:
        p = to_wgs84.transform(wp["point"])
        item = {
            "lon": p.x(), "lat": p.y(), "execute_h": float(wp["execute_h"]),
            "photo": bool(wp.get("photo")),
        }
        if "gimbal" in wp:
            item["gimbal"] = wp["gimbal"]
        if "speed" in wp:
            item["speed"] = wp["speed"]
        if "poi" in wp:
            # DJI Fly gave the point the same height as the waypoint that faces it.
            poi = to_wgs84.transform(wp["poi"])
            item["poi"] = {"lon": poi.x(), "lat": poi.y(), "h": item["execute_h"]}
        data.append(item)
    return data
