# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text that flows around a floating object while it is dragged (#839).

The document is not changed before the button is released. Each step puts the object at
the pointer, lays the pages out for display, and puts it back.
"""

from __future__ import annotations

import copy
import logging
import time
from typing import Any

from PySide6.QtCore import QObject, QTimer

from atboffice.modules.writer.layout.pagination import PaginationResult, paginate_document
from atboffice.modules.writer.models.drawing import WrapMode
from atboffice.modules.writer.views import float_edit

logger = logging.getLogger(__name__)

_MIN_INTERVAL_MS = 40
#: A document whose layout takes longer than this shows only the outline while dragging.
_TOO_SLOW_MS = 250.0
_WRAPS_TEXT = (WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.THROUGH, WrapMode.TOP_BOTTOM)


class FloatReflow(QObject):
    """Throttled layout preview for the canvas's drag in progress."""

    def __init__(self, canvas: Any) -> None:
        super().__init__(canvas)
        self._canvas = canvas
        self._base: PaginationResult | None = None  # the pages as they were at the press
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._step)
        self._cost_ms = 0.0

    @property
    def active(self) -> bool:
        return self._base is not None

    def pointer_moved(self, page_idx: int) -> None:
        """The dragged object follows the pointer, now on page ``page_idx``."""
        canvas = self._canvas
        drag = canvas._float_drag
        if drag is None or drag.handle is not None or self._cost_ms > _TOO_SLOW_MS:
            return
        fp = getattr(drag.item, "float_pr", None)
        if fp is None or fp.wrap not in _WRAPS_TEXT or canvas.hf_edit_kind is not None:
            return
        if canvas._float_more:
            return  # several objects move together: outline only
        if page_idx != drag.page_index:
            self._show_base()  # dropping there re-anchors it; until then show it unmoved
            return
        if not self._timer.isActive():
            self._timer.start(max(_MIN_INTERVAL_MS, int(self._cost_ms * 1.5)))

    def _step(self) -> None:
        canvas = self._canvas
        drag = canvas._float_drag
        if drag is None or drag.current is None:
            self.finish()
            return
        item, doc = drag.item, canvas.doc
        saved = item.float_pr
        started = time.perf_counter()
        try:
            item.float_pr = copy.deepcopy(saved)
            dx = drag.current.x() - drag.start.x()
            dy = drag.current.y() - drag.start.y()
            float_edit.apply_move(item, drag.box[0], drag.box[1], dx, dy)
            pages = paginate_document(doc)
        except Exception:
            logger.exception("Could not lay out the drag preview; showing the outline only")
            self._cost_ms = _TOO_SLOW_MS + 1.0
            return
        finally:
            item.float_pr = saved
        self._cost_ms = (time.perf_counter() - started) * 1000.0
        if self._base is None:
            self._base = canvas.pagination
        self._show(pages)

    def _show(self, pages: PaginationResult) -> None:
        self._canvas.pagination = pages
        self._canvas._invalidate_page_geom_cache()
        self._canvas.viewport().update()

    def _show_base(self) -> None:
        self._timer.stop()
        if self._base is not None:
            base, self._base = self._base, None
            self._show(base)

    def finish(self) -> None:
        """Show the document's own layout again, before the drop is applied or cancelled."""
        self._show_base()
        self._cost_ms = 0.0
