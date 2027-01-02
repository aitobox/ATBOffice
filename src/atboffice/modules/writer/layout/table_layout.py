# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire table layout engine (Word 2003 port).

Computes table geometry, column widths, multi-paragraph cell layout,
row height resolution with vertical merges, vertical alignment,
and cross-page splitting with repeated header rows.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from atboffice.drawing.compound_border import border_width, compound_widths
from atboffice.modules.writer.layout.cell_direction import (
    TurnedFrame,
    is_turned,
    shorten_turned,
    turned_frame,
    turned_margins,
)
from atboffice.modules.writer.layout.float_anchor import (
    anchor_place,
    anchor_places,
    follows_text,
)
from atboffice.modules.writer.layout.portions import (
    LayoutLine,
    ParagraphLayout,
    layout_paragraph,
    spacing_between,
)
from atboffice.modules.writer.layout.table_autofit import (
    columns_follow_text,
    content_widths,
    fit_to_contents,
    grid_for_nested,
    hold_nested,
)
from atboffice.modules.writer.layout.wrap import FloatBox, resolve_float_box
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    Table,
    TextItem,
)
from atboffice.modules.writer.models.drawing import WrapMode
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    ParagraphProperties,
    RunProperties,
    ShadingProperties,
)
from atboffice.modules.writer.models.styles import (
    _default_style_id,
    canonical_style_id,
    merge_p_props,
    merge_r_props,
    style_resolution_scope,
)
from atboffice.modules.writer.models.table import CellMapEntry, table_map
from atboffice.modules.writer.models.table_look import DEFAULT_TBL_LOOK

_TEXT_WRAPS = (WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.THROUGH, WrapMode.TOP_BOTTOM)
# Word sets no text beside an object where less than an inch is left (points).
_MIN_WRAP_WIDTH = 72.0
# Rows lower than this hold no line of text (points).
_LOW_ROW = 12.0


@dataclass
class CellLayout:
    """Computed layout geometry and paragraphs for a single cell."""

    cell: Cell
    col_idx: int
    row_idx: int
    x: float
    y: float
    width: float
    height: float
    paragraphs_layout: list[ParagraphLayout] = field(default_factory=list)
    # Ordered cell content (paragraphs and nested tables) with their top offsets
    # relative to the cell's content origin (before the paragraph's space-before).
    block_layouts: list[ParagraphLayout | TableLayout] = field(default_factory=list)
    block_tops: list[float] = field(default_factory=list)
    block_indices: list[int] | None = None
    borders: dict[str, BorderProperties] = field(default_factory=dict)
    shd: ShadingProperties = field(default_factory=ShadingProperties)
    v_align: str = "top"
    content_offset_y: float = 0.0
    content_height: float = 0.0
    mar_t: float = 0.0
    mar_b: float = 0.0
    mar_l: float = 5.4
    mar_r: float = 5.4
    # w:textDirection. When the text runs up or down the page, the margins, the offset, the
    # content height and the blocks are those of the cell lying on its side (cell_direction.py).
    text_direction: str | None = None
    # (top, bottom, left border, right border) of each row a merged cell spans, in points
    # from its top, when the rows differ in them; otherwise ``borders`` holds the sides (#1109).
    side_borders: list[tuple[float, float, BorderProperties, BorderProperties]] = field(
        default_factory=list
    )
    # The sides by row alone, until the row heights are known.
    row_sides: list[tuple[BorderProperties, BorderProperties]] = field(default_factory=list)
    # Empty, and its end mark takes no room (w:hideMark).
    compact: bool = False


def resolve_cell_borders(
    tbl_borders: dict[str, BorderProperties] | None,
    cell_borders: dict[str, BorderProperties] | None,
    row_idx: int,
    col_idx: int,
    rowspan: int,
    span: int,
    num_rows: int,
    num_cols: int,
    cond_borders: dict[str, BorderProperties] | None = None,
    direct_borders: dict[str, BorderProperties] | None = None,
) -> dict[str, BorderProperties]:
    """Resolve cascading borders for a cell.

    Precedence: direct ``tcBorders`` > conditional ``tblStylePr`` borders >
    table-level ``tblBorders`` (outer vs insideH/insideV). Also preserves diagonal
    borders ``tl2br`` and ``tr2bl``.

    ``direct_borders`` are those the table itself states, not its style. As in Word, a cell
    side of ``val="none" sz="0"`` does not hide them; ``nil`` does (#1299).
    """
    tb = tbl_borders or {}
    cb = cond_borders or {}
    own = cell_borders or {}
    direct = direct_borders or {}

    def pick(side: str, outer_key: str, inner_key: str, is_outer: bool) -> BorderProperties:
        if side in own:
            stated = direct.get(outer_key if is_outer else inner_key)
            if stated is not None and _is_drawn(stated) and _is_unset(own[side]):
                return stated
            return own[side]
        if side in cb:
            return cb[side]
        key = outer_key if is_outer else inner_key
        if key in cb:
            return cb[key]
        if key in tb:
            return tb[key]
        return BorderProperties(val="none")

    out: dict[str, BorderProperties] = {
        "top": pick("top", "top", "insideH", row_idx == 0),
        "bottom": pick("bottom", "bottom", "insideH", row_idx + rowspan >= num_rows),
        "left": pick("left", "left", "insideV", col_idx == 0),
        "right": pick("right", "right", "insideV", col_idx + span >= num_cols),
    }
    for diag in ("tl2br", "tr2bl"):
        if diag in own:
            out[diag] = own[diag]
        elif diag in cb:
            out[diag] = cb[diag]
    return out


def _compound_room(border: BorderProperties | None) -> float:
    """What a border of several lines needs of the height of a cell, in points.

    Half of it lies in the cell; the first two points fit into the space above the letters.
    """
    if not compound_widths(border):
        return 0.0
    return max(0.0, border_width(border) / 2.0 - 2.0)


def _is_drawn(border: BorderProperties) -> bool:
    return (border.val or "none") not in ("none", "nil", "hidden")


def _is_unset(border: BorderProperties) -> bool:
    """``w:val="none" w:sz="0"``. A pen of no line, as Quire sets it, has a width."""
    return border.val == "none" and border.sz == 0.0


def _hides_its_mark(cell: Cell) -> bool:
    """Whether ``cell`` is empty and w:hideMark keeps its end mark from taking room (#1108)."""
    if not cell.tc_pr.hide_mark or len(cell.blocks) != 1:
        return False
    para = cell.blocks[0]
    if not isinstance(para, Paragraph) or para.p_pr.num is not None:
        return False
    return all(isinstance(item, TextItem) and not item.text for item in para.runs)


def _merged_cell_sides(
    table: Table,
    style_props: dict[str, Any],
    cells: list[list[CellMapEntry]],
    entry: CellMapEntry,
    num_rows: int,
    num_cols: int,
    borders: dict[str, BorderProperties],
) -> list[tuple[BorderProperties, BorderProperties]]:
    """Borders of a vertically merged cell, from the cells it is made of (#1109).

    The last of them sets the bottom of ``borders``. Returns the left and right border of
    every row, or nothing when they are the same all the way down. A cell that states no
    side of its own goes on with the side of the first one.
    """
    first = entry.cell.tc_pr.borders or {}
    sides = [(borders["left"], borders["right"])]
    for r_idx in range(entry.row_idx + 1, entry.row_idx + entry.rowspan):
        part = next(e for e in cells[r_idx] if e.col_idx == entry.col_idx)
        own = part.cell.tc_pr.borders or {}
        style = resolve_cell_style(table, style_props, r_idx, entry.col_idx, num_rows, num_cols)
        resolved = resolve_cell_borders(
            tbl_borders=style_props["borders"],
            cell_borders={**{k: first[k] for k in ("left", "right") if k in first}, **own},
            row_idx=r_idx,
            col_idx=entry.col_idx,
            rowspan=1,
            span=entry.span,
            num_rows=num_rows,
            num_cols=num_cols,
            cond_borders=style["borders"],
            direct_borders=table.tbl_pr.borders,
        )
        sides.append((resolved["left"], resolved["right"]))
        borders["bottom"] = resolved["bottom"]
    return sides if any(pair != sides[0] for pair in sides[1:]) else []


@dataclass
class RowLayout:
    """Computed layout geometry and cells for a single table row."""

    row: Row
    row_idx: int
    y: float
    height: float
    cells: list[CellLayout] = field(default_factory=list)
    is_header: bool = False
    is_repeated_header: bool = False


@dataclass
class TableLayout:
    """Computed layout for an entire table or page slice of a table."""

    table: Table
    x: float
    y: float
    width: float
    height: float
    rows: list[RowLayout] = field(default_factory=list)
    grid: list[float] = field(default_factory=list)
    total_grid_width: float = 0.0
    continuation_cell_state: dict[int, tuple[int, int]] | None = None


# Guard against pathological nesting depth in malformed documents.
_MAX_NESTING_DEPTH = 16


def _table_style_chain(doc: Document, table: Table) -> list[Any]:
    """Return the table style chain, most-derived first, following basedOn (cycle-safe)."""
    styles = getattr(doc, "styles", None) or {}
    style_id = canonical_style_id(doc, getattr(table.tbl_pr, "style", "") or "")
    st = styles.get(style_id)
    if st is None or getattr(st, "style_type", "") != "table":
        # Unknown / absent style: fall back to the document's default table style.
        default_sid = _default_style_id(doc, "table")
        st = styles.get(default_sid)
        if st is not None and getattr(st, "style_type", "") != "table":
            st = None
    chain: list[Any] = []
    seen: set[str] = set()
    while st is not None and st.id not in seen:
        seen.add(st.id)
        chain.append(st)
        st = styles.get(canonical_style_id(doc, st.based_on)) if st.based_on else None
    return chain


_DEFAULT_CELL_MAR: dict[str, float] = {"t": 0.0, "b": 0.0, "l": 5.4, "r": 5.4}


def _shd_is_explicit(shd: ShadingProperties | None) -> bool:
    """True when ``shd`` carries an explicit shading fill, pattern, or theme."""
    if shd is None:
        return False
    return (
        (shd.fill or "auto").lower() != "auto"
        or (shd.val or "clear").lower() != "clear"
        or bool(getattr(shd, "theme_attrs", None))
    )


def resolve_table_style_props(doc: Document, table: Table) -> dict[str, Any]:
    """Resolve effective table borders, shading, band sizes, indent, jc, cell margins,
    style pPr/rPr/tcPr, and conditional ``tblStylePr`` map along ``basedOn``.

    Style values cascade along ``basedOn``; direct ``w:tblPr`` values override
    the style per border side, shading, band size, indent, alignment, and cell margin.
    """
    borders: dict[str, BorderProperties] = {}
    ind = 0.0
    jc = "left"
    cell_mar: dict[str, float] = dict(_DEFAULT_CELL_MAR)
    shd: ShadingProperties | None = None
    row_band = 1
    col_band = 1
    p_pr = ParagraphProperties()
    r_pr = RunProperties()
    tc_pr: dict[str, Any] = {}
    cond: dict[str, dict[str, Any]] = {}
    for st in reversed(_table_style_chain(doc, table)):
        st_tbl_pr = getattr(st, "tbl_pr", None) or {}
        borders.update(st_tbl_pr.get("borders") or {})
        if st_tbl_pr.get("ind") is not None:
            ind = float(st_tbl_pr["ind"])
        if st_tbl_pr.get("jc"):
            jc = str(st_tbl_pr["jc"])
        if st_tbl_pr.get("cell_mar"):
            cell_mar.update(st_tbl_pr["cell_mar"])
        if _shd_is_explicit(st_tbl_pr.get("shd")):
            shd = st_tbl_pr["shd"]
        if st_tbl_pr.get("row_band"):
            row_band = max(1, int(st_tbl_pr["row_band"]))
        if st_tbl_pr.get("col_band"):
            col_band = max(1, int(st_tbl_pr["col_band"]))
        if getattr(st, "p_pr", None) is not None:
            p_pr = merge_p_props(p_pr, st.p_pr)
        if getattr(st, "r_pr", None) is not None:
            r_pr = merge_r_props(r_pr, st.r_pr)
        st_tc_pr = getattr(st, "tc_pr", None) or {}
        if st_tc_pr:
            merged_tc = dict(tc_pr)
            if st_tc_pr.get("borders"):
                merged_tc["borders"] = {**(tc_pr.get("borders") or {}), **st_tc_pr["borders"]}
            for k, v in st_tc_pr.items():
                if k != "borders":
                    merged_tc[k] = v
            tc_pr = merged_tc
        st_cond = getattr(st, "cond", None) or {}
        for k, entry in st_cond.items():
            if not entry:
                continue
            prev = cond.get(k)
            if prev is None:
                cond[k] = dict(entry)
            else:
                merged = dict(prev)
                if entry.get("p_pr") is not None:
                    merged["p_pr"] = (
                        merge_p_props(prev["p_pr"], entry["p_pr"])
                        if prev.get("p_pr") is not None
                        else entry["p_pr"]
                    )
                if entry.get("r_pr") is not None:
                    merged["r_pr"] = (
                        merge_r_props(prev["r_pr"], entry["r_pr"])
                        if prev.get("r_pr") is not None
                        else entry["r_pr"]
                    )
                if entry.get("tc_pr"):
                    prev_tc = prev.get("tc_pr") or {}
                    mtc = {**prev_tc, **entry["tc_pr"]}
                    if prev_tc.get("borders") or entry["tc_pr"].get("borders"):
                        mtc["borders"] = {
                            **(prev_tc.get("borders") or {}),
                            **(entry["tc_pr"].get("borders") or {}),
                        }
                    merged["tc_pr"] = mtc
                if entry.get("tbl_pr"):
                    prev_tbl = prev.get("tbl_pr") or {}
                    mtbl = {**prev_tbl, **entry["tbl_pr"]}
                    if prev_tbl.get("borders") or entry["tbl_pr"].get("borders"):
                        mtbl["borders"] = {
                            **(prev_tbl.get("borders") or {}),
                            **(entry["tbl_pr"].get("borders") or {}),
                        }
                    merged["tbl_pr"] = mtbl
                cond[k] = merged

    borders.update(table.tbl_pr.borders or {})
    if _shd_is_explicit(getattr(table.tbl_pr, "shd", None)):
        shd = table.tbl_pr.shd
    direct_rb = getattr(table.tbl_pr, "row_band", 1) or 1
    if direct_rb != 1:
        row_band = max(1, int(direct_rb))
    direct_cb = getattr(table.tbl_pr, "col_band", 1) or 1
    if direct_cb != 1:
        col_band = max(1, int(direct_cb))
    direct_ind = getattr(table.tbl_pr, "ind", None)
    if direct_ind is not None:
        ind = float(direct_ind)
    direct_jc = getattr(table.tbl_pr, "jc", "left") or "left"
    if getattr(table.tbl_pr, "jc_explicit", False) or direct_jc != "left":
        jc = direct_jc
    direct_mar = table.tbl_pr.cell_mar
    if direct_mar and (
        getattr(table.tbl_pr, "cell_mar_explicit", False) or direct_mar != _DEFAULT_CELL_MAR
    ):
        cell_mar.update(direct_mar)
    return {
        "borders": borders,
        "shd": shd,
        "row_band": row_band,
        "col_band": col_band,
        "ind": ind,
        "jc": jc,
        "cell_mar": cell_mar,
        "p_pr": p_pr,
        "r_pr": r_pr,
        "tc_pr": tc_pr,
        "cond": cond,
    }


def cell_conds(
    table: Table,
    row_idx: int,
    col_idx: int,
    num_rows: int,
    num_cols: int,
    look: dict[str, bool] | None = None,
    row_band: int = 1,
    col_band: int = 1,
) -> list[str]:
    """Return ordered conditional ``w:tblStylePr`` keys applying to cell ``(row_idx, col_idx)``.

    Matches Word / ``.vibeoffice`` precedence:
    ``wholeTable`` -> vertical bands -> horizontal bands -> ``firstCol``/``lastCol`` ->
    ``firstRow`` (including all leading consecutive ``tblHeader`` rows) -> ``lastRow`` ->
    corner cells (``nwCell``, ``neCell``, ``swCell``, ``seCell``).
    """
    lk = look if look else DEFAULT_TBL_LOOK
    out: list[str] = ["wholeTable"]
    hdr_rows = 0
    if lk.get("firstRow"):
        hdr_rows = 1
        rows = table.rows
        while (
            hdr_rows < len(rows)
            and rows[hdr_rows - 1].tr_pr.tbl_header
            and rows[hdr_rows].tr_pr.tbl_header
        ):
            hdr_rows += 1
    body_r = row_idx - hdr_rows
    band_r = max(1, int(row_band or 1))
    band_c = max(1, int(col_band or 1))
    if not lk.get("noVBand"):
        cc = col_idx - (1 if lk.get("firstCol") else 0)
        if cc >= 0 and not (lk.get("lastCol") and col_idx == num_cols - 1):
            out.append("band2Vert" if (cc // band_c) % 2 else "band1Vert")
    if (
        not lk.get("noHBand")
        and body_r >= 0
        and not (lk.get("lastRow") and row_idx == num_rows - 1)
    ):
        out.append("band2Horz" if (body_r // band_r) % 2 else "band1Horz")
    if lk.get("firstCol") and col_idx == 0:
        out.append("firstCol")
    if lk.get("lastCol") and col_idx == num_cols - 1:
        out.append("lastCol")
    if lk.get("firstRow") and row_idx < hdr_rows:
        out.append("firstRow")
    if lk.get("lastRow") and row_idx == num_rows - 1:
        out.append("lastRow")
    if lk.get("firstRow") and lk.get("firstCol") and row_idx < hdr_rows and col_idx == 0:
        out.append("nwCell")
    if lk.get("firstRow") and lk.get("lastCol") and row_idx < hdr_rows and col_idx == num_cols - 1:
        out.append("neCell")
    if lk.get("lastRow") and lk.get("firstCol") and row_idx == num_rows - 1 and col_idx == 0:
        out.append("swCell")
    if (
        lk.get("lastRow")
        and lk.get("lastCol")
        and row_idx == num_rows - 1
        and col_idx == num_cols - 1
    ):
        out.append("seCell")
    return out


def resolve_cell_style(
    table: Table,
    style_props: dict[str, Any],
    row_idx: int,
    col_idx: int,
    num_rows: int,
    num_cols: int,
) -> dict[str, Any]:
    """Resolve effective conditional ``tcPr``, ``borders``, ``rPr``, and ``pPr`` for a cell."""
    look = getattr(table.tbl_pr, "look", None) or DEFAULT_TBL_LOOK
    conds = cell_conds(
        table,
        row_idx,
        col_idx,
        num_rows,
        num_cols,
        look=look,
        row_band=style_props.get("row_band", 1),
        col_band=style_props.get("col_band", 1),
    )
    tc_pr: dict[str, Any] = dict(style_props.get("tc_pr") or {})
    borders: dict[str, BorderProperties] = dict(tc_pr.get("borders") or {})
    r_pr: RunProperties = style_props["r_pr"]
    p_pr: ParagraphProperties = style_props["p_pr"]
    cond_map = style_props.get("cond") or {}
    for c_key in conds:
        cf = cond_map.get(c_key)
        if not cf:
            continue
        cf_tc = cf.get("tc_pr")
        if cf_tc:
            for k, v in cf_tc.items():
                if k == "borders":
                    borders.update(v)
                else:
                    tc_pr[k] = v
        cf_tbl = cf.get("tbl_pr")
        if cf_tbl and cf_tbl.get("borders"):
            borders.update(cf_tbl["borders"])
        if cf.get("r_pr") is not None:
            r_pr = merge_r_props(r_pr, cf["r_pr"])
        if cf.get("p_pr") is not None:
            p_pr = merge_p_props(p_pr, cf["p_pr"])
    return {
        "tc_pr": tc_pr,
        "borders": borders,
        "r_pr": r_pr,
        "p_pr": p_pr,
        "conds": conds,
    }


def _wrapped_float_bottom(p: Paragraph, pl: ParagraphLayout, top: float, inner_w: float) -> float:
    """How far down a cell reaches for the objects anchored in ``p``, or 0 (#868).

    Word grows a row until it holds every object that is laid out in the cell and wraps
    text. Where an object leaves less than an inch beside it, the line that anchors it
    goes below the object.
    """
    bottom = 0.0
    for run in p.runs:
        f_pr = getattr(run, "float_pr", None)
        if f_pr is None or not f_pr.layout_in_cell or f_pr.use_simple_pos:
            continue
        if f_pr.wrap not in _TEXT_WRAPS or f_pr.pos_v.rel not in ("paragraph", "line"):
            continue
        end = top + float(f_pr.pos_v.offset or 0.0) + run.height + f_pr.dist.bottom
        if f_pr.wrap == WrapMode.TOP_BOTTOM or inner_w - run.width < _MIN_WRAP_WIDTH:
            end += pl.lines[0].height if pl.lines else 0.0
        bottom = max(bottom, end)
    return bottom


#: Horizontal positions that are counted from the cell an object is laid out in.
_CELL_ANCHORS = ("column", "character", "margin")


def _cell_float_boxes(
    p: Paragraph,
    pl: ParagraphLayout,
    text_area: tuple[float, float],
    top: float,
    sect: Any,
) -> list[FloatBox]:
    """Boxes of the objects anchored in ``p`` that the text of its cell wraps around (#938).

    ``text_area`` is the left edge and width of the cell's text, and ``top`` the height of
    the paragraph's first line, all counted from the cell's corner. A cell does not know its
    place on the page, so objects placed on the page itself are left out.
    """
    out: list[FloatBox] = []
    left, width = text_area
    for run in p.runs:
        f_pr = getattr(run, "float_pr", None)
        if f_pr is None or not f_pr.layout_in_cell or f_pr.use_simple_pos:
            continue
        if f_pr.wrap not in _TEXT_WRAPS or f_pr.pos_v.rel not in ("paragraph", "line"):
            continue
        if f_pr.wrap != WrapMode.TOP_BOTTOM and f_pr.pos_h.rel not in _CELL_ANCHORS:
            continue
        ax, ay = anchor_place(pl, p, run) or (0.0, 0.0)
        fb = resolve_float_box(
            item=run,
            page_dims=(sect.pg_w, sect.pg_h),
            margin_dims=(sect.ml, sect.mr, sect.mt, sect.mb),
            col_dims=(left, width),
            para_top=top,
            anchor_x=left + ax,
            anchor_y=top + ay,
            in_cell=True,
        )
        if width - run.width < _MIN_WRAP_WIDTH:  # too little room beside it: text goes below
            fb.wrap_mode = WrapMode.TOP_BOTTOM
        out.append(fb)
    return out


def layout_table(
    table: Table,
    container_width: float,
    doc: Document,
    _depth: int = 0,
    *,
    para_layout_fn: Callable[..., ParagraphLayout] | None = None,
) -> TableLayout:
    """Layout a Table block into geometric coordinates and paragraph portions.

    Nested tables inside cells are laid out recursively with the cell's inner
    width as their container width.
    """
    with style_resolution_scope(doc):
        return _layout_table_impl(
            table,
            container_width,
            doc,
            _depth=_depth,
            para_layout_fn=para_layout_fn,
        )


def _flow_cell_blocks(
    cell: Cell,
    inner_w: float,
    mar_l: float,
    mar_t: float,
    cell_ctx: dict[str, Any],
    doc: Document,
    _depth: int,
    para_layout_fn: Callable[..., ParagraphLayout] | None,
) -> tuple[list[ParagraphLayout], list[ParagraphLayout | TableLayout], list[float], float]:
    """Lay out what is in ``cell`` in lines of ``inner_w``.

    Returns the paragraphs, all blocks, their tops below the margin, and where they end,
    counted from the cell's top edge.
    """
    layout_p = para_layout_fn or layout_paragraph
    p_layouts: list[ParagraphLayout] = []
    items: list[ParagraphLayout | TableLayout] = []
    item_tops: list[float] = []
    cur_p_y = mar_t
    float_bottom = 0.0
    cell_floats: list[FloatBox] = []  # in points from the cell's top left corner
    cell_blocks = cell.blocks
    prev_pl: ParagraphLayout | None = None
    for b_idx, block in enumerate(cell_blocks):
        if isinstance(block, Paragraph):
            playout = layout_p(
                p=block,
                container_width=inner_w,
                section_props=doc.sect,
                doc=doc,
                table_context=cell_ctx,
            )
            # Word drops Auto spacing at the cell's edges, and adjacent paragraphs
            # are separated by the larger of space after / space before.
            sp_b = playout.space_before
            sp_a = playout.space_after
            if b_idx == 0 and playout.before_auto:
                sp_b = 0.0
            if b_idx == len(cell_blocks) - 1 and playout.after_auto:
                sp_a = 0.0
            if prev_pl is not None:
                # prev_pl's effective space after is already counted below it
                prev_a = prev_pl.effective_space_after
                gap = spacing_between(prev_pl, playout, prev_after=prev_a, cur_before=sp_b)
                if prev_pl.contextual and prev_pl.style_id == playout.style_id:
                    cur_p_y -= prev_a
                    prev_pl.effective_space_after = 0.0
                    prev_a = 0.0
                sp_b = max(0.0, gap - prev_a)
            own_floats = _cell_float_boxes(
                block, playout, (mar_l, inner_w), cur_p_y + sp_b, doc.sect
            )
            flat = playout
            if own_floats or cell_floats:
                if cell_floats and any(follows_text(fb.item) for fb in own_floats):
                    # Objects of the paragraphs above move this anchor.
                    flat = layout_p(
                        p=block,
                        container_width=inner_w,
                        section_props=doc.sect,
                        doc=doc,
                        table_context=cell_ctx,
                        float_boxes=cell_floats,
                        y_offset=cur_p_y + sp_b,
                        col_left=mar_l,
                    )
                    own_floats = _cell_float_boxes(
                        block, flat, (mar_l, inner_w), cur_p_y + sp_b, doc.sect
                    )
                cell_floats.extend(own_floats)
                playout = layout_p(
                    p=block,
                    container_width=inner_w,
                    section_props=doc.sect,
                    doc=doc,
                    table_context=cell_ctx,
                    float_boxes=cell_floats,
                    y_offset=cur_p_y + sp_b,
                    col_left=mar_l,
                )
            places = anchor_places(flat, playout, block)
            if places:  # a paragraph with floating objects is never a cached one
                playout.float_places = places
            playout.effective_space_before = sp_b
            playout.effective_space_after = sp_a
            prev_pl = playout
            p_layouts.append(playout)
            items.append(playout)
            item_tops.append(cur_p_y - mar_t)
            float_bottom = max(
                float_bottom, _wrapped_float_bottom(block, playout, cur_p_y, inner_w)
            )
            cur_p_y += (
                playout.height + playout.effective_space_before + playout.effective_space_after
            )
        elif isinstance(block, Table) and _depth < _MAX_NESTING_DEPTH:
            inner_tl = _layout_table_impl(
                block,
                inner_w,
                doc,
                _depth=_depth + 1,
                para_layout_fn=para_layout_fn,
            )
            # Keep the nested table inside its cell: clamp its indent so the
            # table never starts left of, or runs past, the cell's text box.
            inner_tl.x = min(max(inner_tl.x, 0.0), max(0.0, inner_w - inner_tl.width))
            items.append(inner_tl)
            item_tops.append(cur_p_y - mar_t)
            cur_p_y += inner_tl.height
            prev_pl = None
    return p_layouts, items, item_tops, max(cur_p_y, float_bottom)


def _layout_table_impl(
    table: Table,
    container_width: float,
    doc: Document,
    _depth: int = 0,
    *,
    para_layout_fn: Callable[..., ParagraphLayout] | None = None,
) -> TableLayout:
    container_width = max(20.0, container_width)
    style_props = resolve_table_style_props(doc, table)
    # Columns that fit their text make room for nested tables too (see fit_to_contents).
    follows_text = columns_follow_text(table)
    for_nested = None if follows_text else grid_for_nested(table, style_props["cell_mar"])
    raw_grid = for_nested or table.grid
    total_raw_grid = sum(raw_grid) if raw_grid else container_width
    if total_raw_grid <= 0:
        total_raw_grid = container_width

    # Resolve grid scaling
    jc = style_props["jc"]
    allow_overhang = _depth == 0 and jc in ("center", "right", "end")
    w_type = getattr(table.tbl_pr, "w_type", "auto")
    tbl_w = getattr(table.tbl_pr, "w", 0.0) or 0.0
    if w_type == "pct" and tbl_w > 0:
        target_w = container_width * (tbl_w / 5000.0)
        if _depth > 0:
            target_w = min(target_w, container_width)
    elif w_type == "dxa" and tbl_w > 0:
        target_w = tbl_w if allow_overhang else min(tbl_w, container_width)
        # An automatic layout keeps columns that are wider together, where there is room (#1382).
        if table.tbl_pr.layout != "fixed" and for_nested is None:
            if tbl_w < total_raw_grid <= container_width:
                target_w = total_raw_grid
    elif total_raw_grid > container_width and not allow_overhang:
        target_w = container_width
    else:
        target_w = total_raw_grid

    scale = target_w / total_raw_grid
    resolved_grid = [round(g * scale, 2) for g in raw_grid] if raw_grid else [target_w]

    m = table_map(table)
    num_rows = len(table.rows)
    if follows_text or for_nested is not None:
        n_cols = len(table.grid)

        def cell_context(entry: CellMapEntry) -> dict[str, Any]:
            style = resolve_cell_style(
                table, style_props, entry.row_idx, entry.col_idx, num_rows, n_cols
            )
            return {"tbl_p_pr": style["p_pr"], "tbl_r_pr": style["r_pr"]}

        if for_nested is None:
            fitted = fit_to_contents(doc, table, container_width, cell_context)
        else:
            fitted = hold_nested(
                doc, table, resolved_grid, for_nested, container_width, cell_context
            )
        resolved_grid = [round(w, 2) for w in fitted]
    row_max_cols = max(
        (
            max(0, int(getattr(row.tr_pr, "grid_before", 0) or 0))
            + sum(max(1, getattr(c.tc_pr, "grid_span", 1) or 1) for c in row.cells)
            + max(0, int(getattr(row.tr_pr, "grid_after", 0) or 0))
            for row in table.rows
        ),
        default=len(resolved_grid),
    )
    num_cols = max(len(resolved_grid), row_max_cols, 1)
    if len(resolved_grid) < num_cols:
        pad_w = round(resolved_grid[-1] if resolved_grid else target_w / num_cols, 2)
        resolved_grid.extend([pad_w] * (num_cols - len(resolved_grid)))

    # Precalculate column X boundaries
    col_xs = [0.0]
    for w in resolved_grid:
        col_xs.append(col_xs[-1] + w)

    table_width = col_xs[-1]
    rtl = table.tbl_pr.bidi_visual is True  # w:bidiVisual: the first column is rightmost
    cell_mar = style_props["cell_mar"]
    mar_l = float(cell_mar.get("l", 5.4))
    mar_r = float(cell_mar.get("r", 5.4))
    mar_t = float(cell_mar.get("t", 0.0))
    mar_b = float(cell_mar.get("b", 0.0))
    tbl_shd: ShadingProperties | None = style_props.get("shd")

    # 1. Compute paragraph layouts and content height for each cell
    cell_layouts_grid: list[list[CellLayout | None]] = [[None] * num_cols for _ in range(num_rows)]
    turned_contexts: dict[int, dict[str, Any]] = {}  # id(cell) -> style context

    for r_idx, row in enumerate(table.rows):
        row_entries = m[r_idx]
        for entry in row_entries:
            if entry.is_hidden:
                continue
            c0 = entry.col_idx
            c1 = min(len(col_xs) - 1, c0 + entry.span)
            cell_w = col_xs[c1] - col_xs[c0]

            cs = resolve_cell_style(table, style_props, r_idx, c0, num_rows, num_cols)
            cs_tc = cs["tc_pr"]

            # Cascade per-cell margin: direct tc_mar > conditional tc_mar > tbl_cell_mar
            cs_mar = cs_tc.get("tc_mar") or {}
            tc_mar = entry.cell.tc_pr.tc_mar or {}
            c_mar_l = float(tc_mar.get("l", cs_mar.get("l", mar_l)))
            c_mar_r = float(tc_mar.get("r", cs_mar.get("r", mar_r)))
            c_mar_t = float(tc_mar.get("t", cs_mar.get("t", mar_t)))
            c_mar_b = float(tc_mar.get("b", cs_mar.get("b", mar_b)))

            inner_w = max(10.0, cell_w - c_mar_l - c_mar_r)

            resolved_bds = resolve_cell_borders(
                tbl_borders=style_props["borders"],
                cell_borders=entry.cell.tc_pr.borders,
                row_idx=r_idx,
                col_idx=c0,
                rowspan=entry.rowspan,
                span=entry.span,
                num_rows=num_rows,
                num_cols=num_cols,
                cond_borders=cs["borders"],
                direct_borders=table.tbl_pr.borders,
            )
            # Thick borders of several lines keep off the text (#1137).
            c_mar_t += _compound_room(resolved_bds.get("top"))
            c_mar_b += _compound_room(resolved_bds.get("bottom"))

            # Shading precedence: direct cell > conditional style > table/style shading
            own_shd = entry.cell.tc_pr.shd
            if _shd_is_explicit(own_shd):
                eff_shd = own_shd
            elif _shd_is_explicit(cs_tc.get("shd")):
                eff_shd = cs_tc["shd"]
            elif _shd_is_explicit(tbl_shd):
                eff_shd = tbl_shd
            else:
                eff_shd = ShadingProperties()
            assert eff_shd is not None
            cell_bg = eff_shd.effective_fill()

            cell_ctx: dict[str, Any] = {
                "tbl_p_pr": cs["p_pr"],
                "tbl_r_pr": cs["r_pr"],
            }
            if cell_bg:
                cell_ctx["cell_bg"] = cell_bg

            direction = entry.cell.tc_pr.text_direction
            compact = entry.rowspan == 1 and _hides_its_mark(entry.cell)
            p_layouts: list[ParagraphLayout] = []
            items: list[ParagraphLayout | TableLayout] = []
            item_tops: list[float] = []
            if is_turned(direction):
                # The lines are as long as the cell is tall, so they wait for the row heights.
                # The row holds the longest word; merged cells take the height they get, as
                # in Word.
                total_h = 0.0
                if compact:
                    total_h = c_mar_t + c_mar_b
                elif entry.rowspan == 1:
                    longest, _line = content_widths(doc, entry.cell, cell_ctx)
                    total_h = longest + c_mar_t + c_mar_b
                c_mar_l, c_mar_t, c_mar_r, c_mar_b = turned_margins(
                    direction, c_mar_l, c_mar_t, c_mar_r, c_mar_b
                )
                turned_contexts[id(entry.cell)] = cell_ctx
            else:
                p_layouts, items, item_tops, content_end = _flow_cell_blocks(
                    entry.cell, inner_w, c_mar_l, c_mar_t, cell_ctx, doc, _depth, para_layout_fn
                )
                total_h = (c_mar_t if compact else content_end) + c_mar_b

            row_sides: list[tuple[BorderProperties, BorderProperties]] = []
            if entry.rowspan > 1:
                row_sides = _merged_cell_sides(
                    table, style_props, m, entry, num_rows, num_cols, resolved_bds
                )
            if rtl:  # "left" is the side a row starts from
                resolved_bds["left"], resolved_bds["right"] = (
                    resolved_bds["right"],
                    resolved_bds["left"],
                )
                row_sides = [(right, left) for left, right in row_sides]

            own_va = entry.cell.tc_pr.v_align or "top"
            if getattr(entry.cell.tc_pr, "v_align_explicit", False) or own_va != "top":
                eff_va = own_va
            else:
                eff_va = str(cs_tc.get("v_align") or "top")

            cl = CellLayout(
                cell=entry.cell,
                col_idx=c0,
                row_idx=r_idx,
                x=table_width - col_xs[c1] if rtl else col_xs[c0],
                y=0.0,
                width=cell_w,
                height=total_h,
                paragraphs_layout=p_layouts,
                block_layouts=items,
                block_tops=item_tops,
                borders=resolved_bds,
                shd=ShadingProperties(
                    val=eff_shd.val,
                    color=eff_shd.color,
                    fill=eff_shd.fill,
                    theme_attrs=dict(eff_shd.theme_attrs),
                ),
                v_align=eff_va,
                content_height=total_h,
                mar_t=c_mar_t,
                mar_b=c_mar_b,
                mar_l=c_mar_l,
                mar_r=c_mar_r,
                text_direction=direction,
                row_sides=row_sides,
                compact=compact,
            )
            cell_layouts_grid[r_idx][c0] = cl

    # 2. Compute Row Heights
    row_heights: list[float] = [18.0] * num_rows
    for r_idx, row in enumerate(table.rows):
        single_row_cells = [
            cell_layouts_grid[r_idx][e.col_idx]
            for e in m[r_idx]
            if not e.is_hidden
            and e.rowspan == 1
            and cell_layouts_grid[r_idx][e.col_idx] is not None
        ]
        max_content = max((c.content_height for c in single_row_cells), default=18.0)
        tr_pr = row.tr_pr
        h = tr_pr.h
        h_rule = tr_pr.h_rule or "auto"
        if h_rule == "exact" and h is not None:
            rh = float(h)
        elif h_rule == "atLeast" and h is not None:
            rh = max(float(h), max_content)
        else:
            rh = max(max_content, 18.0)
        if h is not None and h_rule != "exact" and single_row_cells and rh < _LOW_ROW:
            if all(c.compact for c in single_row_cells):
                # As low as the row may be, Word leaves room for the line above it.
                tops = (c.borders.get("top") for c in single_row_cells)
                rh += max((b.sz for b in tops if b is not None and _is_drawn(b)), default=0.0)
        row_heights[r_idx] = rh

    # Spanned cells height expansion
    for r_idx in range(num_rows):
        for entry in m[r_idx]:
            if not entry.is_hidden and entry.rowspan > 1:
                cl = cell_layouts_grid[r_idx][entry.col_idx]
                if cl:
                    sum_spanned_h = sum(row_heights[r_idx : r_idx + entry.rowspan])
                    if cl.content_height > sum_spanned_h:
                        diff = cl.content_height - sum_spanned_h
                        add_per_row = diff / entry.rowspan
                        for r in range(r_idx, r_idx + entry.rowspan):
                            row_heights[r] += add_per_row

    # 3. Finalize RowLayout and CellLayout positions
    row_layouts: list[RowLayout] = []
    cur_y = 0.0

    for r_idx, row in enumerate(table.rows):
        rh = row_heights[r_idx]
        is_hdr = bool(row.tr_pr.tbl_header)
        rl = RowLayout(
            row=row,
            row_idx=r_idx,
            y=cur_y,
            height=rh,
            cells=[],
            is_header=is_hdr,
            is_repeated_header=False,
        )

        for entry in m[r_idx]:
            if entry.is_hidden:
                continue
            cl = cell_layouts_grid[r_idx][entry.col_idx]
            if not cl:
                continue
            total_cell_h = sum(row_heights[r_idx : r_idx + entry.rowspan])
            cl.y = cur_y
            cl.height = total_cell_h
            if cl.row_sides:
                bottom = 0.0
                for k, (left, right) in enumerate(cl.row_sides):
                    top, bottom = bottom, bottom + row_heights[r_idx + k]
                    cl.side_borders.append((top, bottom, left, right))
            depth = total_cell_h  # the room v_align shares out
            if is_turned(cl.text_direction):
                depth = cl.width
                cl.paragraphs_layout, cl.block_layouts, cl.block_tops, content_end = (
                    _flow_cell_blocks(
                        cl.cell,
                        max(10.0, total_cell_h - cl.mar_l - cl.mar_r),
                        cl.mar_l,
                        cl.mar_t,
                        turned_contexts[id(cl.cell)],
                        doc,
                        _depth,
                        para_layout_fn,
                    )
                )
                cl.content_height = content_end + cl.mar_b

            # Vertical Alignment
            valign = cl.v_align or "top"
            if valign == "center" and depth > cl.content_height:
                cl.content_offset_y = (depth - cl.content_height) / 2.0
            elif valign == "bottom" and depth > cl.content_height:
                cl.content_offset_y = depth - cl.content_height
            else:
                cl.content_offset_y = 0.0

            rl.cells.append(cl)

        row_layouts.append(rl)
        cur_y += rh

    if jc == "center":
        table_x = (container_width - table_width) / 2.0
    elif jc in ("right", "end"):
        table_x = container_width - table_width
    else:
        table_x = style_props["ind"]

    return TableLayout(
        table=table,
        x=table_x,
        y=0.0,
        width=table_width,
        height=cur_y,
        rows=row_layouts,
        grid=resolved_grid,
        total_grid_width=table_width,
    )


def _shallow_reposition_row(
    rl: RowLayout,
    y: float,
    *,
    is_repeated_header: bool = False,
    max_bottom_y: float | None = None,
) -> RowLayout:
    """Create a shallow copy of ``RowLayout`` and its ``CellLayout``s with updated ``y``.

    Avoids ``copy.deepcopy`` on ``Row``/``Cell``/``Paragraph`` DOM objects and
    ``ParagraphLayout`` trees while keeping per-slice coordinates independent.
    When ``max_bottom_y`` is provided, cell heights extending past ``max_bottom_y``
    (e.g. a repeated header cell or bisected oversized ``vMerge`` cell) are clamped.
    """
    new_cells: list[CellLayout] = []
    for c in rl.cells:
        moved = replace(c, y=y)
        if max_bottom_y is not None and y + c.height > max_bottom_y:
            shorten_turned(moved, max(rl.height, max_bottom_y - y))
        new_cells.append(moved)
    return RowLayout(
        row=rl.row,
        row_idx=rl.row_idx,
        y=y,
        height=rl.height,
        cells=new_cells,
        is_header=rl.is_header,
        is_repeated_header=is_repeated_header,
    )


def _compute_vmerge_groups(table: Table) -> list[tuple[int, int]]:
    """Partition row indices into atomic ``(start, end)`` groups respecting ``vMerge``.

    No active vertical merge span crosses a boundary between two groups.
    Chained overlapping merges (e.g. col 0 merges rows 1-2 and col 1 merges rows 2-3)
    are coalesced into a single atomic group ``(1, 4)``.
    """
    num_rows = len(table.rows)
    if num_rows == 0:
        return []
    m = table_map(table)
    row_reach = list(range(num_rows))
    for r_idx in range(num_rows):
        for entry in m[r_idx]:
            if not entry.is_hidden and entry.rowspan > 1:
                end_r = min(num_rows - 1, r_idx + entry.rowspan - 1)
                if end_r > row_reach[r_idx]:
                    row_reach[r_idx] = end_r
    groups: list[tuple[int, int]] = []
    r = 0
    while r < num_rows:
        end = row_reach[r]
        k = r
        while k <= end:
            if row_reach[k] > end:
                end = row_reach[k]
            k += 1
        groups.append((r, end + 1))
        r = end + 1
    return groups


def _group_end_for_row(groups: list[tuple[int, int]], row_idx: int, num_rows: int) -> int:
    """Return the exclusive end row index of the atomic vMerge group containing ``row_idx``."""
    for g_start, g_end in groups:
        if g_start <= row_idx < g_end:
            return g_end
    return min(row_idx + 1, num_rows)


def _slice_para_layout(
    pl: ParagraphLayout,
    start_line: int,
    end_line: int,
    *,
    sp_before: float,
    sp_after: float,
) -> ParagraphLayout:
    """Create a shallow sliced ``ParagraphLayout`` for lines ``[start_line, end_line)``."""
    new_lines: list[LayoutLine] = []
    cur_y = 0.0
    # Lines keep their distances: beside an object several share a row (#938).
    first_top = pl.lines[start_line].top if start_line > 0 else 0.0
    for ln in pl.lines[start_line:end_line]:
        base_off = ln.baseline - ln.top
        top = ln.top - first_top
        new_lines.append(replace(ln, top=top, bottom=top + ln.height, baseline=top + base_off))
        cur_y = max(cur_y, top + ln.height)
    return ParagraphLayout(
        lines=new_lines,
        width=pl.width,
        height=cur_y,
        space_before=pl.space_before,
        space_after=pl.space_after,
        effective_space_before=sp_before,
        effective_space_after=sp_after,
        before_auto=pl.before_auto,
        after_auto=pl.after_auto,
        contextual=pl.contextual,
        style_id=pl.style_id,
        # An object is on the page its anchor is on.
        float_places={
            key: place._replace(y=place.y - first_top, line=place.line - start_line)
            for key, place in pl.float_places.items()
            if start_line <= place.line < end_line
        },
    )


def _row_can_mid_split(rl: RowLayout, g_end: int, cur_r: int) -> bool:
    """True when ``rl`` is eligible for mid-row cross-page splitting."""
    if g_end != cur_r + 1:
        return False
    tr_pr = rl.row.tr_pr
    if tr_pr.cant_split or tr_pr.tbl_header:
        return False
    if (tr_pr.h_rule or "auto") == "exact":
        return False
    # Only rows with multiple lines or blocks in at least one cell can split meaningfully.
    for cl in rl.cells:
        if is_turned(cl.text_direction):
            continue  # its lines run along the row, and stay on one page
        total_lines = 0
        for item in cl.block_layouts:
            if isinstance(item, ParagraphLayout):
                total_lines += max(1, len(item.lines))
            else:
                total_lines += 1
        if total_lines > 1:
            return True
    return False


def _turned_length(cl: CellLayout) -> float:
    """The height that the lines of a cell with turned text need, 0 for other cells (#1108)."""
    if not is_turned(cl.text_direction):
        return 0.0
    ends = [0.0]
    for item in cl.block_layouts:
        if isinstance(item, ParagraphLayout):
            for ln in item.lines:
                start = 0.0 if ln.jc in ("center", "right") else ln.indent_left
                ends.append(start + ln.width)
        else:
            ends.append(item.x + item.width)
    return max(ends) + cl.mar_l + cl.mar_r


def _split_row_for_height(
    rl: RowLayout,
    avail_height: float,
    y: float,
    start_cell_state: dict[int, tuple[int, int]] | None,
    *,
    force_one_line: bool = False,
) -> tuple[RowLayout | None, dict[int, tuple[int, int]] | None]:
    """Slice a single row across a page break within ``avail_height``.

    Returns ``(sliced_row_or_None, next_cell_state_or_None)``. When ``next_cell_state``
    is ``None``, all remaining content of the row fit in this slice.
    """
    any_content = False
    any_remaining = False
    next_state: dict[int, tuple[int, int]] = {}
    built_cells: list[CellLayout] = []
    max_cell_h = 0.0
    if start_cell_state is None:
        # Turned text is not continued, so this part of the row has to be as tall as it is long.
        longest = max((_turned_length(cl) for cl in rl.cells), default=0.0)
        if longest > avail_height + 0.5 and not force_one_line:
            return None, start_cell_state
        max_cell_h = min(longest, avail_height)

    for cl in rl.cells:
        if is_turned(cl.text_direction) and start_cell_state is None:
            # Turned text stays on the page where its row begins.
            next_state[cl.col_idx] = (-1, 0)
            built_cells.append(replace(cl, y=y))
            continue
        st = start_cell_state.get(cl.col_idx, (0, 0)) if start_cell_state is not None else (0, 0)
        if st == (-1, 0):
            next_state[cl.col_idx] = (-1, 0)
            built_cells.append(
                CellLayout(
                    cell=cl.cell,
                    col_idx=cl.col_idx,
                    row_idx=cl.row_idx,
                    x=cl.x,
                    y=y,
                    width=cl.width,
                    height=0.0,
                    paragraphs_layout=[],
                    block_layouts=[],
                    block_tops=[],
                    block_indices=[],
                    borders=cl.borders,
                    shd=cl.shd,
                    v_align="top",
                    content_offset_y=0.0,
                    content_height=0.0,
                    mar_t=0.0,
                    mar_b=cl.mar_b,
                    mar_l=cl.mar_l,
                    mar_r=cl.mar_r,
                    text_direction=cl.text_direction,
                )
            )
            continue

        start_b, start_l = st
        eff_mar_t = cl.mar_t if (start_b == 0 and start_l == 0) else 0.0
        inner_limit = max(0.0, avail_height - eff_mar_t - cl.mar_b)
        new_items: list[ParagraphLayout | TableLayout] = []
        new_p_layouts: list[ParagraphLayout] = []
        new_tops: list[float] = []
        new_indices: list[int] = []
        cur_y = 0.0
        placed_in_cell = False
        cell_rem: tuple[int, int] | None = None

        src_indices = (
            cl.block_indices if cl.block_indices is not None else list(range(len(cl.block_layouts)))
        )

        for b_idx in range(start_b, len(cl.block_layouts)):
            item = cl.block_layouts[b_idx]
            orig_b_idx = src_indices[b_idx] if b_idx < len(src_indices) else b_idx
            if isinstance(item, ParagraphLayout):
                lines = item.lines
                l0 = start_l if b_idx == start_b else 0
                if l0 >= len(lines):
                    continue
                sp_b = (
                    item.effective_space_before
                    if (l0 == 0 and (b_idx == 0 or cur_y > 0.0))
                    else 0.0
                )
                end_li = l0
                line_y = cur_y
                text_top = cur_y + sp_b - (lines[l0].top if l0 > 0 else 0.0)
                for li in range(l0, len(lines)):
                    line_end = text_top + lines[li].top + lines[li].height
                    if line_end <= inner_limit + 0.5 or (force_one_line and not placed_in_cell):
                        line_y = max(line_y, line_end)
                        end_li = li + 1
                        placed_in_cell = True
                    else:
                        break
                if end_li > l0:
                    finished_para = end_li >= len(lines)
                    sp_a = item.effective_space_after if finished_para else 0.0
                    sliced_pl = _slice_para_layout(
                        item,
                        l0,
                        end_li,
                        sp_before=sp_b,
                        sp_after=sp_a,
                    )
                    new_items.append(sliced_pl)
                    new_p_layouts.append(sliced_pl)
                    new_tops.append(cur_y)
                    new_indices.append(orig_b_idx)
                    cur_y = line_y + sp_a
                    any_content = True
                    if not finished_para:
                        cell_rem = (b_idx, end_li)
                        any_remaining = True
                        break
                else:
                    cell_rem = (b_idx, l0)
                    any_remaining = True
                    break
            else:
                if cur_y + item.height <= inner_limit + 0.5 or (
                    force_one_line and not placed_in_cell
                ):
                    new_items.append(item)
                    new_tops.append(cur_y)
                    new_indices.append(orig_b_idx)
                    cur_y += item.height
                    placed_in_cell = True
                    any_content = True
                else:
                    cell_rem = (b_idx, 0)
                    any_remaining = True
                    break

        next_state[cl.col_idx] = cell_rem if cell_rem is not None else (-1, 0)
        cell_total_h = eff_mar_t + cur_y + cl.mar_b
        if cell_total_h > max_cell_h:
            max_cell_h = cell_total_h
        built_cells.append(
            CellLayout(
                cell=cl.cell,
                col_idx=cl.col_idx,
                row_idx=cl.row_idx,
                x=cl.x,
                y=y,
                width=cl.width,
                height=cell_total_h,
                paragraphs_layout=new_p_layouts,
                block_layouts=new_items,
                block_tops=new_tops,
                block_indices=new_indices,
                borders=cl.borders,
                shd=cl.shd,
                v_align="top",
                content_offset_y=0.0,
                content_height=cell_total_h,
                mar_t=eff_mar_t,
                mar_b=cl.mar_b,
                mar_l=cl.mar_l,
                mar_r=cl.mar_r,
            )
        )

    if not any_content:
        return None, start_cell_state

    slice_h = max(max_cell_h, 12.0)
    for bc in built_cells:
        shorten_turned(bc, slice_h)

    return (
        RowLayout(
            row=rl.row,
            row_idx=rl.row_idx,
            y=y,
            height=slice_h,
            cells=built_cells,
            is_header=rl.is_header,
            is_repeated_header=False,
        ),
        next_state if any_remaining else None,
    )


def split_table_for_page(
    table_layout: TableLayout,
    start_row: int,
    avail_height: float,
    is_first_page: bool = True,
    *,
    is_page_empty: bool = True,
    start_cell_state: dict[int, tuple[int, int]] | None = None,
    allow_row_split: bool = True,
) -> tuple[TableLayout | None, int | None]:
    """Slice a TableLayout into rows that fit within ``avail_height``.

    Protects atomic ``vMerge`` row groups from being bisected across pages unless
    the entire group exceeds a full empty page. Supports splitting tall single rows
    across page boundaries when ``w:cantSplit`` is not set (returning the remaining
    per-cell cursor on ``sliced.continuation_cell_state`` with ``next_row == cur_r``).
    Repeats leading ``tblHeader`` rows on continuation pages when space allows.

    Returns ``(sliced_table_layout_or_None, next_row_index_or_None)``.
    """
    num_rows = len(table_layout.rows)
    if start_row >= num_rows:
        return None, None

    groups = _compute_vmerge_groups(table_layout.table)

    # Detect leading repeating header rows
    hdr_rows: list[RowLayout] = []
    hdr_height = 0.0
    hdr_idx = 0
    while hdr_idx < num_rows and table_layout.rows[hdr_idx].row.tr_pr.tbl_header:
        hdr_rows.append(table_layout.rows[hdr_idx])
        hdr_height += table_layout.rows[hdr_idx].height
        hdr_idx += 1

    # On the first page of a table that already has preceding content on the page,
    # keep leading header rows together with at least the first data vMerge group
    # (unless the first data row is splittable and at least header + 1 line fits).
    if is_first_page and start_row == 0 and not is_page_empty and start_cell_state is None:
        if hdr_rows and len(hdr_rows) < num_rows:
            first_data_r = len(hdr_rows)
            first_data_end = _group_end_for_row(groups, first_data_r, num_rows)
            min_init_h = sum(table_layout.rows[r].height for r in range(0, first_data_end))
            first_splittable = allow_row_split and _row_can_mid_split(
                table_layout.rows[first_data_r], first_data_end, first_data_r
            )
        else:
            first_data_r = 0
            first_data_end = _group_end_for_row(groups, 0, num_rows)
            min_init_h = sum(table_layout.rows[r].height for r in range(0, first_data_end))
            first_splittable = allow_row_split and _row_can_mid_split(
                table_layout.rows[0], first_data_end, 0
            )
        if min_init_h > avail_height + 0.5:
            if not first_splittable:
                return None, start_row
            rem_after_hdr = avail_height - (hdr_height if first_data_r > 0 else 0.0)
            if rem_after_hdr <= 8.0:
                return None, start_row
            probe, _ = _split_row_for_height(
                table_layout.rows[first_data_r], rem_after_hdr, 0.0, None
            )
            if probe is None:
                return None, start_row

    page_rows: list[RowLayout] = []
    accum_h = 0.0

    # Repeat headers on subsequent pages only when they leave room for at least
    # the next atomic group (or splittable row slice, or on an empty page at least
    # one data row).
    if not is_first_page and hdr_rows and start_row >= len(hdr_rows):
        first_g_end = _group_end_for_row(groups, start_row, num_rows)
        first_g_h = sum(table_layout.rows[r].height for r in range(start_row, first_g_end))
        first_row_h = table_layout.rows[start_row].height
        can_fit_with_hdr = hdr_height + first_g_h <= avail_height + 0.5
        can_split_with_hdr = (
            allow_row_split
            and _row_can_mid_split(table_layout.rows[start_row], first_g_end, start_row)
            and avail_height - hdr_height > 8.0
        )
        if not can_fit_with_hdr and not can_split_with_hdr and not is_page_empty:
            return None, start_row
        if (
            can_fit_with_hdr
            or can_split_with_hdr
            or (is_page_empty and hdr_height + first_row_h <= avail_height + 0.5)
        ):
            for hr in hdr_rows:
                page_rows.append(
                    _shallow_reposition_row(
                        hr,
                        accum_h,
                        is_repeated_header=True,
                        max_bottom_y=hdr_height,
                    )
                )
                accum_h += hr.height

    data_rows_start_idx = len(page_rows)
    data_rows_placed = 0
    cur_r = start_row
    bisected_oversized_group = False
    out_cell_state: dict[int, tuple[int, int]] | None = None

    # Handle continuation of a row split from the previous page
    if start_cell_state is not None and cur_r < num_rows:
        rem_h = max(0.0, avail_height - accum_h)
        cont_rl, next_cs = _split_row_for_height(
            table_layout.rows[cur_r],
            rem_h,
            accum_h,
            start_cell_state,
            force_one_line=is_page_empty,
        )
        if cont_rl is None:
            return None, start_row
        page_rows.append(cont_rl)
        accum_h += cont_rl.height
        data_rows_placed += 1
        if next_cs is not None:
            out_cell_state = next_cs
            sliced = TableLayout(
                table=table_layout.table,
                x=table_layout.x,
                y=0.0,
                width=table_layout.width,
                height=accum_h,
                rows=page_rows,
                grid=list(table_layout.grid),
                total_grid_width=table_layout.total_grid_width,
                continuation_cell_state=out_cell_state,
            )
            return sliced, cur_r
        cur_r += 1

    while cur_r < num_rows:
        g_end = _group_end_for_row(groups, cur_r, num_rows)
        group_h = sum(table_layout.rows[r].height for r in range(cur_r, g_end))

        if accum_h + group_h <= avail_height + 0.5:
            for r in range(cur_r, g_end):
                rl = table_layout.rows[r]
                page_rows.append(_shallow_reposition_row(rl, accum_h))
                accum_h += rl.height
            data_rows_placed += g_end - cur_r
            cur_r = g_end
            continue

        # Try mid-row cross-page splitting for tall splittable single rows without cantSplit
        if allow_row_split and _row_can_mid_split(table_layout.rows[cur_r], g_end, cur_r):
            rem_h = avail_height - accum_h
            if rem_h > 8.0 or (data_rows_placed == 0 and is_page_empty):
                top_rl, next_cs = _split_row_for_height(
                    table_layout.rows[cur_r],
                    rem_h,
                    accum_h,
                    None,
                    force_one_line=(data_rows_placed == 0 and is_page_empty),
                )
                if top_rl is not None:
                    page_rows.append(top_rl)
                    accum_h += top_rl.height
                    data_rows_placed += 1
                    if next_cs is not None:
                        out_cell_state = next_cs
                        break
                    cur_r += 1
                    continue

        # Group does not fit in remaining space
        if data_rows_placed > 0:
            break

        if not is_page_empty:
            return None, start_row

        # Empty page and even this single atomic group exceeds avail_height:
        # bisect row-by-row while forcing at least one row to guarantee progress.
        bisected_oversized_group = True
        while cur_r < g_end:
            rl = table_layout.rows[cur_r]
            if data_rows_placed > 0 and accum_h + rl.height > avail_height + 0.5:
                break
            page_rows.append(_shallow_reposition_row(rl, accum_h))
            accum_h += rl.height
            data_rows_placed += 1
            cur_r += 1
        break

    if data_rows_placed == 0:
        return None, start_row

    # If an oversized vMerge group had to be bisected on an empty page, clamp any
    # vertical-merge cell heights in the data rows so they never overflow the slice.
    if bisected_oversized_group:
        for idx in range(data_rows_start_idx, len(page_rows)):
            rl = page_rows[idx]
            for cl in rl.cells:
                if cl.y + cl.height > accum_h:
                    shorten_turned(cl, max(rl.height, accum_h - cl.y))

    next_r = cur_r if (out_cell_state is not None or cur_r < num_rows) else None
    sliced = TableLayout(
        table=table_layout.table,
        x=table_layout.x,
        y=0.0,
        width=table_layout.width,
        height=accum_h,
        rows=page_rows,
        grid=list(table_layout.grid),
        total_grid_width=table_layout.total_grid_width,
        continuation_cell_state=out_cell_state,
    )
    return sliced, next_r


def turned_frames(tl: TableLayout, x: float, y: float) -> dict[int, TurnedFrame]:
    """By paragraph id, the frames of the cells of a table at (``x``, ``y``) whose text runs
    up or down the page (#1108)."""
    out: dict[int, TurnedFrame] = {}
    for rl in tl.rows:
        for cl in rl.cells:
            frame = turned_frame(cl, x, y)
            if frame is not None:
                out.update(dict.fromkeys(_paragraph_ids(cl.cell), frame))
                continue
            for item, item_top in zip(cl.block_layouts, cl.block_tops, strict=True):
                if isinstance(item, TableLayout):
                    left = x + cl.x + cl.mar_l + item.x
                    top = y + cl.y + cl.content_offset_y + cl.mar_t + item_top
                    out.update(turned_frames(item, left, top))
    return out


def _paragraph_ids(cell: Cell) -> Iterator[int]:
    for block in cell.blocks:
        if isinstance(block, Paragraph):
            yield block.id
        else:
            for row in block.rows:
                for inner in row.cells:
                    yield from _paragraph_ids(inner)


def iter_table_paragraphs(
    table_layout: TableLayout,
    origin_x: float,
    origin_y: float,
) -> Iterator[tuple[Paragraph, ParagraphLayout, float, float]]:
    """Yield ``(paragraph, layout, top, inner_x)`` for every paragraph in a table.

    Recurses into nested tables. ``top`` is the paragraph's first-line origin
    (after space-before) and ``inner_x`` the left edge of the cell's text box, both
    in the same coordinate space as ``origin_x`` / ``origin_y`` (the table's origin).
    For a cell with turned text they are places in the cell lying on its side, which its
    :func:`~atboffice.modules.writer.layout.cell_direction.turned_frame` puts on the page.
    """
    for para, playout, top, inner_x, _inner_w in iter_table_paragraph_cells(
        table_layout, origin_x, origin_y
    ):
        yield para, playout, top, inner_x


def iter_table_paragraph_cells(
    table_layout: TableLayout,
    origin_x: float,
    origin_y: float,
) -> Iterator[tuple[Paragraph, ParagraphLayout, float, float, float]]:
    """Like :func:`iter_table_paragraphs`, also yielding the cell's text-box width."""
    for rl in table_layout.rows:
        for cl in rl.cells:
            inner_x = origin_x + cl.x + cl.mar_l
            length = cl.height if is_turned(cl.text_direction) else cl.width
            inner_w = max(0.0, length - cl.mar_l - cl.mar_r)
            content_y = origin_y + cl.y + cl.content_offset_y + cl.mar_t
            if cl.block_indices is not None:
                for item, item_top, b_idx in zip(cl.block_layouts, cl.block_tops, cl.block_indices):
                    if isinstance(item, TableLayout):
                        yield from iter_table_paragraph_cells(
                            item, inner_x + item.x, content_y + item_top
                        )
                        continue
                    if 0 <= b_idx < len(cl.cell.blocks):
                        blk = cl.cell.blocks[b_idx]
                        if isinstance(blk, Paragraph):
                            yield (
                                blk,
                                item,
                                content_y + item_top + item.effective_space_before,
                                inner_x,
                                inner_w,
                            )
                continue
            paras = iter([b for b in cl.cell.blocks if isinstance(b, Paragraph)])
            for item, item_top in zip(cl.block_layouts, cl.block_tops):
                if isinstance(item, TableLayout):
                    yield from iter_table_paragraph_cells(
                        item, inner_x + item.x, content_y + item_top
                    )
                    continue
                para = next(paras, None)
                if para is None:
                    break
                yield (
                    para,
                    item,
                    content_y + item_top + item.effective_space_before,
                    inner_x,
                    inner_w,
                )
