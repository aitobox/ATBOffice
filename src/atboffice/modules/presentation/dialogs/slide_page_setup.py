# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide Page Setup dialog for Lectern presentations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.ui.styles.luna_2003 import ui_font

if TYPE_CHECKING:
    from atboffice.modules.presentation.models.presentation import Presentation

_PRESETS: list[tuple[str, str, float, float]] = [
    ("widescreen_16_9", "宽屏 (16:9)", 960.0, 540.0),
    ("standard_4_3", "标准 (4:3)", 720.0, 540.0),
    ("widescreen_16_10", "宽屏 (16:10)", 960.0, 600.0),
    ("a4", "A4 纸张", 842.0, 595.0),
    ("custom", "自定义", 0.0, 0.0),
]


class SlidePageSetupDialog(QDialog):
    """PowerPoint 2003 classic Page Setup dialog for slide dimensions and orientation."""

    def __init__(
        self,
        presentation: Presentation | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._presentation = presentation
        self._init_w = float(getattr(presentation, "w", 960.0) or 960.0)
        self._init_h = float(getattr(presentation, "h", 540.0) or 540.0)
        self._syncing = False
        self._init_ui()
        self.retranslate_ui()
        self._load_initial_values()

    def _init_ui(self) -> None:
        self.setFont(ui_font())
        self.resize(380, 310)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        self.grp_size = QGroupBox(self)
        size_form = QFormLayout(self.grp_size)
        size_form.setSpacing(8)

        self.lbl_preset = QLabel(self)
        self.combo_preset = QComboBox(self)
        for key, _label, _pw, _ph in _PRESETS:
            self.combo_preset.addItem("", userData=key)
        size_form.addRow(self.lbl_preset, self.combo_preset)

        self.lbl_width = QLabel(self)
        self.spin_width = QDoubleSpinBox(self)
        self.spin_width.setRange(100.0, 4000.0)
        self.spin_width.setDecimals(1)
        self.spin_width.setSuffix(" pt")
        size_form.addRow(self.lbl_width, self.spin_width)

        self.lbl_height = QLabel(self)
        self.spin_height = QDoubleSpinBox(self)
        self.spin_height.setRange(100.0, 4000.0)
        self.spin_height.setDecimals(1)
        self.spin_height.setSuffix(" pt")
        size_form.addRow(self.lbl_height, self.spin_height)

        root.addWidget(self.grp_size)

        self.grp_orient = QGroupBox(self)
        orient_row = QHBoxLayout(self.grp_orient)
        self.radio_landscape = QRadioButton(self)
        self.radio_portrait = QRadioButton(self)
        orient_row.addWidget(self.radio_landscape)
        orient_row.addWidget(self.radio_portrait)
        orient_row.addStretch(1)
        root.addWidget(self.grp_orient)

        self.chk_scale = QCheckBox(self)
        self.chk_scale.setChecked(True)
        root.addWidget(self.chk_scale)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_ok = QPushButton(self)
        self.btn_ok.setDefault(True)
        self.btn_cancel = QPushButton(self)
        btn_row.addWidget(self.btn_ok)
        btn_row.addWidget(self.btn_cancel)
        root.addLayout(btn_row)

        self.combo_preset.currentIndexChanged.connect(self._on_preset_changed)
        self.spin_width.valueChanged.connect(self._on_dimensions_changed)
        self.spin_height.valueChanged.connect(self._on_dimensions_changed)
        self.radio_landscape.toggled.connect(self._on_orientation_toggled)
        self.btn_ok.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self.reject)

    def _load_initial_values(self) -> None:
        self._syncing = True
        try:
            self.spin_width.setValue(self._init_w)
            self.spin_height.setValue(self._init_h)
            if self._init_w >= self._init_h:
                self.radio_landscape.setChecked(True)
            else:
                self.radio_portrait.setChecked(True)
            self._match_preset(self._init_w, self._init_h)
        finally:
            self._syncing = False

    def _match_preset(self, w: float, h: float) -> None:
        lo, hi = min(w, h), max(w, h)
        for idx, (_key, _label, pw, ph) in enumerate(_PRESETS[:-1]):
            if abs(hi - max(pw, ph)) < 1.0 and abs(lo - min(pw, ph)) < 1.0:
                self.combo_preset.setCurrentIndex(idx)
                return
        self.combo_preset.setCurrentIndex(len(_PRESETS) - 1)

    def _on_preset_changed(self, index: int) -> None:
        if self._syncing or index < 0 or index >= len(_PRESETS):
            return
        _key, _label, pw, ph = _PRESETS[index]
        if pw <= 0 or ph <= 0:
            return
        self._syncing = True
        try:
            if self.radio_portrait.isChecked():
                self.spin_width.setValue(min(pw, ph))
                self.spin_height.setValue(max(pw, ph))
            else:
                self.spin_width.setValue(max(pw, ph))
                self.spin_height.setValue(min(pw, ph))
        finally:
            self._syncing = False

    def _on_dimensions_changed(self) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            w = self.spin_width.value()
            h = self.spin_height.value()
            if w >= h:
                self.radio_landscape.setChecked(True)
            else:
                self.radio_portrait.setChecked(True)
            self._match_preset(w, h)
        finally:
            self._syncing = False

    def _on_orientation_toggled(self, landscape_checked: bool) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            w = self.spin_width.value()
            h = self.spin_height.value()
            if landscape_checked and w < h:
                self.spin_width.setValue(h)
                self.spin_height.setValue(w)
            elif not landscape_checked and w > h:
                self.spin_width.setValue(h)
                self.spin_height.setValue(w)
        finally:
            self._syncing = False

    def get_settings(self) -> tuple[float, float, bool]:
        """Return ``(width_pt, height_pt, scale_content)`` chosen in the dialog."""
        return (
            float(self.spin_width.value()),
            float(self.spin_height.value()),
            bool(self.chk_scale.isChecked()),
        )

    def retranslate_ui(self) -> None:
        """Retranslate all visible labels into the active UI locale."""
        self.setWindowTitle(safe_tr("页面设置"))
        self.grp_size.setTitle(safe_tr("幻灯片大小"))
        self.lbl_preset.setText(safe_tr("幻灯片大小(&S):"))
        self.lbl_width.setText(safe_tr("宽度(&W):"))
        self.lbl_height.setText(safe_tr("高度(&H):"))
        for idx, (_key, label, _pw, _ph) in enumerate(_PRESETS):
            self.combo_preset.setItemText(idx, safe_tr(label))
        self.grp_orient.setTitle(safe_tr("方向"))
        self.radio_landscape.setText(safe_tr("横向(&L)"))
        self.radio_portrait.setText(safe_tr("纵向(&P)"))
        self.chk_scale.setText(safe_tr("按比例调整内容大小(&S)"))
        self.btn_ok.setText(safe_tr("确定"))
        self.btn_cancel.setText(safe_tr("取消"))
