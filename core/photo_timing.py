"""Check that photos are not planned closer together than the camera can take them.

The drone flies through waypoints without stopping (DJI Fly's default hover time
is 0 s), so the time between two photos is the flying time between their
waypoints plus any hover added at the first one. If that is shorter than the
camera's minimum interval, photos fire late and land in the wrong places.
"""

import math

from .flight import path_distance_m

MAX_HOVER_S = 30  # DJI Fly allows 0-30 s per waypoint
MIN_SPEED_MS = 0.5
SPEED_STEP_MS = 0.1


def photo_interval_s(spacing_m, speed_ms, hover_s=0):
    """Time between two photos `spacing_m` apart, flown at `speed_ms`, hovering `hover_s` at each."""
    return spacing_m / max(0.1, speed_ms) + max(0, hover_s)


def suggested_speed_ms(spacing_m, min_interval_s, hover_s=0):
    """Fastest speed (rounded down to 0.1 m/s) that leaves the camera enough time, or None if none does."""
    flying_time = min_interval_s - max(0, hover_s)
    if flying_time <= 0:
        return None
    speed = math.floor(spacing_m / flying_time / SPEED_STEP_MS + 1e-9) * SPEED_STEP_MS
    return round(speed, 1) if speed >= MIN_SPEED_MS else None


def suggested_hover_s(spacing_m, speed_ms, min_interval_s):
    """Whole seconds of hover per photo that leave the camera enough time, or None if over the limit."""
    missing = min_interval_s - spacing_m / max(0.1, speed_ms)
    hover = max(0, math.ceil(missing - 1e-9))
    return hover if hover <= MAX_HOVER_S else None


def check_spacing(spacing_m, speed_ms, hover_s, min_interval_s):
    """Check planned photo spacing before a mission is generated."""
    interval = photo_interval_s(spacing_m, speed_ms, hover_s)
    return {
        "interval_s": interval,
        "min_interval_s": min_interval_s,
        "ok": interval >= min_interval_s - 1e-9,
        "suggested_speed_ms": suggested_speed_ms(spacing_m, min_interval_s, hover_s),
        "suggested_hover_s": suggested_hover_s(spacing_m, speed_ms, min_interval_s),
    }


def mission_photo_intervals(waypoints, speed_ms, hover_s=0):
    """Seconds between each pair of consecutive photos along the generated route."""
    photo_idx = [i for i, wp in enumerate(waypoints) if wp.get("photo")]
    intervals = []
    for a, b in zip(photo_idx, photo_idx[1:]):
        distance = path_distance_m(waypoints[a:b + 1])
        intervals.append(photo_interval_s(distance, speed_ms, hover_s))
    return intervals


def check_mission(waypoints, speed_ms, hover_s, min_interval_s):
    """Count photo pairs in a generated mission that are closer in time than the camera allows."""
    intervals = mission_photo_intervals(waypoints, speed_ms, hover_s)
    too_short = [t for t in intervals if t < min_interval_s - 1e-9]
    return {
        "pairs": len(intervals),
        "too_short": len(too_short),
        "shortest_s": min(intervals) if intervals else None,
        "min_interval_s": min_interval_s,
        "ok": not too_short,
    }
