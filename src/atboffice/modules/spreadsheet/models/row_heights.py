# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Where a row's height came from, so saving does not turn an automatic height into a fixed one.

``geometry.custom_row_heights`` holds the height every row is *shown* at. Three kinds of
height end up there and a file keeps them apart:

* a fixed height (``ht`` with ``customHeight="1"``), or one the person set;
* a height Excel measured and cached (``ht`` alone): the row still auto-fits;
* a height only Ledger measured, for a row the file gives no ``ht``.

The records below remember the pixels they stand for. A record counts only while the row
is still shown at that height, so resizing a row makes it fixed and undoing the resize
brings the file's own state back, without any bookkeeping in the resize commands.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

#: ``{row: (px, ht text, fixed)}`` for rows whose height the file (or AutoFit) states.
STORED = "stored_row_heights"
#: ``{row: px}`` for rows Ledger measured for display only.
AUTO = "auto_row_heights"
#: ``{row: ' thickTop="1"'}``: border hints Excel adds to an automatic height.
THICK = "row_thick_attrs"

#: ``sheet.extra`` keys that are indexed by row and follow it when it moves.
ROW_KEYS = (STORED, AUTO, THICK)


def record_stored(sheet: Any, r: int, px: int, text: str, *, fixed: bool) -> None:
    """Remember that the file gives row ``r`` the height ``text`` (points), shown as ``px``."""
    sheet.extra.setdefault(STORED, {})[r] = (px, text, fixed)


def record_auto(sheet: Any, r: int, px: int) -> None:
    """Remember that ``px`` is Ledger's own measurement of row ``r``, not stored data."""
    sheet.extra.setdefault(AUTO, {})[r] = px


def record_autofit(sheet: Any, r: int, px: int) -> None:
    """Remember that the person had row ``r`` AutoFitted: a height, but not a fixed one."""
    record_stored(sheet, r, px, f"{px * 0.75:g}", fixed=False)


def height_attrs(sheet: Any, r: int) -> str:
    """The ``ht``/``customHeight`` attributes of ``<row>`` for ``r`` (empty when it has none)."""
    px = sheet.geometry.custom_row_heights.get(r)
    if px is None:
        return ""
    stored = (sheet.extra.get(STORED) or {}).get(r)
    if stored is not None and stored[0] == px:
        return f' ht="{stored[1]}"' + (' customHeight="1"' if stored[2] else "")
    if (sheet.extra.get(AUTO) or {}).get(r) == px:
        return ""
    # exact inverse of the reader's round(pt / 0.75): px * 0.75 is a 0.25 pt multiple
    return f' ht="{px * 0.75:g}" customHeight="1"'


def remap_rows(sheet: Any, mv: Callable[[int], int | None]) -> None:
    """Move every record with its row; ``mv`` gives the new row, or None when deleted."""
    for key in ROW_KEYS:
        records = sheet.extra.get(key)
        if records:
            sheet.extra[key] = {y: v for x, v in records.items() if (y := mv(x)) is not None}


def row_records(sheet: Any) -> dict[str, dict[int, Any]]:
    """Copies of the sheet's records, for undo."""
    extra = getattr(sheet, "extra", None) or {}
    return {key: dict(extra[key]) for key in ROW_KEYS if extra.get(key)}


def restore_row_records(sheet: Any, records: dict[str, dict[int, Any]]) -> None:
    """Put back a :func:`row_records` copy."""
    for key in ROW_KEYS:
        if key in records:
            sheet.extra[key] = dict(records[key])
        else:
            sheet.extra.pop(key, None)
