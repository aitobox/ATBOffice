# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The markup of an ``a:gradFill`` that is kept to be saved as it was read."""

from __future__ import annotations

import logging
from typing import Any

from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def gradient_markup(fill: Any) -> str:
    """``fill`` as markup, or "" when it only makes sense in a theme (``phClr``)."""
    if any(el.get("val") == "phClr" for el in fill.iter(f"{{{NS_A}}}schemeClr")):
        return ""
    return str(ET.tostring(fill, encoding="unicode", with_tail=False))


def clean_gradient(xml: Any) -> str:
    """``xml`` when it is an ``a:gradFill``, else "".

    It may come from the clipboard, and bad markup would spoil the file.
    """
    if not xml:
        return ""
    try:
        if ET.fromstring(str(xml)).tag == f"{{{NS_A}}}gradFill":
            return str(xml)
    except (ET.ParseError, ValueError):
        logger.warning("The markup of a gradient cannot be read and is left out")
    return ""


__all__ = ["clean_gradient", "gradient_markup"]
