"""Whole-flight time estimate and splitting a mission into battery-sized flights.

A flight is: take off, climb to the first waypoint's height, fly to the first
waypoint, fly the route (with any hover at photos and a short slow-down at
each turn), return home, descend and land. Every flight in a split mission
repeats the take-off and return, because each one starts and ends at Home.

The defaults were set from one short DJI Lito X1 test flight (20 m, 2 m/s,
27 waypoints, about 3 min in total) and are deliberately cautious. They are
estimates, not measurements of each phase.
"""

import math

from .dji_exporter import MAX_WAYPOINTS_PER_KMZ
from .flight import path_seconds

TAKEOFF_S = 20.0         # motors on, lift off, mission start
CLIMB_MS = 3.0           # vertical speed up to the first waypoint
DESCENT_MS = 2.0         # vertical speed down after returning home
LANDING_S = 20.0         # final slow descent and motors off
RETURN_MS = 8.0          # horizontal speed flying back to Home
TURN_S = 1.0             # extra time per sharp turn
DEFAULT_RESERVE_PCT = 20
TURN_ANGLE_DEG = 45.0    # a heading change above this is a sharp turn
MIN_LEG_M = 0.5          # shorter legs have no meaningful heading


def _xy(wp):
    p = wp["point"]
    return p.x(), p.y()


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def count_turns(waypoints):
    """Number of heading changes sharper than TURN_ANGLE_DEG along the route (very short legs ignored)."""
    headings = []
    for a, b in zip(waypoints, waypoints[1:]):
        (ax, ay), (bx, by) = _xy(a), _xy(b)
        if math.hypot(bx - ax, by - ay) >= MIN_LEG_M:
            headings.append(math.degrees(math.atan2(bx - ax, by - ay)))
    turns = 0
    for h0, h1 in zip(headings, headings[1:]):
        change = abs(h1 - h0) % 360.0
        if min(change, 360.0 - change) > TURN_ANGLE_DEG:
            turns += 1
    return turns


def _height_delay(a, b, speed_ms):
    """Extra seconds on a leg because its height change takes longer than its distance."""
    rise = float(b.get("execute_h", 0.0)) - float(a.get("execute_h", 0.0))
    vertical = rise / CLIMB_MS if rise > 0 else -rise / DESCENT_MS
    return max(0.0, vertical - _dist(_xy(a), _xy(b)) / max(0.1, speed_ms))


def route_seconds(waypoints, speed_ms, hover_s=0):
    """Time to fly the waypoints themselves, from the first to the last.

    A leg that climbs or descends steeply takes as long as its height change does.
    """
    photos = sum(1 for wp in waypoints if wp.get("photo"))
    return (
        path_seconds(waypoints, speed_ms)
        + sum(_height_delay(a, b, a.get("speed", speed_ms)) for a, b in zip(waypoints, waypoints[1:]))
        + photos * max(0, hover_s)
        + count_turns(waypoints) * TURN_S
    )


def flight_seconds(waypoints, home_xy, speed_ms, hover_s=0):
    """Whole flight: take-off, climb, fly to start, route, return, descend, land.

    home_xy is the Home point (x, y) in the same metric CRS as the waypoints.
    Heights are the waypoints' execute_h (relative to Home).
    """
    if not waypoints:
        return 0.0
    first, last = waypoints[0], waypoints[-1]
    climb = max(0.0, float(first.get("execute_h", 0.0))) / CLIMB_MS
    descent = max(0.0, float(last.get("execute_h", 0.0))) / DESCENT_MS
    to_start = _dist(home_xy, _xy(first)) / max(0.1, speed_ms)
    back_home = _dist(_xy(last), home_xy) / RETURN_MS
    return (
        TAKEOFF_S + climb + to_start
        + route_seconds(waypoints, speed_ms, hover_s)
        + back_home + descent + LANDING_S
    )


def usable_seconds(battery_min, reserve_pct=DEFAULT_RESERVE_PCT):
    """Flight time to plan with: battery time less the reserve kept for safety."""
    return battery_min * 60.0 * (1.0 - reserve_pct / 100.0)


def line_ranges(waypoints):
    """(start, end) index pairs, inclusive, for each flight line (same grid and row)."""
    ranges = []
    start = 0
    for i in range(1, len(waypoints) + 1):
        if i == len(waypoints) or _line_key(waypoints[i]) != _line_key(waypoints[start]):
            ranges.append((start, i - 1))
            start = i
    return ranges


def _line_key(wp):
    """Waypoints with the same key are on the same flight line."""
    return wp.get("grid"), wp.get("row")


def plan_flights(waypoints, home_xy, speed_ms, hover_s, usable_s):
    """Split a mission into as few flights as possible, breaking only between flight lines.

    Each flight must fit in usable_s seconds (including its own take-off and return)
    and in one KMZ file. A single line that cannot fit on its own is cut inside the
    line as a last resort, and its flights are marked "cut_line".
    Returns a list of dicts: start, end (inclusive indexes), seconds, waypoints, fits, cut_line.
    """
    if not waypoints:
        return []

    def seconds(a, b):
        return flight_seconds(waypoints[a:b + 1], home_xy, speed_ms, hover_s)

    def fits(a, b):
        return b - a + 1 <= MAX_WAYPOINTS_PER_KMZ and seconds(a, b) <= usable_s

    flights = []
    current = None  # [start, end, cut] of the flight being built; later lines may still join it
    for line_start, line_end in line_ranges(waypoints):
        if current is not None and fits(current[0], line_end):
            current[1] = line_end
            continue
        if current is not None:
            flights.append(_flight(current, seconds, fits))
            current = None
        if fits(line_start, line_end):
            current = [line_start, line_end, False]
            continue
        # This line alone is too long: cut it into the largest pieces that fit.
        # The last piece stays open so the next lines can join it.
        a = line_start
        while True:
            b = a
            while b + 1 <= line_end and fits(a, b + 1):
                b += 1
            if b == line_end:
                current = [a, b, True]
                break
            flights.append(_flight([a, b, True], seconds, fits))
            a = b + 1
    if current is not None:
        flights.append(_flight(current, seconds, fits))
    return flights


def _flight(span, seconds, fits):
    a, b, cut = span
    return {
        "start": a,
        "end": b,
        "waypoints": b - a + 1,
        "seconds": seconds(a, b),
        "fits": fits(a, b),
        "cut_line": cut,
    }
