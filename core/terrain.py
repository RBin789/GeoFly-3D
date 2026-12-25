"""Waypoint heights: the same height above the ground everywhere, or a constant height above Home."""

from qgis.core import Qgis, QgsCoordinateTransform, QgsPointXY, QgsProject


def sample_raster(raster_layer, point, point_crs):
    """Elevation at a point, from the raster's first band."""
    if raster_layer is None or not raster_layer.isValid():
        raise ValueError("Invalid elevation raster.")
    pt = QgsPointXY(point)
    if point_crs != raster_layer.crs():
        pt = QgsCoordinateTransform(point_crs, raster_layer.crs(), QgsProject.instance()).transform(pt)
    result = raster_layer.dataProvider().identify(pt, Qgis.RasterIdentifyFormat.Value)
    if not result.isValid():
        raise ValueError("Could not read the raster elevation at this point.")
    values = result.results()
    if not values:
        raise ValueError("Raster has no value at the queried point.")
    value = values.get(1)
    if value is None:
        value = next(iter(values.values()), None)
    if value is None:
        raise ValueError("Raster has no valid value at the queried point.")
    try:
        value = float(value)
    except Exception as exc:
        raise ValueError("Invalid elevation value in the raster.") from exc
    return value


def apply_terrain(waypoints, raster_layer, metric_crs, home_point_metric, target_agl_m, tolerance_m=1.0):
    """Set heights that keep target_agl_m above the raster. Returns the ground height at Home.

    execute_h counts from Home, as in the KMZ, so it follows the ground's rise or fall from there.
    """
    home_ground = sample_raster(raster_layer, home_point_metric, metric_crs)
    for wp in waypoints:
        ground = sample_raster(raster_layer, wp["point"], metric_crs)
        execute_h = float(target_agl_m) + (ground - home_ground)
        agl_check = (home_ground + execute_h) - ground
        if execute_h < 2.0:
            raise ValueError(f"DJI relative height below 2 m at waypoint: {execute_h:.2f} m")
        if abs(agl_check - target_agl_m) > tolerance_m:
            raise ValueError(
                f"AGL validation failed: target={target_agl_m:.2f} m, computed={agl_check:.2f} m"
            )
        wp["ground_msl"] = ground
        wp["execute_h"] = execute_h
        wp["agl_check"] = agl_check
    return home_ground


def apply_constant_height(waypoints, target_agl_m):
    """Fly at one height above Home, whatever the ground does."""
    for wp in waypoints:
        wp["ground_msl"] = None
        wp["execute_h"] = float(target_agl_m)
        wp["agl_check"] = float(target_agl_m)
