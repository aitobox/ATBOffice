# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Tools shared by the editors: the same commands under the same names and icons.

Each editor runs its own ``quire.*`` or ``lectern.*`` commands. What the person sees is
listed once here, so that a table is worked on the same way in every editor.
"""

from __future__ import annotations

from atboffice.ui.icons import register_office_icon

#: Insert > Table and the Tables and Borders toolbar: the entry that opens the dialog.
INSERT_TABLE_LABEL = "插入表格(&I)..."

#: Table Style Options: action id, label, option.
TABLE_OPTIONS: tuple[tuple[str, str, str], ...] = (
    ("tableHeaderRow", "标题行", "header_row"),
    ("tableTotalRow", "汇总行", "total_row"),
    ("tableBandedRows", "镶边行", "banded_rows"),
    ("tableFirstColumn", "第一列", "first_column"),
    ("tableLastColumn", "最后一列", "last_column"),
    ("tableBandedColumns", "镶边列", "banded_columns"),
)
TABLE_OPTION_TIP = "选择表格样式的哪些部分应用于此表格"

#: The options in the order of the Ribbon group, which fills its columns top down.
TABLE_OPTION_ORDER = (
    "tableHeaderRow",
    "tableFirstColumn",
    "tableTotalRow",
    "tableLastColumn",
    "tableBandedRows",
    "tableBandedColumns",
)

#: AutoFit menu: action id, label, mode.
AUTOFIT_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("tableAutofitContents", "根据内容自动调整表格", "contents"),
    ("tableAutofitWindow", "根据窗口自动调整表格", "window"),
    ("tableFixedWidth", "固定列宽", "fixed"),
)
AUTOFIT_TIP = "根据内容或窗口调整表格的列宽，或固定列宽"

#: The 3 x 3 alignment buttons, row by row: action id, label, horizontal, vertical.
CELL_ALIGNMENTS: tuple[tuple[str, str, str, str], ...] = (
    ("cellAlignTopLeft", "靠上两端对齐", "both", "top"),
    ("cellAlignTopCenter", "靠上居中对齐", "center", "top"),
    ("cellAlignTopRight", "靠上右对齐", "right", "top"),
    ("cellAlignMiddleLeft", "中部两端对齐", "both", "center"),
    ("cellAlignMiddleCenter", "水平居中", "center", "center"),
    ("cellAlignMiddleRight", "中部右对齐", "right", "center"),
    ("cellAlignBottomLeft", "靠下两端对齐", "both", "bottom"),
    ("cellAlignBottomCenter", "靠下居中对齐", "center", "bottom"),
    ("cellAlignBottomRight", "靠下右对齐", "right", "bottom"),
)

#: Rows & Columns > Delete, in menu order: action id, label.
DELETE_ITEMS: tuple[tuple[str, str], ...] = (
    ("tbl_delete_col", "删除列(&C)"),
    ("tbl_delete_row", "删除行(&R)"),
    ("tbl_delete_table", "删除表格(&T)"),
)


def cell_alignment_icon(horizontal: str, vertical: str) -> str:
    """Register (once) and name the icon of an alignment button: three lines in a cell."""
    name = f"cellAlign_{horizontal}_{vertical}"
    top = {"top": 3.5, "center": 6.0, "bottom": 8.5}[vertical]
    lines = ""
    for i, width in enumerate((9.0, 5.0, 9.0) if horizontal != "both" else (9.0, 9.0, 5.0)):
        x = {"both": 3.5, "center": 8.0 - width / 2, "right": 12.5 - width}[horizontal]
        lines += f'<path d="M{x} {top + i * 2}h{width}" stroke="#333"/>'
    register_office_icon(
        name,
        '<rect x="1.5" y="1.5" width="13" height="13" fill="#fff" stroke="#556"/>' + lines,
    )
    return name
