# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Choose the commands of the Quick Access Toolbar and their order (#970)."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

#: Commands the toolbar takes; more would push the Ribbon's tabs away.
MAX_COMMANDS = 16
_ID = Qt.ItemDataRole.UserRole


class CustomizeToolbarDialog(QDialog):
    """``commands`` maps every command id to its name and icon."""

    def __init__(
        self,
        commands: dict[str, tuple[str, QIcon]],
        current: Sequence[str],
        defaults: Sequence[str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._commands = commands
        self._defaults = [aid for aid in defaults if aid in commands]
        self.lbl_available = QLabel(self)
        self.lbl_current = QLabel(self)
        self.edit_filter = QLineEdit(self)
        self.edit_filter.setClearButtonEnabled(True)
        self.list_available = QListWidget(self)
        self.list_current = QListWidget(self)
        self.lbl_available.setBuddy(self.list_available)
        self.lbl_current.setBuddy(self.list_current)
        self.btn_add = QPushButton(self)
        self.btn_remove = QPushButton(self)
        self.btn_up = QPushButton(self)
        self.btn_down = QPushButton(self)
        self.btn_reset = QPushButton(self)
        for button in self._side_buttons():
            button.setAutoDefault(False)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        for aid in sorted(commands, key=lambda a: commands[a][0].casefold()):
            self._append(self.list_available, aid)
        self._show(current)

        middle = QVBoxLayout()
        middle.addStretch(1)
        for button in self._side_buttons():
            middle.addWidget(button)
        middle.addStretch(1)
        grid = QGridLayout()
        grid.addWidget(self.lbl_available, 0, 0)
        grid.addWidget(self.lbl_current, 0, 2)
        grid.addWidget(self.edit_filter, 1, 0)
        grid.addWidget(self.list_available, 2, 0)
        grid.addLayout(middle, 1, 1, 2, 1)
        grid.addWidget(self.list_current, 1, 2, 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)
        root = QVBoxLayout(self)
        root.addLayout(grid)
        root.addWidget(self.buttons)

        self.edit_filter.textChanged.connect(self._filter)
        self.btn_add.clicked.connect(self.add_command)
        self.btn_remove.clicked.connect(self.remove_command)
        self.btn_up.clicked.connect(lambda: self.move_command(-1))
        self.btn_down.clicked.connect(lambda: self.move_command(1))
        self.btn_reset.clicked.connect(lambda: self._show(self._defaults))
        self.list_available.itemDoubleClicked.connect(lambda _item: self.add_command())
        self.list_current.itemDoubleClicked.connect(lambda _item: self.remove_command())
        self.list_available.currentRowChanged.connect(lambda _row: self._sync())
        self.list_current.currentRowChanged.connect(lambda _row: self._sync())
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.resize(620, 420)
        self.retranslate_ui()
        self._sync()

    def _side_buttons(self) -> tuple[QPushButton, ...]:
        return (self.btn_add, self.btn_remove, self.btn_up, self.btn_down, self.btn_reset)

    def _append(self, where: QListWidget, aid: str) -> None:
        label, icon = self._commands[aid]
        item = QListWidgetItem(icon, label, where)
        item.setData(_ID, aid)

    def _show(self, ids: Sequence[str]) -> None:
        self.list_current.clear()
        for aid in ids:
            if aid in self._commands:
                self._append(self.list_current, aid)
        self._sync()

    def _filter(self, text: str) -> None:
        wanted = text.strip().casefold()
        for row in range(self.list_available.count()):
            item = self.list_available.item(row)
            item.setHidden(wanted not in item.text().casefold())
        self._sync()

    def selected(self) -> list[str]:
        """The ids of the toolbar's commands, in order."""
        return [
            str(self.list_current.item(row).data(_ID)) for row in range(self.list_current.count())
        ]

    def add_command(self) -> None:
        """Put the chosen command after the chosen one of the toolbar."""
        item = self.list_available.currentItem()
        if item is None or not self.btn_add.isEnabled():
            return
        ids = self.selected()
        row = self.list_current.currentRow()
        at = len(ids) if row < 0 else row + 1
        self._show([*ids[:at], str(item.data(_ID)), *ids[at:]])
        self.list_current.setCurrentRow(at)

    def remove_command(self) -> None:
        row = self.list_current.currentRow()
        if row >= 0:
            self.list_current.takeItem(row)
        self._sync()

    def move_command(self, by: int) -> None:
        row = self.list_current.currentRow()
        to = row + by
        if row < 0 or not 0 <= to < self.list_current.count():
            return
        self.list_current.insertItem(to, self.list_current.takeItem(row))
        self.list_current.setCurrentRow(to)

    def _sync(self) -> None:
        item, ids = self.list_available.currentItem(), self.selected()
        self.btn_add.setEnabled(
            item is not None
            and not item.isHidden()
            and item.data(_ID) not in ids
            and len(ids) < MAX_COMMANDS
        )
        row = self.list_current.currentRow()
        self.btn_remove.setEnabled(row >= 0)
        self.btn_up.setEnabled(row > 0)
        self.btn_down.setEnabled(0 <= row < len(ids) - 1)

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("自定义快速访问工具栏"))
        self.lbl_available.setText(safe_tr("可用的命令(&C):"))
        self.lbl_current.setText(safe_tr("工具栏上的命令(&T):"))
        self.edit_filter.setPlaceholderText(safe_tr("查找命令"))
        self.btn_add.setText(safe_tr("添加(&A)"))
        self.btn_remove.setText(safe_tr("删除(&R)"))
        self.btn_up.setText(safe_tr("上移(&U)"))
        self.btn_down.setText(safe_tr("下移(&D)"))
        self.btn_reset.setText(safe_tr("恢复默认值(&E)"))


__all__ = ["MAX_COMMANDS", "CustomizeToolbarDialog"]
