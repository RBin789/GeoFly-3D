"""Several passes over the same area, flown one after another as one mission.

A pass is a dict of the settings that may differ between passes: altitude, front and
side overlap, angle (flight direction), gimbal and cross (whether to add a second grid
at 90 degrees). Everything else is shared by the whole mission.

A pass can also be an orbit around a building: see core/orbits.py.
"""

from .cameras import DEFAULT_ASPECT, spacing_for_camera
from .flight import generate_grid
from .mission import merge_waypoints
from .orbits import is_orbit, plan_orbits

PASS_KEYS = ("altitude", "front", "side", "angle", "gimbal", "cross")


def pass_label(number, settings):
    """One line describing a pass, for the panel's list."""
    if is_orbit(settings):
        return f'{number}. Orbit {settings["height"]:g} m, camera {settings["gimbal"]}°, radius {settings["radius"]:g} m'
    text = f'{number}. {settings["altitude"]:g} m, camera {settings["gimbal"]}°, direction {settings["angle"]:g}°'
    return text + (", cross-grid" if settings["cross"] else "")


def pass_spacing(settings, profile, aspect=DEFAULT_ASPECT):
    return spacing_for_camera(
        settings["altitude"], settings["front"], settings["side"], profile, aspect, settings["gimbal"]
    )


def plan_passes(polygon_metric, passes, profile, aspect=DEFAULT_ASPECT, past_edges=False, building=None, home=None):
    """Plan every pass and join them in order. Returns (segments, waypoints).

    Each waypoint and segment records its pass number (from 1), and each waypoint its
    gimbal pitch. Grids are numbered through the whole mission, so that no two passes
    ever look like the same flight line. Heights are not set here.

    Orbits circle the point building, start nearest home, and are flown after all the grids.
    """
    if not passes:
        raise ValueError("Add at least one pass.")
    orbits = any(is_orbit(p) for p in passes)
    if orbits and (building is None or home is None):
        raise ValueError("Choose the building to orbit, and set Home.")
    if polygon_metric is None and not all(is_orbit(p) for p in passes):
        raise ValueError("Select and load a polygon first.")
    segments, waypoints = [], []
    grid_id = 0
    for number, settings in enumerate(passes, start=1):
        if is_orbit(settings):
            continue
        calc = pass_spacing(settings, profile, aspect)
        margins = {}
        if past_edges:
            margins = {key: calc[key] for key in ("margin_m", "look_ahead_m", "end_early_m")}
        angles = [settings["angle"]]
        if settings["cross"]:
            angles.append((settings["angle"] + 90.0) % 360.0)
        for angle in angles:
            grid_id += 1
            new_segments, new_waypoints = generate_grid(
                polygon_metric, calc["line_spacing_m"], calc["photo_spacing_m"], angle, grid_id, **margins
            )
            for item in new_segments:
                item["pass"] = number
            for item in new_waypoints:
                item["pass"] = number
                item["gimbal"] = settings["gimbal"]
            segments.extend(new_segments)
            waypoints = merge_waypoints(waypoints, new_waypoints)
    if orbits:
        new_segments, new_waypoints = plan_orbits(passes, building, home, grid_id + 1, after_grids=bool(waypoints))
        segments.extend(new_segments)
        waypoints = waypoints + new_waypoints
    return segments, waypoints
