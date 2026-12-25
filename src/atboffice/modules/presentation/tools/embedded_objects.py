# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Embedded and linked files (OLE objects) on a slide, and the picture that stands for them.

``Shape.ole`` describes the object: ``prog_id``, ``name`` (the file's), ``icon``, and either
``key`` (its bytes in the deck's media map) or ``link`` (the address of the linked file).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen

from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.tools import placement
from atboffice.modules.presentation.tools.pictures import media_key, unique_shape_id

_OOXML = "application/vnd.openxmlformats-officedocument."
#: Extension -> (ProgID, content type). Office opens the object by its ProgID.
OBJECT_TYPES: dict[str, tuple[str, str]] = {
    "xlsx": ("Excel.Sheet.12", _OOXML + "spreadsheetml.sheet"),
    "xlsm": (
        "Excel.SheetMacroEnabled.12",
        "application/vnd.ms-excel.sheet.macroEnabled.12",
    ),
    "docx": ("Word.Document.12", _OOXML + "wordprocessingml.document"),
    "docm": (
        "Word.DocumentMacroEnabled.12",
        "application/vnd.ms-word.document.macroEnabled.12",
    ),
    "pptx": ("PowerPoint.Show.12", _OOXML + "presentationml.presentation"),
    "ppsx": ("PowerPoint.SlideShow.12", _OOXML + "presentationml.slideshow"),
    "xls": ("Excel.Sheet.8", "application/vnd.ms-excel"),
    "doc": ("Word.Document.8", "application/msword"),
    "ppt": ("PowerPoint.Show.8", "application/vnd.ms-powerpoint"),
}
#: These hold an Open XML package; the others are OLE compound files themselves.
PACKAGE_TYPES = frozenset({"xlsx", "xlsm", "docx", "docm", "pptx", "ppsx"})

_ACCENTS = {"x": "#217346", "d": "#2B579A", "p": "#B7472A"}
_ICON_W, _ICON_H = 96.0, 72.0  # points
_MAX_FRAME = 2000.0  # points; a larger frame gets a picture of this size


def object_type(name: str) -> str | None:
    """The key of ``OBJECT_TYPES`` for a file name; None when it cannot be an object."""
    ext = Path(name).suffix.lstrip(".").lower()
    return ext if ext in OBJECT_TYPES else None


def object_picture(name: str, frame: tuple[float, float] | None = None) -> bytes:
    """PNG picture of a document with its file name below, shown in place of the object.

    With ``frame`` (width and height in points) the document stands in the middle of a
    see-through picture of that shape, so it is not stretched.
    """
    scale = 4.0
    width, height = _ICON_W, _ICON_H
    if frame is not None:
        width, height = (min(max(side, 1.0), _MAX_FRAME) for side in frame)
        scale = 2.0
    img = QImage(
        max(1, int(width * scale)), max(1, int(height * scale)), QImage.Format.Format_ARGB32
    )
    img.fill(QColor("#FFFFFF") if frame is None else Qt.GlobalColor.transparent)
    painter = QPainter(img)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(scale, scale)
        if frame is not None:
            fit = min(1.0, width / _ICON_W, height / _ICON_H)
            painter.translate((width - _ICON_W * fit) / 2, (height - _ICON_H * fit) / 2)
            painter.scale(fit, fit)
        ext = Path(name).suffix.lstrip(".").lower()
        accent = QColor(_ACCENTS.get(ext[:1], "#605E5C"))
        painter.setPen(QPen(QColor("#8A8886"), 1.0))
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawRect(QRectF(34, 6, 28, 38))
        painter.fillRect(QRectF(30, 22, 36, 15), accent)
        if QGuiApplication.instance() is not None:  # text needs the font database
            font = painter.font()
            font.setPixelSize(10)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(QRectF(30, 22, 36, 15), Qt.AlignmentFlag.AlignCenter, ext.upper())
            font.setBold(False)
            painter.setFont(font)
            painter.setPen(QColor("#000000"))
            label = painter.fontMetrics().elidedText(
                Path(name).name, Qt.TextElideMode.ElideMiddle, int(_ICON_W) - 4
            )
            painter.drawText(QRectF(0, 50, _ICON_W, 16), Qt.AlignmentFlag.AlignCenter, label)
    finally:
        painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buffer, "PNG")
    return bytes(buffer.data().data())


def object_shape(presentation: Any, slide: Any, path: Path, link: bool) -> Shape:
    """A shape for the file at ``path``, embedded or linked. Raises OSError / ValueError."""
    ext = object_type(path.name)
    if ext is None:
        raise ValueError(f"{path.name} cannot be inserted as an object")
    data = path.read_bytes()  # also proves that a linked file is there
    media = presentation.props.setdefault("_media_map", {})
    picture = media_key(presentation, "png")
    media[picture] = object_picture(path.name)
    ole: dict[str, Any] = {"prog_id": OBJECT_TYPES[ext][0], "name": path.name, "icon": True}
    if link:
        ole["link"] = path.resolve().as_uri()
    else:
        ole["key"] = media_key(presentation, ext)
        media[ole["key"]] = data
    x, y, w, h = placement.picture_box(presentation, slide, _ICON_W, _ICON_H)
    sid = unique_shape_id(slide, "obj")
    return Shape(
        id=sid,
        type="image",
        name=f"Object {sid.split('_')[-1]}",
        x=x,
        y=y,
        w=w,
        h=h,
        media=picture,
        ole=ole,
        fill=Fill.none(),
        line=Line.none(),
    )


__all__ = [
    "OBJECT_TYPES",
    "PACKAGE_TYPES",
    "object_picture",
    "object_shape",
    "object_type",
]
