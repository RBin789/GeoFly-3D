"""One grid of flight lines over a polygon, and the coordinate systems it is planned in."""

import math

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsWkbTypes,
)

MIN_LINE_M = 0.5         # shorter lines are not flown
SAME_POINT_M = 0.05      # waypoints closer than this count as one


def metric_crs_for_geometry(geom: QgsGeometry, source_crs: QgsCoordinateReferenceSystem):
    """The geometry's own CRS when it is in metres, else the UTM zone at its centre."""
    if source_crs.mapUnits() == Qgis.DistanceUnit.Meters:
        return source_crs

    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    to_wgs = QgsCoordinateTransform(source_crs, wgs84, QgsProject.instance())
    c = QgsPointXY(geom.centroid().asPoint())
    c_wgs = to_wgs.transform(c)
    zone = int((c_wgs.x() + 180.0) / 6.0) + 1
    zone = min(60, max(1, zone))
    epsg = (32600 if c_wgs.y() >= 0 else 32700) + zone
    return QgsCoordinateReferenceSystem(f"EPSG:{epsg}")


def transform_geometry(geom: QgsGeometry, src: QgsCoordinateReferenceSystem, dst: QgsCoordinateReferenceSystem):
    out = QgsGeometry(geom)
    if src != dst:
        out.transform(QgsCoordinateTransform(src, dst, QgsProject.instance()))
    return out


def transform_point(pt: QgsPointXY, src: QgsCoordinateReferenceSystem, dst: QgsCoordinateReferenceSystem):
    if src == dst:
        return QgsPointXY(pt)
    return QgsCoordinateTransform(src, dst, QgsProject.instance()).transform(pt)


def _line_parts(geom: QgsGeometry):
    """The lines in a geometry, as lists of points. Anything else, such as a touched corner, is left out."""
    if geom is None or geom.isEmpty():
        return []
    gtype = QgsWkbTypes.geometryType(geom.wkbType())
    if gtype != Qgis.GeometryType.Line:
        return []
    if QgsWkbTypes.isMultiType(geom.wkbType()):
        return [p for p in geom.asMultiPolyline() if len(p) >= 2]
    p = geom.asPolyline()
    return [p] if len(p) >= 2 else []


def _holes(polygon):
    """The polygon's interior rings as one geometry, or None."""
    polygons = polygon.asMultiPolygon() if polygon.isMultipart() else [polygon.asPolygon()]
    rings = [QgsGeometry.fromPolygonXY([ring]) for rings in polygons for ring in rings[1:]]
    return QgsGeometry.unaryUnion(rings) if rings else None


def _look_ahead_parts(parts, dx, dy, start_back, end_back, holes):
    """Move the start and end of a row's pieces back along the flying direction (dx, dy).

    The pieces returned are drawn in that direction too.
    """
    origin = parts[0][0]
    spans = []
    for part in parts:
        along = [_dot(p.x() - origin.x(), p.y() - origin.y(), dx, dy) for p in part]
        spans.append((min(along) - start_back, max(along) - end_back))
    joined = []
    for start, end in sorted(spans):
        if joined and start <= joined[-1][1]:  # pieces that now overlap are flown as one
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([start, end])
    result = []
    for span in joined:
        line = QgsGeometry.fromPolylineXY([QgsPointXY(origin.x() + dx * t, origin.y() + dy * t) for t in span])
        if holes is not None:
            line = line.difference(holes)
        result.extend(_line_parts(line))
    return result


def _dot(px, py, vx, vy):
    return px * vx + py * vy


def _append_if_distinct(waypoints, point, **attrs):
    """Append a waypoint, unless it sits on the one before."""
    if waypoints:
        prev = waypoints[-1]["point"]
        if math.hypot(point.x() - prev.x(), point.y() - prev.y()) < SAME_POINT_M:
            # Keep the one waypoint, and take the photo there if either wanted one.
            if attrs.get("photo"):
                waypoints[-1]["photo"] = True
            return
    item = {"point": QgsPointXY(point)}
    item.update(attrs)
    waypoints.append(item)


def _photo_distances(length, photo_spacing_m):
    """Where to take photos along a line: evenly spaced from half a spacing in, or one in the middle."""
    if length <= photo_spacing_m:
        return [length / 2.0]
    first = min(photo_spacing_m / 2.0, length / 2.0)
    last = max(first, length - photo_spacing_m / 2.0)
    distances = []
    d = first
    while d <= last + 1e-6:
        distances.append(d)
        d += photo_spacing_m
    return distances


def _add_line_waypoints(waypoints, line, photo_spacing_m, grid_id, row):
    """Append a flight line's waypoints: its start, its photos and its end."""
    length = line.length()

    def add(distance, photo):
        point = QgsPointXY(line.interpolate(distance).asPoint())
        _append_if_distinct(waypoints, point, photo=photo, grid=grid_id, row=row, kind="PHOTO" if photo else "NAV")

    add(0, photo=False)
    for distance in _photo_distances(length, photo_spacing_m):
        add(min(length, distance), photo=True)
    add(length, photo=False)


def generate_grid(polygon_metric: QgsGeometry, line_spacing_m: float, photo_spacing_m: float,
                  azimuth_deg: float, grid_id: int = 1, margin_m: float = 0.0, look_ahead_m: float = 0.0,
                  end_early_m: float = 0.0):
    """Parallel flight lines clipped to the polygon, flown back and forth. Returns (segments, waypoints).

    azimuth_deg is clockwise from North.
    margin_m extends the flown area past the polygon's outer edge.
    look_ahead_m is how far in front of the drone the photos land (tilted camera): each
    line starts that much further back along its own direction, and stops end_early_m
    sooner (at most look_ahead_m), so the photos cover the area.
    None of these ever takes a line into a hole of the polygon, which may be a no-fly area.
    """
    if polygon_metric is None or polygon_metric.isEmpty():
        raise ValueError("Empty polygon.")
    if line_spacing_m <= 0 or photo_spacing_m <= 0:
        raise ValueError("Spacings must be greater than zero.")

    holes = None
    if margin_m > 0 or look_ahead_m > 0:
        holes = _holes(polygon_metric)
    if margin_m > 0:
        polygon_metric = polygon_metric.buffer(margin_m, 16)
        if holes is not None:
            polygon_metric = polygon_metric.difference(holes)

    center = QgsPointXY(polygon_metric.centroid().asPoint())
    bb = polygon_metric.boundingBox()
    corners = [
        QgsPointXY(bb.xMinimum(), bb.yMinimum()),
        QgsPointXY(bb.xMinimum(), bb.yMaximum()),
        QgsPointXY(bb.xMaximum(), bb.yMinimum()),
        QgsPointXY(bb.xMaximum(), bb.yMaximum()),
    ]

    a = math.radians(azimuth_deg % 360.0)
    # Direction vector: azimuth clockwise from North.
    dx, dy = math.sin(a), math.cos(a)
    # Direction across the lines, to the right of the flight direction.
    nx, ny = math.cos(a), -math.sin(a)

    # Rows lie at distances t from the centre, across the lines, far enough out to cover every corner.
    projections = [_dot(c.x() - center.x(), c.y() - center.y(), nx, ny) for c in corners]
    min_n, max_n = min(projections), max(projections)
    diag = math.hypot(bb.width(), bb.height())
    half_len = max(100.0, diag * 1.5 + line_spacing_m * 2.0)

    start_t = math.floor(min_n / line_spacing_m) * line_spacing_m
    end_t = math.ceil(max_n / line_spacing_m) * line_spacing_m

    def position(part):
        """How far along the row a piece lies."""
        mx = sum(p.x() for p in part) / len(part)
        my = sum(p.y() for p in part) / len(part)
        return _dot(mx - center.x(), my - center.y(), dx, dy)

    segments = []
    waypoints = []
    row = 0
    t = start_t
    eps = line_spacing_m * 0.001
    while t <= end_t + eps:
        cx = center.x() + nx * t
        cy = center.y() + ny * t
        p1 = QgsPointXY(cx - dx * half_len, cy - dy * half_len)
        p2 = QgsPointXY(cx + dx * half_len, cy + dy * half_len)
        parts = _line_parts(polygon_metric.intersection(QgsGeometry.fromPolylineXY([p1, p2])))
        backwards = row % 2 == 1  # every other row is flown the opposite way
        if parts and look_ahead_m > 0:
            way = -1.0 if backwards else 1.0
            parts = _look_ahead_parts(parts, dx * way, dy * way, look_ahead_m, min(end_early_m, look_ahead_m), holes)
            if backwards:  # like the other pieces, drawn along (dx, dy) until they are flown below
                parts = [list(reversed(part)) for part in parts]
        for part in sorted(parts, key=position, reverse=backwards):
            line = QgsGeometry.fromPolylineXY(list(reversed(part)) if backwards else part)
            if line.length() < MIN_LINE_M:
                continue
            segments.append({"geometry": line, "grid": grid_id, "row": row})
            _add_line_waypoints(waypoints, line, photo_spacing_m, grid_id, row)
        if parts:
            row += 1
        t += line_spacing_m

    if not segments:
        raise ValueError("No flight line intersected the polygon.")
    return segments, waypoints


def path_seconds(waypoints, speed_ms):
    """Flying time along the route. A waypoint's own "speed" applies to the leg that leaves it."""
    if not any("speed" in wp for wp in waypoints):
        return path_distance_m(waypoints) / max(0.1, speed_ms)
    return sum(
        path_distance_m([a, b]) / max(0.1, a.get("speed", speed_ms)) for a, b in zip(waypoints, waypoints[1:])
    )


def path_distance_m(waypoints):
    """Length of the route on the map, ignoring height changes."""
    total = 0.0
    for i in range(1, len(waypoints)):
        p0, p1 = waypoints[i - 1]["point"], waypoints[i]["point"]
        total += math.hypot(p1.x() - p0.x(), p1.y() - p0.y())
    return total
