# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel's View > Custom Views dialog: Show, Close, Add and Delete (#768)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.models.custom_views import custom_views

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


class CustomViewsDialog(QDialog):
    """Lists the workbook's custom views. Add and Delete go through the callbacks
    the window sets, so each is one command; Show closes with ``chosen_view`` set."""

    def __init__(self, workbook: WorkbookModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.workbook = workbook
        self.chosen_view: str | None = None
        self.add_requested: Callable[[str], bool] | None = None
        self.delete_requested: Callable[[str], bool] | None = None

        layout = QHBoxLayout(self)
        left = QVBoxLayout()
        self.lbl_views = QLabel(self)
        self.list_views = QListWidget(self)
        self.lbl_views.setBuddy(self.list_views)
        left.addWidget(self.lbl_views)
        left.addWidget(self.list_views)
        layout.addLayout(left, 1)

        buttons = QVBoxLayout()
        self.btn_show = QPushButton(self)
        self.btn_close = QPushButton(self)
        self.btn_add = QPushButton(self)
        self.btn_delete = QPushButton(self)
        for btn in (self.btn_show, self.btn_close, self.btn_add, self.btn_delete):
            buttons.addWidget(btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.btn_show.setDefault(True)
        self.btn_show.clicked.connect(self._show)
        self.btn_close.clicked.connect(self.reject)
        self.btn_add.clicked.connect(self._add)
        self.btn_delete.clicked.connect(self._delete)
        self.list_views.itemDoubleClicked.connect(lambda *_: self._show())
        self.list_views.currentRowChanged.connect(lambda *_: self._sync_buttons())

        self.resize(360, 240)
        self.retranslate_ui()
        self.refresh()

    def refresh(self, select: str | None = None) -> None:
        self.list_views.clear()
        names = [v.name for v in custom_views(self.workbook)]
        self.list_views.addItems(names)
        if names:
            row = names.index(select) if select in names else 0
            self.list_views.setCurrentRow(row)
        self._sync_buttons()

    def current_name(self) -> str | None:
        item = self.list_views.currentItem()
        return item.text() if item is not None else None

    def _sync_buttons(self) -> None:
        has = self.current_name() is not None
        self.btn_show.setEnabled(has)
        self.btn_delete.setEnabled(has)

    def _show(self) -> None:
        name = self.current_name()
        if name:
            self.chosen_view = name
            self.accept()

    def _add(self) -> None:
        name, ok = QInputDialog.getText(self, safe_tr("添加视图"), safe_tr("名称(&N):"))
        name = name.strip()
        if not ok or not name or self.add_requested is None:
            return
        if self.add_requested(name):
            self.refresh(select=name)

    def _delete(self) -> None:
        name = self.current_name()
        if not name or self.delete_requested is None:
            return
        answer = QMessageBox.question(
            self,
            safe_tr("自定义视图"),
            safe_tr("是否删除视图“{0}”？").format(name),
        )
        if answer == QMessageBox.StandardButton.Yes and self.delete_requested(name):
            self.refresh()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("自定义视图"))
        self.lbl_views.setText(safe_tr("视图(&U):"))
        self.btn_show.setText(safe_tr("显示(&S)"))
        self.btn_close.setText(safe_tr("关闭"))
        self.btn_add.setText(safe_tr("添加(&A)..."))
        self.btn_delete.setText(safe_tr("删除(&D)"))
