# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture image adjustments and object effects shared by painting and DOCX IO (#514).

Brightness and contrast are in ``[-1, 1]`` (0 = unchanged), matching the Picture
toolbar; the colour mode is ``auto``, ``gray``, ``bw`` or ``washout``. In DrawingML
they are ``a:lum bright/contrast`` (thousandths of a percent), ``a:grayscl`` and
``a:biLevel`` inside ``a:blip``; Word's Washout is ``lum bright=70000 contrast=-70000``.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QImage

WASHOUT = (0.7, -0.7)
DEFAULT_SHADOW: dict[str, Any] = {
    "blur": 2.0,
    "dist": 4.0,
    "alpha": 0.35,
    "color": "#000000",
    "angle": 45.0,
}


def color_mode(item: Any) -> str:
    """Effective colour mode of a picture: ``auto``, ``gray``, ``bw`` or ``washout``."""
    raw = getattr(item, "raw_data", None)
    mode = raw.get("color_mode") if isinstance(raw, dict) else None
    if mode in ("gray", "bw", "washout", "auto"):
        return str(mode)
    if getattr(item, "bw", False):
        return "bw"
    if getattr(item, "washout", False):
        return "washout"
    if getattr(item, "grayscale", False):
        return "gray"
    return "auto"


def shadow_spec(item: Any) -> dict[str, Any] | None:
    """The drop shadow of an object, or None when it has none."""
    raw = getattr(item, "raw_data", None)
    spec = raw.get("shadow") if isinstance(raw, dict) else None
    if isinstance(spec, dict):
        return {**DEFAULT_SHADOW, **spec}
    if getattr(item, "shadow", False):
        return dict(DEFAULT_SHADOW)
    return None


def picture_adjustments(item: Any) -> tuple[float, float, str]:
    """``(brightness, contrast, mode)`` to apply to the picture's pixels."""
    return (
        float(getattr(item, "brightness", 0.0) or 0.0),
        float(getattr(item, "contrast", 0.0) or 0.0),
        color_mode(item),
    )


def has_adjustments(item: Any) -> bool:
    b, c, mode = picture_adjustments(item)
    return abs(b) > 1e-6 or abs(c) > 1e-6 or mode != "auto"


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
