# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide Show > Custom Slide Show: manage named selections of slides (#807)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.deck_lists import custom_show_order

_ROLE = Qt.ItemDataRole.UserRole


def slide_label(pres: Any, index: int) -> str:
    """``3. Title`` for the slide at ``index``."""
    title = pres.slides[index].get_title() or safe_tr("幻灯片 {0}").format(index + 1)
    return f"{index + 1}. {title}"


class DefineCustomShowDialog(QDialog):
    """Name a custom show and pick its slides, in show order. A slide may appear twice."""

    def __init__(
        self, pres: Any, name: str, slides: list[int], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.pres = pres
        self.name_label = QLabel(self)
        self.name_edit = QLineEdit(name, self)
        self.name_label.setBuddy(self.name_edit)
        self.deck_label, self.show_label = QLabel(self), QLabel(self)
        self.deck_list, self.show_list = QListWidget(self), QListWidget(self)
        self.deck_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        for i in range(len(pres.slides)):
            self._append(self.deck_list, i)
        for i in slides:
            self._append(self.show_list, i)
        self.btn_add, self.btn_remove = QPushButton(self), QPushButton(self)
        self.btn_up, self.btn_down = QPushButton(self), QPushButton(self)
        self.btn_add.clicked.connect(self.add_selected)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_up.clicked.connect(lambda: self.move_selected(-1))
        self.btn_down.clicked.connect(lambda: self.move_selected(1))
        self.deck_list.itemDoubleClicked.connect(lambda _i: self.add_selected())
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.name_edit.textChanged.connect(self._sync)

        head = QHBoxLayout()
        head.addWidget(self.name_label)
        head.addWidget(self.name_edit)
        middle, order = QVBoxLayout(), QVBoxLayout()
        for box, buttons in (
            (middle, (self.btn_add, self.btn_remove)),
            (order, (self.btn_up, self.btn_down)),
        ):
            box.addStretch()
            for button in buttons:
                box.addWidget(button)
            box.addStretch()
        grid = QGridLayout()
        grid.addWidget(self.deck_label, 0, 0)
        grid.addWidget(self.show_label, 0, 2)
        grid.addWidget(self.deck_list, 1, 0)
        grid.addLayout(middle, 1, 1)
        grid.addWidget(self.show_list, 1, 2)
        grid.addLayout(order, 1, 3)
        root = QVBoxLayout(self)
        root.addLayout(head)
        root.addLayout(grid)
        root.addWidget(self.buttons)
        self.resize(620, 380)
        self.retranslate_ui()
        self._sync()

    def _append(self, target: QListWidget, index: int) -> None:
        item = QListWidgetItem(slide_label(self.pres, index), target)
        item.setData(_ROLE, index)

    def _sync(self) -> None:
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(bool(self.name_edit.text().strip()) and self.show_list.count() > 0)

    def add_selected(self) -> None:
        rows = sorted(self.deck_list.row(i) for i in self.deck_list.selectedItems())
        for row in rows:
            self._append(self.show_list, row)
        self._sync()

    def remove_selected(self) -> None:
        row = self.show_list.currentRow()
        if row >= 0:
            self.show_list.takeItem(row)
        self._sync()

    def move_selected(self, delta: int) -> None:
        row = self.show_list.currentRow()
        if row >= 0 and 0 <= row + delta < self.show_list.count():
            self.show_list.insertItem(row + delta, self.show_list.takeItem(row))
            self.show_list.setCurrentRow(row + delta)

    def name(self) -> str:
        return self.name_edit.text().strip()

    def slides(self) -> list[int]:
        return [int(self.show_list.item(i).data(_ROLE)) for i in range(self.show_list.count())]

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("定义自定义放映"))
        self.name_label.setText(safe_tr("幻灯片放映名称(&N):"))
        self.deck_label.setText(safe_tr("在演示文稿中的幻灯片:"))
        self.show_label.setText(safe_tr("在自定义放映中的幻灯片:"))
        self.btn_add.setText(safe_tr("添加(&A) >>"))
        self.btn_remove.setText(safe_tr("删除(&R)"))
        self.btn_up.setText(safe_tr("上移"))
        self.btn_down.setText(safe_tr("下移"))


class CustomShowsDialog(QDialog):
    """The deck's custom shows: new, edit, delete, copy, and run one.

    ``run_command`` runs a ``lectern.*`` command, so each change is one undo step.
    After :meth:`exec`, ``show_name`` is the show to run, or None.
    """

    def __init__(
        self, pres: Any, run_command: Callable[[str, dict[str, Any]], Any], parent: QWidget | None
    ) -> None:
        super().__init__(parent)
        self.pres = pres
        self.run_command = run_command
        self.show_name: str | None = None
        self.list = QListWidget(self)
        self.btn_new, self.btn_edit = QPushButton(self), QPushButton(self)
        self.btn_delete, self.btn_copy = QPushButton(self), QPushButton(self)
        self.btn_run, self.btn_close = QPushButton(self), QPushButton(self)
        for button, slot in (
            (self.btn_new, self.new_show),
            (self.btn_edit, self.edit_show),
            (self.btn_delete, self.delete_show),
            (self.btn_copy, self.copy_show),
            (self.btn_run, self.run_show),
            (self.btn_close, self.reject),
        ):
            button.clicked.connect(lambda _c=False, s=slot: s())
        self.list.currentRowChanged.connect(lambda _r: self._sync())
        side = QVBoxLayout()
        for button in (self.btn_new, self.btn_edit, self.btn_delete, self.btn_copy):
            side.addWidget(button)
        side.addStretch()
        top = QHBoxLayout()
        top.addWidget(self.list, 1)
        top.addLayout(side)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(self.btn_run)
        bottom.addWidget(self.btn_close)
        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addLayout(bottom)
        self.retranslate_ui()
        self.reload()

    def current(self) -> str | None:
        item = self.list.currentItem()
        return item.text() if item is not None else None

    def reload(self, select: str | None = None) -> None:
        self.list.clear()
        names = [c.name for c in self.pres.custom_shows]
        self.list.addItems(names)
        if names:
            self.list.setCurrentRow(names.index(select) if select in names else 0)
        self._sync()

    def _sync(self) -> None:
        for button in (self.btn_edit, self.btn_delete, self.btn_copy, self.btn_run):
            button.setEnabled(self.current() is not None)

    def _free_name(self, stem: str) -> str:
        used = {c.name for c in self.pres.custom_shows}
        n = 1
        while f"{stem} {n}" in used:
            n += 1
        return f"{stem} {n}"

    def _define(self, name: str, slides: list[int]) -> tuple[str, list[int]] | None:
        dialog = DefineCustomShowDialog(self.pres, name, slides, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.name(), dialog.slides()

    def new_show(self) -> None:
        made = self._define(self._free_name(safe_tr("自定义放映")), [])
        if made:
            self.run_command("lectern.custom_show.set", {"name": made[0], "slides": made[1]})
            self.reload(made[0])

    def edit_show(self) -> None:
        name = self.current()
        made = self._define(name, custom_show_order(self.pres, name)) if name else None
        if made:
            self.run_command(
                "lectern.custom_show.set", {"name": name, "slides": made[1], "new_name": made[0]}
            )
            self.reload(made[0])

    def copy_show(self) -> None:
        name = self.current()
        if name:
            copy = self._free_name(name)
            slides = custom_show_order(self.pres, name)
            self.run_command("lectern.custom_show.set", {"name": copy, "slides": slides})
            self.reload(copy)

    def delete_show(self) -> None:
        name = self.current()
        if name:
            self.run_command("lectern.custom_show.delete", {"name": name})
            self.reload()

    def run_show(self) -> None:
        self.show_name = self.current()
        self.accept()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("自定义放映"))
        self.btn_new.setText(safe_tr("新建(&N)..."))
        self.btn_edit.setText(safe_tr("编辑(&E)..."))
        self.btn_delete.setText(safe_tr("删除(&R)"))
        self.btn_copy.setText(safe_tr("复制(&Y)"))
        self.btn_run.setText(safe_tr("放映(&S)"))
        self.btn_close.setText(safe_tr("关闭(&C)"))


__all__ = ["CustomShowsDialog", "DefineCustomShowDialog", "slide_label"]
