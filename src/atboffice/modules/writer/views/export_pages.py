# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A Quire document's pages, for PDF and picture export."""

from __future__ import annotations

import copy
from typing import Any

from PySide6.QtGui import QPainter


class QuirePages:
    """Paints with a canvas of its own over a copy of the document.

    The canvas is the one that draws the page on screen, so an export looks like
    the page; the copy keeps the person's view, caret and undo history out of it.
    """

    def __init__(self, session: Any, **_options: Any) -> None:
        from atboffice.modules.writer.views.canvas_view import WriterCanvasView

        self._canvas = WriterCanvasView(doc=copy.deepcopy(session.document))

    def numbers(self) -> list[int]:
        return list(range(1, len(self._canvas.pagination.pages) + 1))

    def _page(self, number: int) -> Any:
        return self._canvas.pagination.pages[number - 1]

    def size(self, number: int) -> tuple[float, float]:
        page = self._page(number)
        return float(page.width), float(page.height)

    def paint(self, painter: QPainter, number: int) -> None:
        self._canvas.render_page_to_painter(painter, self._page(number))

    def close(self) -> None:
        self._canvas.deleteLater()
