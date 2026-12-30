# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""How Excel dresses a PivotTable read from a workbook (#638).

The cells of an imported PivotTable already hold its values; what Excel adds on
screen comes from the ``pivotTableDefinition``: the ``PivotStyle…`` theme shading
(header rows, row subheadings, subtotal and grand total rows, stripes), the [-]
outline buttons beside the items of every outer row field, and the filter arrows on
the field header cells. ``PivotView`` keeps that layout per sheet and answers the
per-cell questions the grid painter asks.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from atboffice.modules.spreadsheet.models.color_utils import DEFAULT_THEME_COLORS, apply_tint
from atboffice.modules.spreadsheet.models.sheet_model import BorderStyle
from atboffice.modules.spreadsheet.models.table_style import TableCellStyle, TableStylePart

_WHITE = "#FFFFFF"
_PIVOT_STYLE_RE = re.compile(r"^PivotStyle(Light|Medium|Dark)(\d+)$")
# Width of the [-] outline button plus the gap before the item text.
OUTLINE_BUTTON_INSET = 13


@dataclass
class PivotStyleSpec:
    """The ``PivotStyle`` elements the grid paints (one optional part each)."""

    whole: TableStylePart | None = None
    header: TableStylePart | None = None
    total: TableStylePart | None = None
    band1: TableStylePart | None = None
    band2: TableStylePart | None = None
    subheadings: tuple[TableStylePart | None, ...] = (None, None, None)
    subtotals: tuple[TableStylePart | None, ...] = (None, None, None)
    row_headers: TableStylePart | None = None  # the columns of the row fields
    inner_v: BorderStyle | None = None  # line between the columns, on every row
    inner_h: BorderStyle | None = None  # line between the rows
    gridlines: bool = False  # the sheet's gridlines show between the rows
    page: TableStylePart | None = None  # report filter cells above the table
    total_column: bool = True  # the grand total column is bold like the total row


def _line(color: str, style: str = "thin") -> BorderStyle:
    return BorderStyle(style=style, color=color)


def _part(
    fill: str | None = None,
    font_color: str | None = None,
    bold: bool | None = None,
    **borders: BorderStyle,
) -> TableStylePart:
    return TableStylePart(fill=fill, font_color=font_color, bold=bold, borders=dict(borders))


def builtin_pivot_style(
    name: str | None, theme_colors: Sequence[str] | None = None, *, compact: bool = False
) -> PivotStyleSpec | None:
    """Spec of a built-in ``PivotStyle{Light,Medium,Dark}N`` (N = 1..28), else None.

    ``compact`` says that the report is in compact form, its row fields in one column.

    Each family has four groups of seven: the first style of a group is grey, the
    next six use Accent 1..6, like the matching table styles.
    """
    m = _PIVOT_STYLE_RE.match(name or "")
    if not m:
        return None
    kind, n = m.group(1), int(m.group(2))
    if not 1 <= n <= 28:
        return None
    theme = list(theme_colors) if theme_colors else list(DEFAULT_THEME_COLORS)
    group, k = divmod(n - 1, 7)
    if k == 0:
        a = theme[1] if len(theme) > 1 and theme[1] else "#000000"
        pale, pale2 = "#D9D9D9", "#BFBFBF"
    else:
        a = theme[3 + k] if 3 + k < len(theme) and theme[3 + k] else DEFAULT_THEME_COLORS[3 + k]
        pale, pale2 = apply_tint(a, 0.8), apply_tint(a, 0.6)
    bold = _part(bold=True)

    if kind == "Light":
        if group == 0:
            # Excel's PivotStyleLight1..7: the second row subheading is in the accent
            # colour (RelationalPivotA4, #771).
            return PivotStyleSpec(
                whole=_part(t=_line(a), b=_line(a)),
                header=_part(bold=True, b=_line(a)),
                total=_part(bold=True, t=_line(a, "double")),
                band1=_part(fill=pale),
                subheadings=(bold, _part(font_color=a if k else None), None),
                subtotals=(bold, None, None),
            )
        if group == 1:
            return PivotStyleSpec(
                whole=_part(t=_line(a), b=_line(a), l=_line(a), r=_line(a)),
                header=_part(fill=a, font_color=_WHITE, bold=True),
                total=_part(bold=True, t=_line(a, "double")),
                band1=_part(t=_line(a), b=_line(a)),
                subheadings=(_part(bold=True, b=_line(a)), bold, None),
                subtotals=(_part(bold=True, t=_line(a)), None, None),
            )
        if group == 2:
            # No outline: only the shaded header and grand total rows have a line.
            edge = _line(apply_tint(a, 0.4) if k else "#808080")
            return PivotStyleSpec(
                header=_part(fill=pale, bold=True, b=edge),
                total=_part(fill=pale, bold=True, t=edge),
                band1=_part(fill=pale),
                subheadings=(bold, bold, None),
                subtotals=(bold, None, None),
                # The report filters are shaded like the header, and grand total columns
                # look like the other data columns (Pivot4 in Excel 2010, #921).
                page=_part(fill=pale, b=edge),
                total_column=False,
            )
        if k == 0 and compact:
            # Light 22 in compact form: a grey grid with bold headers and row labels
            # (Pivot2_Row_Compact in Excel 2010, #1290). No picture shows it in tabular
            # form, which stays like Light 24.
            line = _line("#808080")
            return PivotStyleSpec(
                whole=_part(font_color=a, t=line, b=line, l=line, r=line),
                header=bold,
                band1=_part(fill=pale),
                row_headers=bold,
                inner_v=line,
                inner_h=line,
                gridlines=True,
            )
        # Light 22-28: dark accent text in thin accent lines, with no bold and no shading
        # but the stripes (Pivot2_Row and Pivot2_Row_Grand_Subtotals in Excel 2010, #902).
        line, text = _line(a), apply_tint(a, -0.25) if k else a
        return PivotStyleSpec(
            whole=_part(font_color=text, t=line, b=line, l=line, r=line),
            header=_part(b=line),
            total=_part(t=line),
            band1=_part(fill=pale),
            inner_v=line,
            gridlines=True,
        )

    if kind == "Medium":
        if group in (0, 2):
            return PivotStyleSpec(
                whole=_part(t=_line(a), b=_line(a)),
                header=_part(fill=a, font_color=_WHITE, bold=True),
                total=_part(fill=pale, bold=True, t=_line(a, "double")),
                band1=_part(fill=pale),
                subheadings=(_part(fill=pale, bold=True), bold, None),
                subtotals=(_part(fill=pale, bold=True), None, None),
            )
        return PivotStyleSpec(
            whole=_part(fill=pale),
            header=_part(fill=apply_tint(a, -0.25), font_color=_WHITE, bold=True),
            total=_part(fill=pale2, bold=True, t=_line(a, "double")),
            band1=_part(fill=pale2),
            subheadings=(_part(fill=pale2, bold=True), bold, None),
            subtotals=(_part(fill=pale2, bold=True), None, None),
        )

    dark = apply_tint(a, -0.5)
    return PivotStyleSpec(
        whole=_part(fill=apply_tint(a, -0.25), font_color=_WHITE),
        header=_part(fill=dark, font_color=_WHITE, bold=True, b=_line(_WHITE, "medium")),
        total=_part(fill=dark, font_color=_WHITE, bold=True, t=_line(_WHITE, "double")),
        band1=_part(fill=a),
        subheadings=(_part(fill=dark, bold=True), bold, None),
        subtotals=(_part(bold=True, t=_line(_WHITE)), None, None),
    )


@dataclass(frozen=True)
class FilterMark:
    """What the button of a field header says beside its arrow (#1291)."""

    filtered: bool = False  # some items are hidden
    descending: bool | None = None  # the order the items are sorted in; None: by hand


@dataclass
class PivotView:
    """The on-screen layout of one PivotTable read from the workbook."""

    name: str
    r1: int
    c1: int
    r2: int
    c2: int
    first_data_row: int  # absolute row of the first data row
    style: PivotStyleSpec | None = None
    show_row_headers: bool = True
    show_col_headers: bool = True
    show_row_stripes: bool = False
    show_col_stripes: bool = False
    # data row -> "grand" | ("subtotal", level) | ("heading", level)
    row_roles: dict[int, tuple[str, int]] = field(default_factory=dict)
    # cells that hold an outer item in tabular form: (r, c) -> level
    heading_cells: dict[tuple[int, int], int] = field(default_factory=dict)
    grand_col: int | None = None
    first_data_col: int | None = None  # the row fields have the columns before it
    buttons: list[tuple[int, int]] = field(default_factory=list)
    filter_cells: list[tuple[int, int]] = field(default_factory=list)
    # the filter cells whose field is filtered or sorted
    filter_marks: dict[tuple[int, int], FilterMark] = field(default_factory=dict)
    # value cells of the report filters above the table; each has its label on its left
    page_cells: list[tuple[int, int]] = field(default_factory=list)

    def moved(self, dr: int, dc: int) -> PivotView:
        """A copy shifted by ``dr`` rows and ``dc`` columns."""
        return replace(
            self,
            r1=self.r1 + dr,
            c1=self.c1 + dc,
            r2=self.r2 + dr,
            c2=self.c2 + dc,
            first_data_row=self.first_data_row + dr,
            row_roles={r + dr: v for r, v in self.row_roles.items()},
            heading_cells={(r + dr, c + dc): v for (r, c), v in self.heading_cells.items()},
            grand_col=None if self.grand_col is None else self.grand_col + dc,
            first_data_col=None if self.first_data_col is None else self.first_data_col + dc,
            buttons=[(r + dr, c + dc) for r, c in self.buttons],
            filter_cells=[(r + dr, c + dc) for r, c in self.filter_cells],
            filter_marks={(r + dr, c + dc): v for (r, c), v in self.filter_marks.items()},
            page_cells=[(r + dr, c + dc) for r, c in self.page_cells],
        )

    def contains(self, r: int, c: int) -> bool:
        return self.r1 <= r <= self.r2 and self.c1 <= c <= self.c2

    def in_page_area(self, r: int, c: int) -> bool:
        """Whether (r, c) is the label or the value cell of a report filter."""
        return (r, c) in self.page_cells or (r, c + 1) in self.page_cells

    def cell_style(self, r: int, c: int) -> TableCellStyle | None:
        """The PivotStyle formatting of cell (r, c) (None outside or with no style)."""
        spec = self.style
        if spec is None:
            return None
        out = TableStylePart()
        if not self.contains(r, c):
            if self.in_page_area(r, c):
                _merge(out, spec.page)
            return None if out.is_empty() else out
        whole = spec.whole
        if whole is not None:
            out.fill, out.font_color, out.bold = whole.fill, whole.font_color, whole.bold
            edges = {"t": r == self.r1, "b": r == self.r2, "l": c == self.c1, "r": c == self.c2}
            for side, line in whole.borders.items():
                if edges.get(side):
                    out.borders[side] = line
        if spec.inner_v is not None and c < self.c2:
            out.borders["r"] = spec.inner_v
        if spec.inner_h is not None and r < self.r2:
            out.borders["b"] = spec.inner_h

        if r < self.first_data_row:
            if self.show_col_headers:
                _merge(out, spec.header)
            return None if out.is_empty() else out

        if self.show_row_headers and self.first_data_col is not None and c < self.first_data_col:
            _merge(out, spec.row_headers)
        role = self.row_roles.get(r)
        if role is None or role[0] != "grand":
            data_idx = r - self.first_data_row
            # Excel stripes every data row, subheadings included; a subheading's own
            # fill then wins (RelationalPivotA4, #771).
            if self.show_row_stripes:
                _merge(out, spec.band1 if data_idx % 2 == 0 else spec.band2)
            if role is not None:
                kind, level = role
                parts = spec.subtotals if kind == "subtotal" else spec.subheadings
                if self.show_row_headers or kind == "subtotal":
                    _merge(out, _level_part(parts, level))
            level_here = self.heading_cells.get((r, c))
            if level_here is not None and self.show_row_headers:
                _merge(out, _level_part(spec.subheadings, level_here))
            if c == self.grand_col and spec.total_column:
                _merge(out, _bold_only(spec.total))
        else:
            _merge(out, spec.total)
        return None if out.is_empty() else out


def _level_part(parts: tuple[TableStylePart | None, ...], level: int) -> TableStylePart | None:
    """The subheading or subtotal style of row field ``level``.

    A style has three; deeper levels take the second and third in turn, as in Excel.
    """
    if level < len(parts):
        return parts[level]
    if len(parts) < 3:
        return None
    return parts[1] if level % 2 == 1 else parts[2]


def _bold_only(part: TableStylePart | None) -> TableStylePart | None:
    if part is None or not part.bold:
        return None
    return TableStylePart(bold=True)


def _merge(out: TableStylePart, part: TableStylePart | None) -> None:
    if part is None:
        return
    if part.fill is not None:
        out.fill = part.fill
    if part.font_color is not None:
        out.font_color = part.font_color
    if part.bold is not None:
        out.bold = part.bold
    out.borders.update(part.borders)


def pivot_view_at(sheet: object, r: int, c: int) -> PivotView | None:
    """The PivotTable that (r, c) is part of, its report filters included."""
    for view in getattr(sheet, "pivot_views", None) or ():
        if view.contains(r, c) or view.in_page_area(r, c):
            return view
    return None


def pivot_style_at(sheet: object, r: int, c: int) -> TableCellStyle | None:
    """PivotStyle formatting of cell (r, c) of ``sheet`` (None outside any PivotTable)."""
    view = pivot_view_at(sheet, r, c)
    return view.cell_style(r, c) if view is not None else None


def pivot_header_button(sheet: object, r: int, c: int) -> bool | None:
    """Whether a PivotTable header cell shows a filter button (None: not a header cell).

    Text beside a button ends at the button; other header text runs on into empty cells.
    """
    view = pivot_view_at(sheet, r, c)
    if view is None or r >= view.first_data_row:
        return None
    return (r, c) in view.filter_cells


def filter_button_size(row_height: int) -> int:
    """Side of the filter button in a header row ``row_height`` pixels high."""
    return min(16, max(12, row_height - 2))


def pivot_indent_px(sheet: object, r: int, c: int, step: int = 9) -> int:
    """Pixels the row levels of a compact report move the item in (r, c) right (#992).

    ``step`` is the width of one indent of an ordinary cell.
    """
    cell = getattr(sheet, "cells", {}).get((r, c))
    indent = getattr(cell, "indent", 0) or 0
    if not indent:
        return 0
    view = pivot_view_at(sheet, r, c)
    if view is not None and view.first_data_row <= r and any(bc == c for _r, bc in view.buttons):
        step = max(step, int((getattr(sheet, "extra", None) or {}).get("pivot_indent_px") or 0))
    return int(indent) * step


def pivot_text_inset(sheet: object, r: int, c: int) -> int:
    """Pixels the item text of (r, c) moves right to make room for its [-] button.

    The innermost items have no button, but in the column of those that do Excel lines
    their text up as if they had one.
    """
    view = pivot_view_at(sheet, r, c)
    if view is None or r < view.first_data_row:
        return 0
    if (r, c) in view.buttons:
        return OUTLINE_BUTTON_INSET
    cell = getattr(sheet, "cells", {}).get((r, c))
    if getattr(cell, "indent", 0) and any(bc == c for _r, bc in view.buttons):
        return OUTLINE_BUTTON_INSET
    return 0
