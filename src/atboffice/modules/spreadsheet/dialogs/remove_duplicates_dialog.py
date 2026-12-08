# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Data > Remove Duplicates: choose the columns that decide whether rows repeat."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import col_name


class RemoveDuplicatesDialog(QDialog):
    """Column checklist plus "My data has headers"."""

    def __init__(
        self,
        sheet: Any,
        rect: tuple[int, int, int, int],
        has_header: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.sheet = sheet
        self.rect = rect
        layout = QVBoxLayout(self)
        self.lbl = QLabel(self)
        layout.addWidget(self.lbl)
        self.chk_header = QCheckBox(self)
        self.chk_header.setChecked(has_header)
        self.chk_header.toggled.connect(self._fill)
        layout.addWidget(self.chk_header)
        self.list = QListWidget(self)
        layout.addWidget(self.list)
        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self.retranslate_ui()

    def _fill(self) -> None:
        r1, c1, _r2, c2 = self.rect
        checked = {c for c in self.columns()} if self.list.count() else None
        self.list.clear()
        for c in range(c1, c2 + 1):
            head = self.sheet.get_cell_value(r1, c) if self.chk_header.isChecked() else None
            text = str(head) if head not in (None, "") else safe_tr("列 {0}").format(col_name(c))
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, c)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = checked is None or c in checked
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.list.addItem(item)

    def columns(self) -> list[int]:
        return [
            int(self.list.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.CheckState.Checked
        ]

    def has_header(self) -> bool:
        return self.chk_header.isChecked()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("删除重复项"))
        self.lbl.setText(safe_tr("请选择一个或多个包含重复值的列:"))
        self.chk_header.setText(safe_tr("数据包含标题(&M)"))
        self._fill()
