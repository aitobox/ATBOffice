# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's Selection Pane: the objects of a page, to select, show, hide and rename (#871)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands.objects import anchored_objects, object_kind
from atboffice.modules.writer.models.document import Table
from atboffice.modules.writer.models.position import DocPos

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

_KIND_NAMES = {
    "chart": "图表",
    "group": "组合",
    "text_box": "文本框",
    "shape": "形状",
    "embedded": "对象",
    "picture": "图片",
}


class SelectionPane(QDialog):
    """The objects on the caret's page, topmost first, and its floating tables."""

    def __init__(self, window: QuireWindow) -> None:
        super().__init__(window, Qt.WindowType.Tool)
        self.setObjectName("QuireSelectionPane")
        self.window_ = window
        self._targets: list[Any] = []  # the object or table of each row
        self.list = QListWidget(self)
        self.list.setEditTriggers(QListWidget.EditTrigger.NoEditTriggers)
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.btn_show, self.btn_hide = QPushButton(self), QPushButton(self)
        self.btn_rename = QPushButton(self)
        row = QHBoxLayout()
        for button in (self.btn_show, self.btn_hide, self.btn_rename):
            row.addWidget(button)
        root = QVBoxLayout(self)
        root.addWidget(self.list)
        root.addLayout(row)
        self.btn_show.clicked.connect(lambda: self.set_all_visible(True))
        self.btn_hide.clicked.connect(lambda: self.set_all_visible(False))
        self.btn_rename.clicked.connect(self.rename)
        self.list.itemSelectionChanged.connect(self._select)
        self.list.itemChanged.connect(self._on_checked)
        self.list.itemDoubleClicked.connect(lambda _i: self.rename())
        self.resize(280, 340)
        self.retranslate_ui()

    @property
    def canvas(self) -> Any:
        return self.window_.writer_view.canvas_view

    def _page(self) -> int:
        """The page of the selected object, else the caret's."""
        chosen = self.canvas._selected_float_box()
        if chosen is not None:
            return int(chosen[0])
        controller = self.canvas.controller
        return int(controller.pos_to_canvas(controller.pos)[0])

    def _entries(self) -> list[tuple[Any, str]]:
        """``(object or table, name)`` of the caret's page, topmost first."""
        pages = self.canvas.pagination.pages
        index = self._page()
        if not 0 <= index < len(pages):
            return []
        page = pages[index]
        boxes = {id(b.item): b for b in page.float_boxes if b.item is not None}
        for area in (page.header, page.footer):
            boxes.update({id(b.item): b for b in getattr(area, "float_boxes", ()) or ()})
        found = [item for _p, item in anchored_objects(self.canvas.doc) if id(item) in boxes]
        found.sort(key=lambda i: (not boxes[id(i)].behind, boxes[id(i)].z_index), reverse=True)
        entries = [(i, i.name or safe_tr(_KIND_NAMES[object_kind(i)])) for i in found]
        tables = [
            frag.table_layout.table
            for region in page.regions
            for column in region.columns
            for frag in column.fragments
            if frag.table_layout is not None
            and getattr(getattr(frag.table_layout, "table", None), "tbl_pr", None) is not None
            and frag.table_layout.table.tbl_pr.tblp is not None
        ]
        name = safe_tr("表格")
        return entries + [(t, f"{name} {n}") for n, t in enumerate(tables, 1)]

    def refresh(self) -> None:
        """List the page's objects again and mark the selected ones."""
        if not is_alive(self) or not self.isVisible():
            return
        entries = self._entries()
        selected = {id(i) for i in self.canvas.selected_floats()}
        self.list.blockSignals(True)
        self.list.clear()
        self._targets = [target for target, _name in entries]
        for target, name in entries:
            row = QListWidgetItem(name, self.list)
            if not isinstance(target, Table):
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                hidden = target.hidden
                row.setCheckState(Qt.CheckState.Unchecked if hidden else Qt.CheckState.Checked)
            row.setSelected(id(target) in selected)
        self.list.blockSignals(False)
        self.btn_rename.setEnabled(bool(entries))

    def _rows(self) -> list[Any]:
        return [self._targets[self.list.row(item)] for item in self.list.selectedItems()]

    def _numbers(self, targets: list[Any]) -> list[int]:
        """The numbers ``quire.object`` commands name ``targets`` by."""
        wanted = {id(t) for t in targets}
        found = enumerate(anchored_objects(self.canvas.doc))
        return [i for i, (_p, item) in found if id(item) in wanted]

    def _select(self) -> None:
        """Select on the page what is selected in the list."""
        targets = self._rows()
        canvas = self.canvas
        tables = [t for t in targets if isinstance(t, Table)]
        if tables:
            first = tables[0].rows[0].cells[0].blocks[0]
            canvas.select_float(None, None)
            canvas.controller.set_pos(DocPos(first.id, 0))
            return
        boxes = [canvas._object_box(t, self._page()) for t in targets]
        canvas._select_many([(b[0], t) for b, t in zip(boxes, targets, strict=True) if b])

    def _on_checked(self, row: QListWidgetItem) -> None:
        target = self._targets[self.list.row(row)]
        self._show([target], row.checkState() == Qt.CheckState.Checked)

    def _show(self, targets: list[Any], visible: bool) -> None:
        numbers = self._numbers(targets)
        if numbers:
            params = {"objects": numbers, "visible": visible}
            self.window_.run_command("quire.object.set_visible", params)
        self.refresh()

    def set_all_visible(self, visible: bool) -> None:
        self._show([t for t in self._targets if not isinstance(t, Table)], visible)

    def rename(self) -> None:
        targets = [t for t in self._rows() if not isinstance(t, Table)]
        if not targets:
            return
        name, ok = QInputDialog.getText(
            self, safe_tr("重命名"), safe_tr("名称(&N):"), text=targets[0].name
        )
        if ok and name.strip():
            params = {"object": self._numbers(targets[:1])[0], "name": name.strip()}
            self.window_.run_command("quire.object.rename", params)
            self.refresh()

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self.refresh()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("选择和可见性"))
        self.btn_show.setText(safe_tr("全部显示"))
        self.btn_hide.setText(safe_tr("全部隐藏"))
        self.btn_rename.setText(safe_tr("重命名"))


def show_selection_pane(window: QuireWindow) -> SelectionPane:
    pane = getattr(window, "_selection_pane", None)
    if pane is None or not is_alive(pane):
        pane = SelectionPane(window)
        window._selection_pane = pane
        window.ribbon_syncs.append((pane, pane.refresh))
        canvas = window.writer_view.canvas_view
        canvas.float_selected.connect(lambda _item: pane.refresh())
    pane.show()
    pane.raise_()
    pane.refresh()
    return pane


__all__ = ["SelectionPane", "show_selection_pane"]
