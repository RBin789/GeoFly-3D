"""Camera/drone profiles used by GeoFly QGIS planning calculations.

The geometry calculations use the physical sensor size and actual focal length.
Image resolution changes the estimated GSD, but not the camera footprint for a
fixed sensor/lens combination.

Profiles describe the native 4:3 sensor. A 16:9 photo crops the short side of
the sensor, which shortens the footprint along the flight line.

min_photo_interval_s is the shortest time the camera needs between two photos.
48 MP on the DJI Lito X1 was measured at about 5 s in a test flight; the other
values are cautious estimates (about 2 s for 12 MP, 5 s for 48/50 MP).
"""

ASPECT_RATIOS = {
    "4:3": None,  # native sensor shape: use the profile values as they are
    "16:9": 9.0 / 16.0,
}
DEFAULT_ASPECT = "4:3"

CAMERA_PROFILES = {
    "mini5pro_12": {
        "drone": "DJI Mini 5 Pro",
        "mode": "12 MP",
        "sensor_w_mm": 13.2,
        "sensor_h_mm": 9.9,
        "focal_mm": 9.15,
        "image_w_px": 4096,
        "image_h_px": 3072,
        "min_photo_interval_s": 2.0,
        "export_family": "djifly_native",
        "dji_profile": "mini5pro",
        "note": "1-inch CMOS, 12 MP mode, FOV 84° — native DJI Fly KMZ format confirmed",
    },
    "mini5pro_50": {
        "drone": "DJI Mini 5 Pro",
        "mode": "50 MP",
        "sensor_w_mm": 13.2,
        "sensor_h_mm": 9.9,
        "focal_mm": 9.15,
        "image_w_px": 8192,
        "image_h_px": 6144,
        "min_photo_interval_s": 5.0,
        "export_family": "djifly_native",
        "dji_profile": "mini5pro",
        "note": "1-inch CMOS, 50 MP mode, FOV 84° — native DJI Fly KMZ format confirmed",
    },
    "litox1_12": {
        "drone": "DJI Lito X1",
        "mode": "12 MP",
        "sensor_w_mm": 9.6,
        "sensor_h_mm": 7.2,
        "focal_mm": 6.72,
        "image_w_px": 4032,
        "image_h_px": 3024,
        "min_photo_interval_s": 2.0,
        "export_family": "djifly_native",
        "dji_profile": "litox1",
        "note": "1/1.3\" CMOS, 12 MP mode, 24 mm equivalent — native DJI Fly KMZ format confirmed",
    },
    "litox1_48": {
        "drone": "DJI Lito X1",
        "mode": "48 MP",
        "sensor_w_mm": 9.6,
        "sensor_h_mm": 7.2,
        "focal_mm": 6.72,
        "image_w_px": 8064,
        "image_h_px": 6048,
        "min_photo_interval_s": 5.0,
        "export_family": "djifly_native",
        "dji_profile": "litox1",
        "note": "1/1.3\" CMOS, 48 MP mode, 24 mm equivalent — native DJI Fly KMZ format confirmed",
    },
    "lito1_12": {
        "drone": "DJI Lito 1",
        "mode": "12 MP",
        "sensor_w_mm": 6.4,
        "sensor_h_mm": 4.8,
        "focal_mm": 4.84,
        "image_w_px": 4000,
        "image_h_px": 3000,
        "min_photo_interval_s": 2.0,
        "export_family": "djifly_native",
        "dji_profile": "lito1",
        "note": "1/2\" CMOS, 12 MP mode, 26.2 mm equivalent — native DJI Fly KMZ format confirmed",
    },
    "lito1_48": {
        "drone": "DJI Lito 1",
        "mode": "48 MP",
        "sensor_w_mm": 6.4,
        "sensor_h_mm": 4.8,
        "focal_mm": 4.84,
        "image_w_px": 8000,
        "image_h_px": 6000,
        "min_photo_interval_s": 5.0,
        "export_family": "djifly_native",
        "dji_profile": "lito1",
        "note": "1/2\" CMOS, 48 MP mode, 26.2 mm equivalent — native DJI Fly KMZ format confirmed",
    },
    "mini4pro_12": {
        "drone": "DJI Mini 4 Pro",
        "mode": "12 MP",
        "sensor_w_mm": 9.6,
        "sensor_h_mm": 7.2,
        "focal_mm": 6.72,
        "image_w_px": 4032,
        "image_h_px": 3024,
        "min_photo_interval_s": 2.0,
        "export_family": "mini4pro_djifly",
        "dji_profile": "mini4pro",
        "note": "1/1.3\" CMOS, 12 MP mode — DJI Fly export field-validated",
    },
    "mini4pro_48": {
        "drone": "DJI Mini 4 Pro",
        "mode": "48 MP",
        "sensor_w_mm": 9.6,
        "sensor_h_mm": 7.2,
        "focal_mm": 6.72,
        "image_w_px": 8064,
        "image_h_px": 6048,
        "min_photo_interval_s": 5.0,
        "export_family": "mini4pro_djifly",
        "dji_profile": "mini4pro",
        "note": "1/1.3\" CMOS, 48 MP mode — DJI Fly export field-validated",
    },
    "mini3pro_12": {
        "drone": "DJI Mini 3 Pro",
        "mode": "12 MP",
        "sensor_w_mm": 9.6,
        "sensor_h_mm": 7.2,
        "focal_mm": 6.72,
        "image_w_px": 4032,
        "image_h_px": 3024,
        "min_photo_interval_s": 2.0,
        "export_family": "djifly_native",
        "dji_profile": "mini3pro",
        "note": "1/1.3\" CMOS, 12 MP mode — native DJI Fly KMZ format confirmed",
    },
    "mini3pro_48": {
        "drone": "DJI Mini 3 Pro",
        "mode": "48 MP",
        "sensor_w_mm": 9.6,
        "sensor_h_mm": 7.2,
        "focal_mm": 6.72,
        "image_w_px": 8064,
        "image_h_px": 6048,
        "min_photo_interval_s": 5.0,
        "export_family": "djifly_native",
        "dji_profile": "mini3pro",
        "note": "1/1.3\" CMOS, 48 MP mode — native DJI Fly KMZ format confirmed",
    },
}

DRONE_MODES = {
    "DJI Mini 5 Pro": ["mini5pro_12", "mini5pro_50"],
    "DJI Mini 4 Pro": ["mini4pro_12", "mini4pro_48"],
    "DJI Mini 3 Pro": ["mini3pro_12", "mini3pro_48"],
    "DJI Lito X1": ["litox1_12", "litox1_48"],
    "DJI Lito 1": ["lito1_12", "lito1_48"],
}

# Flight time of one battery, in minutes, used as the panel's default.
# Lito X1: 36 min (as given for the user's drone). Mini 4 Pro / Mini 3 Pro: 34 min with the
# standard battery. Mini 5 Pro and Lito 1 are not verified, so they use a cautious 30 min.
# The panel lets you change it; check your drone's specification.
BATTERY_MINUTES = {
    "DJI Mini 5 Pro": 30,
    "DJI Mini 4 Pro": 34,
    "DJI Mini 3 Pro": 34,
    "DJI Lito X1": 36,
    "DJI Lito 1": 30,
}


def profile_label(profile):
    return f'{profile["mode"]}'


def image_size_px(profile, aspect=DEFAULT_ASPECT):
    """Return (width, height) in pixels of a photo in the given aspect ratio."""
    ratio = _aspect_ratio(aspect)
    width = int(profile["image_w_px"])
    if ratio is None:
        return width, int(profile["image_h_px"])
    return width, int(round(width * ratio))


def _aspect_ratio(aspect):
    if aspect not in ASPECT_RATIOS:
        raise ValueError(f"Unknown photo format: {aspect}")
    return ASPECT_RATIOS[aspect]


def spacing_for_camera(altitude_agl_m, front_overlap_pct, side_overlap_pct, profile, aspect=DEFAULT_ASPECT):
    ratio = _aspect_ratio(aspect)
    focal_mm = float(profile["focal_mm"])
    sensor_w_mm = float(profile["sensor_w_mm"])
    sensor_h_mm = float(profile["sensor_h_mm"])
    image_w_px, image_h_px = image_size_px(profile, aspect)
    if ratio is not None:
        # The long side of the sensor is kept; the short side is cropped.
        sensor_h_mm = sensor_w_mm * ratio

    if focal_mm <= 0 or sensor_w_mm <= 0 or sensor_h_mm <= 0:
        raise ValueError("Invalid physical camera parameters.")
    if image_w_px <= 0 or image_h_px <= 0:
        raise ValueError("Invalid camera resolution.")

    footprint_cross = altitude_agl_m * sensor_w_mm / focal_mm
    footprint_along = altitude_agl_m * sensor_h_mm / focal_mm
    line_spacing = footprint_cross * (1.0 - side_overlap_pct / 100.0)
    photo_spacing = footprint_along * (1.0 - front_overlap_pct / 100.0)

    gsd_x_cm = footprint_cross / image_w_px * 100.0
    gsd_y_cm = footprint_along / image_h_px * 100.0
    gsd_cm = (gsd_x_cm + gsd_y_cm) / 2.0

    return {
        "line_spacing_m": max(1.0, line_spacing),
        "photo_spacing_m": max(1.0, photo_spacing),
        "footprint_cross_m": footprint_cross,
        "footprint_along_m": footprint_along,
        "gsd_cm_px": gsd_cm,
        "gsd_x_cm_px": gsd_x_cm,
        "gsd_y_cm_px": gsd_y_cm,
        "image_w_px": image_w_px,
        "image_h_px": image_h_px,
    }
