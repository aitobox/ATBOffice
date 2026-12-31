# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Spreadsheet cell data model and lightweight virtualized geometry."""

from __future__ import annotations

import datetime
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from atboffice.drawing.numfmt import format_value
from atboffice.modules.spreadsheet.calc.references import (
    MAXC,
    MAXR,
    parse_cell,
    parse_range,
)


@dataclass
class BorderStyle:
    """Border line style and color."""

    style: str = "thin"
    color: str | None = None
    color_spec: dict[str, Any] | None = None

    def clone(self) -> BorderStyle:
        return BorderStyle(self.style, self.color, dict(self.color_spec or {}) or None)


@dataclass(frozen=True)
class CommentSource:
    """A comment as it was read from an XLSX file, so that saving can put it back.

    Attributes:
        cell: The row and column it was read from.
        text: The text shown for it, without the author line.
        author: Its author.
        visible: Whether it was always shown.
        xml: The original ``<comment>`` element, with its rich text.
        shape: The original VML note shape, with its place and size.
    """

    cell: tuple[int, int]
    text: str
    author: str
    visible: bool
    xml: bytes
    shape: str = ""


@dataclass
class CellComment:
    """Cell comment/annotation."""

    text: str
    author: str = ""
    visible: bool = False
    # What the file held for this comment, or None for one made here.
    source: CommentSource | None = field(default=None, compare=False, repr=False)


@dataclass
class RichTextRun:
    """Rich text run within a spreadsheet cell."""

    text: str
    font_family: str | None = None
    font_size: float | None = None  # in points
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    underline_style: str | None = None
    strike: bool | None = None
    fg_color: str | None = None
    fg_color_spec: dict[str, Any] | None = None
    vert_align: str | None = None  # "subscript", "superscript", "baseline", or None

    def clone(self) -> RichTextRun:
        """Create a shallow clone of this rich text run."""
        import copy

        return copy.copy(self)


@dataclass
class CellData:
    """Cell storage representation."""

    value: Any = None
    formula: str | None = None
    cached_value: Any = None
    # Anchor (r, c) of the dynamic array whose result spilled into this cell
    spill_origin: tuple[int, int] | None = None
    format_code: str = "General"
    bold: bool = False
    italic: bool = False
    underline: bool = False
    underline_style: str = "none"
    strike: bool = False
    vert_align: str | None = None
    font_size: float = 10  # points; half points allowed (10.5)
    font_family: str = "Arial"
    fg_color: str | None = None
    bg_color: str | None = None
    fg_color_spec: dict[str, Any] | None = None
    bg_color_spec: dict[str, Any] | None = None
    align_h: str = "general"
    align_v: str = "bottom"
    indent: int = 0
    wrap_text: bool = False
    shrink_to_fit: bool = False
    text_rotation: int = 0
    text_direction: str = "context"
    just_last: bool = False

    # Borders
    border_top: BorderStyle | None = None
    border_bottom: BorderStyle | None = None
    border_left: BorderStyle | None = None
    border_right: BorderStyle | None = None
    border_diag_up: BorderStyle | None = None
    border_diag_down: BorderStyle | None = None

    # Patterns
    pattern: str | None = None
    pattern_color: str | None = None
    pattern_color_spec: dict[str, Any] | None = None
    # Two-colour fill, shown while ``pattern`` is "gradient" and there is no ``bg_color``:
    # {"type": "linear" | "path", "degree", "left", "right", "top", "bottom",
    # "stops": [(position, "#RRGGBB", colour spec), ...]}
    gradient: dict[str, Any] | None = None

    # Protection
    locked: bool = True
    hidden: bool = False

    # Text typed with a leading apostrophe (xf quotePrefix): shown and kept as text
    quote_prefix: bool = False

    # Rich text runs
    rich_runs: list[RichTextRun] | None = None

    def active_gradient(self) -> dict[str, Any] | None:
        """The gradient the cell is filled with; a colour or pattern set later replaces it."""
        return self.gradient if self.pattern == "gradient" and not self.bg_color else None

    def clone(self) -> CellData:
        """Create a clone of this cell data, including deep-cloning rich runs."""
        import copy

        c = copy.copy(self)
        if self.rich_runs is not None:
            c.rich_runs = [r.clone() for r in self.rich_runs]
        return c

    def get_display_value(self) -> Any:
        """Return the value to show; the file's cached value stands in when there is none.

        A cached value also stands in for #NAME? and for errors of formulas linking
        to other workbooks, which Ledger cannot evaluate. Other errors are shown.
        """
        val = self.value
        if self.cached_value is None:
            return val
        if val is None or val == "":
            return self.cached_value
        code = getattr(val, "code", val)
        if code == "#NAME?" or (
            isinstance(code, str) and code.startswith("#") and "[" in (self.formula or "")
        ):
            return self.cached_value
        return val

    def get_effective_align_h(self) -> str:
        """Resolve effective horizontal alignment for this cell according to Excel rules."""
        h = (self.align_h or "").strip().lower()
        if h and h != "general":
            return h

        val = self.get_display_value()
        if val is None or val == "":
            return "left"

        # Check errors
        if isinstance(val, str):
            v_upper = val.strip().upper()
            if v_upper in {
                "#NULL!",
                "#DIV/0!",
                "#VALUE!",
                "#REF!",
                "#NAME?",
                "#NUM!",
                "#N/A",
                "#SPILL!",
                "#CALC!",
                "#GETTING_DATA",
            } or (val.startswith("#") and (val.endswith("!") or val.endswith("?"))):
                return "center"
            if v_upper in ("TRUE", "FALSE"):
                return "center"

        # Check booleans (must check before int since bool is subclass of int)
        if isinstance(val, bool):
            return "center"

        # Check dates/times
        if isinstance(val, (datetime.date, datetime.datetime, datetime.time)):
            return "right"

        # Check numeric; a number in the Text format is aligned like text (#1340)
        if isinstance(val, (int, float, Decimal)) and (self.format_code or "").strip() != "@":
            return "right"

        # RTL text direction
        if (self.text_direction or "").lower() == "rtl":
            return "right"

        return "left"

    def get_effective_align_v(self) -> str:
        """Resolve effective vertical alignment: 'top', 'center', 'bottom'."""
        v = (self.align_v or "").strip().lower()
        if v in ("top", "center", "bottom"):
            return v
        return "bottom"


@dataclass
class FormatDelta:
    """Style modification payload to apply to cells."""

    format_code: str | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    underline_style: str | None = None
    strike: bool | None = None
    vert_align: str | None = None
    font_size: int | None = None
    font_family: str | None = None
    fg_color: str | None = None
    bg_color: str | None = None
    fg_color_spec: dict[str, Any] | None = None
    bg_color_spec: dict[str, Any] | None = None
    align_h: str | None = None
    align_v: str | None = None
    indent: int | None = None
    wrap_text: bool | None = None
    shrink_to_fit: bool | None = None
    text_rotation: int | None = None
    text_direction: str | None = None
    just_last: bool | None = None

    border_top: BorderStyle | None = None
    border_bottom: BorderStyle | None = None
    border_left: BorderStyle | None = None
    border_right: BorderStyle | None = None
    border_diag_up: BorderStyle | None = None
    border_diag_down: BorderStyle | None = None
    clear_borders: bool = False

    pattern: str | None = None
    pattern_color: str | None = None
    pattern_color_spec: dict[str, Any] | None = None
    gradient: dict[str, Any] | None = None
    clear_fill: bool = False

    locked: bool | None = None
    hidden: bool | None = None
    quote_prefix: bool | None = None


@dataclass
class TableStyleInfo:
    """``<tableStyleInfo>`` of an Excel table (ECMA-376 §18.5.1.5)."""

    name: str = "TableStyleMedium2"
    show_first_column: bool = False
    show_last_column: bool = False
    show_row_stripes: bool = False
    show_column_stripes: bool = False


@dataclass
class TableColumn:
    """``<tableColumn>`` of an Excel table."""

    id: int
    name: str = ""
    totals_row_function: str | None = None
    totals_row_label: str | None = None


@dataclass
class Table:
    """Excel ``ListObject`` table (``xl/tables/table*.xml``); bounds are 0-based inclusive."""

    id: int
    name: str
    r1: int
    c1: int
    r2: int
    c2: int
    ref: str = ""
    display_name: str = ""
    header_row_count: int = 1
    totals_row_count: int = 0
    style_info: TableStyleInfo | None = None
    columns: list[TableColumn] = field(default_factory=list)
    has_auto_filter: bool = False
    # Column offsets whose AutoFilter arrow is hidden (<filterColumn hiddenButton="1">).
    hidden_buttons: set[int] = field(default_factory=set)
    # Column offsets the saved AutoFilter filters (its arrow becomes a funnel).
    filtered_columns: set[int] = field(default_factory=set)
    # Column offset -> descending, from the table's <sortState> (sort arrow on its button).
    sorted_columns: dict[int, bool] = field(default_factory=dict)
    part: str | None = None
    # Resolved ``TableStyleSpec`` (see ``table_style.py``); None = no visible style.
    spec: Any = None
    # Header-row AutoFilter of the table (criteria per column), created on first use.
    auto_filter: Any = None
    # Table Style Options changed in Ledger: the writer updates the table part's
    # <tableStyleInfo> on save (#779).
    style_dirty: bool = False

    @property
    def has_header(self) -> bool:
        return self.header_row_count > 0

    @property
    def has_totals(self) -> bool:
        return self.totals_row_count > 0

    def contains(self, r: int, c: int) -> bool:
        return self.r1 <= r <= self.r2 and self.c1 <= c <= self.c2


class SheetGeometry:
    """Maps virtual row and column coordinates to pixel offsets.

    Efficiently supports 1,000,000+ rows and 16,384 columns without large allocations.
    """

    def __init__(
        self,
        default_row_height: int = 20,
        default_col_width: int = 64,
        max_rows: int = MAXR,
        max_cols: int = MAXC,
    ) -> None:
        self.default_row_height = default_row_height
        self.default_col_width = default_col_width
        self.max_rows = max_rows
        self.max_cols = max_cols
        self.custom_row_heights: dict[int, int] = {}
        self.custom_col_widths: dict[int, int] = {}
        self.hidden_rows: set[int] = set()
        self.hidden_cols: set[int] = set()
        self.zero_height: bool = False

    def row_size(self, r: int) -> int:
        """Return height in pixels for row r."""
        if r in self.hidden_rows:
            return 0
        return self.custom_row_heights.get(r, self.default_row_height)

    def col_size(self, c: int) -> int:
        """Return width in pixels for column c."""
        if c in self.hidden_cols:
            return 0
        return self.custom_col_widths.get(c, self.default_col_width)

    def col_width(self, c: int) -> int:
        """Alias for col_size."""
        return self.col_size(c)

    def set_row_height(self, r: int, height: int) -> None:
        """Set custom height for row r."""
        self.custom_row_heights[r] = max(0, height)

    def set_col_width(self, c: int, width: int) -> None:
        """Set custom width for column c."""
        self.custom_col_widths[c] = max(0, width)

    def row_pos(self, target_r: int) -> int:
        """Calculate cumulative pixel Y offset for row target_r."""
        if not self.custom_row_heights and not self.hidden_rows:
            return target_r * self.default_row_height
        if 0 <= target_r < len(self.custom_row_heights) + len(self.hidden_rows):
            # Fewer rows before the target than rows of a height of their own.
            return sum(map(self.row_size, range(target_r)))

        # Sparse calculation
        base = target_r * self.default_row_height
        diff = 0
        # A hidden row contributes 0 whatever its custom height (matches row_size).
        for r, h in self.custom_row_heights.items():
            if r < target_r and r not in self.hidden_rows:
                diff += h - self.default_row_height
        for r in self.hidden_rows:
            if r < target_r:
                diff -= self.default_row_height
        return base + diff

    def col_pos(self, target_c: int) -> int:
        """Calculate cumulative pixel X offset for column target_c."""
        if not self.custom_col_widths and not self.hidden_cols:
            return target_c * self.default_col_width
        if 0 <= target_c < len(self.custom_col_widths) + len(self.hidden_cols):
            # A file may give all 16,384 columns a width; only those before count.
            return sum(map(self.col_size, range(target_c)))

        base = target_c * self.default_col_width
        diff = 0
        for c, w in self.custom_col_widths.items():
            if c < target_c and c not in self.hidden_cols:
                diff += w - self.default_col_width
        for c in self.hidden_cols:
            if c < target_c:
                diff -= self.default_col_width
        return base + diff

    def row_end(self, r: int) -> int:
        """Pixel Y offset of the bottom edge of row r."""
        return self.row_pos(r) + self.row_size(r)

    def col_end(self, c: int) -> int:
        """Pixel X offset of the right edge of column c."""
        return self.col_pos(c) + self.col_size(c)

    def find_row_at(self, y: int) -> int:
        """Find the 0-based row index at pixel offset y."""
        if y <= 0 and self.default_row_height > 0:
            r = 0  # first visible row: leading hidden rows take no space
            while r < self.max_rows - 1 and self.row_size(r) <= 0:
                r += 1
            return r
        if self.default_row_height <= 0:
            pos = 0
            last_visible = 0
            for r in sorted(self.custom_row_heights):
                if r in self.hidden_rows:
                    continue
                h = self.custom_row_heights[r]
                if h <= 0:
                    continue
                last_visible = r
                if pos + h > y:
                    return r
                pos += h
            return last_visible
        if not self.custom_row_heights and not self.hidden_rows:
            return min(self.max_rows - 1, y // self.default_row_height)

        # Approximate start row then scan
        approx = max(0, min(self.max_rows - 1, y // self.default_row_height))
        pos = self.row_pos(approx)
        if pos <= y:
            r = approx
            while r < self.max_rows - 1:
                next_pos = pos + self.row_size(r)
                if next_pos > y:
                    return r
                pos = next_pos
                r += 1
            while r > 0 and self.row_size(r) <= 0:
                r -= 1  # past the end: the last visible row, not the hidden ones after it
            return r
        else:
            r = approx
            while r > 0 and pos > y:
                r -= 1
                pos -= self.row_size(r)
            return r

    def find_col_at(self, x: int) -> int:
        """Find the 0-based column index at pixel offset x."""
        if x <= 0 and self.default_col_width > 0:
            c = 0  # first visible column
            while c < self.max_cols - 1 and self.col_size(c) <= 0:
                c += 1
            return c
        if self.default_col_width <= 0:
            pos = 0
            last_visible = 0
            for c in sorted(self.custom_col_widths):
                if c in self.hidden_cols:
                    continue
                w = self.custom_col_widths[c]
                if w <= 0:
                    continue
                last_visible = c
                if pos + w > x:
                    return c
                pos += w
            return last_visible
        if not self.custom_col_widths and not self.hidden_cols:
            return min(self.max_cols - 1, x // self.default_col_width)

        approx = max(0, min(self.max_cols - 1, x // self.default_col_width))
        pos = self.col_pos(approx)
        if pos <= x:
            c = approx
            while c < self.max_cols - 1:
                next_pos = pos + self.col_size(c)
                if next_pos > x:
                    return c
                pos = next_pos
                c += 1
            while c > 0 and self.col_size(c) <= 0:
                c -= 1  # past the end: the last visible column, not the hidden ones after it
            return c
        else:
            c = approx
            while c > 0 and pos > x:
                c -= 1
                pos -= self.col_size(c)
            return c


#: What a ``<sheetProtection>`` permission that is not stated means: "0" allows, "1" refuses.
SHEET_PROTECTION_DEFAULTS: dict[str, str] = {
    **dict.fromkeys(("selectLockedCells", "selectUnlockedCells", "objects", "scenarios"), "0"),
    **dict.fromkeys(("formatCells", "formatColumns", "formatRows"), "1"),
    **dict.fromkeys(("insertColumns", "insertRows", "insertHyperlinks"), "1"),
    **dict.fromkeys(("deleteColumns", "deleteRows", "sort", "autoFilter", "pivotTables"), "1"),
}

#: The zooms of ``<sheetView>``: the one shown, then the one kept for each view.
SHEET_VIEW_ZOOM_ATTRS = (
    "zoomScale",
    "zoomScaleNormal",
    "zoomScaleSheetLayoutView",
    "zoomScalePageLayoutView",
)
#: ``<sheetView>`` attributes a save writes back as the file had them.
SHEET_VIEW_KEPT_ATTRS = (
    "windowProtection",
    "rightToLeft",
    "showRuler",
    "showOutlineSymbols",
    "defaultGridColor",
    "showWhiteSpace",
    "colorId",
    *SHEET_VIEW_ZOOM_ATTRS,
)


@dataclass
class SheetViewState:
    """Saved ``<sheetView>`` state of a worksheet (cell refs kept in A1 notation)."""

    active_cell: str | None = None
    sqref: str | None = None
    show_grid_lines: bool = True
    show_formulas: bool = False  # showFormulas
    show_zeros: bool = True  # showZeros
    show_headers: bool = True  # showRowColHeaders
    zoom_scale: int | None = None
    # The other attributes of the file's <sheetView> (zoomScaleNormal, colorId,
    # rightToLeft...) and its zoomScale, as written there, for saving them again.
    source_attrs: dict[str, str] = field(default_factory=dict)
    # (view, zoom_scale) as read; the zooms of ``source_attrs`` hold while they are current.
    source_zoom: tuple[str, int | None] | None = None
    view: str = "normal"  # "normal" | "pageBreakPreview" | "pageLayout"
    top_left_cell: str | None = None
    # <pane topLeftCell> of frozen panes: the first cell of the scrolling pane.
    pane_top_left_cell: str | None = None
    # The attributes of the file's <pane> and <selection> elements, for saving them again.
    source_pane: dict[str, str] = field(default_factory=dict)
    source_selections: list[dict[str, str]] = field(default_factory=list)
    row_breaks: list[int] = field(default_factory=list)
    col_breaks: list[int] = field(default_factory=list)
    # Size in points of the workbook window Excel saved (<workbookView windowWidth
    # windowHeight>, in twips), or None when the file gives none.
    excel_window_pt: tuple[float, float] | None = None

    @property
    def show_ruler(self) -> bool:
        """Whether Page Layout view shows the rulers (``showRuler``)."""
        return self.source_attrs.get("showRuler") not in ("0", "false")

    @property
    def show_white_space(self) -> bool:
        """Whether Page Layout view shows the page margins (``showWhiteSpace``)."""
        return self.source_attrs.get("showWhiteSpace") not in ("0", "false")

    def active_cell_rc(self) -> tuple[int, int] | None:
        """Return the 0-based ``(row, col)`` of ``active_cell``, or None if unset/invalid."""
        p = parse_cell(self.active_cell) if self.active_cell else None
        return (p["r"], p["c"]) if p else None

    def top_left_rc(self) -> tuple[int, int] | None:
        """Return the 0-based ``(row, col)`` of ``top_left_cell``, or None if unset/invalid."""
        p = parse_cell(self.top_left_cell) if self.top_left_cell else None
        return (p["r"], p["c"]) if p else None

    def pane_top_left_rc(self) -> tuple[int, int] | None:
        """Return the 0-based ``(row, col)`` of ``pane_top_left_cell``, or None if unset/invalid."""
        p = parse_cell(self.pane_top_left_cell) if self.pane_top_left_cell else None
        return (p["r"], p["c"]) if p else None

    def selection_ranges(self) -> list[tuple[int, int, int, int]]:
        """Parse space-separated ``sqref`` into ``(r1, c1, r2, c2)`` tuples, skipping bad parts."""
        out: list[tuple[int, int, int, int]] = []
        for part in (self.sqref or "").split():
            rg = parse_range(part)
            if rg:
                out.append((rg["r1"], rg["c1"], rg["r2"], rg["c2"]))
        return out


class SheetDataModel:
    """In-memory sparse cell storage for a worksheet."""

    def __init__(self, name: str = "Sheet1") -> None:
        self.name = name
        self.cells: dict[tuple[int, int], CellData] = {}
        self.default_font_family: str = "Arial"
        self.default_font_size: int = 10
        self.geometry = SheetGeometry()
        self.merges: list[tuple[int, int, int, int]] = []
        self.auto_filter: Any | None = None
        self.tables: list[Table] = []
        self.pivot_reports: list[Any] = []
        # Layout of PivotTables read from a workbook (models.pivot_view.PivotView)
        self.pivot_views: list[Any] = []
        self.drawings: list[Any] = []
        # Form controls read from the file's VML / ActiveX parts, shown but not edited
        self.form_controls: list[Any] = []
        self.conditional_formats: list[Any] = []
        self.data_validations: list[Any] = []
        self.comments: dict[tuple[int, int], CellComment] = {}
        self.invalid_circles: list[tuple[int, int]] = []
        self.show_all_comments: bool = False
        self.protection: dict[str, Any] | None = None
        #: Ranges people may edit while the sheet is protected (models.edit_ranges)
        self.edit_ranges: list[Any] = []
        #: Track Changes: (value, formula, rich text) of each cell when tracking began, or when its
        #: change was accepted; None while changes are not tracked (models.tracked_changes)
        self.change_base: dict[tuple[int, int], tuple[Any, str | None, Any]] | None = None
        self.links: list[Any] = []
        self.freeze_rows: int = 0
        self.freeze_cols: int = 0
        self.view_state = SheetViewState()
        self.dirty: bool = False
        #: Groups of small charts inside cells (:mod:`models.sparklines`)
        self.sparklines: list[Any] = []
        self.extra: dict[str, Any] = {}
        self.code_name: str | None = None
        # Solid fills inherited by *empty* cells from row/column default styles
        # (<row s customFormat="1">, <col style>). Stored cells carry their own.
        self.row_fills: dict[int, str] = {}
        self.col_fills: list[tuple[int, int, str]] = []
        # Formatting applied to whole rows/columns (Excel row and column styles):
        # templates for cells created later in that row or column. Row wins.
        self.row_styles: dict[int, CellData] = {}
        self.col_styles: dict[int, CellData] = {}

    @property
    def is_chartsheet(self) -> bool:
        """Whether this is an OOXML ``<chartsheet>``: one chart and no cells (#1150)."""
        return self.extra.get("sheet_kind") == "chartsheet"

    def default_fill_at(self, r: int, c: int) -> str | None:
        """Fill an empty cell inherits: row default style first, then column."""
        style = self.style_template(r, c)
        if style is not None and style.bg_color:
            return style.bg_color
        fill = self.row_fills.get(r)
        if fill is not None:
            return fill
        for c1, c2, col_fill in reversed(self.col_fills):
            if c1 <= c <= c2:
                return col_fill
        return None

    def current_region(self, r: int, c: int) -> tuple[int, int, int, int]:
        """Expand a single cell to its contiguous non-empty block (Excel CurrentRegion)."""
        if self.is_empty(r, c):
            return r, c, r, c
        r1 = r2 = r
        c1 = c2 = c
        changed = True
        while changed:
            changed = False
            if r1 > 0 and any(not self.is_empty(r1 - 1, cc) for cc in range(c1, c2 + 1)):
                r1 -= 1
                changed = True
            if any(not self.is_empty(r2 + 1, cc) for cc in range(c1, c2 + 1)):
                r2 += 1
                changed = True
            if c1 > 0 and any(not self.is_empty(rr, c1 - 1) for rr in range(r1, r2 + 1)):
                c1 -= 1
                changed = True
            if any(not self.is_empty(rr, c2 + 1) for rr in range(r1, r2 + 1)):
                c2 += 1
                changed = True
            if r2 - r1 > 10000 or c2 - c1 > 1000:
                break
        return r1, c1, r2, c2

    def table_at(self, r: int, c: int) -> Table | None:
        """Return the table covering cell (r, c), if any."""
        for t in self.tables:
            if t.contains(r, c):
                return t
        return None

    def set_comment(
        self,
        r: int,
        c: int,
        text: str,
        author: str = "",
        visible: bool = False,
        source: CommentSource | None = None,
    ) -> CellComment:
        """Set or update comment on cell (r, c).

        An updated comment keeps the formatting and place it had in its file, unless
        ``source`` brings those of another comment (a paste).
        """
        if source is None and (r, c) in self.comments:
            source = getattr(self.comments[(r, c)], "source", None)
        cm = CellComment(text=text, author=author, visible=visible, source=source)
        self.comments[(r, c)] = cm
        return cm

    def get_comment(self, r: int, c: int) -> CellComment | None:
        """Get comment at cell (r, c) if any."""
        return self.comments.get((r, c))

    def delete_comment(self, r: int, c: int) -> bool:
        """Remove comment from cell (r, c). Return True if existed and deleted."""
        if (r, c) in self.comments:
            del self.comments[(r, c)]
            return True
        return False

    def has_comment(self, r: int, c: int) -> bool:
        """Check if cell (r, c) has a comment."""
        return (r, c) in self.comments

    def add_conditional_format(self, cf: Any) -> None:
        """Add a conditional format to the sheet."""
        self.conditional_formats.append(cf)

    def clear_conditional_formats(self) -> None:
        """Clear all conditional formatting rules."""
        self.conditional_formats.clear()

    def add_data_validation(self, dv: Any) -> None:
        """Add a data validation rule to the sheet."""
        self.data_validations.append(dv)

    def clear_data_validations(self) -> None:
        """Clear all data validation rules."""
        self.data_validations.clear()

    def get_validation_at(self, r: int, c: int) -> Any | None:
        """Find the matching DataValidation rule for cell (r, c) if any."""
        for dv in reversed(self.data_validations):
            ranges = getattr(dv, "ranges", [])
            for r1, c1, r2, c2 in ranges:
                if r1 <= r <= r2 and c1 <= c <= c2:
                    return dv
        return None

    def add_merge(self, r1: int, c1: int, r2: int, c2: int) -> None:
        """Add a merged cell region (r1, c1, r2, c2)."""
        self.dirty = True
        min_r, max_r = min(r1, r2), max(r1, r2)
        min_c, max_c = min(c1, c2), max(c1, c2)
        self.merges = [
            m
            for m in self.merges
            if not (min_r <= m[2] and max_r >= m[0] and min_c <= m[3] and max_c >= m[1])
        ]
        self.merges.append((min_r, min_c, max_r, max_c))

    def remove_merge(self, r: int, c: int) -> None:
        """Remove any merge containing cell (r, c)."""
        self.merges = [m for m in self.merges if not (m[0] <= r <= m[2] and m[1] <= c <= m[3])]

    def is_merged(self, r: int, c: int) -> bool:
        """Return True if (r, c) is part of a merged region."""
        return any(m[0] <= r <= m[2] and m[1] <= c <= m[3] for m in self.merges)

    def get_merge_range(self, r: int, c: int) -> tuple[int, int, int, int] | None:
        """Return the (min_r, min_c, max_r, max_c) region for cell (r, c) or None."""
        for m in self.merges:
            if m[0] <= r <= m[2] and m[1] <= c <= m[3]:
                return m
        return None

    def apply_format_delta(self, r: int, c: int, delta: FormatDelta) -> CellData:
        """Apply style modifications in delta to cell (r, c)."""
        cell = self.get_cell(r, c)
        if cell is None:
            cell = self.new_cell(r, c)
            self.set_cell(r, c, cell)
        return self.apply_delta_to(cell, delta)

    @staticmethod
    def apply_delta_to(cell: CellData, delta: FormatDelta) -> CellData:
        """Apply the style fields set in ``delta`` to ``cell`` and return it."""
        if delta.format_code is not None:
            cell.format_code = delta.format_code
        if delta.bold is not None:
            cell.bold = delta.bold
        if delta.italic is not None:
            cell.italic = delta.italic
        if delta.underline is not None:
            cell.underline = delta.underline
        if delta.underline_style is not None:
            cell.underline_style = delta.underline_style
            cell.underline = delta.underline_style != "none"
        if delta.strike is not None:
            cell.strike = delta.strike
        if delta.vert_align is not None:
            cell.vert_align = delta.vert_align
        if delta.font_size is not None:
            cell.font_size = delta.font_size
        if delta.font_family is not None:
            cell.font_family = delta.font_family
        if delta.fg_color is not None:
            cell.fg_color = delta.fg_color
            cell.fg_color_spec = delta.fg_color_spec
        elif delta.fg_color_spec is not None:
            cell.fg_color_spec = delta.fg_color_spec
        if delta.bg_color is not None:
            cell.bg_color = delta.bg_color
            cell.bg_color_spec = delta.bg_color_spec
        elif delta.bg_color_spec is not None:
            cell.bg_color_spec = delta.bg_color_spec
        if delta.align_h is not None:
            cell.align_h = delta.align_h
        if delta.align_v is not None:
            cell.align_v = delta.align_v
        if delta.indent is not None:
            cell.indent = delta.indent
        if delta.wrap_text is not None:
            cell.wrap_text = delta.wrap_text
        if delta.shrink_to_fit is not None:
            cell.shrink_to_fit = delta.shrink_to_fit
        if delta.text_rotation is not None:
            cell.text_rotation = delta.text_rotation
        if delta.text_direction is not None:
            cell.text_direction = delta.text_direction
        if delta.just_last is not None:
            cell.just_last = delta.just_last

        if delta.clear_borders:
            cell.border_top = None
            cell.border_bottom = None
            cell.border_left = None
            cell.border_right = None
            cell.border_diag_up = None
            cell.border_diag_down = None
        else:
            if delta.border_top is not None:
                cell.border_top = delta.border_top
            if delta.border_bottom is not None:
                cell.border_bottom = delta.border_bottom
            if delta.border_left is not None:
                cell.border_left = delta.border_left
            if delta.border_right is not None:
                cell.border_right = delta.border_right
            if delta.border_diag_up is not None:
                cell.border_diag_up = delta.border_diag_up
            if delta.border_diag_down is not None:
                cell.border_diag_down = delta.border_diag_down

        if delta.clear_fill:
            cell.bg_color = None
            cell.bg_color_spec = None
            cell.pattern = None
            cell.pattern_color = None
            cell.pattern_color_spec = None
            cell.gradient = None
        else:
            if delta.pattern is not None:
                cell.pattern = delta.pattern
            if delta.gradient is not None:
                cell.gradient = delta.gradient
            if delta.pattern_color is not None:
                cell.pattern_color = delta.pattern_color
                cell.pattern_color_spec = delta.pattern_color_spec
            elif delta.pattern_color_spec is not None:
                cell.pattern_color_spec = delta.pattern_color_spec

        if delta.locked is not None:
            cell.locked = delta.locked
        if delta.hidden is not None:
            cell.hidden = delta.hidden
        if delta.quote_prefix is not None:
            cell.quote_prefix = delta.quote_prefix

        return cell

    def get_cell(self, r: int, c: int) -> CellData | None:
        return self.cells.get((r, c))

    def set_cell(self, r: int, c: int, cell: CellData) -> None:
        self.dirty = True
        self.cells[(r, c)] = cell

    def style_template(self, r: int, c: int) -> CellData | None:
        """Row or column style a new cell at (r, c) starts from (row first)."""
        style = self.row_styles.get(r)
        return style if style is not None else self.col_styles.get(c)

    def _file_row_style(self, r: int) -> CellData | None:
        """The format the opened file gives row ``r`` (``<row s customFormat>``)."""
        xf = (self.extra.get("xlsx_row_xfs") or {}).get(r)
        return (self.extra.get("xlsx_row_formats") or {}).get(xf)

    def reset_cell(self, r: int, c: int) -> None:
        """Empty cell (r, c) and take its format away, also that of a formatted row."""
        self.cells.pop((r, c), None)
        if self._file_row_style(r) is not None:
            plain = CellData(font_family=self.default_font_family, font_size=self.default_font_size)
            self.cells[(r, c)] = plain

    def new_cell(self, r: int, c: int) -> CellData:
        """An empty cell for (r, c) carrying its row or column style; not stored."""
        style = self.style_template(r, c) or self._file_row_style(r)
        if style is not None:
            return style.clone()
        return CellData(font_family=self.default_font_family, font_size=self.default_font_size)

    def format_range(
        self, r1: int, c1: int, r2: int, c2: int, apply: Callable[[CellData, int, int], None]
    ) -> None:
        """Call ``apply(cell, r, c)`` for every cell of the range, in time bound by used cells.

        A range spanning whole columns or whole rows formats only the stored
        cells inside it and records the formatting as column or row styles, so
        Select All or a column header click does not visit a million cells.
        """
        geo = self.geometry
        full_cols = r1 <= 0 and r2 >= geo.max_rows - 1
        full_rows = c1 <= 0 and c2 >= geo.max_cols - 1
        if not (full_cols or full_rows):
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    cell = self.ensure_cell(r, c)
                    apply(cell, r, c)
            return
        self.dirty = True
        for (r, c), cell in list(self.cells.items()):
            if r1 <= r <= r2 and c1 <= c <= c2:
                apply(cell, r, c)
        mid_r, mid_c = (r1 + r2) // 2, (c1 + c2) // 2
        if full_cols:
            for c in range(c1, c2 + 1):
                style = self.col_styles.get(c) or self.new_cell(-1, c)
                apply(style, mid_r, c)
                self.col_styles[c] = style
            if full_rows:  # Select All: rows with their own style change too.
                for r, style in self.row_styles.items():
                    apply(style, r, mid_c)
            else:  # A row style hides the column one: store the crossings.
                for r in list(self.row_styles):
                    for c in range(c1, c2 + 1):
                        if (r, c) not in self.cells:
                            cell = self.ensure_cell(r, c)
                            apply(cell, r, c)
        else:
            for r in range(r1, r2 + 1):
                style = self.row_styles.get(r) or self.new_cell(r, -1)
                apply(style, r, mid_c)
                self.row_styles[r] = style

    def ensure_cell(self, r: int, c: int) -> CellData:
        """Return the cell at (r, c), creating and storing an empty one if absent."""
        cell = self.cells.get((r, c))
        if cell is None:
            cell = self.new_cell(r, c)
            self.cells[(r, c)] = cell
            self.dirty = True
        return cell

    def get_cell_value(self, r: int, c: int, default: Any = None) -> Any:
        cell = self.cells.get((r, c))
        return cell.value if cell is not None else default

    def set_cell_value(self, r: int, c: int, value: Any) -> None:
        self.dirty = True
        cell = self.cells.get((r, c))
        if cell is None:
            cell = self.new_cell(r, c)
            cell.value = value
            self.cells[(r, c)] = cell
        else:
            cell.value = value
            cell.spill_origin = None  # typed over a spill: the user's value blocks it

    def is_empty(self, r: int, c: int) -> bool:
        cell = self.cells.get((r, c))
        if cell is None:
            return True
        val = cell.get_display_value()
        return val is None or val == ""

    def get_formatted_text(self, r: int, c: int) -> str:
        cell = self.cells.get((r, c))
        if cell is None:
            return ""
        val = cell.get_display_value()
        if val is None or val == "":
            return ""
        res = format_value(val, cell.format_code)
        return res.text

    def get_effective_alignment(self, r: int, c: int) -> tuple[str, str]:
        """Return (align_h, align_v) for cell at (r, c)."""
        cell = self.cells.get((r, c))
        if cell is None:
            return ("left", "bottom")
        return (cell.get_effective_align_h(), cell.get_effective_align_v())
