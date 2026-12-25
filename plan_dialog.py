"""The question asked by "Plan for 3D": what to model, and in how much detail."""

from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
)

from .core.auto_plan import AREA, AREA_AND_BUILDING, BUILDING, DEFAULT_DETAIL_CM

TARGETS = (
    (AREA, "The whole area"),
    (AREA_AND_BUILDING, "The area and one building in it"),
    (BUILDING, "One building (the polygon is its outline)"),
)


class PlanDialog(QDialog):
    def __init__(self, parent, altitude_text, measured_height, building_height=None, no_orbits=""):
        """altitude_text(detail, height or None) describes the flight; measured_height(target)
        returns a height read from the DSM, or None. no_orbits says why buildings are unavailable."""
        super().__init__(parent)
        self.setWindowTitle("GeoFly — Plan for 3D")
        self._altitude_text = altitude_text
        self._measured_height = measured_height
        self._known_height = building_height
        form = QFormLayout(self)

        self.target = QComboBox()
        for key, text in TARGETS:
            if key == AREA or not no_orbits:
                self.target.addItem(text, key)
        self.target.setToolTip("What the 3D model should show. Choosing a building adds orbits around it.")
        self.detail = QDoubleSpinBox()
        self.detail.setDecimals(1)
        self.detail.setSingleStep(0.1)
        self.detail.setRange(0.3, 10)
        self.detail.setSuffix(" cm/px")
        self.detail.setToolTip("Size on the ground of one photo pixel, looking straight down. Smaller is sharper, but flies lower and longer.")
        self.lbl_height = QLabel("Building height:")
        self.height = QDoubleSpinBox()
        self.height.setDecimals(1)
        self.height.setRange(2, 200)
        self.height.setValue(building_height or 8.0)
        self.height.setSuffix(" m")
        self.height.setToolTip("From the ground up to the top of the roof.")
        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setMinimumWidth(320)
        self.lbl_info.setToolTip("The altitude that gives this detail, and where the building's height comes from.")
        form.addRow("Model:", self.target)
        form.addRow("Detail:", self.detail)
        self.lbl_height.setToolTip(self.height.toolTip())
        for field in (self.target, self.detail):
            form.labelForField(field).setToolTip(field.toolTip())
        form.addRow(self.lbl_height, self.height)
        form.addRow(self.lbl_info)
        if no_orbits:
            note = QLabel(no_orbits)
            note.setWordWrap(True)
            note.setToolTip("Why only the whole area can be chosen with this drone.")
            form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        plan = buttons.button(QDialogButtonBox.StandardButton.Ok)
        plan.setText("Plan")
        plan.setToolTip("Replace the passes in the list with ones worked out for this model.")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setToolTip("Close without changing anything.")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        self.target.currentIndexChanged.connect(self._target_changed)
        self.detail.valueChanged.connect(self._update_info)
        self.height.valueChanged.connect(self._update_info)
        self._target_changed()

    def _target_changed(self, *_):
        """Offer the usual detail for the new target, and ask for a height only when there is a building."""
        target = self.target.currentData()
        self.detail.setValue(DEFAULT_DETAIL_CM[target])
        building = target != AREA
        self.lbl_height.setVisible(building)
        self.height.setVisible(building)
        self._measured = self._measured_height(target) if building else None
        if building:
            self.height.setValue(self._measured or self._known_height or 8.0)
        self._update_info()

    def _update_info(self, *_):
        """Say what the choices lead to."""
        target, detail, height = self.values()
        text = self._altitude_text(detail, height)
        if target != AREA:
            if self._measured is None:
                text += "\nEnter the building's height up to the top of its roof."
            else:
                text += f"\nThe DSM gives a height of {self._measured:.1f} m. Check it: a tree over the roof makes it too high."
        self.lbl_info.setText(text + "\nThis replaces the passes in the list.")

    def values(self):
        """(target, detail in cm/px, building height or None)"""
        target = self.target.currentData()
        return target, self.detail.value(), None if target == AREA else self.height.value()
