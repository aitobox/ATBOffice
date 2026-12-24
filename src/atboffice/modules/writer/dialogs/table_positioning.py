# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Properties > Positioning: where a table with text around it sits (#939)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import clean_amp, safe_tr

#: What Word writes when Around is chosen for a table: beside its paragraph, 0.125 inch
#: from the text. A position of 0 counts as "not set", so it is one twip.
DEFAULT_POSITION = {
    "leftFromText": "180",
    "rightFromText": "180",
    "vertAnchor": "text",
    "tblpY": "1",
}

# "" is an absolute position; the rest are the keywords of tblpXSpec and tblpYSpec.
_PLACES_H = (
    ("绝对位置", ""),
    ("左对齐", "left"),
    ("居中", "center"),
    ("右对齐", "right"),
    ("内侧", "inside"),
    ("外侧", "outside"),
)
_PLACES_V = (
    ("绝对位置", ""),
    ("顶端", "top"),
    ("居中", "center"),
    ("底端", "bottom"),
    ("内侧", "inside"),
    ("外侧", "outside"),
)
_ANCHORS_H = (("栏", "text"), ("页边距", "margin"), ("页面", "page"))
_ANCHORS_V = (("段落", "text"), ("页边距", "margin"), ("页面", "page"))
_DISTANCES = (
    ("上(&T):", "topFromText"),
    ("下(&B):", "bottomFromText"),
    ("左(&L):", "leftFromText"),
    ("右(&R):", "rightFromText"),
)
_LIMIT_PT = 1584.0


def _points(position: dict[str, str], key: str) -> float:
    try:
        return float(position.get(key) or 0) / 20.0
    except ValueError:
        return 0.0


class TablePositioningDialog(QDialog):
    """Edits ``w:tblpPr`` and ``w:tblOverlap``; attributes left alone keep their text."""

    def __init__(
        self,
        parent: QWidget | None = None,
        position: dict[str, str] | None = None,
        overlap: str = "",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("QuireTablePositioningDialog")
        self.setModal(True)
        self._position = dict(position or DEFAULT_POSITION)
        self._overlap = overlap

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        self.grp_h, self.combo_place_h, self.spin_h, self.combo_anchor_h, self.lbl_rel_h = (
            self._axis("H", _PLACES_H, _ANCHORS_H, "tblpX", "horzAnchor", "text")
        )
        self.grp_v, self.combo_place_v, self.spin_v, self.combo_anchor_v, self.lbl_rel_v = (
            self._axis("V", _PLACES_V, _ANCHORS_V, "tblpY", "vertAnchor", "margin")
        )
        layout.addWidget(self.grp_h)
        layout.addWidget(self.grp_v)

        self.grp_dist = QGroupBox(self)
        grid = QGridLayout(self.grp_dist)
        self.dist_labels: list[QLabel] = []
        self.dist_spins: list[QDoubleSpinBox] = []
        for i, (_label, key) in enumerate(_DISTANCES):
            label, spin = QLabel(self.grp_dist), self._spin(self.grp_dist, 0.0)
            spin.setObjectName(f"TablePositioning_{key}")
            spin.setValue(_points(self._position, key))
            label.setBuddy(spin)
            grid.addWidget(label, i % 2, i // 2 * 2)
            grid.addWidget(spin, i % 2, i // 2 * 2 + 1)
            self.dist_labels.append(label)
            self.dist_spins.append(spin)
        layout.addWidget(self.grp_dist)

        self.grp_options = QGroupBox(self)
        box = QVBoxLayout(self.grp_options)
        self.chk_move = QCheckBox(self.grp_options)
        self.chk_overlap = QCheckBox(self.grp_options)
        self.chk_overlap.setChecked(overlap != "never")
        box.addWidget(self.chk_move)
        box.addWidget(self.chk_overlap)
        layout.addWidget(self.grp_options)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self.combo_place_h.currentIndexChanged.connect(self._sync)
        self.combo_place_v.currentIndexChanged.connect(self._sync)
        self.combo_anchor_v.currentIndexChanged.connect(self._sync)
        self.chk_move.toggled.connect(self._on_move_with_text)
        self._start = self._values()
        self._sync()
        self.retranslate_ui()

    @staticmethod
    def _spin(parent: QWidget, least: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(parent)
        spin.setRange(least, _LIMIT_PT)
        spin.setDecimals(2)
        spin.setSuffix(" pt")
        return spin

    def _axis(
        self,
        axis: str,
        places: tuple[tuple[str, str], ...],
        anchors: tuple[tuple[str, str], ...],
        offset_key: str,
        anchor_key: str,
        anchor_default: str,
    ) -> tuple[QGroupBox, QComboBox, QDoubleSpinBox, QComboBox, QLabel]:
        group = QGroupBox(self)
        grid = QGridLayout(group)
        place, anchor = QComboBox(group), QComboBox(group)
        place.setObjectName(f"TablePositioningPlace{axis}")
        anchor.setObjectName(f"TablePositioningAnchor{axis}")
        for label, value in places:
            place.addItem(clean_amp(safe_tr(label)), value)
        for label, value in anchors:
            anchor.addItem(clean_amp(safe_tr(label)), value)
        spin = self._spin(group, -_LIMIT_PT)
        spin.setValue(_points(self._position, offset_key))
        place.setCurrentIndex(max(0, place.findData(self._position.get(f"{offset_key}Spec", ""))))
        anchor.setCurrentIndex(
            max(0, anchor.findData(self._position.get(anchor_key) or anchor_default))
        )
        relative = QLabel(group)
        relative.setBuddy(anchor)
        for column, widget in enumerate((place, spin, relative, anchor)):
            grid.addWidget(widget, 0, column)
        return group, place, spin, anchor, relative

    def _sync(self) -> None:
        self.spin_h.setEnabled(not self.combo_place_h.currentData())
        self.spin_v.setEnabled(not self.combo_place_v.currentData())
        blocked = self.chk_move.blockSignals(True)
        self.chk_move.setChecked(self.combo_anchor_v.currentData() == "text")
        self.chk_move.blockSignals(blocked)

    def _on_move_with_text(self, on: bool) -> None:
        self.combo_anchor_v.setCurrentIndex(self.combo_anchor_v.findData("text" if on else "page"))

    def retranslate_ui(self) -> None:
        """Update all visible text strings for the active locale."""
        self.setWindowTitle(safe_tr("表格定位"))
        self.grp_h.setTitle(safe_tr("水平位置"))
        self.grp_v.setTitle(safe_tr("垂直位置"))
        for combo, choices in (
            (self.combo_place_h, _PLACES_H),
            (self.combo_place_v, _PLACES_V),
            (self.combo_anchor_h, _ANCHORS_H),
            (self.combo_anchor_v, _ANCHORS_V),
        ):
            for i, (label, _value) in enumerate(choices):
                combo.setItemText(i, clean_amp(safe_tr(label)))
        for relative in (self.lbl_rel_h, self.lbl_rel_v):
            relative.setText(safe_tr("相对于"))
        self.grp_dist.setTitle(safe_tr("距正文"))
        for widget, (label, _key) in zip(self.dist_labels, _DISTANCES, strict=True):
            widget.setText(safe_tr(label))
        self.grp_options.setTitle(safe_tr("选项"))
        self.chk_move.setText(safe_tr("对象随文字移动(&M)"))
        self.chk_overlap.setText(safe_tr("允许重叠(&w)"))
        for which, text in (
            (QDialogButtonBox.StandardButton.Ok, "确定"),
            (QDialogButtonBox.StandardButton.Cancel, "取消"),
        ):
            button = self.button_box.button(which)
            if button is not None:
                button.setText(safe_tr(text))

    def _values(self) -> dict[str, str]:
        """The attributes as the controls show them; "" where there is none."""

        def twips(spin: QDoubleSpinBox) -> str:
            return str(round(spin.value() * 20.0))

        out = {
            "horzAnchor": str(self.combo_anchor_h.currentData()),
            "vertAnchor": str(self.combo_anchor_v.currentData()),
            "tblpXSpec": str(self.combo_place_h.currentData()),
            "tblpYSpec": str(self.combo_place_v.currentData()),
            "tblpX": "" if self.combo_place_h.currentData() else twips(self.spin_h),
            "tblpY": "" if self.combo_place_v.currentData() else twips(self.spin_v),
        }
        for spin, (_label, key) in zip(self.dist_spins, _DISTANCES, strict=True):
            out[key] = twips(spin)
        return out

    def get_position(self) -> tuple[dict[str, str], str]:
        """(``w:tblpPr`` attributes, ``w:tblOverlap`` value) after the edits."""
        position = dict(self._position)
        for key, value in self._values().items():
            if value == self._start[key]:
                continue
            if value:
                # Word takes a position of 0 as "not set".
                position[key] = "1" if value == "0" and key in ("tblpX", "tblpY") else value
            else:
                position.pop(key, None)
        overlap = self._overlap
        if self.chk_overlap.isChecked() != (overlap != "never"):
            overlap = "overlap" if self.chk_overlap.isChecked() else "never"
        return position, overlap
