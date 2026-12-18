# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture image adjustments and object effects shared by painting and DOCX IO (#514).

Brightness and contrast are in ``[-1, 1]`` (0 = unchanged), matching the Picture
toolbar; the colour mode is ``auto``, ``gray``, ``bw`` or ``washout``. In DrawingML
they are ``a:lum bright/contrast`` (thousandths of a percent), ``a:grayscl`` and
``a:biLevel`` inside ``a:blip``; Word's Washout is ``lum bright=70000 contrast=-70000``.
"""

from __future__ import annotations

from PySide6.QtGui import QImage

# Re-exported: these live with the model so DOCX IO can read them (#704).
from atboffice.modules.writer.models.picture_style import (
    DEFAULT_SHADOW,
    color_mode,
    has_adjustments,
    picture_adjustments,
    shadow_spec,
)

WASHOUT = (0.7, -0.7)

__all__ = [
    "DEFAULT_SHADOW",
    "WASHOUT",
    "apply_adjustments",
    "color_mode",
    "has_adjustments",
    "picture_adjustments",
    "shadow_spec",
]


def _lut(brightness: float, contrast: float) -> bytes:
    if contrast >= 0:
        factor = 1.0 / max(0.01, 1.0 - min(contrast, 0.99))
    else:
        factor = 1.0 + max(contrast, -1.0)
    shift = brightness * 255.0
    out = bytearray(256)
    for v in range(256):
        out[v] = max(0, min(255, int(round((v - 127.5) * factor + 127.5 + shift))))
    return bytes(out)


def apply_adjustments(image: QImage, brightness: float, contrast: float, mode: str) -> QImage:
    """Return a copy of ``image`` with the colour mode, brightness and contrast applied."""
    if mode == "washout":
        brightness, contrast = brightness + WASHOUT[0], contrast + WASHOUT[1]
    src = image.convertToFormat(QImage.Format.Format_ARGB32)
    alpha = src.convertToFormat(QImage.Format.Format_Alpha8)
    if mode in ("gray", "bw"):
        src = src.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(
            QImage.Format.Format_ARGB32
        )
    lut = _lut(brightness, contrast)
    if mode == "bw":
        lut = bytes(255 if v >= 128 else 0 for v in lut)
    width, height = src.width(), src.height()
    stride = src.bytesPerLine()
    buf = bytearray(src.constBits().tobytes()[: stride * height])
    adjusted = bytearray(buf.translate(lut))
    adjusted[3::4] = buf[3::4]  # Format_ARGB32 is B, G, R, A in memory: keep alpha
    out = QImage(bytes(adjusted), width, height, stride, QImage.Format.Format_ARGB32).copy()
    out.setAlphaChannel(alpha)
    return out
