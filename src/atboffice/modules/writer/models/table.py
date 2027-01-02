# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table models, grid mapping, and structural editing operations for Quire."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from atboffice.modules.writer.models.document import (
    BreakItem,
    Cell,
    Document,
    Paragraph,
    Row,
    Table,
    TextItem,
    all_stories,
    ilen,
    info,
    plen,
    reindex,
)
from atboffice.modules.writer.models.editing import split_paragraph
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    CellProperties,
    RowProperties,
    TableProperties,
)
from atboffice.modules.writer.models.styles import resolve_p_props_readonly


@dataclass
class CellMapEntry:
    """Mapping entry for a cell on the 2D table grid."""

    cell: Cell
    row_idx: int
    col_idx: int
    span: int = 1
    rowspan: int = 1
    is_hidden: bool = False


def grid_borders() -> dict[str, BorderProperties]:
    """Borders of Word's Insert Table: a single 0.5 pt line around and between the cells."""
    return {
        side: BorderProperties(val="single", sz=0.5, color="auto")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    }


def create_simple_table(
    rows: int,
    cols: int,
    width: float = 468.0,
    col_widths: list[float] | None = None,
) -> Table:
    """Create a standard N x M table with paragraphs initialized in each cell.

    It has the Table Grid style, as in Word. The borders are also set on the table,
    because a document's Table Grid style may be missing or define none (#831).
    """
    rows = max(1, rows)
    cols = max(1, cols)
    if col_widths and len(col_widths) == cols:
        grid = [float(w) for w in col_widths]
    else:
        grid = [round(width / cols, 2)] * cols

    table_rows: list[Row] = []
    for _ in range(rows):
        cells: list[Cell] = []
        for _ in range(cols):
            p = Paragraph(runs=[TextItem()])
            c = Cell(tc_pr=CellProperties(grid_span=1), blocks=[p])
            cells.append(c)
        table_rows.append(Row(cells=cells))

    return Table(
        grid=grid,
        rows=table_rows,
        tbl_pr=TableProperties(
            style="TableGrid", w=sum(grid), w_type="dxa", borders=grid_borders()
        ),
    )


def table_map(table: Table) -> list[list[CellMapEntry]]:
    """Generate a 2D mapping of cells with resolved spans, rowspans, and hidden flags."""
    mapped_rows: list[list[CellMapEntry]] = []

    for r_idx, row in enumerate(table.rows):
        cur_c = max(0, int(getattr(row.tr_pr, "grid_before", 0) or 0))
        entry_list: list[CellMapEntry] = []
        for cell in row.cells:
            span = max(1, getattr(cell.tc_pr, "grid_span", 1) or 1)
            entry = CellMapEntry(
                cell=cell,
                row_idx=r_idx,
                col_idx=cur_c,
                span=span,
                rowspan=1,
                is_hidden=False,
            )
            entry_list.append(entry)
            cur_c += span
        mapped_rows.append(entry_list)

    # Resolve vertical merges (rowspan and is_hidden)
    num_rows = len(mapped_rows)
    for r_idx in range(num_rows):
        for entry in mapped_rows[r_idx]:
            vm = getattr(entry.cell.tc_pr, "v_merge", None)
            if vm == "continue":
                # Check if there is a restart above with matching col_idx
                has_restart_above = False
                for k in range(r_idx - 1, -1, -1):
                    above_entry = next(
                        (e for e in mapped_rows[k] if e.col_idx == entry.col_idx), None
                    )
                    if above_entry:
                        above_vm = getattr(above_entry.cell.tc_pr, "v_merge", None)
                        if above_vm == "restart":
                            has_restart_above = True
                            break
                        if above_vm != "continue":
                            break
                if has_restart_above:
                    entry.is_hidden = True
                else:
                    # Rogue continue without restart, treat as normal cell
                    entry.is_hidden = False
            elif vm == "restart":
                # Count subsequent continue cells in same column
                entry.rowspan = 1
                for k in range(r_idx + 1, num_rows):
                    below_entry = next(
                        (e for e in mapped_rows[k] if e.col_idx == entry.col_idx), None
                    )
                    if (
                        below_entry
                        and getattr(below_entry.cell.tc_pr, "v_merge", None) == "continue"
                    ):
                        entry.rowspan += 1
                    else:
                        break

    return mapped_rows


def cell_at(table: Table, row_idx: int, col_idx: int) -> Cell | None:
    """The cell of row ``row_idx`` covering grid column ``col_idx`` (span-aware, #516).

    ``row.cells[col_idx]`` is wrong as soon as a row holds a horizontally merged cell;
    every lookup by grid coordinates goes through this instead.
    """
    if not 0 <= row_idx < len(table.rows):
        return None
    for entry in table_map(table)[row_idx]:
        if entry.col_idx <= col_idx < entry.col_idx + entry.span:
            return entry.cell
    return None


def cell_coords(table: Table, cell: Cell) -> CellMapEntry | None:
    """The grid map entry of ``cell`` (row, first grid column, span, rowspan)."""
    for row in table_map(table):
        for entry in row:
            if entry.cell is cell:
                return entry
    return None


def clean_merges(table: Table) -> None:
    """Sanitize orphaned vertical merges in the table."""
    m = table_map(table)
    num_rows = len(m)

    # 1. Continue with no restart above becomes restart
    for r_idx in range(num_rows):
        for entry in m[r_idx]:
            if entry.cell.tc_pr.v_merge == "continue":
                up = (
                    next(
                        (
                            x
                            for x in m[r_idx - 1]
                            if x.col_idx == entry.col_idx and x.span == entry.span
                        ),
                        None,
                    )
                    if r_idx > 0
                    else None
                )
                if not up or not up.cell.tc_pr.v_merge:
                    entry.cell.tc_pr.v_merge = "restart"

    # 2. Restart with no continue below loses v_merge
    m2 = table_map(table)
    for r_idx in range(num_rows):
        for entry in m2[r_idx]:
            if entry.cell.tc_pr.v_merge == "restart":
                dn = (
                    next((x for x in m2[r_idx + 1] if x.col_idx == entry.col_idx), None)
                    if r_idx + 1 < num_rows
                    else None
                )
                if not dn or dn.cell.tc_pr.v_merge != "continue":
                    entry.cell.tc_pr.v_merge = None


def _new_row_props(row: Row) -> RowProperties:
    """Properties for a new row like ``row``, without its tracked insertion or deletion."""
    tr_pr = copy.deepcopy(row.tr_pr)
    tr_pr.ins = tr_pr.del_rev = None
    return tr_pr


def insert_rows(
    table: Table,
    row_idx: int,
    count: int = 1,
    above: bool = False,
) -> None:
    """Insert new row(s) above or below row_idx."""
    if not table.rows:
        return
    row_idx = max(0, min(row_idx, len(table.rows) - 1))
    at = row_idx if above else row_idx + 1
    m = table_map(table)
    ref_row_entries = m[row_idx]
    ref_row = table.rows[row_idx]

    new_rows: list[Row] = []
    for _ in range(count):
        new_cells: list[Cell] = []
        for entry in ref_row_entries:
            span = entry.span
            below_m = (
                next((x for x in m[row_idx + 1] if x.col_idx == entry.col_idx), None)
                if row_idx + 1 < len(m)
                else None
            )
            in_merge = (
                entry.cell.tc_pr.v_merge == "continue"
                if above
                else (
                    entry.cell.tc_pr.v_merge in ("restart", "continue")
                    and below_m is not None
                    and below_m.cell.tc_pr.v_merge == "continue"
                )
            )
            tc_pr = CellProperties(
                grid_span=span,
                v_merge="continue" if in_merge else None,
                v_align=entry.cell.tc_pr.v_align,
            )
            p = Paragraph(runs=[TextItem()])
            new_cells.append(Cell(tc_pr=tc_pr, blocks=[p]))

        tr_pr = _new_row_props(ref_row)
        if not above or row_idx > 0:
            tr_pr.tbl_header = False
        new_rows.append(Row(tr_pr=tr_pr, cells=new_cells))

    table.rows[at:at] = new_rows
    clean_merges(table)


def delete_rows(table: Table, r0: int, r1: int) -> None:
    """Delete row(s) from r0 to r1 (inclusive)."""
    if not table.rows:
        return
    r0 = max(0, min(r0, len(table.rows) - 1))
    r1 = max(r0, min(r1, len(table.rows) - 1))
    m = table_map(table)

    # If merge starts in deleted rows and continues below, restart below
    if r1 + 1 < len(m):
        below_entries = m[r1 + 1]
        for entry in below_entries:
            if entry.cell.tc_pr.v_merge == "continue":
                # Find if restart was in deleted range
                had_restart_in_deleted = any(
                    any(
                        e.col_idx == entry.col_idx and e.cell.tc_pr.v_merge == "restart"
                        for e in m[r]
                    )
                    for r in range(r0, r1 + 1)
                )
                if had_restart_in_deleted:
                    entry.cell.tc_pr.v_merge = "restart"
                    # If below cell was empty, carry content from the restart cell
                    if all(isinstance(b, Paragraph) and plen(b) == 0 for b in entry.cell.blocks):
                        src_entry = next(
                            (
                                e
                                for r in range(r0, r1 + 1)
                                for e in m[r]
                                if e.col_idx == entry.col_idx and e.cell.tc_pr.v_merge == "restart"
                            ),
                            None,
                        )
                        if src_entry:
                            entry.cell.blocks = copy.deepcopy(src_entry.cell.blocks)

    del table.rows[r0 : r1 + 1]
    if not table.rows:
        # Keep at least one valid row
        cols = len(table.grid) or 1
        table.rows.append(
            Row(
                cells=[
                    Cell(tc_pr=CellProperties(grid_span=1), blocks=[Paragraph(runs=[TextItem()])])
                    for _ in range(cols)
                ]
            )
        )
    clean_merges(table)


def insert_cols(
    table: Table,
    col_idx: int,
    count: int = 1,
    left: bool = False,
    default_width: float = 72.0,
) -> None:
    """Insert count column(s) left or right of col_idx."""
    gi = col_idx if left else col_idx + 1
    gi = max(0, min(gi, len(table.grid)))

    ref_w = table.grid[min(col_idx, len(table.grid) - 1)] if table.grid else default_width
    new_widths = [ref_w] * count
    table.grid[gi:gi] = new_widths

    m = table_map(table)
    for r_idx, row in enumerate(table.rows):
        row_entries = m[r_idx]
        spanning = next(
            (e for e in row_entries if e.col_idx < gi and e.col_idx + e.span > gi), None
        )
        if spanning:
            spanning.cell.tc_pr.grid_span += count
            continue

        insert_pos = len(row.cells)
        for i, cell in enumerate(row.cells):
            entry = next((e for e in row_entries if e.cell is cell), None)
            if entry and entry.col_idx >= gi:
                insert_pos = i
                break

        new_cells = [
            Cell(
                tc_pr=CellProperties(grid_span=1),
                blocks=[Paragraph(runs=[TextItem()])],
            )
            for _ in range(count)
        ]
        row.cells[insert_pos:insert_pos] = new_cells

    clean_merges(table)


def delete_cols(table: Table, c0: int, c1: int) -> None:
    """Delete columns from c0 to c1 (inclusive)."""
    if not table.grid:
        return
    c0 = max(0, min(c0, len(table.grid) - 1))
    c1 = max(c0, min(c1, len(table.grid) - 1))
    del table.grid[c0 : c1 + 1]

    m = table_map(table)
    for row in table.rows:  # the columns a row skips go as well
        pr = row.tr_pr
        end = pr.grid_before + sum(max(1, c.tc_pr.grid_span) for c in row.cells)
        after = max(0, min(c1 + 1, end + pr.grid_after) - max(c0, end))
        pr.grid_before -= max(0, min(c1 + 1, pr.grid_before) - c0)
        pr.grid_after -= after
    for r_idx, row in enumerate(table.rows):
        row_entries = m[r_idx]
        cells_to_remove: list[Cell] = []
        for entry in row_entries:
            a = max(entry.col_idx, c0)
            b = min(entry.col_idx + entry.span - 1, c1)
            if a > b:
                continue
            overlap = b - a + 1
            if overlap >= entry.span:
                cells_to_remove.append(entry.cell)
            else:
                entry.cell.tc_pr.grid_span -= overlap

        row.cells = [c for c in row.cells if c not in cells_to_remove]
        if not row.cells:
            row.cells.append(
                Cell(tc_pr=CellProperties(grid_span=1), blocks=[Paragraph(runs=[TextItem()])])
            )

    if not table.grid:
        table.grid.append(72.0)

    fit_skipped_widths(table)
    clean_merges(table)


def set_cell_borders(table: Table, cell: Cell, borders: dict[str, BorderProperties]) -> None:
    """Give ``cell`` its own ``borders``, all the way down when it is vertically merged.

    The cells a merged cell goes on in set its sides there, and the last one its bottom
    (#1109).
    """
    cell.tc_pr.borders = borders
    cells = table_map(table)
    entry = next((e for row in cells for e in row if e.cell is cell), None)
    if entry is None:
        return
    for row in cells[entry.row_idx + 1 : entry.row_idx + entry.rowspan]:
        for part in row:
            if part.col_idx == entry.col_idx:
                part.cell.tc_pr.borders = {
                    side: copy.deepcopy(border)
                    for side, border in borders.items()
                    if side in ("left", "right", "bottom")
                }


def merge_cells(table: Table, r0: int, r1: int, c0: int, c1: int) -> Cell:
    """Merge cells within bounding box [r0..r1, c0..c1] respecting vMerge and gridSpan."""
    r0 = max(0, min(r0, len(table.rows) - 1))
    r1 = max(r0, min(r1, len(table.rows) - 1))
    c0 = max(0, min(c0, len(table.grid) - 1))
    c1 = max(c0, min(c1, len(table.grid) - 1))

    # Expand box until no cell crosses boundary
    m = table_map(table)
    for _ in range(20):
        changed = False
        for r in range(r0, r1 + 1):
            for entry in m[r]:
                if entry.col_idx + entry.span - 1 < c0 or entry.col_idx > c1:
                    continue
                if entry.col_idx < c0:
                    c0 = entry.col_idx
                    changed = True
                if entry.col_idx + entry.span - 1 > c1:
                    c1 = entry.col_idx + entry.span - 1
                    changed = True
                if not entry.is_hidden and entry.rowspan > 1 and r + entry.rowspan - 1 > r1:
                    r1 = r + entry.rowspan - 1
                    changed = True
        if not changed:
            break

    # Gather non-empty paragraph blocks
    collected_blocks: list[Paragraph] = []
    for r in range(r0, r1 + 1):
        for entry in m[r]:
            if entry.col_idx < c0 or entry.col_idx > c1 or entry.is_hidden:
                continue
            for block in entry.cell.blocks:
                if isinstance(block, Paragraph) and plen(block) > 0:
                    collected_blocks.append(copy.deepcopy(block))

    top_entry = next((e for e in m[r0] if e.col_idx == c0), None)
    if not top_entry:
        return table.rows[r0].cells[0]

    top_cell = top_entry.cell
    span_width = c1 - c0 + 1
    top_cell.tc_pr.grid_span = span_width
    top_cell.tc_pr.v_merge = "restart" if r1 > r0 else None
    top_cell.blocks = collected_blocks if collected_blocks else [Paragraph(runs=[TextItem()])]

    # In row r0, remove other cells that were in [c0, c1]
    r0_row = table.rows[r0]
    r0_row.cells = [
        c
        for c in r0_row.cells
        if c is top_cell
        or not any(e.cell is c and e.col_idx >= c0 and e.col_idx <= c1 for e in m[r0])
    ]

    # In rows r0+1..r1, keep one continuation cell and remove the rest
    for r in range(r0 + 1, r1 + 1):
        row = table.rows[r]
        row_entries_in_range = [e for e in m[r] if e.col_idx >= c0 and e.col_idx <= c1]
        if not row_entries_in_range:
            continue
        first_entry = row_entries_in_range[0]
        first_entry.cell.tc_pr.grid_span = span_width
        first_entry.cell.tc_pr.v_merge = "continue"
        first_entry.cell.blocks = [Paragraph(runs=[TextItem()])]

        # Remove other cells in this range (by identity: empty cells compare equal)
        other_ids = {id(e.cell) for e in row_entries_in_range[1:]}
        row.cells = [c for c in row.cells if id(c) not in other_ids]

    clean_merges(table)
    return top_cell


def split_cells(
    table: Table,
    cell: Cell,
    num_rows: int,
    num_cols: int,
) -> list[Cell]:
    """Split cell into num_rows x num_cols sub-cells."""
    num_rows = max(1, num_rows)
    num_cols = max(1, num_cols)
    m = table_map(table)

    target_entry: CellMapEntry | None = None
    for row in m:
        for entry in row:
            if entry.cell is cell:
                target_entry = entry
                break
        if target_entry:
            break

    if not target_entry:
        return [cell]

    ri = target_entry.row_idx
    c0 = target_entry.col_idx
    cur_span = target_entry.span

    news: list[Cell] = [cell]

    # Column split
    if num_cols > 1:
        if cur_span >= num_cols:
            # Distribute span
            base_span = cur_span // num_cols
            rem = cur_span % num_cols
            cell.tc_pr.grid_span = base_span + (1 if rem > 0 else 0)
            created: list[Cell] = []
            for i in range(1, num_cols):
                sp = base_span + (1 if i < rem else 0)
                nc = Cell(
                    tc_pr=CellProperties(grid_span=sp),
                    blocks=[Paragraph(runs=[TextItem()])],
                )
                created.append(nc)
            row = table.rows[ri]
            idx = row.cells.index(cell)
            row.cells[idx + 1 : idx + 1] = created
            news.extend(created)
        else:
            # Need to split grid columns across full table width matrix
            orig_w = sum(table.grid[c0 : c0 + cur_span])
            sub_w = round(orig_w / num_cols, 2)
            new_sub_grid = [sub_w] * num_cols
            extra_cols = num_cols - cur_span
            table.grid[c0 : c0 + cur_span] = new_sub_grid

            for r_other, row_entries in enumerate(m):
                if r_other == ri:
                    continue
                for entry in row_entries:
                    if entry.col_idx <= c0 < entry.col_idx + entry.span:
                        entry.cell.tc_pr.grid_span = max(1, entry.span) + extra_cols
                        break

            cell.tc_pr.grid_span = 1
            created = [
                Cell(
                    tc_pr=CellProperties(
                        grid_span=1,
                        borders=copy.deepcopy(cell.tc_pr.borders),
                        shd=copy.deepcopy(cell.tc_pr.shd),
                    ),
                    blocks=[Paragraph(runs=[TextItem()])],
                )
                for _ in range(num_cols - 1)
            ]
            row = table.rows[ri]
            idx = row.cells.index(cell)
            row.cells[idx + 1 : idx + 1] = created
            news.extend(created)
            clean_merges(table)

    if num_rows > 1:
        for base_cell in list(news):
            row_split = split_cell_rows(table, base_cell, num_rows=num_rows)
            news.extend(row_split[1:])

    return news


def split_cell_rows(table: Table, cell: Cell, num_rows: int = 2) -> list[Cell]:
    """Split ``cell`` vertically into ``num_rows`` stacked rows preserving sibling rowspans."""
    num_rows = max(1, int(num_rows))
    if num_rows == 1 or not table.rows:
        return [cell]

    m = table_map(table)
    target: CellMapEntry | None = None
    for row_entries in m:
        for entry in row_entries:
            if entry.cell is cell:
                target = entry
                break
        if target is not None:
            break
    if target is None:
        return [cell]

    ri = target.row_idx
    c0 = target.col_idx
    span = target.span
    rowspan = target.rowspan

    # If the cell already spans >= num_rows via vertical merge, unmerge its continuation slots.
    if rowspan >= num_rows:
        created: list[Cell] = [cell]
        step = max(1, rowspan // num_rows)
        for k in range(1, num_rows):
            r_sub = ri + k * step
            if r_sub >= len(m):
                break
            entry_sub = next((e for e in m[r_sub] if e.col_idx == c0), None)
            if entry_sub is not None:
                entry_sub.cell.tc_pr.v_merge = (
                    "restart" if (step > 1 and k < num_rows - 1) else None
                )
                created.append(entry_sub.cell)
        cell.tc_pr.v_merge = "restart" if step > 1 else None
        clean_merges(table)
        return created

    extra_rows = num_rows - 1
    ref_row = table.rows[ri]
    row_entries = m[ri]

    # Mark non-target cells in this row as restart/continue owners of their new height.
    for entry in row_entries:
        if entry.cell is cell:
            continue
        if entry.cell.tc_pr.v_merge not in ("restart", "continue"):
            entry.cell.tc_pr.v_merge = "restart"

    cell.tc_pr.v_merge = None
    created = [cell]
    new_rows: list[Row] = []
    for _ in range(extra_rows):
        new_cells: list[Cell] = []
        for entry in row_entries:
            if entry.cell is cell:
                sub = Cell(
                    tc_pr=CellProperties(
                        grid_span=span,
                        borders=copy.deepcopy(cell.tc_pr.borders),
                        shd=copy.deepcopy(cell.tc_pr.shd),
                        v_align=cell.tc_pr.v_align,
                    ),
                    blocks=[Paragraph(runs=[TextItem()])],
                )
                created.append(sub)
                new_cells.append(sub)
            else:
                new_cells.append(
                    Cell(
                        tc_pr=CellProperties(
                            grid_span=entry.span,
                            v_merge="continue",
                            borders=copy.deepcopy(entry.cell.tc_pr.borders),
                            shd=copy.deepcopy(entry.cell.tc_pr.shd),
                            v_align=entry.cell.tc_pr.v_align,
                        ),
                        blocks=[Paragraph(runs=[TextItem()])],
                    )
                )
        tr_pr = _new_row_props(ref_row)
        tr_pr.tbl_header = False
        new_rows.append(Row(tr_pr=tr_pr, cells=new_cells))

    table.rows[ri + 1 : ri + 1] = new_rows
    clean_merges(table)
    return created


def split_cell_at_x(table: Table, row_idx: int, col_idx: int, cut_pt: float) -> Cell:
    """Split ``table.rows[row_idx].cells[col_idx]`` at table-local X coordinate ``cut_pt`` (pt)."""
    if not table.rows or not table.grid:
        return table.rows[0].cells[0]
    row_idx = max(0, min(row_idx, len(table.rows) - 1))
    row = table.rows[row_idx]
    col_idx = max(0, min(col_idx, len(row.cells) - 1))
    cell = row.cells[col_idx]

    m = table_map(table)
    entry = next((e for e in m[row_idx] if e.cell is cell), None)
    if entry is None:
        return cell

    c0 = entry.col_idx
    span = entry.span

    xs: list[float] = [0.0]
    for w in table.grid:
        xs.append(xs[-1] + w)
    cell_left = xs[c0]
    cell_right = xs[min(c0 + span, len(xs) - 1)]
    cell_w = cell_right - cell_left
    if cell_w >= 12.0:
        cut_pt = max(cell_left + 6.0, min(cell_right - 6.0, float(cut_pt)))
    else:
        cut_pt = (cell_left + cell_right) / 2.0

    # Reuse an internal grid line if cut_pt lands within 0.5 pt of one.
    reuse_grid_col: int | None = None
    for k in range(c0 + 1, min(c0 + span, len(xs) - 1)):
        if abs(xs[k] - cut_pt) <= 0.5:
            reuse_grid_col = k
            break

    if reuse_grid_col is not None:
        left_span = reuse_grid_col - c0
        right_span = c0 + span - reuse_grid_col
    else:
        split_grid_idx = c0
        for g in range(c0, min(c0 + span, len(table.grid))):
            if xs[g] <= cut_pt <= xs[g + 1]:
                split_grid_idx = g
                break
        left_w = max(4.0, round(cut_pt - xs[split_grid_idx], 2))
        right_w = max(4.0, round(xs[split_grid_idx + 1] - cut_pt, 2))
        table.grid[split_grid_idx : split_grid_idx + 1] = [left_w, right_w]

        for r_other, row_entries in enumerate(m):
            if r_other == row_idx:
                continue
            for other in row_entries:
                if other.col_idx <= split_grid_idx < other.col_idx + other.span:
                    other.cell.tc_pr.grid_span = max(1, other.span) + 1
                    break

        left_span = (split_grid_idx - c0) + 1
        right_span = (span + 1) - left_span

    cell.tc_pr.grid_span = max(1, left_span)
    right_cell = Cell(
        tc_pr=CellProperties(
            grid_span=max(1, right_span),
            borders=copy.deepcopy(cell.tc_pr.borders),
            shd=copy.deepcopy(cell.tc_pr.shd),
            v_align=cell.tc_pr.v_align,
        ),
        blocks=[Paragraph(runs=[TextItem()])],
    )
    row.cells.insert(col_idx + 1, right_cell)
    clean_merges(table)
    return right_cell


def blocks_holding(doc: Document, table: Table) -> list[Any] | None:
    """The block list ``table`` is in: a story's, or a cell's for a nested table."""

    def search(blocks: list[Any]) -> list[Any] | None:
        for block in blocks:
            if block is table:
                return blocks
            if isinstance(block, Table):
                for row in block.rows:
                    for cell in row.cells:
                        found = search(cell.blocks)
                        if found is not None:
                            return found
        return None

    return next((b for b in (search(st.blocks) for st in all_stories(doc)) if b is not None), None)


def _starts_page(doc: Document, para: Paragraph) -> bool:
    """Whether ``para`` begins with a page break, set for it, by its style or in its text."""
    if resolve_p_props_readonly(doc, para).page_break_before:
        # Word ignores it on an empty paragraph that only ends a section.
        return para.sect is None or plen(para) > 0
    first = next((run for run in para.runs if ilen(run) > 0), None)
    return isinstance(first, BreakItem) and first.break_type == "page"


def place_table(doc: Document, blocks: list[Any], at: int, table: Table) -> None:
    """Put ``table`` at index ``at`` of ``blocks``, followed by a paragraph.

    Word always keeps a paragraph after a table: one is added when the table would be the
    last block, or would touch the next table and merge with it. One is also added when the
    next paragraph of the body starts a new page, so that the caret can go below the table
    on its own page (#944).
    """
    blocks.insert(at, table)
    after = blocks[at + 1] if at + 1 < len(blocks) else None
    if not isinstance(after, Paragraph) or (blocks is doc.main.blocks and _starts_page(doc, after)):
        blocks.insert(at + 1, Paragraph())


def _room_in_cell(table: Table, cell: Cell) -> float:
    """Text width of ``cell`` in ``table`` (its columns without the side margins)."""
    entry = cell_coords(table, cell)
    if entry is None:
        return 0.0
    width = sum(table.grid[entry.col_idx : entry.col_idx + entry.span])
    margins = {"l": 5.4, "r": 5.4, **table.tbl_pr.cell_mar, **(cell.tc_pr.tc_mar or {})}
    return width - float(margins["l"]) - float(margins["r"])


def insert_table_at(doc: Document, para: Paragraph, offset: int, table: Table) -> bool:
    """Insert ``table`` after ``para``, in the container ``para`` is in.

    Inside the text of ``para`` the paragraph is split around the table. If ``para`` ends a
    section, the table stays in that section and a new paragraph after it ends the section.
    In a cell the table is nested, and narrowed to the cell if it is wider. False if
    ``para`` is not in the document.
    """
    inf = info(doc, para)
    if inf is None:
        return False
    blocks = inf["cont"].blocks
    at = next(i for i, b in enumerate(blocks) if b is para) + 1
    if 0 < offset < plen(para):
        rest = split_paragraph(para, offset)
        # What marks the end of the paragraph now ends the text after the table.
        rest.sect, para.sect = para.sect, None
        rest.mark_ins, para.mark_ins = para.mark_ins, None
        rest.mark_del, para.mark_del = para.mark_del, None
        rest.p_pr.sdts, para.p_pr.sdte = [], []
        blocks.insert(at, rest)
    elif para.sect is not None:
        blocks.insert(at, Paragraph(sect=para.sect))
        para.sect = None
    if inf["parents"]:
        outer = inf["parents"][-1]
        room = _room_in_cell(outer["tbl"], outer["cell"])
        if 0 < room < sum(table.grid):
            stated = table.tbl_pr.w, table.tbl_pr.w_type
            scale_table(table, room, {})
            if stated[1] != "dxa":  # a percentage or an automatic width still holds
                table.tbl_pr.w, table.tbl_pr.w_type = stated
    place_table(doc, blocks, at, table)
    reindex(doc)
    return True


def split_table_at(table: Table, row_idx: int) -> Table:
    """Cut ``table`` above row ``row_idx`` and return the new table with the rows below.

    A cell merged down across the cut stays merged on both sides.
    """
    if not 0 < row_idx < len(table.rows):
        raise ValueError(f"cannot split above row {row_idx} of {len(table.rows)}")
    for entry in table_map(table)[row_idx]:
        if entry.is_hidden:  # it continues a merge from above: here it starts its own
            entry.cell.tc_pr.v_merge = "restart"
    lower = Table(
        grid=list(table.grid), rows=table.rows[row_idx:], tbl_pr=copy.deepcopy(table.tbl_pr)
    )
    table.rows = table.rows[:row_idx]
    # A content control around the table still starts above it and now ends below both.
    lower.tbl_pr.sdts, table.tbl_pr.sdte = [], []
    for part in (table, lower):
        clean_merges(part)
    return lower


def split_table_in(doc: Document, table: Table, row_idx: int) -> Paragraph | None:
    """Split ``table`` above row ``row_idx`` and return the new paragraph in between.

    Above the first row the paragraph goes before the table, as in Word. None if the table
    is not in the document.
    """
    blocks = blocks_holding(doc, table)
    if blocks is None:
        return None
    at = next(i for i, b in enumerate(blocks) if b is table)
    between = Paragraph()
    if row_idx == 0:
        blocks.insert(at, between)
    else:
        blocks[at + 1 : at + 1] = [between, split_table_at(table, row_idx)]
    reindex(doc)
    return between


def float_table_at(table: Table, x: float, y: float, vert_anchor: str) -> None:
    """Make ``table`` float ``x`` points from the page's left edge.

    ``y`` is counted from the top of the paragraph after the table (``vert_anchor``
    "text") or of the page ("page"). Its distances to the text are kept.
    """

    def twips(value: float) -> str:
        return str(round(value * 20.0) or 1)  # Word takes 0 as "not set"

    tblp = dict(table.tbl_pr.tblp or {"leftFromText": "180", "rightFromText": "180"})
    tblp.pop("tblpXSpec", None)
    tblp.pop("tblpYSpec", None)
    tblp.update(horzAnchor="page", vertAnchor=vert_anchor, tblpX=twips(x), tblpY=twips(y))
    table.tbl_pr.tblp = tblp


def fit_skipped_widths(table: Table) -> None:
    """Give each row's w:wBefore / w:wAfter the width of the columns it now skips."""
    for row in table.rows:
        pr = row.tr_pr
        if pr.grid_before <= 0:
            pr.w_before = None
        elif pr.w_before is not None:
            pr.w_before = round(sum(table.grid[: pr.grid_before]), 2)
            pr.w_before_type = "dxa"
        if pr.grid_after <= 0:
            pr.w_after = None
        elif pr.w_after is not None:
            pr.w_after = round(sum(table.grid[-pr.grid_after :]), 2)
            pr.w_after_type = "dxa"


def set_column_widths(table: Table, widths: list[float]) -> None:
    """Give the columns ``widths`` points and every cell the width of its columns."""
    table.grid = [round(w, 2) for w in widths]
    for row in table_map(table):
        for entry in row:
            width = sum(table.grid[entry.col_idx : entry.col_idx + entry.span])
            entry.cell.tc_pr.w = round(width, 2)
            entry.cell.tc_pr.w_type = "dxa"
    fit_skipped_widths(table)


def scale_table(table: Table, width: float | None, row_heights: dict[int, float]) -> None:
    """Make ``table`` ``width`` points wide, its columns in proportion, and set the least
    height of the rows in ``row_heights``. ``width`` None keeps the columns."""
    total = sum(table.grid)
    if width is not None and total > 0:
        factor = width / total
        table.grid = [round(w * factor, 2) for w in table.grid]
        for row in table.rows:
            for cell in row.cells:
                if cell.tc_pr.w > 0 and getattr(cell.tc_pr, "w_type", "dxa") != "pct":
                    cell.tc_pr.w = round(cell.tc_pr.w * factor, 2)
        fit_skipped_widths(table)
        table.tbl_pr.w, table.tbl_pr.w_type = round(sum(table.grid), 2), "dxa"
    for i, height in row_heights.items():
        if 0 <= i < len(table.rows):
            table.rows[i].tr_pr.h = round(height, 2)
            table.rows[i].tr_pr.h_rule = "atLeast"


def header_row_count(table: Table) -> int:
    """How many leading rows repeat at the top of each page."""
    count = 0
    for row in table.rows:
        if not row.tr_pr.tbl_header:
            break
        count += 1
    return count


def apply_table_properties(table: Table, props: dict[str, Any], row_idx: int, col_idx: int) -> None:
    """Apply the Table Properties dialog's result to ``table``.

    ``props`` holds ``table_props``, ``row_props`` (for row ``row_idx``),
    ``cell_props`` (for the cell covering grid column ``col_idx``) and
    ``col_width`` (that grid column's width, or None).
    """
    tp: TableProperties = props["table_props"]
    rp: RowProperties = props["row_props"]
    cp: CellProperties = props["cell_props"]
    cw: float | None = props["col_width"]

    # Table level
    width_before = table.tbl_pr.w, table.tbl_pr.w_type
    table.tbl_pr.jc = tp.jc
    table.tbl_pr.ind = tp.ind
    table.tbl_pr.cell_spacing = tp.cell_spacing
    table.tbl_pr.layout = tp.layout
    table.tbl_pr.w = tp.w
    table.tbl_pr.w_type = tp.w_type
    table.tbl_pr.borders = tp.borders
    table.tbl_pr.shd = tp.shd
    table.tbl_pr.cell_mar = tp.cell_mar
    table.tbl_pr.cell_mar_explicit = tp.cell_mar_explicit
    table.tbl_pr.tblp = tp.tblp
    table.tbl_pr.overlap = tp.overlap

    # Row level
    r_idx = min(row_idx, len(table.rows) - 1) if table.rows else 0
    if 0 <= r_idx < len(table.rows):
        row = table.rows[r_idx]
        row.tr_pr.h = rp.h
        row.tr_pr.h_rule = rp.h_rule
        row.tr_pr.cant_split = rp.cant_split
        row.tr_pr.tbl_header = rp.tbl_header

        # Cell level: the cell covering the grid column, merged cells included
        cell = cell_at(table, r_idx, col_idx)
        if cell is not None:
            cell.tc_pr.v_align = cp.v_align
            cell.tc_pr.v_align_explicit = True
            if cp.w > 0:
                cell.tc_pr.w = cp.w
            cell.tc_pr.tc_mar = cp.tc_mar

    # Column level grid adjustment
    if props.get("grid") is not None:  # the columns followed their text until now (#939)
        set_column_widths(table, props["grid"])
    elif cw is not None and table.grid:
        c_idx = min(col_idx, len(table.grid) - 1)
        if 0 <= c_idx < len(table.grid):
            table.grid[c_idx] = round(cw, 2)
            table.tbl_pr.w = sum(table.grid)
    if (tp.w, tp.w_type) != width_before and cw is None and tp.w_type == "dxa":
        total = sum(table.grid)
        if 0 < tp.w < total:  # the layout would keep wider columns (#1382)
            table.grid = [round(w * tp.w / total, 2) for w in table.grid]
            fit_skipped_widths(table)
