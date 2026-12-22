# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Page Layout > Background: a picture tiled behind a worksheet's cells (#768).

Excel keeps it as ``<picture r:id>`` in the worksheet, pointing at an image part.
The model holds it in ``sheet.extra["background"]`` as ``{"data", "mime"}``; a
change sets ``sheet.extra["background_changed"]`` so a save rewrites the reference.
"""

from __future__ import annotations

from typing import Any

#: Image types Excel accepts as a sheet background, by file signature.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"BM", "image/bmp"),
)

#: File extension of each image type, for the media part a save writes.
MEDIA_EXT: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpeg",
    "image/gif": "gif",
    "image/bmp": "bmp",
}


def image_mime(data: bytes) -> str | None:
    """Return the MIME type of a PNG, JPEG, GIF or BMP image, or None for anything else."""
    for magic, mime in _SIGNATURES:
        if data.startswith(magic):
            return mime
    return None


def background_of(sheet: Any) -> dict[str, Any] | None:
    """The sheet's background picture ``{"data", "mime"}``, or None."""
    extra = getattr(sheet, "extra", None)
    bg = extra.get("background") if isinstance(extra, dict) else None
    return bg if isinstance(bg, dict) and bg.get("data") else None


def set_background(sheet: Any, background: dict[str, Any] | None) -> None:
    """Set (or with None remove) the sheet's background picture and mark it for saving."""
    if background:
        sheet.extra["background"] = dict(background)
    else:
        sheet.extra.pop("background", None)
    sheet.extra["background_changed"] = True
    sheet.dirty = True
