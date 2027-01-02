# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The pictures of a diagram: ``sa["pictures"]``, by the id of the item they belong to (#1362)."""

from __future__ import annotations

import base64
import binascii
import logging
from typing import Any

from atboffice.modules.presentation.models.shape import Fill

logger = logging.getLogger(__name__)


def kept_picture(fill: Fill) -> dict[str, Any]:
    """``fill`` with its picture, in plain values like the rest of ``sa``."""
    return {"fill": fill.to_dict(), "data": base64.b64encode(fill.image_bytes or b"").decode()}


def picture_fill(picture: dict[str, Any]) -> Fill:
    """The fill :func:`kept_picture` was given."""
    fill = Fill.from_dict(picture.get("fill"))
    try:
        fill.image_bytes = base64.b64decode(str(picture.get("data") or ""), validate=True) or None
    except (binascii.Error, ValueError):
        logger.warning("A picture of a diagram cannot be read", exc_info=True)
    return fill


__all__ = ["kept_picture", "picture_fill"]
