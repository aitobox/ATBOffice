# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern shape clipboard on the system clipboard.

Copied shapes travel as JSON under a private MIME type, together with the bytes of
every picture or media part they use, so they can be pasted into another Lectern
window (or another ATBOffice process). The payload also records the slide they came
from, so a paste offsets the copies only when it lands back on that same slide.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QByteArray, QMimeData

from atboffice.modules.presentation.models.shape import Shape, iter_shapes

SHAPES_MIME = "application/x-atboffice-lectern-shapes"
_FORMAT_VERSION = 1
PASTE_OFFSET = 12.0

# How many times each copied payload has been pasted back onto its own slide.
_paste_counts: dict[str, int] = {}


@dataclass
class ShapeClip:
    """Shapes read back from the clipboard, ready to be cloned onto a slide."""

    shapes: list[Shape]
    source_slide: str
    nonce: str
    cut: bool


def slide_token(slide: Any) -> str:
    """Identify ``slide`` for this process (two decks may share a slide id)."""
    return f"{os.getpid()}:{id(slide)}:{getattr(slide, 'id', '')}"


def _media_map(presentation: Any) -> dict[str, bytes]:
    props = getattr(presentation, "props", None)
    if not isinstance(props, dict):
        return {}
    media = props.setdefault("_media_map", {})
    return media if isinstance(media, dict) else {}


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def _replace_strings(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, dict):
        return {k: _replace_strings(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace_strings(v, mapping) for v in value]
    return value


def _fill_images(shape: Shape, out: list[str | None]) -> None:
    """Picture-fill bytes are not part of ``to_dict``; carry them alongside, in tree order."""
    data = shape.fill.image_bytes if shape.fill.type == "img" else None
    out.append(base64.b64encode(data).decode("ascii") if data else None)
    for kid in shape.kids or []:
        _fill_images(kid, out)


def _restore_fill_images(shape: Shape, images: list[Any]) -> None:
    encoded = images.pop(0) if images else None
    if isinstance(encoded, str) and shape.fill.type == "img":
        try:
            shape.fill.image_bytes = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            shape.fill.image_bytes = None
    for kid in shape.kids or []:
        _restore_fill_images(kid, images)


def _source_frames(shapes: list[Shape]) -> list[Any]:
    """Where each shape was loaded from, in tree order; the clipboard text cannot hold it."""
    return [shape.source_frame for shape in iter_shapes(shapes)]


# The nonce and source frames of the last copy, for pasting in this process (#912, #913).
_last_copy: tuple[str, list[Any]] = ("", [])


def _bytes_to_text(value: Any) -> str:
    if isinstance(value, bytes):  # a chart's workbook
        return base64.b64encode(value).decode("ascii")
    raise TypeError(f"{type(value).__name__} cannot be copied")


def _restore_workbooks(shapes: list[Shape]) -> None:
    for shape in iter_shapes(shapes):
        chart = shape.chart
        if isinstance(chart, dict) and isinstance(chart.get("embedded_workbook"), str):
            try:
                data = base64.b64decode(chart["embedded_workbook"], validate=True)
                chart["embedded_workbook"] = data
            except (binascii.Error, ValueError):
                del chart["embedded_workbook"]


def shapes_to_mime(
    shapes: list[Shape], presentation: Any, slide: Any, *, cut: bool = False, text: str = ""
) -> QMimeData:
    """Build clipboard data for ``shapes`` copied from ``slide`` of ``presentation``."""
    dicts = [sh.to_dict() for sh in shapes]
    source_media = _media_map(presentation)
    used = {s for s in _strings(dicts) if s in source_media}
    fill_images: list[str | None] = []
    for sh in shapes:
        _fill_images(sh, fill_images)
    payload = {
        "version": _FORMAT_VERSION,
        "nonce": uuid.uuid4().hex,
        "source_slide": slide_token(slide),
        "cut": bool(cut),
        "shapes": dicts,
        "fill_images": fill_images,
        "media": {key: base64.b64encode(source_media[key]).decode("ascii") for key in sorted(used)},
    }
    mime = QMimeData()
    encoded = json.dumps(payload, default=_bytes_to_text).encode("utf-8")
    mime.setData(SHAPES_MIME, QByteArray(encoded))
    global _last_copy
    _last_copy = (str(payload["nonce"]), _source_frames(shapes))
    if text:
        mime.setText(text)
    return mime


def _unique_media_key(media: dict[str, bytes], key: str) -> str:
    stem, dot, ext = key.rpartition(".")
    if not dot:
        stem, ext = key, "bin"
    n = 1
    while f"{stem}_pasted{n}.{ext}" in media:
        n += 1
    return f"{stem}_pasted{n}.{ext}"


def shapes_from_mime(mime: QMimeData | None, presentation: Any) -> ShapeClip | None:
    """Read copied shapes from ``mime``; their media is added to ``presentation``.

    Returns None when the clipboard holds no (readable) Lectern shapes. The data may
    come from another process, so anything malformed is rejected rather than trusted.
    """
    if mime is None or not mime.hasFormat(SHAPES_MIME):
        return None
    try:
        payload = json.loads(bytes(mime.data(SHAPES_MIME).data()).decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("version") != _FORMAT_VERSION:
        return None
    dicts = payload.get("shapes")
    if not isinstance(dicts, list) or not all(isinstance(d, dict) for d in dicts):
        return None

    target_media = _media_map(presentation)
    # Work on a copy so a payload whose shapes turn out unreadable adds no media.
    merged = dict(target_media)
    remap: dict[str, str] = {}
    raw_media = payload.get("media")
    if isinstance(raw_media, dict):
        for key, encoded in raw_media.items():
            if not isinstance(key, str) or not isinstance(encoded, str):
                continue
            try:
                data = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                continue
            existing = merged.get(key)
            if existing is None:
                merged[key] = data
            elif existing != data:
                new_key = _unique_media_key(merged, key)
                merged[new_key] = data
                remap[key] = new_key
    if remap:
        dicts = _replace_strings(dicts, remap)

    try:
        shapes = [Shape.from_dict(d) for d in dicts]
    except (TypeError, ValueError, AttributeError, KeyError):
        return None
    target_media.update(merged)
    images = payload.get("fill_images")
    images = list(images) if isinstance(images, list) else []
    for sh in shapes:
        _restore_fill_images(sh, images)
    _restore_workbooks(shapes)
    nonce, frames = _last_copy
    pasted = list(iter_shapes(shapes))
    if nonce and nonce == payload.get("nonce") and len(pasted) == len(frames):
        for sh, frame in zip(pasted, frames, strict=True):
            sh.source_frame = frame
    return ShapeClip(
        shapes=shapes,
        source_slide=str(payload.get("source_slide", "")),
        nonce=str(payload.get("nonce", "")),
        cut=bool(payload.get("cut", False)),
    )


def paste_offset(clip: ShapeClip, slide: Any) -> float:
    """Offset for this paste: none on another slide, cumulative on the source slide.

    Cut shapes come back in place the first time they are pasted on their own slide.
    """
    if clip.source_slide != slide_token(slide):
        return 0.0
    count = _paste_counts.get(clip.nonce, 0) + 1
    _paste_counts[clip.nonce] = count
    steps = count - 1 if clip.cut else count
    return PASTE_OFFSET * steps
