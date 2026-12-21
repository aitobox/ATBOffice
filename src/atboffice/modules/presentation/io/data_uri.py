# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Decode RFC 2397 ``data:`` URIs used as picture media (issue #722)."""

from __future__ import annotations

import base64
import binascii
import logging
from urllib.parse import unquote_to_bytes

logger = logging.getLogger(__name__)

_EXT_BY_SUBTYPE = {
    "jpeg": "jpeg",
    "jpg": "jpeg",
    "pjpeg": "jpeg",
    "svg+xml": "svg",
    "x-emf": "emf",
    "x-wmf": "wmf",
    "x-icon": "ico",
    "vnd.microsoft.icon": "ico",
}


def decode_data_uri(uri: str) -> tuple[bytes, str] | None:
    """Return ``(bytes, extension)`` for a ``data:`` URI, or ``None`` if it is not one.

    A malformed base64 payload is logged and returns ``None`` so the caller can
    fall back to its normal handling instead of writing a corrupt part.
    """
    if not uri.startswith("data:") or "," not in uri:
        return None
    header, payload = uri[5:].split(",", 1)
    params = header.split(";")
    mime = (params[0] or "text/plain").strip().lower()
    is_b64 = any(p.strip().lower() == "base64" for p in params[1:])
    try:
        data = base64.b64decode(payload, validate=True) if is_b64 else unquote_to_bytes(payload)
    except (binascii.Error, ValueError):
        logger.warning("Ignoring a malformed data: URI picture source", exc_info=True)
        return None
    subtype = mime.split("/", 1)[-1] if "/" in mime else "png"
    ext = _EXT_BY_SUBTYPE.get(subtype, subtype if subtype.isalnum() else "png")
    return data, ext


_CT_BY_EXT = {
    "svg": "image/svg+xml",
    "emf": "image/x-emf",
    "wmf": "image/x-wmf",
    "ico": "image/x-icon",
}


def image_content_type(ext: str) -> str:
    """The OPC content type for a picture part with extension ``ext``."""
    return _CT_BY_EXT.get(ext, f"image/{ext}")
