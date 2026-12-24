# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture Tools > Format edits that change the picture's pixels (#812).

Each takes encoded bytes and returns PNG bytes; :func:`replace_media` stores the
result as new media, so the original stays in the deck until Undo no longer needs it.
Only Qt GUI painting is used, so a picture of several megapixels takes well under a
second.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, qRgb

from atboffice.modules.presentation.models.media_item import MediaItem
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.tools.pictures import media_key

_SMOOTH = Qt.TransformationMode.SmoothTransformation
_ANY = Qt.AspectRatioMode.IgnoreAspectRatio
#: Longest side of the copy the background is looked for in.
_MASK_SIZE = 360


def decode(data: bytes) -> QImage:
    """``data`` as an ARGB image; raises ``ValueError`` when it is no picture Qt can read."""
    img = QImage.fromData(data)
    if img.isNull():
        raise ValueError("not an image")
    return img.convertToFormat(QImage.Format.Format_ARGB32)


def encode(img: QImage, fmt: str = "PNG", quality: int = -1) -> bytes:
    out = QByteArray()
    buffer = QBuffer(out)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(buffer, fmt, quality):
        raise ValueError(f"cannot write the picture as {fmt}")
    buffer.close()
    return bytes(out.data())


def _keep_alpha(result: QImage, original: QImage) -> QImage:
    out = result.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, original)
    painter.end()
    return out


def _resampled(img: QImage, factor: float, smooth_up: bool) -> QImage:
    w, h = max(1, round(img.width() / factor)), max(1, round(img.height() / factor))
    small = img.scaled(w, h, _ANY, _SMOOTH)
    mode = _SMOOTH if smooth_up else Qt.TransformationMode.FastTransformation
    return small.scaled(img.width(), img.height(), _ANY, mode)


def _amount(img: QImage, share: float) -> float:
    """A block size of ``share`` of the picture's longer side, at least two pixels."""
    return max(2.0, max(img.width(), img.height()) * share)


def blur(img: QImage) -> QImage:
    return _resampled(img, _amount(img, 0.02), True)


def soften(img: QImage) -> QImage:
    return _resampled(img, 2.0, True)


def mosaic(img: QImage) -> QImage:
    return _resampled(img, _amount(img, 0.03), False)


def pencil(img: QImage) -> QImage:
    """A pencil sketch: grey tones divided by their own blurred negative."""
    grey = img.convertToFormat(QImage.Format.Format_Grayscale8)
    negative = grey.copy()
    negative.invertPixels()
    negative = _resampled(negative.convertToFormat(QImage.Format.Format_RGB32), 6.0, True)
    out = grey.convertToFormat(QImage.Format.Format_RGB32)
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_ColorDodge)
    painter.drawImage(0, 0, negative)
    painter.end()
    return out


def photocopy(img: QImage) -> QImage:
    """Grey tones pushed towards black and white."""
    out = img.convertToFormat(QImage.Format.Format_Grayscale8)
    out = out.convertToFormat(QImage.Format.Format_Indexed8)
    table = []
    for rgb in out.colorTable():
        level = max(0, min(255, round(((rgb & 0xFF) - 118) * 3.2 + 128)))
        table.append(qRgb(level, level, level))
    out.setColorTable(table)
    return out


#: Artistic effects: key -> (Chinese name, painter)
ARTISTIC_EFFECTS: dict[str, tuple[str, Callable[[QImage], QImage]]] = {
    "blur": ("虚化", blur),
    "soften": ("柔化", soften),
    "mosaic": ("马赛克", mosaic),
    "pencil": ("铅笔素描", pencil),
    "photocopy": ("影印", photocopy),
}


def artistic(data: bytes, effect: str) -> bytes:
    img = decode(data)
    return encode(_keep_alpha(ARTISTIC_EFFECTS[effect][1](img), img))


def _background_mask(img: QImage, tolerance: int) -> tuple[QImage, int]:
    """Opaque where the picture stays; also how many pixels of the copy are background.

    Background is what can be reached from the edges through pixels that differ little
    from the edge colour they started at.
    """
    small = img
    if max(img.width(), img.height()) > _MASK_SIZE:
        small = img.scaled(_MASK_SIZE, _MASK_SIZE, Qt.AspectRatioMode.KeepAspectRatio, _SMOOTH)
    small = small.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = small.width(), small.height()
    px = memoryview(small.constBits()).cast("B")
    line = small.bytesPerLine()

    def colour(x: int, y: int) -> tuple[int, int, int]:
        at = y * line + x * 4
        return px[at], px[at + 1], px[at + 2]

    keep = bytearray(b"\xff") * (w * h)
    queue: deque[tuple[int, int, tuple[int, int, int]]] = deque()

    def visit(x: int, y: int, seed: tuple[int, int, int]) -> None:
        c = colour(x, y)
        if keep[y * w + x] and all(abs(a - b) <= tolerance for a, b in zip(c, seed)):
            keep[y * w + x] = 0
            queue.append((x, y, seed))

    corners = ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))
    seeds = [colour(x, y) for x, y in corners]
    for x in range(w):
        for seed in seeds:
            visit(x, 0, seed)
            visit(x, h - 1, seed)
    for y in range(h):
        for seed in seeds:
            visit(0, y, seed)
            visit(w - 1, y, seed)
    while queue:
        x, y, seed = queue.popleft()
        if x:
            visit(x - 1, y, seed)
        if x < w - 1:
            visit(x + 1, y, seed)
        if y:
            visit(x, y - 1, seed)
        if y < h - 1:
            visit(x, y + 1, seed)
    mask = QImage(bytes(keep), w, h, w, QImage.Format.Format_Alpha8).copy()
    return mask, keep.count(0)


def remove_background(data: bytes, tolerance: int = 36) -> bytes:
    """Make the area around the subject transparent.

    Raises ``ValueError`` when nothing at the edges looks like a background, or
    when everything does.
    """
    img = decode(data)
    mask, gone = _background_mask(img, tolerance)
    if gone == 0 or gone == mask.width() * mask.height():
        raise ValueError("no background found")
    mask = mask.scaled(img.width(), img.height(), _ANY, _SMOOTH)
    out = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(out)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(0, 0, mask)
    painter.end()
    return encode(out)


def compress(
    data: bytes, width_pt: float, height_pt: float, ppi: int, crop: dict[str, float] | None
) -> tuple[bytes, str] | None:
    """The picture at ``ppi`` for the size it is shown at, without its cropped parts.

    Returns ``(bytes, extension)``, or None when that would not make it clearly smaller.
    """
    img = decode(data)
    if crop:
        w, h = img.width(), img.height()
        left, top = float(crop.get("l", 0) or 0), float(crop.get("t", 0) or 0)
        right, bottom = float(crop.get("r", 0) or 0), float(crop.get("b", 0) or 0)
        if min(left, top, right, bottom) >= 0:
            img = img.copy(
                QRect(
                    round(left * w),
                    round(top * h),
                    max(1, round((1 - left - right) * w)),
                    max(1, round((1 - top - bottom) * h)),
                )
            )
    target_w, target_h = round(width_pt / 72 * ppi), round(height_pt / 72 * ppi)
    if 0 < target_w < img.width() and 0 < target_h < img.height():
        img = img.scaled(target_w, target_h, _ANY, _SMOOTH)
    opaque = not data.startswith(b"\x89PNG") or not _has_transparency(img)
    out = encode(img.convertToFormat(QImage.Format.Format_RGB32), "JPG", 85) if opaque else None
    ext = "jpg"
    if out is None:
        out, ext = encode(img), "png"
    # Encoding again always costs a little quality, so it has to be worth it.
    return (out, ext) if len(out) < 0.9 * len(data) else None


def _has_transparency(img: QImage) -> bool:
    alpha = img.convertToFormat(QImage.Format.Format_Alpha8)
    row = alpha.bytesPerLine()
    bits = bytes(alpha.constBits())
    return any(min(bits[y * row : y * row + alpha.width()]) < 255 for y in range(alpha.height()))


def replace_media(pres: Any, shape: Shape, data: bytes, ext: str = "png") -> None:
    """Show ``data`` in ``shape``; its size, crop and effects stay."""
    key = media_key(pres, ext)
    pres.props["_media_map"][key] = data
    shape.media = key
    if shape.media_item is not None:
        shape.media_item = MediaItem(
            media_type="image", media_path=key, poster_path=key, poster_bytes=data
        )
    shape.clr_change = None


#: ``Presentation.props`` key: picture shown -> the one it was made from and how.
PICTURE_SOURCES = "_picture_sources"


def effects_of(pres: Any, shape: Shape) -> dict[str, Any]:
    """The picture's artistic ``effect`` ("" for none), ``background`` and ``source``.

    Known while the presentation is open: the file holds the changed pixels only.
    """
    made = pres.props.get(PICTURE_SOURCES, {}).get(shape.media or "")
    return dict(made) if made else {"source": shape.media, "effect": "", "background": False}


def apply_effects(
    pres: Any, shape: Shape, data: bytes, rendered: bytes, how: dict[str, Any]
) -> None:
    """Show ``rendered``, made as ``how`` says from the picture ``data``."""
    source = how["source"] or media_key(pres, "png")
    pres.props["_media_map"].setdefault(source, data)
    replace_media(pres, shape, rendered)
    if how["effect"] or how["background"]:
        pres.props.setdefault(PICTURE_SOURCES, {})[shape.media] = {**how, "source": source}


def fit_rect(old: QRectF, px_w: int, px_h: int) -> QRectF:
    """The largest rectangle of the new picture's shape, centred in the old one."""
    scale = min(old.width() / max(1, px_w), old.height() / max(1, px_h))
    w, h = px_w * scale, px_h * scale
    return QRectF(old.center().x() - w / 2, old.center().y() - h / 2, w, h)


__all__ = [
    "ARTISTIC_EFFECTS",
    "apply_effects",
    "effects_of",
    "artistic",
    "compress",
    "fit_rect",
    "remove_background",
    "replace_media",
]
