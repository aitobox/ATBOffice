# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Pages of a document as PDF or pictures, with no print dialog and no window.

Each editor describes its pages with a :class:`PageSource`, painted by the code
that prints them; this module turns pages into files. The Control layer finds an
editor's source by its dotted name (:mod:`atboffice.control.export`), so it
works the same for a document on screen and for one opened headlessly.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtPrintSupport import QPrinter

from atboffice.ui.printing.printer_setup import begin_points_painter, configure_page, new_page

#: Pictures larger than this in either direction are refused rather than half drawn.
MAX_IMAGE_SIDE = 20000


class PageSource(Protocol):
    """The pages of one document, numbered as the person knows them (from 1)."""

    def numbers(self) -> list[int]:
        """The pages an export covers, in order."""
        ...

    def size(self, number: int) -> tuple[float, float]:
        """Width and height of a page in points."""
        ...

    def paint(self, painter: QPainter, number: int) -> None:
        """Paint a page; the painter's units are points from its top-left corner."""
        ...

    def close(self) -> None:
        """Let go of whatever painting needed."""
        ...


def write_pdf(source: PageSource, target: Path, numbers: Sequence[int]) -> None:
    """Write the pages ``numbers`` to ``target`` as one vector PDF.

    Raises:
        OSError: No PDF was written (the printer engine fails silently).
    """
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(target))
    configure_page(printer, *source.size(numbers[0]))
    painter = begin_points_painter(printer)
    if not painter.isActive():
        raise OSError(f"Could not write {target.name}")
    try:
        for position, number in enumerate(numbers):
            if position:
                new_page(printer, *source.size(number))
            painter.save()
            source.paint(painter, number)
            painter.restore()
    finally:
        painter.end()
    if not target.is_file() or target.stat().st_size == 0:
        raise OSError(f"Could not write {target.name}")


def write_png(source: PageSource, target: Path, number: int, dpi: int) -> None:
    """Write one page to ``target`` as a PNG picture at ``dpi``.

    Raises:
        ValueError: The picture would be too large.
        OSError: It could not be written.
    """
    width, height = source.size(number)
    scale = dpi / 72.0
    pixels = max(1, round(width * scale)), max(1, round(height * scale))
    if max(pixels) > MAX_IMAGE_SIDE:
        raise ValueError(f"A {pixels[0]} x {pixels[1]} picture is too large; use a lower dpi")
    image = QImage(*pixels, QImage.Format.Format_ARGB32_Premultiplied)
    if image.isNull():
        raise OSError("Not enough memory for the picture")
    image.fill(QColor("#FFFFFF"))
    # 72 logical dpi, as the printer has, so a point is a point for every font;
    # the painter's scale supplies the resolution.
    dots = round(72.0 / 0.0254)
    image.setDotsPerMeterX(dots)
    image.setDotsPerMeterY(dots)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.scale(scale, scale)
        source.paint(painter, number)
    finally:
        painter.end()
    dots = round(dpi / 0.0254)
    image.setDotsPerMeterX(dots)
    image.setDotsPerMeterY(dots)
    if not image.save(str(target), "PNG"):
        raise OSError(f"Could not write {target.name}")
