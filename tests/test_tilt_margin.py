"""Tilted-camera spacing and edge margins, checked with an independent pinhole camera."""

import math

import pytest
from qgis.core import QgsGeometry, QgsPointXY

from geofly_qgis.core.cameras import CAMERA_PROFILES, spacing_for_camera
from geofly_qgis.core.flight import generate_grid

X0, Y0 = 500000.0, 8000000.0
LITO = CAMERA_PROFILES["litox1_12"]


def in_frame(forward, right, gimbal, height, profile=LITO, aspect="4:3"):
    """Position (across, up) of a ground point in the photo, each -0.5..0.5 inside the frame."""
    tilt = math.radians(gimbal + 90)
    depth = forward * math.sin(tilt) + height * math.cos(tilt)
    if depth <= 0:
        return 9.0, 9.0
    up = (forward * math.cos(tilt) - height * math.sin(tilt)) / depth
    sensor_h = profile["sensor_w_mm"] * 9 / 16 if aspect == "16:9" else profile["sensor_h_mm"]
    f = profile["focal_mm"]
    return right / depth * f / profile["sensor_w_mm"], up * f / sensor_h


def forward_at(up, gimbal, height, profile=LITO):
    """Ground distance ahead of the drone seen at a height in the frame."""
    return height * math.tan(math.radians(gimbal + 90) + math.atan(up * profile["sensor_h_mm"] / profile["focal_mm"]))


@pytest.mark.parametrize("aspect", ["4:3", "16:9"])
def test_straight_down_is_unchanged(aspect):
    old = spacing_for_camera(80, 75, 70, LITO, aspect)
    assert spacing_for_camera(80, 75, 70, LITO, aspect, -90) == old
    assert old["look_ahead_m"] == 0.0
    assert old["photo_spacing_m"] == old["footprint_along_m"] * 0.25
    assert old["margin_m"] == pytest.approx(old["footprint_along_m"] / 2)


@pytest.mark.parametrize("gimbal", [-85, -75, -60, -45, -35, -30])
@pytest.mark.parametrize("overlap", [60, 80])
def test_consecutive_photos_share_the_front_overlap(gimbal, overlap):
    calc = spacing_for_camera(80, overlap, 70, LITO, gimbal_deg=gimbal)
    step = calc["photo_spacing_m"]
    # Share of the first photo's rows that the next one, a step further on, still sees.
    ups = [-0.5 + (i + 0.5) / 1000 for i in range(1000)]
    shared = sum(abs(in_frame(forward_at(u, gimbal, 80) - step, 0, gimbal, 80)[1]) <= 0.5 for u in ups) / 1000
    assert shared == pytest.approx(overlap / 100, abs=0.002)


@pytest.mark.parametrize("gimbal", [-75, -45])
def test_centre_of_tilted_photo(gimbal):
    calc = spacing_for_camera(80, 80, 70, LITO, gimbal_deg=gimbal)
    assert in_frame(calc["look_ahead_m"], 0, gimbal, 80) == pytest.approx((0, 0))
    assert abs(in_frame(calc["look_ahead_m"], calc["footprint_cross_m"] / 2, gimbal, 80)[0]) == pytest.approx(0.5)
    assert calc["line_spacing_m"] == spacing_for_camera(80, 80, 70, LITO)["line_spacing_m"]
    assert calc["gsd_cm_px"] > spacing_for_camera(80, 80, 70, LITO)["gsd_cm_px"]


def test_look_ahead_at_45_degrees_is_the_altitude():
    assert spacing_for_camera(30, 80, 70, LITO, gimbal_deg=-45)["look_ahead_m"] == pytest.approx(30)


@pytest.mark.parametrize("gimbal", [-29, 0, 60])
def test_near_horizon_falls_back_to_straight_down(gimbal):
    assert spacing_for_camera(80, 80, 70, LITO, gimbal_deg=gimbal) == spacing_for_camera(80, 80, 70, LITO)


# --- edge margin --------------------------------------------------------------------


def rect(w=200.0, h=200.0, hole=None):
    wkt = f"POLYGON(({X0} {Y0}, {X0 + w} {Y0}, {X0 + w} {Y0 + h}, {X0} {Y0 + h}, {X0} {Y0})"
    if hole:
        a, b, c, d = hole
        wkt += f",({X0 + a} {Y0 + b}, {X0 + c} {Y0 + b}, {X0 + c} {Y0 + d}, {X0 + a} {Y0 + d}, {X0 + a} {Y0 + b})"
    return QgsGeometry.fromWkt(wkt + ")")


def views(waypoints, px, py, gimbal, height):
    """How many photos see a ground point well, with the drone facing along its line.

    A tilted photo's upper half sees ground far past its centre, small and slanted. Those
    views pile up in the middle of a site but add little, so they are not counted.
    """
    top = 0.5 if gimbal == -90 else 0.0
    lines = {}
    for w in waypoints:
        lines.setdefault(w["row"], []).append(w["point"])
    count = 0
    for w in waypoints:
        if not w["photo"]:
            continue
        a, b = lines[w["row"]][0], lines[w["row"]][-1]
        length = math.hypot(b.x() - a.x(), b.y() - a.y())
        ux, uy = (b.x() - a.x()) / length, (b.y() - a.y()) / length
        ex, ey = X0 + px - w["point"].x(), Y0 + py - w["point"].y()
        x, y = in_frame(ex * ux + ey * uy, ex * uy - ey * ux, gimbal, height)
        count += abs(x) <= 0.5 and -0.5 <= y <= top
    return count


def plan(gimbal, margin, height=40.0, polygon=None, azimuth=0.0):
    calc = spacing_for_camera(height, 80, 70, LITO, gimbal_deg=gimbal)
    extra = {"margin_m": calc["margin_m"], "look_ahead_m": calc["look_ahead_m"],
             "end_early_m": calc["end_early_m"]} if margin else {}
    return generate_grid(polygon or rect(), calc["line_spacing_m"], calc["photo_spacing_m"], azimuth, **extra)[1]


@pytest.mark.parametrize("gimbal", [-90, -70, -45])
def test_margin_photographs_edges_like_the_middle(gimbal):
    edge_points = [(1, 100), (199, 100), (100, 1), (100, 199), (1, 1), (199, 1), (1, 199), (199, 199)]
    middle = views(plan(gimbal, True), 100, 100, gimbal, 40)
    with_margin = min(views(plan(gimbal, True), x, y, gimbal, 40) for x, y in edge_points)
    without = min(views(plan(gimbal, False), x, y, gimbal, 40) for x, y in edge_points)
    print(gimbal, "middle", middle, "worst edge with", with_margin, "without", without)  # shown with -s
    assert with_margin >= 0.6 * middle
    assert without < 0.5 * middle


def test_lines_start_back_along_their_own_direction():
    _, wps = generate_grid(rect(), 40, 10, 0.0, look_ahead_m=30, end_early_m=20)
    rows = {}
    for w in wps:
        rows.setdefault(w["row"], []).append(w["point"].y() - Y0)
    assert rows[0][0] == pytest.approx(-30) and rows[0][-1] == pytest.approx(180)  # northbound
    assert rows[1][0] == pytest.approx(230) and rows[1][-1] == pytest.approx(20)   # southbound


@pytest.mark.parametrize("azimuth", [0, 37])
@pytest.mark.parametrize("margin, ahead", [(15, 0), (0, 30), (15, 30), (15, 60)])
def test_holes_are_never_entered(azimuth, margin, ahead):
    hole = QgsGeometry.fromWkt(
        f"POLYGON(({X0 + 80} {Y0 + 80}, {X0 + 120} {Y0 + 80}, {X0 + 120} {Y0 + 120}, {X0 + 80} {Y0 + 120}, {X0 + 80} {Y0 + 80}))"
    )
    segments, wps = generate_grid(rect(hole=(80, 80, 120, 120)), 12, 8, azimuth, margin_m=margin, look_ahead_m=ahead,
                                  end_early_m=ahead / 2)
    inside = hole.buffer(-0.01, 4)
    assert not any(s["geometry"].intersects(inside) for s in segments)
    assert not any(inside.contains(w["point"]) for w in wps)
    # A row cut by the hole continues on its far side, always flown forwards.
    assert len(segments) > len({s["row"] for s in segments})
    a = math.radians(azimuth)
    for row in {w["row"] for w in wps}:
        along = [w["point"].x() * math.sin(a) + w["point"].y() * math.cos(a) for w in wps if w["row"] == row]
        assert along == sorted(along, reverse=row % 2 == 1)


def test_narrow_gap_is_flown_as_one_line():
    """With a look-ahead longer than a gap between areas, the pieces join instead of being flown twice."""
    moved = rect(50, 50)
    moved.translate(0, 60)
    both = QgsGeometry.collectGeometry([rect(50, 50), moved])
    segments, _ = generate_grid(both, 20, 5, 0.0, look_ahead_m=30, end_early_m=10)
    assert len(segments) == len({s["row"] for s in segments})
    assert segments[0]["geometry"].length() == pytest.approx(130)


def test_margin_reaches_the_expected_distance():
    segments, _ = generate_grid(rect(), 10, 10, 0.0, margin_m=15)
    area = QgsGeometry.unaryUnion([s["geometry"] for s in segments]).boundingBox()
    assert area.yMinimum() == pytest.approx(Y0 - 15, abs=0.5)
    assert area.yMaximum() == pytest.approx(Y0 + 215, abs=0.5)
    assert X0 - 15 <= area.xMinimum() <= X0 - 5


def test_multipart_polygon():
    moved = rect(50, 50)
    moved.translate(120, 0)
    both = QgsGeometry.collectGeometry([rect(50, 50), moved])
    _, wps = generate_grid(both, 10, 10, 90.0, margin_m=5, look_ahead_m=5)
    assert any(w["point"].x() < X0 + 50 for w in wps) and any(w["point"].x() > X0 + 120 for w in wps)
    assert isinstance(wps[0]["point"], QgsPointXY)
