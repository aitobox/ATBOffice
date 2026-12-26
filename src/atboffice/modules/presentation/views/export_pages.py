# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A Lectern deck's slides, for PDF and picture export."""

from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainter

from atboffice.modules.presentation.printing import (
    PresentationPrintOptions,
    page_size,
    paint_slide,
)


class LecternPages:
    """Paints slides as printing does; page numbers are slide numbers.

    Drawing a slide resolves the styles it inherits, so a copy is drawn and the
    deck stays as it is. Hidden slides are left out unless asked for by number.
    """

    def __init__(self, session: Any, **_options: Any) -> None:
        deck = session.model
        self._deck = copy.copy(deck)
        self._deck.slides = copy.deepcopy(deck.slides)
        self._size = page_size(deck, PresentationPrintOptions())

    def numbers(self) -> list[int]:
        return [
            index + 1
            for index, slide in enumerate(self._deck.slides)
            if not getattr(slide, "hidden", False)
        ]

    def size(self, number: int) -> tuple[float, float]:
        return self._size

    def paint(self, painter: QPainter, number: int) -> None:
        paint_slide(
            painter, self._deck.slides[number - 1], self._deck, QRectF(0.0, 0.0, *self._size)
        )

    def total(self) -> int:
        """How many slides there are, hidden ones included."""
        return len(self._deck.slides)

    def close(self) -> None:
        """Nothing is kept between pages."""
