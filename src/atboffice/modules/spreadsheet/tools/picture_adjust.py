# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture Tools > Adjust: brightness, contrast, recolouring and artistic effects (#852)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.tools.picture_effects import (
    artistic,
    decode,
    encode,
    remove_background,
)

_MODE = QPainter.CompositionMode


def _painted(img: QImage, color: QColor, mode: QPainter.CompositionMode) -> QImage:
    """``img`` with ``color`` blended over it; transparent parts stay transparent."""
    out = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(out)
    painter.setCompositionMode(mode)
    painter.fillRect(out.rect(), color)
    painter.setCompositionMode(_MODE.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, img)
    painter.end()
    return out


def _gray(img: QImage) -> QImage:
    out = img.convertToFormat(QImage.Format.Format_Grayscale8)
    return _with_alpha(out, img)


def _with_alpha(img: QImage, original: QImage) -> QImage:
    out = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(out)
    painter.setCompositionMode(_MODE.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, original)
    painter.end()
    return out


def _toward(level: int, amount: float) -> QColor:
    return QColor(level, level, level, round(255 * min(1.0, amount)))


def _contrast(img: QImage, percent: int) -> QImage:
    if percent < 0:  # towards middle grey
        return _painted(img, _toward(128, -percent / 100), _MODE.CompositionMode_SourceOver)
    # Hard light with the picture itself steepens the tones around middle grey.
    top = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    out = top.copy()
    painter = QPainter(out)
    painter.setCompositionMode(_MODE.CompositionMode_HardLight)
    painter.setOpacity(percent / 100)
    painter.drawImage(0, 0, top)
    painter.end()
    return _with_alpha(out, img)


def _recolor(img: QImage, name: str) -> QImage:
    if name == "washout":
        return _painted(img, _toward(255, 0.7), _MODE.CompositionMode_SourceOver)
    gray = _gray(img)
    if name == "sepia":
        return _painted(gray, QColor(240, 210, 165), _MODE.CompositionMode_Multiply)
    if name == "black_white":
        mono = gray.convertToFormat(QImage.Format.Format_RGB32)
        for _ in range(6):  # each pass doubles the slope around middle grey
            mono = _contrast(mono, 100)
        return _with_alpha(mono, img)
    return gray


def _cropped(img: QImage, crop: Sequence[float]) -> QImage:
    """``img`` less the fractions (left, top, right, bottom) cut from its edges."""
    left, top, right, bottom = crop
    w, h = img.width(), img.height()
    x, y = min(w - 1, round(left * w)), min(h - 1, round(top * h))
    return img.copy(
        x, y, max(1, round((1 - left - right) * w)), max(1, round((1 - top - bottom) * h))
    )


def adjusted(data: bytes, settings: dict[str, Any]) -> bytes:
    """PNG bytes of the picture ``data`` with ``settings`` applied to it.

    Raises ``ValueError`` when ``data`` is no picture Qt can read.
    """
    if settings.get("remove_background"):
        data = remove_background(data)
    img = decode(data)
    if settings.get("crop"):
        img = _cropped(img, settings["crop"])
    if settings.get("recolor"):
        img = _recolor(img, str(settings["recolor"]))
    brightness = int(settings.get("brightness") or 0)
    if brightness:
        level = 255 if brightness > 0 else 0
        img = _painted(img, _toward(level, abs(brightness) / 100), _MODE.CompositionMode_SourceOver)
    if settings.get("contrast"):
        img = _contrast(img, int(settings["contrast"]))
    out = encode(img.convertToFormat(QImage.Format.Format_ARGB32))
    return artistic(out, str(settings["effect"])) if settings.get("effect") else out
