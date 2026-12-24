# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What Quire's Selection pane lists: the objects of a page and its floating tables (#871)."""

from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import TYPE_CHECKING, Any

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands.objects import anchored_objects, object_kind
from atboffice.modules.writer.models.document import Table
from atboffice.modules.writer.models.position import DocPos
from atboffice.ui.panes.selection_pane import PaneRow, SelectionPane, open_selection_pane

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


class QuireSelectionSource:
    """The objects on the caret's page. A row's key is the ``id()`` of its object."""

    def __init__(self, window: QuireWindow) -> None:
        self.window = window
        self._targets: dict[Hashable, Any] = {}  # the object or table of each key
        self._shown: tuple[int, Any] | None = None  # the page listed, and the caret then

    @property
    def canvas(self) -> Any:
        return self.window.writer_view.canvas_view

    def _page(self) -> int:
        """The page of the selected object, else the caret's.

        Hiding the selected object ends its selection; its page stays listed until the
        caret moves.
        """
        chosen = self.canvas._selected_float_box()
        controller = self.canvas.controller
        caret = controller.pos
        if chosen is not None:
            page = int(chosen[0])
        elif self._shown is not None and self._shown[1] == caret:
            page = self._shown[0]
        else:
            page = int(controller.pos_to_canvas(caret)[0])
        self._shown = (page, caret)
        return page

    def rows(self) -> list[PaneRow]:
        self._targets = {}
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
        tables = [
            frag.table_layout.table
            for region in page.regions
            for column in region.columns
            for frag in column.fragments
            if frag.table_layout is not None
            and getattr(getattr(frag.table_layout, "table", None), "tbl_pr", None) is not None
            and frag.table_layout.table.tbl_pr.tblp is not None
        ]
        self._targets = {id(t): t for t in [*found, *tables]}
        rows = [
            PaneRow(id(i), i.name or safe_tr(_KIND_NAMES[object_kind(i)]), not i.hidden)
            for i in found
        ]
        name = safe_tr("表格")
        for n, table in enumerate(tables, 1):
            rows.append(PaneRow(id(table), f"{name} {n}", None, can_rename=False, can_move=False))
        return rows

    def selected(self) -> list[Hashable]:
        return [id(i) for i in self.canvas.selected_floats()]

    def select(self, keys: list[Hashable]) -> None:
        """Select the objects; a table is chosen by putting the caret in its first cell."""
        canvas = self.canvas
        targets = [self._targets[k] for k in keys]
        tables = [t for t in targets if isinstance(t, Table)]
        if tables:
            first = tables[0].rows[0].cells[0].blocks[0]
            canvas.select_float(None, None)
            canvas.controller.set_pos(DocPos(first.id, 0))
            return
        boxes = [canvas._object_box(t, self._page()) for t in targets]
        canvas._select_many([(b[0], t) for b, t in zip(boxes, targets, strict=True) if b])

    def _numbers(self, keys: list[Hashable]) -> list[int]:
        """The numbers ``quire.object`` commands name the objects by."""
        found = enumerate(anchored_objects(self.canvas.doc))
        return [i for i, (_p, item) in found if id(item) in keys]

    def set_visible(self, keys: list[Hashable], visible: bool) -> None:
        params = {"objects": self._numbers(keys), "visible": visible}
        self.window.run_command("quire.object.set_visible", params)

    def reorder(self, keys: list[Hashable], where: str) -> None:
        params = {"objects": self._numbers(keys), "where": where}
        self.window.run_command("quire.object.reorder", params)

    def rename(self, key: Hashable, name: str) -> None:
        params = {"object": self._numbers([key])[0], "name": name}
        self.window.run_command("quire.object.rename", params)

    def follow(self, refresh: Callable[[], None]) -> None:
        # The window runs these when the caret or the document changes.
        self.window.ribbon_syncs.append((self.canvas, refresh))
        self.canvas.float_selected.connect(lambda _item: refresh())


def show_selection_pane(window: QuireWindow) -> SelectionPane:
    return open_selection_pane(window, lambda: QuireSelectionSource(window))


__all__ = ["QuireSelectionSource", "show_selection_pane"]
