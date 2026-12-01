# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire table layout engine (Word 2003 port).

Computes table geometry, column widths, multi-paragraph cell layout,
row height resolution with vertical merges, vertical alignment,
and cross-page splitting with repeated header rows.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.layout.portions import (
    ParagraphLayout,
    layout_paragraph,
    spacing_between,
)
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    Table,
)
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
from atboffice.modules.writer.models.table import table_map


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
    borders: dict[str, BorderProperties] = field(default_factory=dict)
    shd: ShadingProperties = field(default_factory=ShadingProperties)
    v_align: str = "top"
    content_offset_y: float = 0.0
    content_height: float = 0.0
    mar_t: float = 0.0
    mar_b: float = 0.0
    mar_l: float = 5.4
    mar_r: float = 5.4


def resolve_cell_borders(
    tbl_borders: dict[str, BorderProperties] | None,
    cell_borders: dict[str, BorderProperties] | None,
    row_idx: int,
    col_idx: int,
    rowspan: int,
    span: int,
    num_rows: int,
    num_cols: int,
) -> dict[str, BorderProperties]:
    """Resolve cascading borders for a cell.

    Handles outer borders vs insideH/insideV and cell-level overrides.
    """
    tb = tbl_borders or {}
    own = cell_borders or {}

    def pick(side: str, outer_key: str, inner_key: str, is_outer: bool) -> BorderProperties:
        if side in own:
            return own[side]
        if is_outer:
            if outer_key in tb:
                return tb[outer_key]
        else:
            if inner_key in tb:
                return tb[inner_key]
        return BorderProperties(val="none")

    return {
        "top": pick("top", "top", "insideH", row_idx == 0),
        "bottom": pick("bottom", "bottom", "insideH", row_idx + rowspan >= num_rows),
        "left": pick("left", "left", "insideV", col_idx == 0),
        "right": pick("right", "right", "insideV", col_idx + span >= num_cols),
    }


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


def resolve_table_style_props(doc: Document, table: Table) -> dict[str, Any]:
    """Resolve effective table borders, indent, jc, cell margins, and style pPr/rPr.

    Style values cascade along ``basedOn``; direct ``w:tblPr`` values override
    the style per border side, indent, alignment, and cell margin side.
    """
    borders: dict[str, BorderProperties] = {}
    ind = 0.0
    jc = "left"
    cell_mar: dict[str, float] = dict(_DEFAULT_CELL_MAR)
    p_pr = ParagraphProperties()
    r_pr = RunProperties()
    for st in reversed(_table_style_chain(doc, table)):
        st_tbl_pr = getattr(st, "tbl_pr", None) or {}
        borders.update(st_tbl_pr.get("borders") or {})
        if st_tbl_pr.get("ind") is not None:
            ind = float(st_tbl_pr["ind"])
        if st_tbl_pr.get("jc"):
            jc = str(st_tbl_pr["jc"])
        if st_tbl_pr.get("cell_mar"):
            cell_mar.update(st_tbl_pr["cell_mar"])
        if getattr(st, "p_pr", None) is not None:
            p_pr = merge_p_props(p_pr, st.p_pr)
        if getattr(st, "r_pr", None) is not None:
            r_pr = merge_r_props(r_pr, st.r_pr)
    borders.update(table.tbl_pr.borders or {})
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
        "ind": ind,
        "jc": jc,
        "cell_mar": cell_mar,
        "p_pr": p_pr,
        "r_pr": r_pr,
    }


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
    total_raw_grid = sum(table.grid) if table.grid else container_width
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
    elif total_raw_grid > container_width and not allow_overhang:
        target_w = container_width
    else:
        target_w = total_raw_grid

    scale = target_w / total_raw_grid
    resolved_grid = [round(g * scale, 2) for g in table.grid] if table.grid else [target_w]

    # Precalculate column X boundaries
    col_xs = [0.0]
    for w in resolved_grid:
        col_xs.append(col_xs[-1] + w)

    table_width = col_xs[-1]
    cell_mar = style_props["cell_mar"]
    mar_l = float(cell_mar.get("l", 5.4))
    mar_r = float(cell_mar.get("r", 5.4))
    mar_t = float(cell_mar.get("t", 0.0))
    mar_b = float(cell_mar.get("b", 0.0))
    tbl_ctx = {"tbl_p_pr": style_props["p_pr"], "tbl_r_pr": style_props["r_pr"]}
    layout_p = para_layout_fn or layout_paragraph

    m = table_map(table)
    num_rows = len(table.rows)

    # 1. Compute paragraph layouts and content height for each cell
    cell_layouts_grid: list[list[CellLayout | None]] = [
        [None] * len(resolved_grid) for _ in range(num_rows)
    ]
    cell_content_heights: dict[int, float] = {}  # id(cell) -> height

    for r_idx, row in enumerate(table.rows):
        row_entries = m[r_idx]
        for entry in row_entries:
            if entry.is_hidden:
                continue
            c0 = entry.col_idx
            c1 = min(len(col_xs) - 1, c0 + entry.span)
            cell_w = col_xs[c1] - col_xs[c0]

            # Cascade per-cell margin: tc_mar overrides tbl_cell_mar
            tc_mar = entry.cell.tc_pr.tc_mar or {}
            c_mar_l = float(tc_mar.get("l", mar_l))
            c_mar_r = float(tc_mar.get("r", mar_r))
            c_mar_t = float(tc_mar.get("t", mar_t))
            c_mar_b = float(tc_mar.get("b", mar_b))

            inner_w = max(10.0, cell_w - c_mar_l - c_mar_r)

            src_shd = entry.cell.tc_pr.shd
            cell_bg = src_shd.effective_fill() if src_shd is not None else None
            cell_ctx = {**tbl_ctx, "cell_bg": cell_bg} if cell_bg else tbl_ctx

            p_layouts: list[ParagraphLayout] = []
            items: list[ParagraphLayout | TableLayout] = []
            item_tops: list[float] = []
            cur_p_y = c_mar_t
            cell_blocks = entry.cell.blocks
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
                    playout.effective_space_before = sp_b
                    playout.effective_space_after = sp_a
                    prev_pl = playout
                    p_layouts.append(playout)
                    items.append(playout)
                    item_tops.append(cur_p_y - c_mar_t)
                    cur_p_y += (
                        playout.height
                        + playout.effective_space_before
                        + playout.effective_space_after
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
                    item_tops.append(cur_p_y - c_mar_t)
                    cur_p_y += inner_tl.height
                    prev_pl = None

            total_h = cur_p_y + c_mar_b
            cell_content_heights[id(entry.cell)] = total_h

            resolved_bds = resolve_cell_borders(
                tbl_borders=style_props["borders"],
                cell_borders=entry.cell.tc_pr.borders,
                row_idx=r_idx,
                col_idx=c0,
                rowspan=entry.rowspan,
                span=entry.span,
                num_rows=num_rows,
                num_cols=len(resolved_grid),
            )

            src_shd = entry.cell.tc_pr.shd
            cl = CellLayout(
                cell=entry.cell,
                col_idx=c0,
                row_idx=r_idx,
                x=col_xs[c0],
                y=0.0,
                width=cell_w,
                height=total_h,
                paragraphs_layout=p_layouts,
                block_layouts=items,
                block_tops=item_tops,
                borders=resolved_bds,
                shd=ShadingProperties(
                    val=src_shd.val,
                    color=src_shd.color,
                    fill=src_shd.fill,
                ),
                v_align=entry.cell.tc_pr.v_align or "top",
                content_height=total_h,
                mar_t=c_mar_t,
                mar_b=c_mar_b,
                mar_l=c_mar_l,
                mar_r=c_mar_r,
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

            # Vertical Alignment
            valign = getattr(cl.cell.tc_pr, "v_align", "top") or "top"
            if valign == "center" and total_cell_h > cl.content_height:
                cl.content_offset_y = (total_cell_h - cl.content_height) / 2.0
            elif valign == "bottom" and total_cell_h > cl.content_height:
                cl.content_offset_y = total_cell_h - cl.content_height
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
        ch = c.height
        if max_bottom_y is not None and y + ch > max_bottom_y:
            ch = max(rl.height, max_bottom_y - y)
        new_cells.append(
            CellLayout(
                cell=c.cell,
                col_idx=c.col_idx,
                row_idx=c.row_idx,
                x=c.x,
                y=y,
                width=c.width,
                height=ch,
                paragraphs_layout=c.paragraphs_layout,
                block_layouts=c.block_layouts,
                block_tops=c.block_tops,
                borders=c.borders,
                shd=c.shd,
                v_align=c.v_align,
                content_offset_y=c.content_offset_y,
                content_height=c.content_height,
                mar_t=c.mar_t,
                mar_b=c.mar_b,
                mar_l=c.mar_l,
                mar_r=c.mar_r,
            )
        )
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


def split_table_for_page(
    table_layout: TableLayout,
    start_row: int,
    avail_height: float,
    is_first_page: bool = True,
    *,
    is_page_empty: bool = True,
) -> tuple[TableLayout | None, int | None]:
    """Slice a TableLayout into rows that fit within ``avail_height``.

    Protects atomic ``vMerge`` row groups from being bisected across pages unless
    the entire group exceeds a full empty page. Repeats leading ``tblHeader`` rows
    on continuation pages when space allows. When ``is_page_empty`` is ``False``
    and the first row/group (or header + first data group) does not fit, returns
    ``(None, start_row)`` so the caller moves the table cleanly to the next page.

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
    # keep leading header rows together with at least the first data vMerge group.
    if is_first_page and start_row == 0 and not is_page_empty:
        if hdr_rows and len(hdr_rows) < num_rows:
            first_data_end = _group_end_for_row(groups, len(hdr_rows), num_rows)
            min_init_h = sum(table_layout.rows[r].height for r in range(0, first_data_end))
        else:
            first_end = _group_end_for_row(groups, 0, num_rows)
            min_init_h = sum(table_layout.rows[r].height for r in range(0, first_end))
        if min_init_h > avail_height + 0.5:
            return None, start_row

    page_rows: list[RowLayout] = []
    accum_h = 0.0

    # Repeat headers on subsequent pages only when they leave room for at least
    # the next atomic group (or, on an empty page with an oversized group, at least
    # one data row).
    if not is_first_page and hdr_rows and start_row >= len(hdr_rows):
        first_g_end = _group_end_for_row(groups, start_row, num_rows)
        first_g_h = sum(table_layout.rows[r].height for r in range(start_row, first_g_end))
        first_row_h = table_layout.rows[start_row].height
        can_fit_with_hdr = hdr_height + first_g_h <= avail_height + 0.5
        if not can_fit_with_hdr and not is_page_empty:
            return None, start_row
        if can_fit_with_hdr or (is_page_empty and hdr_height + first_row_h <= avail_height + 0.5):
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
                    cl.height = max(rl.height, accum_h - cl.y)

    next_r = cur_r if cur_r < num_rows else None
    sliced = TableLayout(
        table=table_layout.table,
        x=table_layout.x,
        y=0.0,
        width=table_layout.width,
        height=accum_h,
        rows=page_rows,
        grid=list(table_layout.grid),
        total_grid_width=table_layout.total_grid_width,
    )
    return sliced, next_r


def iter_table_paragraphs(
    table_layout: TableLayout,
    origin_x: float,
    origin_y: float,
) -> Iterator[tuple[Paragraph, ParagraphLayout, float, float]]:
    """Yield ``(paragraph, layout, top, inner_x)`` for every paragraph in a table.

    Recurses into nested tables. ``top`` is the paragraph's first-line origin
    (after space-before) and ``inner_x`` the left edge of the cell's text box, both
    in the same coordinate space as ``origin_x`` / ``origin_y`` (the table's origin).
    """
    for rl in table_layout.rows:
        for cl in rl.cells:
            inner_x = origin_x + cl.x + cl.mar_l
            content_y = origin_y + cl.y + cl.content_offset_y + cl.mar_t
            paras = iter([b for b in cl.cell.blocks if isinstance(b, Paragraph)])
            for item, item_top in zip(cl.block_layouts, cl.block_tops):
                if isinstance(item, TableLayout):
                    yield from iter_table_paragraphs(item, inner_x + item.x, content_y + item_top)
                    continue
                para = next(paras, None)
                if para is None:
                    break
                yield para, item, content_y + item_top + item.effective_space_before, inner_x
