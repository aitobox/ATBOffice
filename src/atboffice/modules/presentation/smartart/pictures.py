# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The pictures of a diagram: ``sa["pictures"]``, by the id of the item they belong to (#1362)."""

from __future__ import annotations

import base64
import binascii
import logging
from collections.abc import Iterator
from typing import Any

from atboffice.modules.presentation.io.pptx_common import _get_child, _get_children, _local_tag
from atboffice.modules.presentation.models.shape import Fill
from atboffice.vfs import etree as ET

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


def picture_slots(data: ET.Element | None, layout: ET.Element | None) -> set[str]:
    """The ids of the shapes that are places for a picture (``dgm:shape blipPhldr="1"``).

    A shape of the drawing has the id of its presentation point, which names its layout node.
    """
    if data is None or layout is None:
        return set()

    def shapes(node: ET.Element) -> Iterator[ET.Element]:
        """The ``dgm:shape`` of a layout node, also in a choice, but not those of nodes in it."""
        for child in node:
            tag = _local_tag(child.tag)
            if tag == "shape":
                yield child
            elif tag != "layoutNode":
                yield from shapes(child)

    names = {
        node.get("name", "")
        for node in layout.iter()
        if _local_tag(node.tag) == "layoutNode"
        and any(shape.get("blipPhldr") in ("1", "true") for shape in shapes(node))
    }
    points = _get_children(_get_child(data, "ptLst"), "pt")
    return {
        point.get("modelId", "")
        for point in points
        if point.get("type") == "pres"
        and (props := _get_child(point, "prSet")) is not None
        and props.get("presName", "") in names - {""}
    }


__all__ = ["kept_picture", "picture_fill", "picture_slots"]
