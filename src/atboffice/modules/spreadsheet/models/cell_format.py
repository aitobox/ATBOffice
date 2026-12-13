# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Copy every format attribute of a cell (Paste Special Formats, Format Painter; issue 600)."""

from __future__ import annotations

import copy
import dataclasses

from atboffice.modules.spreadsheet.models.sheet_model import CellData

# Content, not format.
_CONTENT = frozenset(
    {"value", "formula", "cached_value", "spill_origin", "rich_runs", "quote_prefix"}
)
BORDER_FIELDS = frozenset(
    {
        "border_top",
        "border_bottom",
        "border_left",
        "border_right",
        "border_diag_up",
        "border_diag_down",
    }
)
FORMAT_FIELDS: tuple[str, ...] = tuple(
    f.name for f in dataclasses.fields(CellData) if f.name not in _CONTENT
)


def copy_cell_format(src: CellData | None, dst: CellData, *, borders: bool = True) -> None:
    """Give ``dst`` every format attribute of ``src`` (a default cell when None)."""
    source = src if src is not None else CellData()
    for name in FORMAT_FIELDS:
        if not borders and name in BORDER_FIELDS:
            continue
        setattr(dst, name, copy.deepcopy(getattr(source, name)))
