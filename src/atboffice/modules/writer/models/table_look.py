# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``w:tblLook``: which conditional parts of a table style a table shows."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# (model key, attribute, bit of the legacy ``w:val`` mask)
_LOOK_FLAGS: tuple[tuple[str, str, int], ...] = (
    ("firstRow", "firstRow", 0x0020),
    ("lastRow", "lastRow", 0x0040),
    ("firstCol", "firstColumn", 0x0080),
    ("lastCol", "lastColumn", 0x0100),
    ("noHBand", "noHBand", 0x0200),
    ("noVBand", "noVBand", 0x0400),
)

# What Word shows for a table without w:tblLook.
DEFAULT_TBL_LOOK: dict[str, bool] = {
    "firstRow": True,
    "lastRow": False,
    "firstCol": True,
    "lastCol": False,
    "noHBand": False,
    "noVBand": True,
}


def parse_look(attrs: dict[str, str]) -> dict[str, bool]:
    """The flags of ``w:tblLook`` attributes (local names), as Word reads them.

    ``w:val`` is the legacy mask. As soon as one of the named attributes is present Word
    ignores the mask, and a named attribute that is missing counts as on (#793).
    """
    if any(attr in attrs for _key, attr, _bit in _LOOK_FLAGS):
        return {
            key: str(attrs.get(attr, "1")).lower() not in ("0", "false", "off")
            for key, attr, _bit in _LOOK_FLAGS
        }
    try:
        bits = int(attrs.get("val") or "", 16)
    except ValueError:
        logger.debug("Ignoring malformed table look %r", attrs)
        return {}
    return {key: bool(bits & bit) for key, _attr, bit in _LOOK_FLAGS}


def look_attrs(look: dict[str, bool], source: dict[str, str] | None) -> dict[str, str]:
    """The ``w:tblLook`` attributes to save for ``look``.

    ``source`` holds the attributes read from the file; they are written back as they were
    unless the look was edited.
    """
    if source and parse_look(source) == look:
        return dict(source)
    if not look:
        return {}
    bits = sum(bit for key, _attr, bit in _LOOK_FLAGS if look.get(key))
    out = {"val": f"{bits:04X}"}
    out.update({attr: "1" if look.get(key) else "0" for key, attr, _bit in _LOOK_FLAGS})
    return out
