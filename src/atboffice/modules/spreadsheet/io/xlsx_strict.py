# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Strict OOXML support for the xlsx writer; the translation is in ``vfs.strict_ooxml``."""

from __future__ import annotations

from atboffice.vfs.opc import SourcePackage
from atboffice.vfs.strict_ooxml import (
    restore_strict,
    to_strict,
    to_transitional,
    transitional_view,
)

__all__ = [
    "is_strict_workbook",
    "restore_strict",
    "to_strict",
    "to_transitional",
    "transitional_view",
]

_STRICT_MAIN = b"http://purl.oclc.org/ooxml/spreadsheetml/main"


def is_strict_workbook(pkg: SourcePackage, wb_part: str) -> bool:
    """True when the workbook part's root element is in the Strict SpreadsheetML namespace."""
    if not pkg.has_part(wb_part):
        return False
    head = pkg.read_part(wb_part)[:2048]
    return _STRICT_MAIN in head and b"schemas.openxmlformats.org/spreadsheetml/2006/main" not in (
        head
    )
