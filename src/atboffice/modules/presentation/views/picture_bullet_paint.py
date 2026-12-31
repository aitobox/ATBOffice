# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture bullets (``a:buBlip``) in the text of a slide (#1327)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QPixmap, QTextCharFormat, QTextCursor, QTextDocument, QTextImageFormat

from atboffice.modules.presentation.io.text_picture_fill import picture_layout
from atboffice.modules.presentation.views.background_renderer import decoded_picture
from atboffice.modules.presentation.views.text_picture_brush import faded_picture

#: What a picture bullet is in the text of a document: Qt's character for an inline picture.
PICTURE_PREFIX = "\ufffc"
# PowerPoint 2010 shows a square picture 19.6 pt high beside text of 28 pt.
_HEIGHT = 0.7
_GAP = 0.03  # between a picture that is wider than the indent and its text


def bullet_picture(bullet: Any, media: Mapping[str, bytes]) -> QPixmap | None:
    """The picture of a bullet, or None when it is missing or cannot be read."""
    pic = bullet.get("pic") if isinstance(bullet, dict) else None
    data = media.get(pic["media"]) if pic else None
    decoded = decoded_picture(data) if data else None
    if not pic or decoded is None:
        return None
    layout = picture_layout(str(pic["xml"]))
    if layout is not None and layout.alpha < 1.0:
        return faded_picture(decoded[0], layout.alpha)
    return decoded[0]


def bullet_picture_size(bullet: Any, text_size: float, scale: float = 1.0) -> float:
    """The height of a picture bullet beside text of ``text_size`` points, already scaled."""
    pic = (bullet.get("pic") if isinstance(bullet, dict) else None) or {}
    if pic.get("pts"):
        return float(pic["pts"]) * scale * _HEIGHT
    return text_size * float(pic.get("pct") or 1.0) * _HEIGHT


def insert_picture_bullet(
    cursor: QTextCursor,
    bullet: Any,
    char_format: QTextCharFormat,
    height: float,
    hang: float,
    picture: QPixmap | None = None,
    visible: bool = True,
) -> int:
    """Insert a picture bullet and what leads to the text; how many characters that is.

    Without ``picture``, or when it is not ``visible``, it only takes up its place. The text
    starts after ``hang``, or right after a picture that is wider than that.
    """
    width = height
    if picture is not None and picture.height() > 0:
        width = height * picture.width() / picture.height()
    shown = picture if visible else None
    if shown is None:
        shown = QPixmap(1, 1)
        shown.fill(Qt.GlobalColor.transparent)
    name = f"bullet:{shown.cacheKey()}"
    cursor.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), shown)
    fmt = QTextImageFormat()
    fmt.setName(name)
    fmt.setHeight(height)
    tab = width < hang
    fmt.setWidth(width if tab else width + _GAP * height)
    cursor.insertImage(fmt)
    if tab:
        cursor.insertText("\t", char_format)
    return 2 if tab else 1
