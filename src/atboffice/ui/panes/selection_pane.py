# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Selection pane of every editor: the objects of a page, slide or sheet.

A person selects, shows, hides, renames and reorders objects here. The pane is the same in
all three editors; a :class:`SelectionSource` tells it which objects there are and carries
out each change with the editor's own commands.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Protocol

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr


@dataclass(frozen=True)
class PaneRow:
    """One object: the ``key`` its editor knows it by, and what can be done with it."""

    key: Hashable
    name: str
    #: None when it cannot be hidden, such as a table that text flows around.
    visible: bool | None = True
    can_rename: bool = True
    can_move: bool = True


class SelectionSource(Protocol):
    """What the pane asks of an editor. ``keys`` are those of :meth:`rows`."""

    def rows(self) -> list[PaneRow]:
        """The objects, topmost first."""

    def selected(self) -> list[Hashable]:
        """The objects selected in the document. A hidden one never is."""

    def select(self, keys: list[Hashable]) -> None:
        """Select these objects in the document, and nothing else."""

    def set_visible(self, keys: list[Hashable], visible: bool) -> None: ...

    def reorder(self, keys: list[Hashable], where: str) -> None:
        """Move them one step ``forward`` or ``backward``."""

    def rename(self, key: Hashable, name: str) -> None: ...

    def follow(self, refresh: Callable[[], None]) -> None:
        """Call ``refresh`` whenever the objects or the selection change."""


class SelectionPane(QDialog):
    """The list of objects with its check boxes and buttons."""

    def __init__(self, window: QWidget, source: SelectionSource) -> None:
        super().__init__(window, Qt.WindowType.Tool)
        self.setObjectName("SelectionPane")
        self.source = source
        self._rows: list[PaneRow] = []
        self._busy = False
        self.list = QListWidget(self)
        self.list.setEditTriggers(QListWidget.EditTrigger.NoEditTriggers)
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.btn_show, self.btn_hide = QPushButton(self), QPushButton(self)
        self.btn_up, self.btn_down = QPushButton(self), QPushButton(self)
        self.btn_rename = QPushButton(self)
        root = QVBoxLayout(self)
        root.addWidget(self.list)
        for buttons in (
            (self.btn_show, self.btn_hide, self.btn_rename),
            (self.btn_up, self.btn_down),
        ):
            line = QHBoxLayout()
            for button in buttons:
                button.setAutoDefault(False)
                line.addWidget(button)
            root.addLayout(line)
        self.btn_show.clicked.connect(lambda: self.set_all_visible(True))
        self.btn_hide.clicked.connect(lambda: self.set_all_visible(False))
        self.btn_up.clicked.connect(lambda: self.reorder("forward"))
        self.btn_down.clicked.connect(lambda: self.reorder("backward"))
        self.btn_rename.clicked.connect(self.rename)
        self.list.itemSelectionChanged.connect(self._select)
        self.list.itemChanged.connect(self._on_checked)
        self.list.itemDoubleClicked.connect(lambda _i: self.rename())
        self.resize(280, 340)
        self.retranslate_ui()
        source.follow(self.refresh)

    # -- the list ----------------------------------------------------------------------

    def _marked(self) -> list[PaneRow]:
        """The rows selected in the list, from the top down, whichever was clicked first."""
        return [self._rows[n] for n in sorted(map(self.list.row, self.list.selectedItems()))]

    def refresh(self) -> None:
        """List the objects again and mark the ones selected in the document.

        A hidden object cannot be selected there, so its row stays marked until the
        selection moves on.
        """
        if self._busy or not is_alive(self) or not self.isVisible():
            return
        marked = self._marked()
        selected = set(self.source.selected())
        if selected == {row.key for row in marked if row.visible is not False}:
            selected = {row.key for row in marked}
        self._fill(selected)

    def _fill(self, selected: set[Hashable]) -> None:
        rows, old = self.source.rows(), self._rows
        self._rows = rows
        self.list.blockSignals(True)
        if [(r.key, r.visible is None) for r in rows] != [(r.key, r.visible is None) for r in old]:
            self.list.clear()
            for _row in rows:
                self.list.addItem(QListWidgetItem())
        for n, row in enumerate(rows):
            item = self.list.item(n)
            item.setText(row.name)
            if row.visible is not None:  # also puts back the check of a refused change
                shown = Qt.CheckState.Checked if row.visible else Qt.CheckState.Unchecked
                item.setCheckState(shown)
            item.setSelected(row.key in selected)
        self.list.blockSignals(False)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        marked = self._marked()
        shown = [row.visible for row in self._rows if row.visible is not None]
        self.btn_show.setEnabled(False in shown)
        self.btn_hide.setEnabled(True in shown)
        self.btn_rename.setEnabled(len(marked) == 1 and marked[0].can_rename)
        stack = [row for row in self._rows if row.can_move]
        moving = [row for row in marked if row.can_move]
        # Rows already at that end of the list, together, have nowhere to go.
        self.btn_up.setEnabled(bool(moving) and moving != stack[: len(moving)])
        self.btn_down.setEnabled(bool(moving) and moving != stack[-len(moving) :])

    @contextmanager
    def _changing(self) -> Iterator[None]:
        """Make a change and keep the marked rows, whatever the document selects now."""
        keep = {row.key for row in self._marked()}
        self._busy = True
        try:
            yield
        finally:
            self._busy = False
            self._fill(keep)
            self._select()

    # -- what a person does ------------------------------------------------------------

    def _select(self) -> None:
        """Select in the document what is marked in the list."""
        self._busy = True
        try:
            self.source.select([row.key for row in self._marked() if row.visible is not False])
        finally:
            self._busy = False
        self._sync_buttons()

    def _on_checked(self, item: QListWidgetItem) -> None:
        key = self._rows[self.list.row(item)].key
        with self._changing():
            self.source.set_visible([key], item.checkState() == Qt.CheckState.Checked)

    def set_all_visible(self, visible: bool) -> None:
        keys = [row.key for row in self._rows if row.visible is (not visible)]
        if keys:
            with self._changing():
                self.source.set_visible(keys, visible)

    def reorder(self, where: str) -> None:
        """Move the marked objects one step ``forward`` (up the list) or ``backward``."""
        keys = [row.key for row in self._marked() if row.can_move]
        if keys:
            with self._changing():
                self.source.reorder(keys, where)

    def rename(self) -> None:
        marked = self._marked()
        if len(marked) != 1 or not marked[0].can_rename:
            return
        old = marked[0].name
        name, ok = QInputDialog.getText(self, safe_tr("重命名"), safe_tr("名称(&N):"), text=old)
        if ok and name.strip() and name.strip() != old:
            with self._changing():
                self.source.rename(marked[0].key, name.strip())

    # -- Qt ----------------------------------------------------------------------------

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self.refresh()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("选择和可见性"))
        self.btn_show.setText(safe_tr("全部显示"))
        self.btn_hide.setText(safe_tr("全部隐藏"))
        self.btn_up.setText(safe_tr("上移一层"))
        self.btn_down.setText(safe_tr("下移一层"))
        self.btn_rename.setText(safe_tr("重命名"))
        self.refresh()  # objects without a name of their own show a translated one


def open_selection_pane(window: Any, make_source: Callable[[], SelectionSource]) -> SelectionPane:
    """Show the window's Selection pane, made the first time it is asked for."""
    pane = getattr(window, "selection_pane", None)
    if pane is None or not is_alive(pane):
        pane = SelectionPane(window, make_source())
        window.selection_pane = pane
    pane.show()
    pane.raise_()
    pane.refresh()
    return pane


__all__ = ["PaneRow", "SelectionPane", "SelectionSource", "open_selection_pane"]
