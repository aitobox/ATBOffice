# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Insert Table dialog, shared by Quire and Lectern."""

from __future__ import annotations

import json
import logging
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.core.settings import get_app_settings

logger = logging.getLogger(__name__)

#: Word's limits; an editor with smaller tables passes its own.
MAX_COLS = 63
MAX_ROWS = 32767
FIT_MODES = ("fixed", "contents", "window")


def _settings_key(app: str) -> str:
    return f"table/new_table_{app}"


def remembered_table(app: str) -> dict[str, Any] | None:
    """What "Remember dimensions for new tables" kept for ``app``; None when nothing is."""
    raw = str(get_app_settings().get_value(_settings_key(app), "") or "")
    if not raw:
        return None
    try:
        kept = json.loads(raw)
        return {
            "cols": int(kept["cols"]),
            "rows": int(kept["rows"]),
            "fit": kept["fit"] if kept["fit"] in FIT_MODES else FIT_MODES[0],
            "width": float(kept["width"]),
        }
    except (KeyError, TypeError, ValueError):
        logger.warning("Ignoring the remembered table size %r", raw)
        return None


class InsertTableDialog(QDialog):
    """Number of columns and rows, AutoFit behaviour, and whether to remember them.

    ``app`` names the editor the size is remembered for. ``max_cols`` and ``max_rows``
    are its limits, and ``default_fit`` the behaviour offered first.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        initial_cols: int = 5,
        initial_rows: int = 2,
        *,
        app: str = "quire",
        max_cols: int = MAX_COLS,
        max_rows: int = MAX_ROWS,
        default_fit: str = "fixed",
    ) -> None:
        super().__init__(parent)
        self._app = app
        kept = remembered_table(app)
        if kept is not None:
            initial_cols, initial_rows, default_fit = kept["cols"], kept["rows"], kept["fit"]
        self.setWindowTitle(safe_tr("插入表格"))
        self.setModal(True)
        self.setMinimumWidth(320)

        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(12)

        # 1. Table size group
        self.group_size = QGroupBox(self)
        grid_size = QGridLayout(self.group_size)
        grid_size.setSpacing(8)

        self.label_cols = QLabel(self.group_size)
        self.spin_cols = QSpinBox(self.group_size)
        self.spin_cols.setRange(1, max_cols)
        self.spin_cols.setValue(max(1, min(max_cols, initial_cols)))
        self.label_cols.setBuddy(self.spin_cols)

        self.label_rows = QLabel(self.group_size)
        self.spin_rows = QSpinBox(self.group_size)
        self.spin_rows.setRange(1, max_rows)
        self.spin_rows.setValue(max(1, min(max_rows, initial_rows)))
        self.label_rows.setBuddy(self.spin_rows)

        grid_size.addWidget(self.label_cols, 0, 0)
        grid_size.addWidget(self.spin_cols, 0, 1)
        grid_size.addWidget(self.label_rows, 1, 0)
        grid_size.addWidget(self.spin_rows, 1, 1)
        main_layout.addWidget(self.group_size)

        # 2. AutoFit behavior group
        self.group_autofit = QGroupBox(self)
        layout_autofit = QVBoxLayout(self.group_autofit)
        layout_autofit.setSpacing(6)

        self.btn_group_fit = QButtonGroup(self)

        # Fixed column width
        row_fixed = QHBoxLayout()
        self.radio_fixed = QRadioButton(self.group_autofit)
        self.radio_fixed.setChecked(True)
        self.spin_col_width = QDoubleSpinBox(self.group_autofit)
        self.spin_col_width.setRange(9.0, 1500.0)
        self.spin_col_width.setValue(kept["width"] if kept is not None else 72.0)
        self.spin_col_width.setSuffix(" pt")
        row_fixed.addWidget(self.radio_fixed)
        row_fixed.addWidget(self.spin_col_width)
        layout_autofit.addLayout(row_fixed)

        # Contents / Window
        self.radio_contents = QRadioButton(self.group_autofit)
        self.radio_window = QRadioButton(self.group_autofit)
        layout_autofit.addWidget(self.radio_contents)
        layout_autofit.addWidget(self.radio_window)

        self.btn_group_fit.addButton(self.radio_fixed, 0)
        self.btn_group_fit.addButton(self.radio_contents, 1)
        self.btn_group_fit.addButton(self.radio_window, 2)

        self.radio_fixed.toggled.connect(self._on_fit_mode_changed)
        {
            "contents": self.radio_contents,
            "window": self.radio_window,
        }.get(default_fit, self.radio_fixed).setChecked(True)

        main_layout.addWidget(self.group_autofit)

        # 3. Remember checkbox
        self.check_remember = QCheckBox(self)
        self.check_remember.setChecked(kept is not None)
        main_layout.addWidget(self.check_remember)

        # 4. Dialog button box
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        main_layout.addWidget(self.button_box)

        self.retranslate_ui()

    def _on_fit_mode_changed(self, checked: bool) -> None:
        self.spin_col_width.setEnabled(checked)

    def accept(self) -> None:
        """Keep the size for the next new table, or forget it when that is unticked."""
        settings = get_app_settings()
        key = _settings_key(self._app)
        if self.check_remember.isChecked():
            cols, rows, fit, _width = self.get_dimensions()
            width = self.spin_col_width.value()
            settings.set_value(
                key, json.dumps({"cols": cols, "rows": rows, "fit": fit, "width": width})
            )
        elif settings.has_key(key):
            settings.set_value(key, "")
        super().accept()

    def retranslate_ui(self) -> None:
        """Update all translatable strings dynamically."""
        self.setWindowTitle(safe_tr("插入表格"))
        self.group_size.setTitle(safe_tr("表格尺寸"))
        self.label_cols.setText(safe_tr("列数(&C):"))
        self.label_rows.setText(safe_tr("行数(&R):"))

        self.group_autofit.setTitle(safe_tr("“自动调整”操作"))
        self.radio_fixed.setText(safe_tr("固定列宽(&X):"))
        self.radio_contents.setText(safe_tr("根据内容调整表格(&F)"))
        self.radio_window.setText(safe_tr("根据窗口调整表格(&W)"))

        self.check_remember.setText(safe_tr("记住新表格的尺寸(&N)"))

        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.setText(safe_tr("确定"))
        cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn:
            cancel_btn.setText(safe_tr("取消"))

    def get_dimensions(self) -> tuple[int, int, str, float | None]:
        """Return (cols, rows, fit_mode, col_width_pt)."""
        cols = self.spin_cols.value()
        rows = self.spin_rows.value()
        if self.radio_contents.isChecked():
            fit_mode = "contents"
            cw = None
        elif self.radio_window.isChecked():
            fit_mode = "window"
            cw = None
        else:
            fit_mode = "fixed"
            cw = float(self.spin_col_width.value())
        return cols, rows, fit_mode, cw
