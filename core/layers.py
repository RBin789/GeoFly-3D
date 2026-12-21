"""Build the temporary QGIS layers that show a planned mission."""

from qgis.PyQt.QtCore import QVariant
from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsVectorLayer

LINES_LAYER_NAME = "GeoFly - Flight lines"
WAYPOINTS_LAYER_NAME = "GeoFly - Waypoints"
HOME_LAYER_NAME = "GeoFly - Home"


def build_lines_layer(segments, to_project, project_crs):
    lines = QgsVectorLayer(f"LineString?crs={project_crs.authid()}", LINES_LAYER_NAME, "memory")
    lines.dataProvider().addAttributes([
        QgsField("grid", QVariant.Int), QgsField("row", QVariant.Int), QgsField("pass", QVariant.Int),
    ])
    lines.updateFields()
    feats = []
    for item in segments:
        g = QgsGeometry(item["geometry"])
        g.transform(to_project)
        f = QgsFeature(lines.fields())
        f.setGeometry(g)
        f["grid"] = item["grid"]
        f["row"] = item["row"]
        f["pass"] = item.get("pass", 1)
        feats.append(f)
    lines.dataProvider().addFeatures(feats)
    lines.updateExtents()
    return lines


def build_waypoints_layer(waypoints, to_project, project_crs):
    pts = QgsVectorLayer(f"Point?crs={project_crs.authid()}", WAYPOINTS_LAYER_NAME, "memory")
    pts.dataProvider().addAttributes([
        QgsField("id", QVariant.Int), QgsField("type", QVariant.String), QgsField("photo", QVariant.Int),
        QgsField("grid", QVariant.Int), QgsField("ground_msl", QVariant.Double),
        QgsField("execute_h", QVariant.Double), QgsField("agl_check", QVariant.Double),
        QgsField("clearance", QVariant.Double), QgsField("raised_m", QVariant.Double),
        QgsField("pass", QVariant.Int), QgsField("gimbal", QVariant.Int),
    ])
    pts.updateFields()
    feats = []
    for i, wp in enumerate(waypoints):
        p = to_project.transform(wp["point"])
        f = QgsFeature(pts.fields())
        f.setGeometry(QgsGeometry.fromPointXY(p))
        f["id"] = i
        f["type"] = wp.get("kind", "")
        f["photo"] = 1 if wp.get("photo") else 0
        f["grid"] = wp.get("grid", 1)
        if wp.get("ground_msl") is not None:
            f["ground_msl"] = float(wp["ground_msl"])
        f["execute_h"] = float(wp["execute_h"])
        f["agl_check"] = float(wp["agl_check"])
        f["pass"] = wp.get("pass", 1)
        if wp.get("gimbal") is not None:
            f["gimbal"] = int(wp["gimbal"])
        for name in ("clearance", "raised_m"):  # only set by the obstacle check
            if wp.get(name) is not None:
                f[name] = float(wp[name])
        feats.append(f)
    pts.dataProvider().addFeatures(feats)
    pts.updateExtents()
    return pts


def build_home_layer(home_metric, home_ground, to_project, project_crs):
    home = QgsVectorLayer(f"Point?crs={project_crs.authid()}", HOME_LAYER_NAME, "memory")
    home.dataProvider().addAttributes([QgsField("ground_msl", QVariant.Double)])
    home.updateFields()
    hp = to_project.transform(home_metric)
    hf = QgsFeature(home.fields())
    hf.setGeometry(QgsGeometry.fromPointXY(hp))
    if home_ground is not None:
        hf["ground_msl"] = float(home_ground)
    home.dataProvider().addFeature(hf)
    home.updateExtents()
    return home


def build_mission_layers(segments, waypoints, home_metric, home_ground, to_project, project_crs):
    """Return (lines, waypoints, home) memory layers, not yet added to any project."""
    return (
        build_lines_layer(segments, to_project, project_crs),
        build_waypoints_layer(waypoints, to_project, project_crs),
        build_home_layer(home_metric, home_ground, to_project, project_crs),
    )
