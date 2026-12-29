# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire dynamic multi-page pagination & flow engine (Word 2003 port).

This module implements:
1. Physical page generation and geometry calculations (dimensions, margins, orientation).
2. Flowing paragraphs, tables, and runs across column frames and page regions.
3. Accurate hard break handling: page breaks, column breaks.
4. Section breaks: nextPage, oddPage, evenPage, and continuous with parity padding.
5. Orphan / Widow control (minimum 2 lines at page bottom, minimum 2 lines at page top).
6. Keep rules: pageBreakBefore, keepWithNext, and keepLines.
7. Headers and Footers resolution and dynamic margin adaptation.
8. Dynamic field evaluation: PAGE, NUMPAGES, SECTIONPAGES.
"""

from __future__ import annotations

import copy
import dataclasses
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.layout.cell_direction import TurnedFrame
from atboffice.modules.writer.layout.float_anchor import (
    anchor_place,
    follows_text,
    keep_apart,
)
from atboffice.modules.writer.layout.float_reflow_passes import EarlyFloats, settle_floats
from atboffice.modules.writer.layout.note_marks import (
    note_marks,
    refresh_note_marks,
    renumber_by_page,
)
from atboffice.modules.writer.layout.portions import (
    LayoutLine,
    ParagraphLayout,
    PortionType,
    compute_lists,
    layout_paragraph,
    resolved_paragraph_spacing,
    spacing_between,
)
from atboffice.modules.writer.layout.table_layout import (
    TableLayout,
    iter_table_paragraph_cells,
    layout_table,
    resolve_table_style_props,
    split_table_for_page,
    turned_frames,
)
from atboffice.modules.writer.layout.wrap import (
    FloatBox,
    is_drop_cap,
    resolve_float_box,
    resolve_frame_box,
    resolve_table_float_box,
)
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    NoteRefItem,
    Paragraph,
    Story,
    Table,
    TextItem,
    plen,
    sections,
)
from atboffice.modules.writer.models.drawing import PictureItem, ShapeItem, WrapMode
from atboffice.modules.writer.models.properties import (
    DocGridProperties,
    ParagraphProperties,
    SectionProperties,
)
from atboffice.modules.writer.models.styles import (
    resolve_p_props_readonly,
    style_resolution_scope,
)

# ---------------------------------------------------------------------------
# Number Formatting Helper
# ---------------------------------------------------------------------------


def _to_roman(n: int) -> str:
    """Convert positive integer to Roman numerals."""
    if n <= 0:
        return ""
    val = [1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1]
    syb = ["M", "CM", "D", "CD", "C", "XC", "L", "XL", "X", "IX", "V", "IV", "I"]
    res: list[str] = []
    i = 0
    while n > 0:
        for _ in range(n // val[i]):
            res.append(syb[i])
            n -= val[i]
        i += 1
    return "".join(res)


def _to_letters(n: int, lowercase: bool = False) -> str:
    """Convert positive integer to alphabetical sequence (1 -> A, 27 -> AA)."""
    if n <= 0:
        return ""
    base = 97 if lowercase else 65
    repeats = (n - 1) // 26 + 1
    char = chr(base + ((n - 1) % 26))
    return char * repeats


def _ordinal_suffix(n: int) -> str:
    """Return ordinal suffix for an integer (1st, 2nd, 3rd, 4th, 11th, etc.)."""
    if 11 <= (n % 100) <= 13:
        return "th"
    last = n % 10
    if last == 1:
        return "st"
    if last == 2:
        return "nd"
    if last == 3:
        return "rd"
    return "th"


def zero_padded_width(pattern: str | None) -> int:
    """Digits of a ``w:format`` such as ``0001, 0002, 0003, ...``; 0 for any other."""
    first = str(pattern or "").split(",", 1)[0].strip()
    return len(first) if re.fullmatch("0+1", first) else 0


def format_number(n: int, fmt: str = "decimal", pattern: str | None = None) -> str:
    """Format an integer according to Word numbering format specifications.

    ``pattern`` is the ``w:format`` of the format ``custom``.
    """
    fmt = str(fmt or "decimal").lower()
    if fmt == "custom":
        return str(n).zfill(zero_padded_width(pattern))
    if fmt in ("upperroman", "roman"):
        return _to_roman(n)
    if fmt == "lowerroman":
        return _to_roman(n).lower()
    if fmt in ("upperletter", "alphabet"):
        return _to_letters(n, lowercase=False)
    if fmt == "lowerletter":
        return _to_letters(n, lowercase=True)
    if fmt == "decimalzero":
        return f"{n:02d}" if 0 <= n < 10 else str(n)
    if fmt == "ordinal":
        return f"{n}{_ordinal_suffix(n)}"
    if fmt in ("none", "bullet"):
        return ""
    return str(n)


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass
class PageFragment:
    """Rendered portion of a paragraph (or block) placed on a column frame."""

    paragraph: Paragraph | None = None
    line_start_idx: int = 0
    line_end_idx: int = 0
    lines: list[LayoutLine] = field(default_factory=list)
    top: float = 0.0
    height: float = 0.0
    space_before: float = 0.0
    space_after: float = 0.0
    char_start: int = 0
    char_end: int = 0
    table_layout: TableLayout | None = None
    # Layout of the paragraph this fragment came from (spacing against the next paragraph)
    p_layout: ParagraphLayout | None = None


@dataclass
class ColumnFrame:
    """An individual column on a page region."""

    index: int
    left: float
    top: float
    width: float
    height: float
    used_height: float = 0.0
    fragments: list[PageFragment] = field(default_factory=list)


@dataclass
class PageRegion:
    """A section region on a page (can hold one or more columns)."""

    section_index: int
    section: SectionProperties
    top: float
    height: float
    columns: list[ColumnFrame] = field(default_factory=list)
    col_sep: bool = False  # w:cols w:sep: a line in the middle of each gap between columns


@dataclass
class PageHeaderFooter:
    """Header or footer layout and fragments on a page."""

    kind: str  # "header" or "footer"
    story: Story | None
    y: float
    width: float
    height: float
    fragments: list[PageFragment] = field(default_factory=list)
    float_boxes: list[FloatBox] = field(default_factory=list)


@dataclass
class PageFootnoteArea:
    """Footnote area located at the bottom of a page above the footer."""

    y: float
    height: float
    separator_width: float = 144.0  # 2 inches = 144 points
    separator_height: float = 14.0  # Standard height reservation for separator rule & gap
    # The text of a separator that has some, above the notes, and how far down the rule is;
    # None for no rule (#1275)
    separator_fragments: list[PageFragment] = field(default_factory=list)
    rule_y: float | None = 0.0
    fragments: list[PageFragment] = field(default_factory=list)
    note_ids: list[str] = field(default_factory=list)


@dataclass
class Page:
    """A complete physical page with dimensions, margins, and placed regions."""

    index: int
    page_number: int
    page_number_format: str
    section_index: int
    section: SectionProperties
    width: float
    height: float
    body_left: float
    body_right: float
    body_top: float
    body_bottom_gap: float
    body_width: float
    body_height: float
    header: PageHeaderFooter | None = None
    footer: PageHeaderFooter | None = None
    regions: list[PageRegion] = field(default_factory=list)
    footnote_area: PageFootnoteArea | None = None
    float_boxes: list[FloatBox] = field(default_factory=list)
    is_blank: bool = False
    # (x, y) in page points of the 2-inch rule above endnotes starting on this page (#519)
    endnote_separators: list[tuple[float, float]] = field(default_factory=list)
    # Header/footer floats that wrap body text (square, tight, through, top-and-bottom).
    # They paint with the header/footer; body text wraps around them too (#564).
    hf_wrap_boxes: list[FloatBox] = field(default_factory=list)
    # Floating tables (w:tblpPr): the table paints as a column fragment; text wraps
    # around these boxes, which carry the table and no item.
    table_wrap_boxes: list[FloatBox] = field(default_factory=list)

    def wrap_obstacles(self) -> list[FloatBox]:
        """Every float the body text on this page wraps around."""
        if not self.hf_wrap_boxes and not self.table_wrap_boxes:
            return self.float_boxes
        return [*self.float_boxes, *self.hf_wrap_boxes, *self.table_wrap_boxes]


logger = logging.getLogger(__name__)

#: The share of the page's text height a table in a footnote may take.
_MAX_NOTE_TABLE = 0.8

#: Room beside an object below this is not used for text, as when lines are broken.
_MIN_TEXT_SPAN_PT = 18.0


def _floating_table_width(table: Table) -> float:
    """The width a floating table asks for in points (0 when it leaves it to layout)."""
    if table.tbl_pr.w_type == "dxa" and table.tbl_pr.w:
        return float(table.tbl_pr.w)
    return float(sum(table.grid)) if table.grid else 0.0


def _body_margins(page: Page, sect: SectionProperties) -> tuple[float, float, float, float]:
    """(left, right, top, bottom) margins of ``page``: its sides include the gutter and
    are swapped on mirrored pages."""
    return page.body_left, page.body_right, sect.mt, sect.mb


def _text_width(
    p: Paragraph, p_pr: Any, width: float, sect: SectionProperties, doc: Document
) -> float:
    """Width of the text of ``p`` with its indents, laid out within ``width`` points."""
    probe_pr = copy.copy(p_pr)
    probe_pr.jc = "left"  # centred or justified lines are as wide as ``width``
    probe = layout_paragraph(
        p=p, container_width=width, section_props=sect, doc=doc, is_page_top=True, _p_pr=probe_pr
    )
    lines = (ln.indent_left + ln.width + ln.indent_right for ln in probe.lines)
    # A hair more, so that the text does not wrap in a box of just this width.
    return max(1.0, min(width, max(lines, default=0.0) + 0.01))


def _fit_drop_cap_lines(lines: list[LayoutLine]) -> None:
    """Put the letters of a drop cap where Word does in lines too low for them (#1048).

    The exact line height is shared out like the ascent and descent of the font. Raising or
    lowering the letters moves them from there.
    """
    for line in lines:
        text = [po for po in line.portions if po.type is PortionType.TEXT]
        if not text:
            continue
        ascent = max(po.ascent - po.baseline_shift for po in text)
        descent = max(po.descent + po.baseline_shift for po in text)
        if ascent + descent > line.height:
            line.baseline = round(line.height * ascent / (ascent + descent), 4)


def _place_floating_table(
    ctx: _PaginationContext,
    col: ColumnFrame,
    t_layout: TableLayout,
    b_idx: int,
    sect: SectionProperties,
) -> bool:
    """Place a ``w:tblpPr`` table at its own position and let the text wrap around it.

    The table takes no room in the column. Returns False when it is taller than the
    column, so it flows with the text and can break across pages instead.
    """
    tblp = t_layout.table.tbl_pr.tblp
    if tblp is None or t_layout.height > col.height:
        return False
    page = ctx.current_page
    origin_x = page.body_left + col.left
    origin_y = page.body_top + col.top
    fb = resolve_table_float_box(
        tblp,
        (t_layout.width, t_layout.height),
        (page.width, page.height),
        (page.body_left, page.body_top, page.body_width, page.body_height),
        (origin_x, col.width),
        origin_y + col.used_height,
    )
    to_text = (tblp.get("vertAnchor") or "margin") == "text"
    if to_text:
        # Anchored to text, the table stays on the page of its paragraph.
        fb.y = max(origin_y, min(fb.y, origin_y + col.height - fb.h))
    early = ctx.early_floats
    given = next((o for o in page.table_wrap_boxes if o.table is t_layout.table), None)
    wanted_y = fb.y
    if t_layout.table.tbl_pr.overlap == "never":
        for other in page.table_wrap_boxes:
            if (
                early is not None
                and early.holds(other.table)
                and id(other.table) not in early.wanted
            ):
                continue  # this table, or one whose anchor comes later
            if other.x < fb.x + fb.w and fb.x < other.x + other.w and other.y < fb.y + fb.h:
                fb.y = max(fb.y, other.y + other.h + other.dist.bottom)
    pushed = fb.y - wanted_y
    fb.table = t_layout.table
    if early is not None:
        early.wanted[id(fb.table)] = fb
    if given is not None:  # the text is set around it already: it stays where it was put
        fb = given
    if to_text and pushed > 0.0 and fb.y + fb.h <= origin_y + col.height:
        # Its paragraph comes along when another table pushes it down, and starts beside it
        # as in Word (#1178). It stays when the table does not fit there any more.
        below = wanted_y - (origin_y + col.used_height)
        # Less than a line below its paragraph (Word writes 1 twip for 0) is beside it: the
        # text starts at the top of the table, clear of the one that pushed.
        col.used_height += pushed + (below if 0.0 < below < 12.0 else 0.0)
    if not col.fragments:
        ctx.mark_page_first_block(b_idx, is_clean=False)
    placed = dataclasses.replace(t_layout, x=fb.x - origin_x, y=0.0)
    col.fragments.append(
        PageFragment(paragraph=None, top=fb.y - origin_y, height=fb.h, table_layout=placed)
    )
    if given is None:
        page.table_wrap_boxes.append(fb)
    cell_floats = table_float_boxes(
        placed,
        fb.x,
        fb.y,
        sect,
        _body_margins(page, sect),
        odd_page=page.page_number % 2 == 1,
    )
    ctx.add_cell_floats(cell_floats)
    ctx.invalidate_current_page_boundary()
    return True


def _clear_floating_tables(page: Page, col: ColumnFrame) -> None:
    """Move a column's next block below the floating tables beside it.

    Text wraps around a floating table, but a table that flows with the text cannot,
    so it starts under the float as in Word.
    """
    # Those of the header and footer too (#1177).
    boxes = [*page.table_wrap_boxes, *(fb for fb in page.hf_wrap_boxes if fb.table is not None)]
    if not boxes:
        return
    left = page.body_left + col.left
    right = left + col.width
    origin = page.body_top + col.top
    top = origin + col.used_height
    for fb in boxes:
        if fb.x + fb.w <= left or fb.x >= right:
            continue
        bottom = fb.y + fb.h + fb.dist.bottom
        if fb.y - fb.dist.top <= top < bottom:
            top = bottom
    col.used_height = max(col.used_height, top - origin)


@dataclass
class _PageStartState:
    """Block boundary metadata recorded at the start of a physical page."""

    section_index: int
    block_idx: int = -1
    first_of_section: bool = False
    is_clean_block_boundary: bool = False
    side_offset: int = 0


def _collect_table_para_ids(table_layout: TableLayout, out: list[int]) -> None:
    """Append paragraph IDs contained in a table layout slice (including nested tables)."""
    for rl in table_layout.rows:
        for cl in rl.cells:
            for blk in cl.cell.blocks:
                if isinstance(blk, Paragraph):
                    out.append(blk.id)
                elif isinstance(blk, Table):
                    _collect_dom_table_para_ids(blk, out)


def _collect_dom_table_para_ids(table: Table, out: list[int]) -> None:
    for row in table.rows:
        for cell in row.cells:
            for blk in cell.blocks:
                if isinstance(blk, Paragraph):
                    out.append(blk.id)
                elif isinstance(blk, Table):
                    _collect_dom_table_para_ids(blk, out)


def _collect_page_para_ids(page: Page) -> set[int]:
    """Return all paragraph IDs rendered on a page (body paragraphs and table cells)."""
    pids: set[int] = set()
    tbl_pids: list[int] = []
    for reg in page.regions:
        for col in reg.columns:
            for frag in col.fragments:
                if frag.paragraph is not None:
                    pids.add(frag.paragraph.id)
                elif frag.table_layout is not None:
                    tbl_pids.clear()
                    _collect_table_para_ids(frag.table_layout, tbl_pids)
                    pids.update(tbl_pids)
    return pids


def _build_para_page_map(pages: list[Page]) -> dict[int, list[int]]:
    """Build mapping from paragraph ID to sorted unique 0-based page indices."""
    mapping: dict[int, list[int]] = {}
    tbl_pids: list[int] = []
    for pg_idx, page in enumerate(pages):
        for reg in page.regions:
            for col in reg.columns:
                for frag in col.fragments:
                    if frag.paragraph is not None:
                        pid = frag.paragraph.id
                        lst = mapping.get(pid)
                        if lst is None:
                            mapping[pid] = [pg_idx]
                        elif lst[-1] != pg_idx:
                            lst.append(pg_idx)
                    elif frag.table_layout is not None:
                        tbl_pids.clear()
                        _collect_table_para_ids(frag.table_layout, tbl_pids)
                        for pid in tbl_pids:
                            lst = mapping.get(pid)
                            if lst is None:
                                mapping[pid] = [pg_idx]
                            elif lst[-1] != pg_idx:
                                lst.append(pg_idx)
    return mapping


def _splice_para_page_map(
    prev_map: dict[int, list[int]],
    old_pages: list[Page],
    new_pages: list[Page],
    start_pg_idx: int,
) -> dict[int, list[int]]:
    """Incrementally update ``para_page_map`` for a same-length page slice replacement."""
    new_map = dict(prev_map)
    end_pg_idx = start_pg_idx + len(old_pages)
    # Remove page indices in [start_pg_idx, end_pg_idx) for paragraphs that were on old_pages
    touched_old: set[int] = set()
    for pg in old_pages:
        touched_old.update(_collect_page_para_ids(pg))
    for pid in touched_old:
        old_list = new_map.get(pid)
        if old_list is None:
            continue
        filtered = [idx for idx in old_list if idx < start_pg_idx or idx >= end_pg_idx]
        if filtered:
            new_map[pid] = filtered
        else:
            new_map.pop(pid, None)
    # Insert page indices for paragraphs on new_pages
    for offset, pg in enumerate(new_pages):
        pg_idx = start_pg_idx + offset
        for pid in _collect_page_para_ids(pg):
            cur = new_map.get(pid)
            if cur is None:
                new_map[pid] = [pg_idx]
            else:
                if pg_idx not in cur:
                    updated = sorted([*cur, pg_idx])
                    new_map[pid] = updated
    return new_map


@dataclass
class PaginationResult:
    """Result of document pagination."""

    pages: list[Page] = field(default_factory=list)
    total_pages: int = 0
    section_pages: list[int] = field(default_factory=list)
    duration_ms: float = 0.0
    _para_page_map: dict[int, list[int]] | None = field(default=None, repr=False, compare=False)
    _page_start_states: list[_PageStartState] = field(
        default_factory=list, repr=False, compare=False
    )
    _doc_id: int = field(default=0, repr=False, compare=False)
    _block_count: int = field(default=0, repr=False, compare=False)
    _web_layout_width: float | None = field(default=None, repr=False, compare=False)
    _sect_ranges: list[tuple[int, int]] = field(default_factory=list, repr=False, compare=False)
    _sect_list: list[dict[str, Any]] = field(default_factory=list, repr=False, compare=False)
    _has_hf_styleref: bool = field(default=False, repr=False, compare=False)
    _has_body_fields: bool = field(default=True, repr=False, compare=False)
    linked_textbox_flows: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def para_page_map(self) -> dict[int, list[int]]:
        """O(1) cached mapping from paragraph ID to sorted 0-based page indices."""
        if self._para_page_map is None:
            self._para_page_map = _build_para_page_map(self.pages)
        return self._para_page_map

    def find_para_pages(self, para_id: int) -> list[int]:
        """Return sorted 0-based page indices containing ``para_id`` (empty if absent)."""
        return self.para_page_map.get(para_id, [])


# ---------------------------------------------------------------------------
# Header & Footer Layout & Resolution
# ---------------------------------------------------------------------------


def resolve_page_type(
    sect: SectionProperties,
    first_of_section: bool,
    page_number: int,
    even_odd_settings: bool = False,
) -> str:
    """Determine header/footer variant for the page ('first', 'even', or 'default')."""
    if sect.title_pg and first_of_section:
        return "first"
    if even_odd_settings and (page_number % 2 == 0):
        return "even"
    return "default"


def get_hf_story(
    sect_list: list[dict[str, Any]],
    sect_idx: int,
    kind: str,
    page_type: str,
    hf_dict: dict[str, Story],
) -> Story | None:
    """Find the active header/footer story by inspecting current and ancestor sections."""
    for k in range(sect_idx, -1, -1):
        sect = sect_list[k]["sect"]
        refs = getattr(sect, "refs", None) or {}
        kind_refs = refs.get(kind, {})
        story_id = kind_refs.get(page_type)
        if story_id and story_id in hf_dict:
            return hf_dict[story_id]
    if page_type == "default" and sect_idx > 0:
        s0_refs = getattr(sect_list[0]["sect"], "refs", {}).get(kind, {})
        s0_id = s0_refs.get("default")
        if s0_id and s0_id in hf_dict:
            return hf_dict[s0_id]
    return None


def _evaluate_hf_paragraph(
    p: Paragraph,
    doc: Document,
    page_number: int,
    total_pages: int,
    page_number_format: str = "decimal",
    section_index: int = 0,
    section_pages: int = 1,
    *,
    page: Page | None = None,
    pagination_result: PaginationResult | None = None,
) -> Paragraph:
    """Clone and evaluate dynamic fields for a header/footer paragraph on the active page."""
    import copy

    from atboffice.modules.writer.models.document import (
        FieldBeginItem,
        FieldEndItem,
        FieldSeparateItem,
        TextItem,
    )
    from atboffice.modules.writer.models.field import (
        HF_LAYOUT_FIELD_TYPES,
        FieldContext,
        evaluate_field,
        field_result_r_pr,
        keeps_stored_result,
        parse_field_instruction,
    )

    has_fields = any(
        isinstance(r, (FieldBeginItem, FieldEndItem, FieldSeparateItem)) for r in p.runs
    )
    has_tokens = any(
        isinstance(r, TextItem) and r.text in ("PAGE", "NUMPAGES", "SECTIONPAGES") for r in p.runs
    )
    if not has_fields and not has_tokens:
        return p

    ctx = FieldContext(
        page_number=page_number,
        total_pages=total_pages,
        section_index=section_index,
        section_pages=section_pages,
        page_number_format=page_number_format,
        page=page,
        pagination_result=pagination_result,
    )

    p_clone = copy.copy(p)
    # The loop below replaces runs and never changes one, so a new list is enough.
    runs_copy = list(p.runs)
    fstack: list[list[int]] = []
    i = 0
    while i < len(runs_copy):
        it = runs_copy[i]
        if isinstance(it, FieldBeginItem):
            fstack.append([i, -1])
        elif isinstance(it, FieldSeparateItem) and fstack:
            fstack[-1][1] = i
        elif isinstance(it, FieldEndItem) and fstack:
            fb_idx, fs_idx = fstack.pop()
            fb_item = runs_copy[fb_idx]
            instr = fb_item.instr or fb_item.field_type or ""
            ftype = parse_field_instruction(instr).type
            if ftype not in HF_LAYOUT_FIELD_TYPES:
                # Non-layout fields (DATE, AUTHOR, HYPERLINK, ...) keep their stored result
                i += 1
                continue
            eval_res = evaluate_field(instr, doc, ctx)
            start_repl = (fs_idx + 1) if fs_idx >= 0 else (fb_idx + 1)
            end_repl = i
            if keeps_stored_result(fb_item, ftype, eval_res, runs_copy[start_repl:end_repl]):
                i += 1
                continue

            res_r_pr = field_result_r_pr(runs_copy, start_repl, end_repl, fb_item.r_pr)
            runs_copy[start_repl:end_repl] = [TextItem(text=eval_res, r_pr=res_r_pr)]
            i = start_repl + 1
        elif isinstance(it, TextItem) and not fstack:
            if it.text == "PAGE":
                eval_res = evaluate_field("PAGE", doc, ctx)
                runs_copy[i] = TextItem(text=eval_res, r_pr=it.r_pr)
            elif it.text == "NUMPAGES":
                eval_res = evaluate_field("NUMPAGES", doc, ctx)
                runs_copy[i] = TextItem(text=eval_res, r_pr=it.r_pr)
            elif it.text == "SECTIONPAGES":
                eval_res = evaluate_field("SECTIONPAGES", doc, ctx)
                runs_copy[i] = TextItem(text=eval_res, r_pr=it.r_pr)
        i += 1

    p_clone.runs = runs_copy
    return p_clone


def _footnote_table(doc: Document, table: Table, page: Page) -> TableLayout | None:
    """The layout of a table in a footnote, or None if it is too tall for the page.

    A footnote does not go on on the next page, so such a table would push the footnotes
    off the page.
    """
    laid = layout_table(table, container_width=page.body_width, doc=doc)
    if laid.height <= page.body_height * _MAX_NOTE_TABLE:
        return laid
    logger.info("A footnote table %.0f pt high does not fit its page", laid.height)
    return None


def _remove_floats(page: Page, items: list[Any]) -> None:
    """Take the boxes of ``items`` off ``page``: the paragraph anchoring them left it."""
    gone = {id(item) for item in items}
    if any(id(fb.item) in gone for fb in page.float_boxes if fb.item is not None):
        page.float_boxes = [
            fb for fb in page.float_boxes if fb.item is None or id(fb.item) not in gone
        ]


def _move_anchored_floats(
    boxes: list[FloatBox],
    old_page: Page,
    new_page: Page,
    sect: SectionProperties,
    col: ColumnFrame,
    para_top: float,
) -> None:
    """Re-anchor ``boxes`` from ``old_page`` to the paragraph's new place on ``new_page``."""
    for i, fb in enumerate(boxes):
        _remove_floats(old_page, [fb.item])
        moved = resolve_float_box(
            item=fb.item,
            page_dims=(sect.pg_w, sect.pg_h),
            margin_dims=_body_margins(new_page, sect),
            col_dims=(col.left + new_page.body_left, col.width),
            para_top=para_top,
            anchor_x=col.left + new_page.body_left,
            anchor_y=para_top,
            odd_page=new_page.page_number % 2 == 1,
        )
        keep_apart(moved, new_page.wrap_obstacles(), new_page)
        new_page.float_boxes.append(moved)
        boxes[i] = moved


def _shape_has_dynamic_fields(shape: ShapeItem) -> bool:
    """Return True if a shape's text box (or nested children) contains dynamic fields."""
    if shape.story and shape.story.blocks:
        for blk in shape.story.blocks:
            if isinstance(blk, Paragraph):
                for r in blk.runs:
                    if isinstance(r, (FieldBeginItem, FieldEndItem, FieldSeparateItem)) or (
                        isinstance(r, TextItem) and r.text in ("PAGE", "NUMPAGES", "SECTIONPAGES")
                    ):
                        return True
    for ch in getattr(shape, "children", ()) or ():
        ch_item = getattr(ch, "item", None)
        if isinstance(ch_item, ShapeItem) and _shape_has_dynamic_fields(ch_item):
            return True
    return False


def _evaluate_hf_shape(
    shape: ShapeItem,
    doc: Document,
    *,
    page_number: int,
    total_pages: int,
    page_number_format: str,
    section_index: int,
    section_pages: int,
    page: Page | None = None,
    pagination_result: PaginationResult | None = None,
) -> ShapeItem:
    """Return ``shape`` with dynamic fields in its text box story evaluated."""
    if not _shape_has_dynamic_fields(shape):
        return shape

    cloned = copy.copy(shape)
    if hasattr(cloned, "_text_layout_cache"):
        delattr(cloned, "_text_layout_cache")

    if shape.story and shape.story.blocks:
        new_blocks: list[Any] = []
        for blk in shape.story.blocks:
            if isinstance(blk, Paragraph):
                new_blocks.append(
                    _evaluate_hf_paragraph(
                        blk,
                        doc,
                        page_number=page_number,
                        total_pages=total_pages,
                        page_number_format=page_number_format,
                        section_index=section_index,
                        section_pages=section_pages,
                        page=page,
                        pagination_result=pagination_result,
                    )
                )
            else:
                new_blocks.append(blk)
        st = copy.copy(shape.story)
        st.blocks = new_blocks
        cloned.story = st

    if getattr(shape, "children", None):
        new_children = []
        for ch in shape.children:
            ch_item = getattr(ch, "item", None)
            if isinstance(ch_item, ShapeItem):
                ch_eval = _evaluate_hf_shape(
                    ch_item,
                    doc,
                    page_number=page_number,
                    total_pages=total_pages,
                    page_number_format=page_number_format,
                    section_index=section_index,
                    section_pages=section_pages,
                    page=page,
                    pagination_result=pagination_result,
                )
                if ch_eval is not ch_item:
                    ch_copy = copy.copy(ch)
                    ch_copy.item = ch_eval
                    new_children.append(ch_copy)
                    continue
            new_children.append(ch)
        cloned.children = new_children

    return cloned


def _is_floating_run(run: Any) -> bool:
    """True for a picture or shape laid out outside the text flow."""
    float_pr = getattr(run, "float_pr", None)
    return float_pr is not None and getattr(float_pr, "wrap", None) not in (
        WrapMode.INLINE,
        "inline",
        None,
    )


def table_float_boxes(
    t_layout: TableLayout,
    origin_x: float,
    origin_y: float,
    sect: SectionProperties,
    margin_dims: tuple[float, float, float, float],
    item_filter: Callable[[Any], Any] | None = None,
    odd_page: bool = True,
) -> list[FloatBox]:
    """Float boxes for pictures and shapes anchored in the paragraphs of a table's cells.

    ``origin_x`` / ``origin_y`` are the table's page origin. Column- and
    paragraph-relative positions resolve against the cell's text box, like Word's
    ``layoutInCell`` (#564). So do those from the left and right margins, for an object
    laid out in its cell (#946).
    """
    boxes: list[FloatBox] = []
    turned = turned_frames(t_layout, origin_x, origin_y)
    for para, pl, p_top, inner_x, inner_w in iter_table_paragraph_cells(
        t_layout, origin_x, origin_y
    ):
        for run in getattr(para, "runs", ()):
            if not isinstance(run, (PictureItem, ShapeItem)) or not _is_floating_run(run):
                continue
            place = pl.float_places.get(id(run))
            if place is None:
                continue  # it is on the page where this paragraph began
            item = item_filter(run) if item_filter is not None else run
            boxes.append(
                resolve_float_box(
                    item=item,
                    page_dims=(sect.pg_w, sect.pg_h),
                    margin_dims=margin_dims,
                    col_dims=(inner_x, inner_w),
                    para_top=p_top,
                    anchor_x=inner_x + place.x,
                    anchor_y=p_top + place.y,
                    odd_page=odd_page,
                    in_cell=True,
                )
            )
            frame = turned.get(para.id)
            if frame is not None:
                _place_in_turned_cell(boxes[-1], frame)
    return boxes


def _place_in_turned_cell(box: FloatBox, frame: TurnedFrame) -> None:
    """Move ``box``, placed in the lying cell, to where its middle is on the page (#1108).

    Objects stay upright, and inside the cell where they fit.
    """
    mid_x, mid_y = frame.to_page(box.x + box.w / 2.0, box.y + box.h / 2.0)
    x = max(frame.x, min(mid_x - box.w / 2.0, frame.x + frame.width - box.w))
    y = max(frame.y, min(mid_y - box.h / 2.0, frame.y + frame.height - box.h))
    if box.polygon is not None:
        box.polygon = [(px + x - box.x, py + y - box.y) for px, py in box.polygon]
    box.x, box.y = x, y


def _covers_body(
    fb: FloatBox, sect: SectionProperties, body_left: float, body_width: float
) -> bool:
    """Whether ``fb``, a table of a header or footer, leaves too little room for the body.

    Such a table is a frame or a form the text is written into: set around it, the text
    would find no place on any page (#1177).
    """
    beside = max(fb.x - body_left, body_left + body_width - fb.x - fb.w)
    if beside >= 72.0:  # an inch, in which most words fit
        return False
    top, bottom = abs(sect.mt), sect.pg_h - abs(sect.mb)
    covered = min(bottom, fb.y + fb.h) - max(top, fb.y)
    return covered > (bottom - top) / 2.0


def layout_hf_story(
    doc: Document,
    story: Story | None,
    sect: SectionProperties,
    body_width: float,
    kind: str,
    y: float,
    page_number: int = 1,
    total_pages: int = 1,
    page_number_format: str = "decimal",
    section_index: int = 0,
    section_pages: int = 1,
    *,
    page: Page | None = None,
    pagination_result: PaginationResult | None = None,
    body_left: float | None = None,
) -> PageHeaderFooter:
    """Layout header or footer story and return PageHeaderFooter with computed height.

    ``body_left`` is where the text of the page starts, if not at the section's left margin
    (mirrored pages). Tables that float (``w:tblpPr``) are placed on the page from there.
    """
    if not story or not story.blocks:
        return PageHeaderFooter(kind=kind, story=story, y=y, width=body_width, height=0.0)

    fragments: list[PageFragment] = []
    pending_floats: list[tuple[float, Any]] = []
    anchor_places: dict[int, tuple[float, float]] = {}  # by id(run), for "character" and "line"
    pending_tables: list[tuple[PageFragment, TableLayout]] = []
    # Floating tables, and those of them the text of this story is set around.
    table_boxes: list[tuple[PageFragment, FloatBox]] = []
    wrap_boxes: list[FloatBox] = []
    if body_left is None:
        body_left = sect.ml + sect.gutter_sides()[0]
    # Where the story starts on the page. That of a footer depends on its height, so until
    # that is known its places are counted from its own top.
    origin = sect.hdr if kind == "header" else 0.0
    pending_frames: list[tuple[float, dict[str, str], FloatBox]] = []
    cur_y = 0.0
    # Headers and footers never snap to the body's East Asian line grid.
    hf_sect = dataclasses.replace(sect, doc_grid=DocGridProperties(type="none", line_pitch=0.0))

    def _hf_para_layout(p: Paragraph, **kw: Any) -> ParagraphLayout:
        p_eval = _evaluate_hf_paragraph(
            p,
            doc,
            page_number=page_number,
            total_pages=total_pages,
            page_number_format=page_number_format,
            section_index=section_index,
            section_pages=section_pages,
            page=page,
            pagination_result=pagination_result,
        )
        kw["section_props"] = hf_sect
        return layout_paragraph(p=p_eval, **kw)

    for block in story.blocks:
        if isinstance(block, Table):
            tblp = block.tbl_pr.tblp
            table_w = body_width
            if tblp is not None and block.tbl_pr.w_type != "pct":
                table_w = max(body_width, _floating_table_width(block))  # as in the body (#836)
            t_layout = layout_table(
                block, container_width=table_w, doc=doc, para_layout_fn=_hf_para_layout
            )
            if tblp is not None and t_layout.height <= sect.pg_h:
                # It takes no room in the story, so the body does not move down (#1177).
                mt = abs(sect.mt) + (sect.gutter if doc.settings.get("gutterAtTop") else 0.0)
                fb = resolve_table_float_box(
                    tblp,
                    (t_layout.width, t_layout.height),
                    (sect.pg_w, sect.pg_h),
                    (body_left, mt, body_width, sect.pg_h - mt - abs(sect.mb)),
                    (body_left, body_width),
                    origin + cur_y,
                )
                fb.table = block
                t_layout = dataclasses.replace(t_layout, x=fb.x - body_left, y=0.0)
                frag = PageFragment(top=cur_y, height=fb.h, table_layout=t_layout)
                table_boxes.append((frag, fb))
                on_page = kind == "header" or tblp.get("vertAnchor") != "text"
                if on_page and _covers_body(fb, sect, body_left, body_width):
                    fb.wrap_mode = WrapMode.IN_FRONT
                elif kind == "header" or not on_page:
                    wrap_boxes.append(fb)
            else:
                if table_w != body_width:
                    t_layout = layout_table(
                        block, container_width=body_width, doc=doc, para_layout_fn=_hf_para_layout
                    )
                frag = PageFragment(top=cur_y, height=t_layout.height, table_layout=t_layout)
                cur_y += t_layout.height
            fragments.append(frag)
            pending_tables.append((frag, t_layout))
        elif isinstance(block, Paragraph):
            p_pr = resolve_p_props_readonly(doc, block)
            if p_pr.frame_pr is not None:
                fp = p_pr.frame_pr
                p_eval = _evaluate_hf_paragraph(
                    block,
                    doc,
                    page_number=page_number,
                    total_pages=total_pages,
                    page_number_format=page_number_format,
                    section_index=section_index,
                    section_pages=section_pages,
                    page=page,
                    pagination_result=pagination_result,
                )
                gutter_l, gutter_r = sect.gutter_sides()
                ml = sect.ml + gutter_l
                fb = resolve_frame_box(
                    p=p_eval,
                    fp=fp,
                    page_dims=(sect.pg_w, sect.pg_h),
                    margin_dims=(ml, sect.mr + gutter_r, sect.mt, sect.mb),
                    col_dims=(0.0, body_width),
                    para_top=0.0,
                )
                has_explicit_w = bool(fp.get("w") or fp.get("w:w"))
                h_anchor = fp.get("hAnchor") or "column"
                layout_w = sect.pg_w if (not has_explicit_w and h_anchor == "page") else fb.w
                p_layout = layout_paragraph(
                    p=p_eval,
                    container_width=layout_w,
                    section_props=hf_sect,
                    doc=doc,
                    is_page_top=True,
                    _p_pr=p_pr,
                )
                if not has_explicit_w and p_layout.width > 0:
                    fb.w = p_layout.width
                    x_val = fp.get("x") or fp.get("w:x")
                    x_align = fp.get("xAlign") or fp.get("w:xAlign")
                    if x_val is None and x_align in ("center", "right"):
                        ref_x = 0.0 if h_anchor == "page" else ml
                        ref_w = sect.pg_w if h_anchor == "page" else body_width
                        fb.x = (
                            ref_x + max(0.0, (ref_w - fb.w) / 2.0)
                            if x_align == "center"
                            else ref_x + max(0.0, ref_w - fb.w)
                        )
                fb.lines = p_layout.lines
                fb.h = max(fb.h, p_layout.height)
                pending_frames.append((cur_y, fp, fb))
                if fb.wrap_mode == WrapMode.TOP_BOTTOM and (fp.get("vAnchor") or "text") == "text":
                    cur_y += fb.h + fb.dist.bottom
                continue

            for run in block.runs:
                if isinstance(run, (PictureItem, ShapeItem)):
                    float_pr = getattr(run, "float_pr", None)
                    if float_pr is not None and float_pr.wrap not in (
                        WrapMode.INLINE,
                        "inline",
                        None,
                    ):
                        pending_floats.append((cur_y, run))

            around: dict[str, Any] = {}
            if wrap_boxes:
                around = {
                    "float_boxes": wrap_boxes,
                    "y_offset": origin + cur_y + resolved_paragraph_spacing(p_pr.sp)[0],
                    "col_left": body_left,
                }
            p_layout = _hf_para_layout(block, container_width=body_width, doc=doc, **around)
            for run in getattr(block, "runs", []):
                if _is_floating_run(run) and follows_text(run):
                    ax, ay = anchor_place(p_layout, block, run) or (0.0, 0.0)
                    anchor_places[id(run)] = (ax, cur_y + p_layout.space_before + ay)
            h = p_layout.height + p_layout.space_before + p_layout.space_after
            frag = PageFragment(
                paragraph=block,
                line_start_idx=0,
                line_end_idx=len(p_layout.lines),
                lines=p_layout.lines,
                top=cur_y + p_layout.space_before,
                height=p_layout.height,
                space_before=p_layout.space_before,
                space_after=p_layout.space_after,
            )
            fragments.append(frag)
            cur_y += h

    actual_y = y
    if kind == "footer":
        actual_y = max(0.0, sect.pg_h - sect.ftr - cur_y)
    elif kind == "header":
        actual_y = sect.hdr

    hf_floats: list[FloatBox] = []
    for frag, fb in table_boxes:
        if kind != "header" and any(fb is own for own in wrap_boxes):
            fb.y += actual_y
        frag.top = fb.y - actual_y
        hf_floats.append(fb)  # the text of the body is set around it
    for rel_y, fp, fb in pending_frames:
        if (fp.get("vAnchor") or "text") == "text":
            fb.y += actual_y + rel_y
        hf_floats.append(fb)

    def _eval_hf_item(run: Any) -> Any:
        if not isinstance(run, ShapeItem):
            return run
        return _evaluate_hf_shape(
            run,
            doc,
            page_number=page_number,
            total_pages=total_pages,
            page_number_format=page_number_format,
            section_index=section_index,
            section_pages=section_pages,
            page=page,
            pagination_result=pagination_result,
        )

    gutter_l, gutter_r = sect.gutter_sides()
    # Floats inside header/footer tables: letterhead logos (#564).
    floating = {id(frag) for frag, _fb in table_boxes}
    for frag, t_layout in pending_tables:
        hf_floats.extend(
            table_float_boxes(
                t_layout,
                (body_left if id(frag) in floating else sect.ml + gutter_l) + t_layout.x,
                actual_y + frag.top,
                sect,
                (sect.ml + gutter_l, sect.mr + gutter_r, sect.mt, sect.mb),
                item_filter=_eval_hf_item,
                odd_page=page_number % 2 == 1,
            )
        )
    if pending_floats:
        ml = sect.ml + gutter_l
        mr = sect.mr + gutter_r
        mt = sect.mt
        mb = sect.mb
        for anchor_rel_y, run in pending_floats:
            eval_item = (
                _evaluate_hf_shape(
                    run,
                    doc,
                    page_number=page_number,
                    total_pages=total_pages,
                    page_number_format=page_number_format,
                    section_index=section_index,
                    section_pages=section_pages,
                    page=page,
                    pagination_result=pagination_result,
                )
                if isinstance(run, ShapeItem)
                else run
            )
            anchor_y = actual_y + anchor_rel_y
            place_x, place_y = anchor_places.get(id(run), (0.0, anchor_rel_y))
            hf_floats.append(
                resolve_float_box(
                    item=eval_item,
                    page_dims=(sect.pg_w, sect.pg_h),
                    margin_dims=(ml, mr, mt, mb),
                    col_dims=(ml, body_width),
                    para_top=anchor_y,
                    anchor_x=ml + place_x,
                    anchor_y=actual_y + place_y,
                    odd_page=page_number % 2 == 1,
                )
            )

    return PageHeaderFooter(
        kind=kind,
        story=story,
        y=actual_y,
        width=body_width,
        height=cur_y,
        fragments=fragments,
        float_boxes=hf_floats,
    )


# ---------------------------------------------------------------------------
# Block Layout Cache & Fingerprinting
# ---------------------------------------------------------------------------


def _freeze_value(v: Any) -> Any:
    """Convert nested dicts/lists/properties into a hashable fingerprint."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, dict):
        return tuple(sorted((str(k), _freeze_value(val)) for k, val in v.items()))
    if isinstance(v, (list, tuple)):
        return tuple(_freeze_value(x) for x in v)
    if hasattr(v, "font") and hasattr(v, "sz"):
        return _r_pr_fp(v)
    if hasattr(v, "ind") and hasattr(v, "sp"):
        return _p_pr_fp(v)
    if hasattr(v, "val") and hasattr(v, "sz") and hasattr(v, "color"):
        return (v.val, v.sz, v.color, getattr(v, "space", 0.0))
    return repr(v)


def _r_pr_fp(r_pr: Any) -> Any:
    if r_pr is None:
        return None
    ins = r_pr.ins
    del_rev = r_pr.del_rev
    chg = r_pr.chg
    return (
        r_pr.style,
        r_pr.font,
        r_pr.font_ea,
        r_pr.font_cs,
        r_pr.sz,
        r_pr.sz_ea,
        r_pr.sz_cs,
        r_pr.b,
        r_pr.i,
        r_pr.u,
        r_pr.u_color,
        r_pr.color,
        r_pr.vert,
        r_pr.highlight,
        r_pr.strike,
        r_pr.dstrike,
        r_pr.strike_off,
        r_pr.dstrike_off,
        r_pr.shd.effective_fill() if r_pr.shd is not None else None,
        (r_pr.bdr.val, r_pr.bdr.sz, r_pr.bdr.color) if r_pr.bdr is not None else None,
        tuple(sorted(r_pr.ea_layout.items())) if r_pr.ea_layout else None,
        tuple(sorted(r_pr.fit_text.items())) if r_pr.fit_text else None,
        tuple(sorted(r_pr.w14.items())) if r_pr.w14 else None,
        r_pr.b_off,
        r_pr.i_off,
        r_pr.caps_off,
        r_pr.small_caps_off,
        r_pr.caps,
        r_pr.small_caps,
        r_pr.kern,
        r_pr.spacing,
        r_pr.spacing_explicit,
        r_pr.position,
        r_pr.position_explicit,
        r_pr.vert_explicit,
        r_pr.rtl,
        r_pr.rtl_off,
        r_pr.font_explicit,
        r_pr.font_ea_explicit,
        r_pr.font_cs_explicit,
        r_pr.sz_explicit,
        ins.author if ins is not None else None,
        ins is not None,
        del_rev.author if del_rev is not None else None,
        del_rev is not None,
        chg.author if chg is not None else None,
        chg is not None,
    )


def _p_pr_fp(p_pr: Any) -> Any:
    if p_pr is None:
        return None
    ind = p_pr.ind
    sp = p_pr.sp
    num = p_pr.num
    tabs = p_pr.tabs
    frame_pr = p_pr.frame_pr
    return (
        p_pr.style,
        p_pr.jc,
        p_pr.jc_explicit,
        p_pr.jc_src,
        p_pr.keep_next,
        p_pr.keep_lines,
        p_pr.page_break_before,
        p_pr.widow_control,
        p_pr.keep_next_off,
        p_pr.keep_lines_off,
        p_pr.page_break_before_off,
        p_pr.widow_control_explicit,
        p_pr.bidi,
        p_pr.contextual,
        p_pr.snap_to_grid,
        p_pr.shd.effective_fill() if p_pr.shd is not None else None,
        ind.left,
        ind.right,
        ind.first_line,
        ind.left_explicit,
        ind.right_explicit,
        ind.first_line_explicit,
        ind.first_line_chars_zero,
        sp.before,
        sp.after,
        sp.line,
        sp.line_rule,
        sp.before_auto,
        sp.after_auto,
        sp.before_explicit,
        sp.after_explicit,
        sp.line_explicit,
        sp.line_rule_explicit,
        sp.before_auto_explicit,
        sp.after_auto_explicit,
        tuple((t.pos, t.align, t.leader) for t in tabs) if tabs else (),
        (str(num.id), num.lvl) if num is not None else None,
        tuple(sorted(frame_pr.items())) if frame_pr is not None else None,
    )


def _run_fp(it: Any) -> Any:
    t = getattr(it, "t", None)
    if t == "text":
        return ("text", it.text, _r_pr_fp(it.r_pr))
    if t == "tab":
        return ("tab", _r_pr_fp(it.r_pr))
    if t == "br":
        return ("br", getattr(it, "break_type", "line"), _r_pr_fp(it.r_pr))
    if t == "sym":
        return ("sym", getattr(it, "font", ""), getattr(it, "char", ""), _r_pr_fp(it.r_pr))
    if t in ("fn", "en"):
        return (
            t,
            getattr(it, "note_id", "0"),
            getattr(it, "custom_mark", ""),
            _r_pr_fp(it.r_pr),
        )
    if t in ("fb", "fs", "fe", "bs", "be", "cs", "ce", "cr", "mr", "perm", "sdts", "sdte"):
        return (t, getattr(it, "instr", ""), getattr(it, "field_type", ""), _r_pr_fp(it.r_pr))
    if t == "ruby":
        texts = (it.base, it.rt, _r_pr_fp(it.base_r_pr), _r_pr_fp(it.rt_r_pr))
        return (t, *texts, tuple(sorted(it.pr.items())), _r_pr_fp(it.r_pr))
    if t == "eq":
        return (t, tuple((text, _r_pr_fp(r)) for text, r in it.parts), _r_pr_fp(it.r_pr))
    # Complex objects (math, floating images, custom objects) bypass caching when mutable
    if t == "omml" or hasattr(it, "xml") or hasattr(it, "omml"):
        return None
    float_pr = getattr(it, "float_pr", None)
    if float_pr is not None and getattr(float_pr, "wrap", None) not in (
        WrapMode.INLINE,
        "inline",
        None,
    ):
        return None
    return (
        t,
        getattr(it, "width", 0.0),
        getattr(it, "height", 0.0),
        getattr(it, "w", 0.0),
        getattr(it, "h", 0.0),
        getattr(it, "image_part", None),
        _r_pr_fp(getattr(it, "r_pr", None)),
    )


def _para_fp(p: Paragraph) -> Any:
    run_fps: list[Any] = []
    for it in p.runs:
        fp = _run_fp(it)
        if fp is None:
            return None
        run_fps.append(fp)
    return (
        p.label,
        _p_pr_fp(p.p_pr),
        _r_pr_fp(p.r_pr),
        _r_pr_fp(getattr(p, "mark", None)),
        tuple(run_fps),
    )


def _borders_fp(borders: dict[str, Any] | None) -> Any:
    if not borders:
        return ()
    return tuple(
        sorted(
            (k, b.val, b.sz, b.color, getattr(b, "space", 0.0))
            for k, b in borders.items()
            if b is not None
        )
    )


def _table_fp(table: Table, _depth: int = 0) -> Any:
    if _depth > 8:
        return None
    tpr = table.tbl_pr
    row_fps: list[Any] = []
    for row in table.rows:
        tr = row.tr_pr
        cell_fps: list[Any] = []
        for cell in row.cells:
            tc = cell.tc_pr
            shd = tc.shd
            blk_fps: list[Any] = []
            for blk in cell.blocks:
                if isinstance(blk, Paragraph):
                    bfp = _para_fp(blk)
                elif isinstance(blk, Table):
                    bfp = _table_fp(blk, _depth + 1)
                else:
                    bfp = None
                if bfp is None:
                    return None
                blk_fps.append(bfp)
            cell_fps.append(
                (
                    tc.w,
                    tc.w_type,
                    tc.grid_span,
                    tc.v_merge,
                    tc.v_align,
                    tc.text_direction,
                    tc.hide_mark,
                    _borders_fp(tc.borders),
                    (shd.val, shd.color, shd.fill) if shd is not None else None,
                    tuple(sorted(tc.tc_mar.items())) if tc.tc_mar else (),
                    tuple(blk_fps),
                )
            )
        # A tracked deletion tints the row, so a layout kept from before shows it wrong (#1174).
        deleted = tr.del_rev is not None
        row_fps.append((tr.h, tr.h_rule, tr.tbl_header, tr.cant_split, deleted, tuple(cell_fps)))
    return (
        tpr.style,
        tpr.jc,
        tpr.w,
        tpr.w_type,
        tpr.ind,
        tpr.bidi_visual,
        _borders_fp(tpr.borders),
        tuple(sorted(tpr.cell_mar.items())) if tpr.cell_mar else (),
        getattr(tpr, "cell_mar_explicit", False),
        tuple(table.grid),
        tuple(row_fps),
    )


def _numbering_fp(numbering: Any) -> Any:
    """Fast fingerprint for ``doc.numbering`` without recursive dict sorting."""
    if not isinstance(numbering, dict) or not numbering:
        return None
    nums = numbering.get("nums")
    abs_map = numbering.get("abs")
    nums_fp = (
        tuple(
            (
                k,
                v.get("abs") if isinstance(v, dict) else v,
                tuple(
                    (
                        ok,
                        ov.get("start"),
                        ov.get("fmt"),
                        ov.get("format"),
                        ov.get("text"),
                    )
                    if isinstance(ov, dict)
                    else (ok, ov)
                    for ok, ov in (v.get("ov") or {}).items()
                )
                if isinstance(v, dict) and v.get("ov")
                else (),
            )
            for k, v in nums.items()
        )
        if isinstance(nums, dict)
        else None
    )
    abs_fp = (
        tuple(
            (
                k,
                tuple(
                    (
                        lv.get("start"),
                        lv.get("fmt"),
                        lv.get("format"),
                        lv.get("text"),
                        lv.get("suff"),
                        lv.get("tab_pos"),
                        (lv["ind"].get("l"), lv["ind"].get("fl"))
                        if isinstance(lv.get("ind"), dict)
                        else None,
                    )
                    if isinstance(lv, dict)
                    else None
                    for lv in (v.get("levels") or ())
                )
                if isinstance(v, dict)
                else None,
            )
            for k, v in abs_map.items()
        )
        if isinstance(abs_map, dict)
        else None
    )
    return (nums_fp, abs_fp)


def _doc_style_sig(doc: Document) -> Any:
    """Compute a lightweight signature of document-wide styles/defaults/numbering/settings."""
    defaults = getattr(doc, "defaults", None) or {}
    styles = getattr(doc, "styles", None) or {}
    settings = getattr(doc, "settings", None) or {}
    style_items = tuple(
        (
            sid,
            s.based_on,
            s.style_type,
            s.is_default,
            _p_pr_fp(s.p_pr),
            _r_pr_fp(s.r_pr),
            _freeze_value(s.tbl_pr) if s.tbl_pr else (),
        )
        for sid, s in styles.items()
    )
    return (
        _p_pr_fp(defaults.get("p_pr")),
        _r_pr_fp(defaults.get("r_pr")),
        style_items,
        _numbering_fp(getattr(doc, "numbering", None)),
        (
            settings.get("defaultTabStop"),
            settings.get("revisionView"),
            settings.get("showInsDel"),
            settings.get("showFormatting"),
        ),
        note_marks(doc).signature(),
    )


_UNSET = object()


def _clone_paragraph_layout(pl: ParagraphLayout, effective_space_before: float) -> ParagraphLayout:
    """Fast shallow copy of ``ParagraphLayout`` with updated ``effective_space_before``."""
    return ParagraphLayout(
        lines=pl.lines,
        width=pl.width,
        height=pl.height,
        space_before=pl.space_before,
        space_after=pl.space_after,
        effective_space_before=effective_space_before,
        effective_space_after=pl.effective_space_after,
        before_auto=pl.before_auto,
        after_auto=pl.after_auto,
        contextual=pl.contextual,
        style_id=pl.style_id,
    )


class _BlockLayoutCache:
    """Per-document cache for ``ParagraphLayout`` and ``TableLayout`` objects."""

    __slots__ = ("style_sig", "paras", "tables", "para_nums")

    def __init__(self, style_sig: Any) -> None:
        self.style_sig = style_sig
        # para.id -> (geom_key, para_fp, ParagraphLayout, resolved_p_pr)
        self.paras: dict[int, tuple[Any, Any, ParagraphLayout, ParagraphProperties]] = {}
        # table.id -> (geom_key, table_fp, TableLayout)
        self.tables: dict[int, tuple[Any, Any, TableLayout]] = {}
        # para.id -> (num.id, num.lvl) | None recorded on full pagination
        self.para_nums: dict[int, tuple[str, int] | None] = {}

    def resolve_cached_p_pr(
        self,
        p: Paragraph,
        *,
        trust_cached_content: bool = False,
    ) -> tuple[ParagraphProperties | None, Any]:
        """Return ``(cached_p_pr, precomputed_pfp)`` for an untouched body paragraph."""
        entry = self.paras.get(p.id)
        if entry is None or entry[0][3] is not None:
            return None, _UNSET
        if trust_cached_content:
            return entry[3], _UNSET
        pfp = _para_fp(p)
        if pfp is not None and entry[1] == pfp:
            return entry[3], pfp
        return None, pfp

    def get_paragraph(
        self,
        p: Paragraph,
        container_width: float,
        sect: SectionProperties,
        doc: Document,
        *,
        is_page_top: bool = False,
        float_boxes: list[FloatBox] | None = None,
        y_offset: float = 0.0,
        col_left: float = 0.0,
        table_context: dict[str, Any] | None = None,
        p_pr: Any = None,
        trust_cached_content: bool = False,
        readonly_layout: bool = False,
        _pfp: Any = _UNSET,
    ) -> ParagraphLayout:
        if float_boxes or (p_pr is not None and p_pr.frame_pr is not None):
            return layout_paragraph(
                p=p,
                container_width=container_width,
                section_props=sect,
                doc=doc,
                is_page_top=is_page_top,
                float_boxes=float_boxes,
                y_offset=y_offset,
                col_left=col_left,
                table_context=table_context,
                _p_pr=p_pr,
            )

        tbl_fp: Any = None
        if table_context is not None:
            tbl_fp = (
                _p_pr_fp(table_context.get("tbl_p_pr")),
                _r_pr_fp(table_context.get("tbl_r_pr")),
            )

        geom_key = (
            round(container_width, 2),
            sect.doc_grid.type,
            round(sect.doc_grid.line_pitch, 4),
            tbl_fp,
        )

        entry = self.paras.get(p.id)
        if trust_cached_content and entry is not None and entry[0] == geom_key:
            pl_cached = entry[2]
            eff = 0.0 if is_page_top else pl_cached.space_before
            if readonly_layout and pl_cached.effective_space_before == eff:
                return pl_cached
            return _clone_paragraph_layout(pl_cached, eff)

        pfp = _para_fp(p) if _pfp is _UNSET else _pfp
        if pfp is None:
            return layout_paragraph(
                p=p,
                container_width=container_width,
                section_props=sect,
                doc=doc,
                is_page_top=is_page_top,
                table_context=table_context,
                _p_pr=p_pr,
            )

        if entry is not None and entry[0] == geom_key and entry[1] == pfp:
            pl_cached = entry[2]
            eff = 0.0 if is_page_top else pl_cached.space_before
            if readonly_layout and pl_cached.effective_space_before == eff:
                return pl_cached
            return _clone_paragraph_layout(pl_cached, eff)

        resolved_p = (
            p_pr if p_pr is not None else resolve_p_props_readonly(doc, p, context=table_context)
        )
        num = resolved_p.num
        self.para_nums[p.id] = (str(num.id), num.lvl) if num is not None else None

        pl = layout_paragraph(
            p=p,
            container_width=container_width,
            section_props=sect,
            doc=doc,
            is_page_top=is_page_top,
            table_context=table_context,
            _p_pr=resolved_p,
        )
        self.paras[p.id] = (geom_key, pfp, pl, resolved_p)
        if readonly_layout:
            return pl
        return _clone_paragraph_layout(pl, pl.effective_space_before)

    def get_table(
        self,
        table: Table,
        container_width: float,
        doc: Document,
        *,
        trust_cached_content: bool = False,
    ) -> TableLayout:
        geom_key = (
            round(container_width, 2),
            doc.sect.doc_grid.type,
            round(doc.sect.doc_grid.line_pitch, 4),
        )
        entry = self.tables.get(table.id)
        if trust_cached_content and entry is not None and entry[0] == geom_key:
            return entry[2]

        tfp = _table_fp(table)
        if tfp is None:
            return layout_table(table, container_width=container_width, doc=doc)

        if entry is not None and entry[0] == geom_key and entry[1] == tfp:
            return entry[2]

        def _cell_para_layout(
            p: Paragraph,
            container_width: float,
            section_props: SectionProperties | None = None,
            doc: Document | None = None,
            table_context: dict[str, Any] | None = None,
            float_boxes: list[FloatBox] | None = None,
            y_offset: float = 0.0,
            col_left: float = 0.0,
        ) -> ParagraphLayout:
            return self.get_paragraph(
                p=p,
                container_width=container_width,
                sect=section_props or SectionProperties(),
                doc=doc or Document(),
                is_page_top=False,
                float_boxes=float_boxes,
                y_offset=y_offset,
                col_left=col_left,
                table_context=table_context,
                trust_cached_content=trust_cached_content,
            )

        tl = layout_table(
            table,
            container_width=container_width,
            doc=doc,
            para_layout_fn=_cell_para_layout,
        )
        self.tables[table.id] = (geom_key, tfp, tl)
        return tl


def _get_block_layout_cache(doc: Document) -> tuple[_BlockLayoutCache, bool]:
    """Return ``(cache, style_matched)`` for ``doc``, resetting if styles changed."""
    sig = _doc_style_sig(doc)
    existing: _BlockLayoutCache | None = getattr(doc, "_layout_cache", None)
    if existing is not None and existing.style_sig == sig:
        return existing, True
    cache = _BlockLayoutCache(sig)
    doc._layout_cache = cache  # type: ignore[attr-defined]
    return cache, False


# ---------------------------------------------------------------------------
# Header & Footer Classification & In-Place Refresh
# ---------------------------------------------------------------------------

_HF_TOTAL_DEP_TYPES = frozenset({"NUMPAGES", "SECTIONPAGES", "PAGEREF", "STYLEREF"})
_HF_RAW_TOTAL_TOKENS = frozenset({"NUMPAGES", "SECTIONPAGES"})
_HF_RAW_ANY_TOKENS = frozenset({"PAGE", "NUMPAGES", "SECTIONPAGES"})


def _classify_hf_story(story: Story | None) -> tuple[bool, bool, bool, bool]:
    """Return ``(has_any_dynamic, depends_on_total_or_sec_pages, has_styleref, counts_only)``.

    ``counts_only``: all it shows are page and section numbers and counts, so it looks the
    same wherever those are the same.
    """
    if not story or not story.blocks:
        return False, False, False, True

    from atboffice.modules.writer.models.field import (
        HF_LAYOUT_FIELD_TYPES,
        parse_field_instruction,
    )

    has_any = False
    dep_total = False
    has_styleref = False
    counts_only = True

    def _scan_blocks(blocks: list[Any]) -> None:
        nonlocal has_any, dep_total, has_styleref, counts_only
        for blk in blocks:
            if isinstance(blk, Paragraph):
                for run in blk.runs:
                    if isinstance(run, FieldBeginItem):
                        instr = run.instr or run.field_type or ""
                        ftype = parse_field_instruction(instr).type
                        if ftype in HF_LAYOUT_FIELD_TYPES:
                            has_any = True
                        if ftype in _HF_TOTAL_DEP_TYPES:
                            dep_total = True
                        if ftype == "STYLEREF":
                            has_styleref = True
                        if ftype in ("STYLEREF", "PAGEREF"):
                            counts_only = False
                    elif isinstance(run, TextItem):
                        if run.text in _HF_RAW_ANY_TOKENS:
                            has_any = True
                            if run.text in _HF_RAW_TOTAL_TOKENS:
                                dep_total = True
                    elif isinstance(run, ShapeItem):
                        if run.story and run.story.blocks:
                            _scan_blocks(run.story.blocks)
                        for ch in getattr(run, "children", ()) or ():
                            ch_item = getattr(ch, "item", None)
                            if ch_item is not None and getattr(ch_item, "story", None):
                                _scan_blocks(ch_item.story.blocks)
            elif isinstance(blk, Table):
                for row in blk.rows:
                    for cell in row.cells:
                        if cell.blocks:
                            _scan_blocks(cell.blocks)

    _scan_blocks(story.blocks)
    return has_any, dep_total, has_styleref, counts_only


def _hf_wrap_boxes(
    header: PageHeaderFooter | None, footer: PageHeaderFooter | None
) -> list[FloatBox]:
    """Header/footer floats that body text wraps around (#564)."""
    return [
        fb
        for hf in (header, footer)
        if hf is not None
        for fb in hf.float_boxes
        if fb.wrap_mode in (WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.THROUGH, WrapMode.TOP_BOTTOM)
    ]


def _refresh_headers_footers_in_place(
    doc: Document,
    res: PaginationResult,
    hf_flags: dict[int, tuple[bool, bool, bool, bool]],
) -> bool:
    """Re-layout only headers/footers that depend on final page/section counts.

    Returns True if any page's body top/bottom margin changed (requiring a body
    re-pagination pass), False if all body geometry remained identical.
    """
    body_geom_changed = False
    total_pgs = res.total_pages
    sec_pages_list = res.section_pages

    for pg in res.pages:
        sect = pg.section
        sec_idx = pg.section_index
        sec_pgs = sec_pages_list[sec_idx] if sec_idx < len(sec_pages_list) else 1

        hdr_changed = False
        ftr_changed = False

        if pg.header is not None and pg.header.story is not None:
            flags = hf_flags.get(id(pg.header.story))
            if flags is None:
                flags = _classify_hf_story(pg.header.story)
                hf_flags[id(pg.header.story)] = flags
            if flags[1]:
                pg.header = layout_hf_story(
                    doc,
                    pg.header.story,
                    sect,
                    pg.body_width,
                    "header",
                    sect.hdr,
                    page_number=pg.page_number,
                    total_pages=total_pgs,
                    page_number_format=pg.page_number_format,
                    section_index=sec_idx,
                    section_pages=sec_pgs,
                    page=pg,
                    pagination_result=res,
                    body_left=pg.body_left,
                )
                hdr_changed = True

        if pg.footer is not None and pg.footer.story is not None:
            flags = hf_flags.get(id(pg.footer.story))
            if flags is None:
                flags = _classify_hf_story(pg.footer.story)
                hf_flags[id(pg.footer.story)] = flags
            if flags[1]:
                ftr_y = max(0.0, sect.pg_h - sect.ftr)
                pg.footer = layout_hf_story(
                    doc,
                    pg.footer.story,
                    sect,
                    pg.body_width,
                    "footer",
                    ftr_y,
                    page_number=pg.page_number,
                    total_pages=total_pgs,
                    page_number_format=pg.page_number_format,
                    section_index=sec_idx,
                    section_pages=sec_pgs,
                    page=pg,
                    pagination_result=res,
                    body_left=pg.body_left,
                )
                ftr_changed = True

        if hdr_changed or ftr_changed:
            if not pg.is_blank:
                pg.hf_wrap_boxes = _hf_wrap_boxes(pg.header, pg.footer)
            hdr_h = pg.header.height if pg.header else 0.0
            ftr_h = pg.footer.height if pg.footer else 0.0
            top = sect.mt + (sect.gutter if doc.settings.get("gutterAtTop") else 0.0)
            bottom_gap = sect.mb
            if sect.mt >= 0 and hdr_h > 0 and (sect.hdr + hdr_h > top):
                top = sect.hdr + hdr_h
            if sect.mb >= 0 and ftr_h > 0 and (sect.ftr + ftr_h > bottom_gap):
                bottom_gap = sect.ftr + ftr_h
            top = max(1.0, abs(top))
            bottom_gap = max(1.0, abs(bottom_gap))
            if abs(top - pg.body_top) > 0.01 or abs(bottom_gap - pg.body_bottom_gap) > 0.01:
                body_geom_changed = True

    return body_geom_changed


# ---------------------------------------------------------------------------
# Flow & Pagination Context
# ---------------------------------------------------------------------------


def _first_page_numbering(sect_list: list[dict[str, Any]]) -> tuple[int, int]:
    """The number of the first page, and 1 when it is a left-hand page with an odd number.

    A first section that starts on an even page starts on page 2 unless it states a number
    of its own (#1110).
    """
    if not sect_list:
        return 1, 0
    sect = sect_list[0].get("sect")
    pg_num = getattr(sect, "pg_num", None)
    start = getattr(pg_num, "start", None) if pg_num is not None else None
    if not isinstance(start, int):
        start = None
    if sect is None or getattr(sect, "sect_type", None) != "evenPage":
        return 1 if start is None else start, 0
    if start is None:
        return 2, 0
    return start, start % 2


class _PaginationContext:
    """Stateful worker for document pagination."""

    def __init__(
        self,
        doc: Document,
        *,
        sect_list: list[dict[str, Any]] | None = None,
        block_cache: _BlockLayoutCache | None = None,
        hf_flags: dict[int, tuple[bool, bool, bool, bool]] | None = None,
        static_hf_cache: dict[tuple[Any, ...], tuple[list[PageFragment], float, list[FloatBox]]]
        | None = None,
        page_index_offset: int = 0,
        reuse_hf_from_pages: list[Page] | None = None,
        early_floats: EarlyFloats | None = None,
    ) -> None:
        self.doc = doc
        self.early_floats = early_floats
        self.sect_list = sect_list if sect_list is not None else _web_layout(doc, sections(doc))
        self.block_cache = block_cache
        self.hf_flags: dict[int, tuple[bool, bool, bool, bool]] = (
            hf_flags if hf_flags is not None else {}
        )
        self.static_hf_cache: dict[
            tuple[Any, ...], tuple[list[PageFragment], float, list[FloatBox]]
        ] = static_hf_cache if static_hf_cache is not None else {}
        self.page_index_offset = page_index_offset
        self.reuse_hf_from_pages = reuse_hf_from_pages
        self.pages: list[Page] = []
        self.page_start_states: list[_PageStartState] = []
        self.current_page: Page | None = None
        self.current_region: PageRegion | None = None
        self.current_col_idx: int = 0
        # ``side_offset`` is 1 while left-hand pages have odd numbers: Word lays the first
        # page of a first section that starts on an even page out as a left page (mirrored
        # margins, even header) without a blank page before it, even when the section
        # numbers it 1.
        self.page_number: int
        self.side_offset: int
        self.page_number, self.side_offset = _first_page_numbering(self.sect_list)
        # Each entry: (b_idx, block, fragment, column_frame)
        self.keep_chain: list[tuple[int, Paragraph, PageFragment, ColumnFrame]] = []

    def restart_numbering(self, start: int | None) -> None:
        """Number the next page ``start``, if a section states one: its side follows from it."""
        if start is not None:
            self.page_number = start
            self.side_offset = 0

    def current_column(self) -> ColumnFrame | None:
        if not self.current_region or not self.current_region.columns:
            return None
        if self.current_col_idx < len(self.current_region.columns):
            return self.current_region.columns[self.current_col_idx]
        return self.current_region.columns[-1]

    def settled_obstacles(self) -> list[FloatBox]:
        """The objects on the current page whose anchors were reached already."""
        if self.current_page is None:
            return []
        boxes = self.current_page.wrap_obstacles()
        early = self.early_floats
        if early is None:
            return boxes
        return [fb for fb in boxes if not early.holds(fb.owner) or id(fb.owner) in early.wanted]

    def add_cell_floats(self, boxes: list[FloatBox]) -> None:
        """Put the objects anchored in the cells of a table on the current page."""
        page = self.current_page
        if page is None:
            return
        for fb in boxes:
            if self.early_floats is not None:
                self.early_floats.wanted[id(fb.item)] = fb
            if not any(e.item is fb.item for e in page.float_boxes):
                page.float_boxes.append(fb)

    def get_current_region_bottom(self) -> float:
        """Return the bottom y position of the current page's content in body coordinates."""
        if not self.current_page or not self.current_page.regions:
            return 0.0
        reg = self.current_page.regions[-1]
        max_col_bottom = max((col.used_height for col in reg.columns), default=0.0)
        return reg.top + max_col_bottom

    def _layout_hf_cached(
        self,
        story: Story | None,
        sect: SectionProperties,
        body_w: float,
        kind: str,
        y: float,
        page_number: int,
        total_pages: int,
        page_number_format: str,
        section_index: int,
        section_pages: int,
        body_left: float,
    ) -> PageHeaderFooter:
        if not story or not story.blocks:
            return PageHeaderFooter(kind=kind, story=story, y=y, width=body_w, height=0.0)

        sid = id(story)
        flags = self.hf_flags.get(sid)
        if flags is None:
            flags = _classify_hf_story(story)
            self.hf_flags[sid] = flags

        if not flags[0] or flags[3]:
            # The passes of a layout meet the same page numbers again and again (#1017).
            numbers = (
                (page_number, total_pages, page_number_format, section_index, section_pages)
                if flags[0]
                else None
            )
            cache_key = (
                sid,
                numbers,
                kind,
                round(body_w, 2),
                round(body_left, 2),
                round(sect.pg_w, 2),
                round(sect.pg_h, 2),
                round(sect.ml, 2),
                round(sect.mr, 2),
                sect.rtl_gutter,
                round(sect.mt, 2),
                round(sect.mb, 2),
                round(sect.hdr, 2),
                round(sect.ftr, 2),
                sect.doc_grid.type,
                round(sect.doc_grid.line_pitch, 4),
            )
            cached = self.static_hf_cache.get(cache_key)
            if cached is None:
                hf = layout_hf_story(
                    self.doc,
                    story,
                    sect,
                    body_w,
                    kind,
                    y,
                    page_number=page_number,
                    total_pages=total_pages,
                    page_number_format=page_number_format,
                    section_index=section_index,
                    section_pages=section_pages,
                    body_left=body_left,
                )
                self.static_hf_cache[cache_key] = (hf.fragments, hf.height, hf.float_boxes)
                return hf
            frags, cur_y, cached_floats = cached
            actual_y = y
            if kind == "footer":
                actual_y = max(0.0, sect.pg_h - sect.ftr - cur_y)
            elif kind == "header":
                actual_y = sect.hdr
            return PageHeaderFooter(
                kind=kind,
                story=story,
                y=actual_y,
                width=body_w,
                height=cur_y,
                fragments=frags,
                float_boxes=cached_floats,
            )

        return layout_hf_story(
            self.doc,
            story,
            sect,
            body_w,
            kind,
            y,
            page_number=page_number,
            total_pages=total_pages,
            page_number_format=page_number_format,
            section_index=section_index,
            section_pages=section_pages,
            body_left=body_left,
        )

    def start_page(
        self,
        sect_idx: int,
        sect: SectionProperties,
        first_of_section: bool,
        is_blank: bool = False,
    ) -> Page:
        pg_idx = self.page_index_offset + len(self.pages)
        even_odd = bool(
            self.doc.settings.get("evenAndOddHeaders", False)
            or self.doc.settings.get("evenOdd", False)
        )
        mirror = bool(
            self.doc.settings.get("mirror", False) or self.doc.settings.get("mirrorMargins", False)
        ) and ((self.page_number + self.side_offset) % 2 == 0)
        ml = sect.mr if mirror else sect.ml
        mr = sect.ml if mirror else sect.mr
        gutter_top = bool(self.doc.settings.get("gutterAtTop", False))
        side_gutter = 0.0 if gutter_top else sect.gutter
        if mirror != sect.rtl_gutter:
            mr += side_gutter
        else:
            ml += side_gutter

        body_w = max(10.0, sect.pg_w - ml - mr)
        pg_fmt = (
            getattr(sect.pg_num, "fmt", "decimal") if getattr(sect, "pg_num", None) else "decimal"
        )

        reused_prev: Page | None = None
        if self.reuse_hf_from_pages is not None and 0 <= pg_idx < len(self.reuse_hf_from_pages):
            cand = self.reuse_hf_from_pages[pg_idx]
            if (
                cand.section_index == sect_idx
                and cand.page_number == self.page_number
                and abs(cand.body_width - body_w) < 0.01
            ):
                reused_prev = cand

        if reused_prev is not None:
            hdr_out = reused_prev.header
            ftr_out = reused_prev.footer
            top = reused_prev.body_top
            bottom_gap = reused_prev.body_bottom_gap
            body_h = reused_prev.body_height
        else:
            page_type = resolve_page_type(
                sect, first_of_section, self.page_number + self.side_offset, even_odd
            )
            hdr_story = get_hf_story(self.sect_list, sect_idx, "hdr", page_type, self.doc.hf)
            ftr_story = get_hf_story(self.sect_list, sect_idx, "ftr", page_type, self.doc.hf)

            total_pgs = (
                self.doc._last_pagination.total_pages
                if hasattr(self.doc, "_last_pagination") and self.doc._last_pagination
                else max(1, pg_idx + 1)
            )
            sec_pages = (
                self.doc._last_pagination.section_pages[sect_idx]
                if hasattr(self.doc, "_last_pagination")
                and self.doc._last_pagination
                and sect_idx < len(self.doc._last_pagination.section_pages)
                else 1
            )

            hdr_layout = self._layout_hf_cached(
                hdr_story,
                sect,
                body_w,
                "header",
                sect.hdr,
                page_number=self.page_number,
                total_pages=total_pgs,
                page_number_format=pg_fmt,
                section_index=sect_idx,
                section_pages=sec_pages,
                body_left=ml,
            )
            ftr_y = max(0.0, sect.pg_h - sect.ftr)
            ftr_layout = self._layout_hf_cached(
                ftr_story,
                sect,
                body_w,
                "footer",
                ftr_y,
                page_number=self.page_number,
                total_pages=total_pgs,
                page_number_format=pg_fmt,
                section_index=sect_idx,
                section_pages=sec_pages,
                body_left=ml,
            )

            top = sect.mt + (sect.gutter if gutter_top else 0.0)
            bottom_gap = sect.mb
            if sect.mt >= 0 and hdr_layout.height > 0 and (sect.hdr + hdr_layout.height > top):
                top = sect.hdr + hdr_layout.height
            if (
                sect.mb >= 0
                and ftr_layout.height > 0
                and (sect.ftr + ftr_layout.height > bottom_gap)
            ):
                bottom_gap = sect.ftr + ftr_layout.height

            top = max(1.0, abs(top))
            bottom_gap = max(1.0, abs(bottom_gap))
            body_h = max(10.0, sect.pg_h - top - bottom_gap)
            hdr_out = hdr_layout if hdr_story else None
            ftr_out = ftr_layout if ftr_story else None

        page = Page(
            index=pg_idx,
            page_number=self.page_number,
            page_number_format=pg_fmt,
            section_index=sect_idx,
            section=sect,
            width=sect.pg_w,
            height=sect.pg_h,
            body_left=ml,
            body_right=mr,
            body_top=top,
            body_bottom_gap=bottom_gap,
            body_width=body_w,
            body_height=body_h,
            header=hdr_out,
            footer=ftr_out,
            regions=[],
            is_blank=is_blank,
        )
        if not is_blank:
            page.hf_wrap_boxes = _hf_wrap_boxes(hdr_out, ftr_out)
            if self.early_floats is not None:
                page.float_boxes = self.early_floats.on_page(pg_idx)
                page.table_wrap_boxes = self.early_floats.tables_on_page(pg_idx)
        self.pages.append(page)
        self.page_start_states.append(
            _PageStartState(
                section_index=sect_idx,
                block_idx=-1,
                first_of_section=first_of_section,
                is_clean_block_boundary=False,
                side_offset=self.side_offset,
            )
        )
        self.current_page = page
        self.page_number += 1

        self.start_region(sect_idx, sect, top=0.0, height=body_h)
        return page

    def mark_page_first_block(self, b_idx: int, is_clean: bool) -> None:
        """Record starting block boundary on the current page on its first fragment."""
        if not self.page_start_states or self.current_page is None:
            return
        st = self.page_start_states[-1]
        if st.block_idx != -1:
            return
        st.block_idx = b_idx
        pg = self.current_page
        st.is_clean_block_boundary = (
            is_clean
            and not pg.is_blank
            and len(pg.regions) == 1
            and len(pg.regions[0].columns) == 1
            and not pg.float_boxes
            and not pg.hf_wrap_boxes
            and not pg.table_wrap_boxes
            and pg.footnote_area is None
        )

    def invalidate_current_page_boundary(self) -> None:
        if self.page_start_states:
            self.page_start_states[-1].is_clean_block_boundary = False

    def start_region(
        self,
        sect_idx: int,
        sect: SectionProperties,
        top: float,
        height: float,
    ) -> PageRegion:
        body_w = self.current_page.body_width if self.current_page else sect.pg_w
        num_cols = max(1, sect.cols.num)
        col_space = max(0.0, sect.cols.space)
        total_space = (num_cols - 1) * col_space
        equal_w = max(10.0, (body_w - total_space) / num_cols)

        columns: list[ColumnFrame] = []
        cur_x = 0.0
        for c in range(num_cols):
            col_w, gap = equal_w, col_space
            if not sect.cols.equal_width:
                if c < len(sect.cols.widths) and sect.cols.widths[c] > 0.0:
                    col_w = sect.cols.widths[c]
                if c < len(sect.cols.spaces):
                    gap = max(0.0, sect.cols.spaces[c])
            columns.append(
                ColumnFrame(
                    index=c,
                    left=cur_x,
                    top=top,
                    width=col_w,
                    height=height,
                    used_height=0.0,
                    fragments=[],
                )
            )
            cur_x += col_w + gap

        region = PageRegion(
            section_index=sect_idx,
            section=sect,
            top=top,
            height=height,
            columns=columns,
            col_sep=bool(sect.cols.sep) and len(columns) > 1,
        )
        if self.current_page:
            self.current_page.regions.append(region)
            if len(self.current_page.regions) > 1 or num_cols > 1:
                self.invalidate_current_page_boundary()
        self.current_region = region
        self.current_col_idx = 0
        return region

    def advance_column_or_page(
        self,
        sect_idx: int,
        sect: SectionProperties,
    ) -> None:
        if self.current_region and self.current_col_idx + 1 < len(self.current_region.columns):
            self.current_col_idx += 1
        else:
            self.start_page(sect_idx, sect, first_of_section=False)


def _split_paragraph_by_hard_breaks(p: Paragraph) -> list[tuple[Paragraph, str | None]]:
    """Split paragraph into sub-paragraphs along hard BreakItems ('page' or 'column')."""
    has_hard = False
    for it in p.runs:
        if isinstance(it, BreakItem) and it.break_type in ("page", "column"):
            has_hard = True
            break
    if not has_hard:
        return [(p, None)]

    checked = bool(getattr(p, "_lists_checked", False))
    sub_paras: list[tuple[Paragraph, str | None]] = []
    cur_runs = []
    for it in p.runs:
        if isinstance(it, BreakItem) and it.break_type in ("page", "column"):
            is_tail = bool(sub_paras)
            sub_p = Paragraph(
                id=p.id,
                runs=list(cur_runs),
                p_pr=p.p_pr,
                r_pr=p.r_pr,
                sect=p.sect,
                label="" if is_tail else p.label,
            )
            if is_tail or checked:
                sub_p._lists_checked = True
            sub_p._is_tail = is_tail
            sub_paras.append((sub_p, it.break_type))
            cur_runs = []
        else:
            cur_runs.append(it)

    # Only append trailing segment if it has runs or if no break occurred
    if cur_runs or not sub_paras:
        is_tail = bool(sub_paras)
        sub_p = Paragraph(
            id=p.id,
            runs=list(cur_runs),
            p_pr=p.p_pr,
            r_pr=p.r_pr,
            sect=p.sect,
            label="" if is_tail else p.label,
        )
        if is_tail or checked:
            sub_p._lists_checked = True
        sub_p._is_tail = is_tail
        sub_paras.append((sub_p, None))
    return sub_paras


def _grid_slack(ln: LayoutLine) -> float:
    """Bottom-margin slack for a line snapped to an East Asian document grid."""
    text_bottom = (ln.baseline - ln.top) + ln.descent
    slack = ln.height - text_bottom
    return slack if slack > 0.0 else 0.0


def _make_line_slack_fn(
    p_pr: ParagraphProperties,
    sect: SectionProperties,
) -> Callable[[LayoutLine], float] | None:
    """Return Word's bottom-margin slack for the last line on a column/page.

    Matches Word / .vibeoffice layout.js:
    - Exact / atLeast line spacing: no bottom-margin slack.
    - Active docGrid (when ``snapToGrid`` is not False): only the space below the
      centered text (``height - (baseline_offset + descent)``) may extend into the margin.
    - Multiple line spacing (``line_rule == "auto"``, ``line > 1.0``): the extra leading
      ``height * (1 - 1 / mult)`` may extend into the margin, capped so inline graphics
      never dip into the bottom margin.
    """
    sp = p_pr.sp
    line_rule = getattr(sp, "line_rule", "auto") or "auto"
    if line_rule in ("exact", "atLeast"):
        return None
    on_grid = (
        p_pr.snap_to_grid is not False
        and sect.doc_grid.type in ("lines", "linesAndChars", "snapToChars")
        and sect.doc_grid.line_pitch > 0
    )
    if on_grid:
        return _grid_slack

    mult = float(getattr(sp, "line", 1.0) or 1.0)
    if mult > 1.0:
        slack_ratio = 1.0 - 1.0 / mult

        def _mult_slack(ln: LayoutLine) -> float:
            slack = ln.height * slack_ratio
            if any(po.type is PortionType.GRAPHIC for po in ln.portions):
                obj_slack = max(0.0, ln.height - (ln.baseline - ln.top))
                slack = min(slack, obj_slack)
            return max(0.0, slack)

        return _mult_slack
    return None


def _apply_widow_orphan_rules(
    lines: list[LayoutLine],
    space_left: float,
    widow_control: bool,
    column_has_fragments: bool,
    line_slack_fn: Callable[[LayoutLine], float] | None = None,
    first_top: float = 0.0,
) -> int:
    """Calculate line cutoff k respecting widow/orphan rules and bottom-margin slack.

    ``first_top`` is the ``top`` that lands at the start of the space left.
    """
    nl = len(lines)
    limit = space_left + 0.5
    k = 0
    while k < nl:
        ln = lines[k]
        if line_slack_fn is None:
            slack = 0.0
        elif line_slack_fn is _grid_slack:
            slack = max(0.0, ln.height - ((ln.baseline - ln.top) + ln.descent))
        else:
            slack = line_slack_fn(ln)
        # Lines pushed down by an object end lower than their heights add up to, and
        # lines side by side higher.
        if ln.top - first_top + ln.height - slack > limit:
            break
        k += 1

    if widow_control and nl > 1:
        if k == 1 and column_has_fragments:
            k = 0
        if nl - k == 1 and k >= 2:
            k -= 1
        if k == 1 and nl > 2 and column_has_fragments:
            k = 0

    return k


def _update_dynamic_fields(
    doc: Document,
    pages: list[Page],
    section_pages: list[int],
) -> bool:
    """Evaluate and update text values of dynamic fields across all pages."""
    from atboffice.modules.writer.models.field import LAYOUT_FIELD_TYPES, update_fields

    p_res = PaginationResult(
        pages=pages,
        total_pages=len(pages),
        section_pages=section_pages,
    )
    return update_fields(doc, p_res, types=LAYOUT_FIELD_TYPES)


def _is_floating_table_fragment(frag: PageFragment) -> bool:
    return frag.table_layout is not None and frag.table_layout.table.tbl_pr.tblp is not None


def _blocked_bands(page: Page | None, region: PageRegion) -> list[list[tuple[float, float]]] | None:
    """Per column, the (top, bottom) ranges its floating tables take, from the region's top.

    None when a table covers only part of a column: the lines beside it were measured for
    that place, so they cannot be moved without a new line break.
    """
    bands: list[list[tuple[float, float]]] = [[] for _ in region.columns]
    for fb in page.table_wrap_boxes if page is not None else ():
        for i, col in enumerate(region.columns):
            left = page.body_left + col.left  # type: ignore[union-attr]
            right = left + col.width
            top = fb.y - fb.dist.top - (page.body_top + col.top)  # type: ignore[union-attr]
            bottom = top + fb.dist.top + fb.h + fb.dist.bottom
            if bottom <= 0.0 or top >= col.height:
                continue
            obs_l, obs_r = fb.x - fb.dist.left, fb.x + fb.w + fb.dist.right
            if obs_r <= left or obs_l >= right:
                continue
            if obs_l - left >= _MIN_TEXT_SPAN_PT or right - obs_r >= _MIN_TEXT_SPAN_PT:
                return None
            bands[i].append((top, bottom))
    for col_bands in bands:
        col_bands.sort()
    return bands


def _balance_multicolumn_region(region: PageRegion | None, page: Page | None = None) -> None:
    """Balance line fragments across columns in a multi-column region before section breaks.

    Floating tables keep their place; lines that would run into one continue below it (#836).
    """
    if region is None or len(region.columns) < 2:
        return
    if any(abs(col.width - region.columns[0].width) > 0.01 for col in region.columns):
        # This balancer moves measured lines; unequal columns require a complete
        # content reflow. Keep the valid natural fill instead of overflowing them.
        return
    all_items: list[tuple[Paragraph, LayoutLine]] = []
    for col in region.columns:
        for frag in col.fragments:
            if frag.paragraph is not None and frag.lines:
                for line in frag.lines:
                    all_items.append((frag.paragraph, line))
            elif frag.table_layout is not None and not _is_floating_table_fragment(frag):
                return

    if not all_items:
        return

    n_cols = len(region.columns)
    total_h = sum(line.height for _, line in all_items)
    if total_h <= 0.0:
        return
    bands = _blocked_bands(page, region)
    if bands is None:
        return

    target_h = total_h / float(n_cols)

    tables = [[f for f in c.fragments if _is_floating_table_fragment(f)] for c in region.columns]
    for col in region.columns:
        col.fragments = []
        col.used_height = 0.0

    col_idx = 0
    text_h = 0.0  # height of the lines placed in the column, without gaps at tables
    cur_p: Paragraph | None = None
    cur_p_lines: list[LayoutLine] = []
    cur_frag_top = 0.0

    def flush_frag() -> None:
        nonlocal cur_p_lines, cur_frag_top
        col = region.columns[col_idx]
        if cur_p is not None and cur_p_lines:
            col.fragments.append(
                PageFragment(
                    paragraph=cur_p,
                    line_start_idx=0,
                    line_end_idx=len(cur_p_lines),
                    lines=list(cur_p_lines),
                    top=cur_frag_top,
                    height=col.used_height - cur_frag_top,
                )
            )
            cur_p_lines = []
        cur_frag_top = col.used_height

    for p, line in all_items:
        if col_idx + 1 < n_cols and text_h > 0.0 and text_h + line.height > target_h:
            flush_frag()
            col_idx += 1
            text_h = 0.0
            cur_p = None
            cur_frag_top = 0.0

        if p is not cur_p:
            flush_frag()
            cur_p = p

        col = region.columns[col_idx]
        top = col.used_height
        for band_top, band_bottom in bands[col_idx]:
            if top < band_bottom and top + line.height > band_top:
                top = band_bottom
        if not cur_p_lines:
            cur_frag_top = top
        l_copy = copy.copy(line)
        local_baseline = line.baseline - line.top
        l_copy.top = top - cur_frag_top
        l_copy.bottom = l_copy.top + l_copy.height
        l_copy.baseline = l_copy.top + local_baseline
        cur_p_lines.append(l_copy)
        col.used_height = top + line.height
        text_h += line.height

    flush_frag()
    for col, floating in zip(region.columns, tables, strict=True):
        col.fragments.extend(floating)


def _reset_page_start_state_for_col(ctx: _PaginationContext, kcol: ColumnFrame) -> None:
    """If a keep_chain rollback empties a page's sole column, reset its recorded start block."""
    if kcol.fragments:
        return
    for idx in range(len(ctx.pages) - 1, -1, -1):
        pg = ctx.pages[idx]
        if pg.regions and any(kcol is c for reg in pg.regions for c in reg.columns):
            if idx < len(ctx.page_start_states):
                ctx.page_start_states[idx].block_idx = -1
                ctx.page_start_states[idx].is_clean_block_boundary = False
            break


def _compat_version(doc: Document) -> int:
    """Return Word compatibilityMode integer (e.g. 14, 15) from doc.settings, or 0."""
    val = getattr(doc, "settings", {}).get("compat")
    if isinstance(val, bool) or val is None:
        return 0
    try:
        return int(val)
    except (TypeError, ValueError):
        return 0


def _space_kept_at_page_top(doc: Document, p: Paragraph, prev: Any) -> float:
    """Space before ``p`` that Word leaves above it on a page ``p`` itself starts.

    ``prev`` is the block that ends the page before, ``None`` at the start of the document.
    Word measures the space from the end of the previous paragraph, so that paragraph's
    space after is taken off it: 36pt before following 20pt after leaves 16pt. Automatic
    spacing (``w:beforeAutospacing``) is never drawn at the top of a page.
    """
    p_pr = resolve_p_props_readonly(doc, p)
    if p_pr.sp.before_auto:
        return 0.0
    before = resolved_paragraph_spacing(p_pr.sp)[0]
    if before <= 0.0 or not isinstance(prev, Paragraph):
        return max(0.0, before)
    prev_pr = resolve_p_props_readonly(doc, prev)
    after = resolved_paragraph_spacing(prev_pr.sp)[1]
    if (prev_pr.style or "Normal") == (p_pr.style or "Normal"):
        if p_pr.contextual:
            return 0.0
        if prev_pr.contextual:
            after = 0.0
    return max(0.0, before - after)


def _section_top_space(ctx: _PaginationContext, si: int, blocks: list[Any]) -> float:
    """Space kept above the first paragraph of section ``si``, about to start on its page.

    Word keeps it at the start of the document and after a next-page section break. Other
    section starts keep none here: what Word does there has not been measured.
    """
    col = ctx.current_column()
    if col is None or col.fragments or col.used_height > 0.0 or col.top > 0.0:
        return 0.0
    if not blocks or not isinstance(blocks[0], Paragraph):
        return 0.0
    if si == 0:
        return _space_kept_at_page_top(ctx.doc, blocks[0], None)
    info = ctx.sect_list[si]
    sect = info["sect"]
    s_type = getattr(sect, "sect_type", None) or getattr(sect, "type", "nextPage") or "nextPage"
    if s_type != "nextPage" or not ctx.page_start_states[-1].first_of_section:
        return 0.0
    return _space_kept_at_page_top(ctx.doc, blocks[0], ctx.doc.main.blocks[info["from"] - 1])


def _next_section_starts_page(ctx: _PaginationContext, si: int) -> bool:
    """Return True when section ``si + 1`` exists and starts on a new physical page."""
    if si + 1 >= len(ctx.sect_list):
        return False
    cur_sect = ctx.sect_list[si]["sect"]
    nxt_sect = ctx.sect_list[si + 1]["sect"]
    nxt_type = (
        getattr(nxt_sect, "sect_type", None) or getattr(nxt_sect, "type", "nextPage") or "nextPage"
    )
    same_geom = (
        abs(nxt_sect.pg_w - cur_sect.pg_w) < 1.0 and abs(nxt_sect.pg_h - cur_sect.pg_h) < 1.0
    )
    num_cols = len(ctx.current_region.columns) if ctx.current_region else 1
    return not (
        (nxt_type == "continuous" or (nxt_type == "nextColumn" and num_cols > 1)) and same_geom
    )


def _is_trailing_break_segment(segments: list[tuple[Paragraph, str | None]], seg_idx: int) -> bool:
    """Return True if ``seg_idx`` is the last non-empty break segment of a paragraph."""
    for rem_p, rem_brk in segments[seg_idx + 1 :]:
        if rem_brk is not None or plen(rem_p) > 0:
            return False
    return True


def _table_has_first_cell_page_break_before(doc: Document, table: Table) -> bool:
    """Return True if the first paragraph of the table's first cell sets pageBreakBefore."""
    if not table.rows or not table.rows[0].cells:
        return False
    first_blocks = table.rows[0].cells[0].blocks
    if not first_blocks or not isinstance(first_blocks[0], Paragraph):
        return False
    style_props = resolve_table_style_props(doc, table)
    tbl_ctx = {"tbl_p_pr": style_props["p_pr"], "tbl_r_pr": style_props["r_pr"]}
    p0_pr = resolve_p_props_readonly(doc, first_blocks[0], context=tbl_ctx)
    return bool(p0_pr.page_break_before)


def _rollback_keep_chain_if_safe(
    ctx: _PaginationContext, si: int, sect: SectionProperties
) -> int | None:
    """Roll back ``ctx.keep_chain`` onto a fresh column/page if it will not empty a column.

    Returns the restarted block index if rolled back, or ``None`` if no rollback occurred.
    """
    if not ctx.keep_chain:
        return None
    first_b_idx, _, first_frag, first_col = ctx.keep_chain[0]
    if not first_col.fragments or first_col.fragments[0] is first_frag:
        # Rolling back would empty the column/page; keep the chain on the current page.
        ctx.keep_chain.clear()
        return None
    for _, kblock, kfrag, kcol in reversed(ctx.keep_chain):
        if ctx.current_page is not None:  # they are placed again with their paragraph
            _remove_floats(ctx.current_page, getattr(kblock, "runs", []))
        if kfrag in kcol.fragments:
            kcol.fragments.remove(kfrag)
            kcol.used_height = max(0.0, kcol.used_height - (kfrag.height + kfrag.space_before))
            _reset_page_start_state_for_col(ctx, kcol)
    ctx.keep_chain.clear()
    ctx.advance_column_or_page(si, sect)
    return first_b_idx


def _flow_section_blocks(
    ctx: _PaginationContext,
    si: int,
    sect: SectionProperties,
    blocks: list[Any],
    *,
    start_b_idx: int = 0,
    sync_fn: Any = None,
    trust_untouched_cache: bool = False,
) -> tuple[bool, int | None]:
    """Flow blocks for a single section starting at ``start_b_idx``.

    When ``sync_fn`` is provided (incremental pagination mode), ``sync_fn(b_idx)`` is called
    whenever a fresh empty page starts cleanly at block boundary ``b_idx`` with no active
    ``keep_chain``. It returns:
      - ``None`` to keep flowing,
      - a non-negative ``sync_pg_idx`` to stop immediately and splice,
      - ``-1`` to abort incremental flow and fall back to full pagination.

    Returns ``(aborted, synced_pg_idx)``.
    """
    doc = ctx.doc
    block_cache = ctx.block_cache
    b_idx = start_b_idx
    guard = 0
    num_blocks = len(blocks)
    # The block that keeps space before at a column top, that column, and how much. At any
    # other column top (text flowed on, a manual break) Word drops it.
    top_space_idx = 0
    top_space_col = ctx.current_column()
    top_space = _section_top_space(ctx, si, blocks) if start_b_idx == 0 else 0.0

    def _check_sync(next_b_idx: int) -> tuple[bool, int | None]:
        if sync_fn is None or ctx.keep_chain:
            return False, None
        col_now = ctx.current_column()
        if col_now is not None and col_now.fragments:
            return False, None
        if len(ctx.pages) <= 1:
            return False, None
        res = sync_fn(next_b_idx)
        if res is None:
            return False, None
        if res < 0:
            return True, None
        return False, res

    while b_idx < num_blocks:
        guard += 1
        if guard > 20000:
            break

        aborted, synced = _check_sync(b_idx)
        if aborted:
            return True, None
        if synced is not None:
            return False, synced

        block = blocks[b_idx]
        if isinstance(block, Table):
            col = ctx.current_column()
            if col and col.fragments and _table_has_first_cell_page_break_before(doc, block):
                ctx.keep_chain.clear()
                ctx.advance_column_or_page(si, sect)
                aborted, synced = _check_sync(b_idx)
                if aborted:
                    return True, None
                if synced is not None:
                    return False, synced
                col = ctx.current_column()

            col_w = col.width if col else ctx.current_page.body_width
            if block.tbl_pr.tblp is not None and block.tbl_pr.w_type != "pct":
                # A floating table is not held to the column: it may span several (#836).
                col_w = max(col_w, _floating_table_width(block), ctx.current_page.body_width)
            if block_cache is not None:
                t_layout = block_cache.get_table(
                    block,
                    container_width=col_w,
                    doc=doc,
                    trust_cached_content=trust_untouched_cache,
                )
            else:
                t_layout = layout_table(block, container_width=col_w, doc=doc)

            if col is not None and block.tbl_pr.tblp is not None:
                if sync_fn is not None:
                    return True, None
                if _place_floating_table(ctx, col, t_layout, b_idx, sect):
                    ctx.keep_chain.clear()
                    b_idx += 1
                    continue
                if col_w != col.width:  # too tall to float: it flows within the column
                    t_layout = layout_table(block, container_width=col.width, doc=doc)
            elif col is not None:
                _clear_floating_tables(ctx.current_page, col)

            start_row: int | None = 0
            row_cell_state: dict[int, tuple[int, int]] | None = None
            is_first_slice = True
            rolled_back = False
            while start_row is not None and start_row < len(t_layout.rows):
                col = ctx.current_column()
                is_col_empty = not bool(col.fragments)
                space_left = col.height - col.used_height
                gap = 0.0
                if is_first_slice and not is_col_empty and col.used_height > 0.0:
                    # The paragraph above keeps its space after
                    prev_frag = col.fragments[-1]
                    if prev_frag.table_layout is None and prev_frag.space_after > 0.0:
                        gap = prev_frag.space_after

                avail_for_table = max(0.0, space_left - gap)
                sliced_tbl, next_row = split_table_for_page(
                    t_layout,
                    start_row=start_row,
                    avail_height=avail_for_table,
                    is_first_page=is_first_slice,
                    is_page_empty=is_col_empty,
                    start_cell_state=row_cell_state,
                    allow_row_split=True,
                )
                if sliced_tbl is None or not sliced_tbl.rows:
                    if not is_col_empty:
                        if start_row == 0 and is_first_slice and ctx.keep_chain:
                            restarted = _rollback_keep_chain_if_safe(ctx, si, sect)
                            if restarted is not None:
                                b_idx = restarted
                                rolled_back = True
                                break
                        ctx.keep_chain.clear()
                        ctx.advance_column_or_page(si, sect)
                        if start_row == 0 and is_first_slice:
                            aborted, synced = _check_sync(b_idx)
                            if aborted:
                                return True, None
                            if synced is not None:
                                return False, synced
                        continue
                    break

                if gap > 0.0 and gap < space_left:
                    col.used_height += gap

                if is_col_empty:
                    ctx.mark_page_first_block(
                        b_idx,
                        is_clean=(start_row == 0 and row_cell_state is None and is_first_slice),
                    )

                page_now = ctx.current_page
                cell_floats = table_float_boxes(
                    sliced_tbl,
                    page_now.body_left + col.left + sliced_tbl.x,
                    page_now.body_top + col.top + col.used_height,
                    sect,
                    _body_margins(ctx.current_page, sect),
                    odd_page=page_now.page_number % 2 == 1,
                )
                if cell_floats and sync_fn is not None:
                    return True, None
                frag = PageFragment(
                    paragraph=None,
                    top=col.used_height,
                    height=sliced_tbl.height,
                    table_layout=sliced_tbl,
                )
                col.fragments.append(frag)
                col.used_height += sliced_tbl.height
                # Floats anchored in cells are laid out and painted with the page (#564).
                ctx.add_cell_floats(cell_floats)
                if cell_floats:
                    ctx.invalidate_current_page_boundary()
                ctx.keep_chain.clear()

                start_row = next_row
                row_cell_state = sliced_tbl.continuation_cell_state
                is_first_slice = False
                if start_row is not None:
                    ctx.advance_column_or_page(si, sect)

            if rolled_back:
                continue
            b_idx += 1
            continue

        if not isinstance(block, Paragraph):
            b_idx += 1
            continue

        block_runs = block.runs
        all_plain_text = (len(block_runs) == 1 and type(block_runs[0]) is TextItem) or all(
            type(r) is TextItem for r in block_runs
        )
        segments: Any = (
            ((block, None),) if all_plain_text else _split_paragraph_by_hard_breaks(block)
        )
        restarted_b_idx = False
        is_empty_sect_para = bool(block.sect is not None and plen(block) == 0)

        for seg_idx, (p_seg, hard_break) in enumerate(segments):
            pre_pfp: Any = _UNSET
            if block_cache is not None and p_seg is block:
                cached_p_pr, pre_pfp = block_cache.resolve_cached_p_pr(
                    block, trust_cached_content=trust_untouched_cache
                )
                if cached_p_pr is not None:
                    p_pr = cached_p_pr
                else:
                    p_pr = resolve_p_props_readonly(doc, p_seg)
                    num = p_pr.num
                    block_cache.para_nums[block.id] = (
                        (str(num.id), num.lvl) if num is not None else None
                    )
            else:
                p_pr = resolve_p_props_readonly(doc, p_seg)

            col = ctx.current_column()
            own_page_top = False
            # Word ignores pageBreakBefore on an empty paragraph that only carries a section break.
            if p_pr.page_break_before and col and col.fragments and not is_empty_sect_para:
                ctx.keep_chain.clear()
                ctx.advance_column_or_page(si, sect)
                if seg_idx == 0:
                    aborted, synced = _check_sync(b_idx)
                    if aborted:
                        return True, None
                    if synced is not None:
                        return False, synced
                col = ctx.current_column()
                # Up to Word 2010 the paragraph keeps its space; from mode 15 it does not.
                if seg_idx == 0 and col and col.index == 0 and _compat_version(doc) < 15:
                    top_space_idx, top_space_col = b_idx, col
                    top_space = _space_kept_at_page_top(
                        doc, block, blocks[b_idx - 1] if b_idx else None
                    )
                    own_page_top = resolved_paragraph_spacing(p_pr.sp)[0] > 0.0

            col_w = col.width if col else ctx.current_page.body_width
            is_top = (col.used_height == 0.0) if col else True

            # Floating paragraph frame (framePr)
            if p_pr.frame_pr is not None:
                if sync_fn is not None:
                    return True, None
                cl = col.left if col else 0.0
                cw = col.width if col else ctx.current_page.body_width
                para_top_y = (col.used_height if col else 0.0) + sect.mt
                own_w = p_pr.frame_pr.get("w") or p_pr.frame_pr.get("w:w")
                content_w = None
                if is_drop_cap(p_pr.frame_pr) and not own_w:
                    content_w = _text_width(p_seg, p_pr, cw, sect, doc)
                fb = resolve_frame_box(
                    p=p_seg,
                    fp=p_pr.frame_pr,
                    page_dims=(sect.pg_w, sect.pg_h),
                    margin_dims=_body_margins(ctx.current_page, sect),
                    col_dims=(cl, cw),
                    para_top=para_top_y,
                    content_w=content_w,
                    rtl=bool(p_pr.bidi),
                )
                p_layout = layout_paragraph(
                    p=p_seg,
                    container_width=fb.w,
                    section_props=sect,
                    doc=doc,
                    is_page_top=True,
                    _p_pr=p_pr,
                )
                fb.lines = p_layout.lines
                fb.h = max(fb.h, p_layout.height)
                if is_drop_cap(p_pr.frame_pr) and p_pr.sp.line_rule == "exact":
                    _fit_drop_cap_lines(fb.lines)
                    fb.clip_lines = True
                ctx.current_page.float_boxes.append(fb)
                ctx.invalidate_current_page_boundary()
                if (
                    fb.wrap_mode == WrapMode.TOP_BOTTOM
                    and p_pr.frame_pr.get("vAnchor") == "text"
                    and col
                ):
                    col.used_height += fb.h + fb.dist.bottom
                continue

            def _kept_top_space(c: ColumnFrame) -> float:
                """Space before kept at the top of the empty column ``c``."""
                if b_idx != top_space_idx or seg_idx > 0:
                    return 0.0
                return top_space if c is top_space_col and not c.fragments else 0.0

            # Page y of this paragraph's first line: body top + column top + space before
            # (#515). Floats positioned relative to the paragraph and the wrap test of its
            # lines both use it.
            def _para_origin_y(c: ColumnFrame | None) -> float:
                if c is None:
                    return ctx.current_page.body_top
                before = _kept_top_space(c)
                if c.used_height > 0.0:
                    before = resolved_paragraph_spacing(p_pr.sp)[0]
                    above = c.fragments[-1] if c.fragments else None
                    if above is not None and above.table_layout is None:
                        # The larger space separates them, as when the lines are placed.
                        if above.p_layout is None:
                            before = max(before, above.space_after)
                        else:
                            this = ParagraphLayout(
                                space_before=before,
                                before_auto=bool(p_pr.sp.before_auto),
                                contextual=bool(p_pr.contextual),
                                style_id=(p_seg.p_pr.style if p_seg.p_pr else None) or "Normal",
                            )
                            before = spacing_between(
                                above.p_layout,
                                this,
                                prev_after=above.space_after,
                                cur_before=before,
                            )
                return ctx.current_page.body_top + c.top + c.used_height + before

            anchored_boxes: list[FloatBox] = []
            anchor_page = ctx.current_page
            anchor_col = col
            # Accumulate floating drawings anchored to this paragraph
            if not all_plain_text:
                for run_item in getattr(p_seg, "runs", []):
                    float_pr = getattr(run_item, "float_pr", None)
                    if float_pr is not None and getattr(float_pr, "wrap", None) not in (
                        WrapMode.INLINE,
                        "inline",
                        None,
                    ):
                        if sync_fn is not None:
                            return True, None
                        # Page coordinates: the column origin includes the left margin.
                        cl = (col.left if col else 0.0) + ctx.current_page.body_left
                        cw = col.width if col else ctx.current_page.body_width
                        para_top_y = _para_origin_y(col)
                        fb = resolve_float_box(
                            item=run_item,
                            page_dims=(sect.pg_w, sect.pg_h),
                            margin_dims=_body_margins(ctx.current_page, sect),
                            col_dims=(cl, cw),
                            para_top=para_top_y,
                            anchor_x=cl,
                            anchor_y=para_top_y,
                            odd_page=ctx.current_page.page_number % 2 == 1,
                        )
                        keep_apart(fb, ctx.settled_obstacles(), ctx.current_page)
                        placed = next(
                            (e for e in ctx.current_page.float_boxes if e.item is run_item), None
                        )
                        if placed is not None:
                            if ctx.early_floats is not None:
                                ctx.early_floats.wanted[id(run_item)] = fb
                                anchored_boxes.append(placed)
                        else:
                            ctx.current_page.float_boxes.append(fb)
                            ctx.invalidate_current_page_boundary()
                            anchored_boxes.append(fb)

            def _follow_anchor(c: ColumnFrame) -> None:
                """Take the paragraph's floats along to column ``c``, where it now starts."""
                nonlocal anchor_page, anchor_col
                if anchored_boxes and c is not anchor_col:
                    _move_anchored_floats(
                        anchored_boxes, anchor_page, ctx.current_page, sect, c, _para_origin_y(c)
                    )
                    if ctx.early_floats is not None:
                        ctx.early_floats.wanted.update({id(b.item): b for b in anchored_boxes})
                    ctx.invalidate_current_page_boundary()
                anchor_page, anchor_col = ctx.current_page, c

            def _settle_anchors(c: ColumnFrame, laid: ParagraphLayout) -> ParagraphLayout:
                """Place the floats that follow a character or line, and wrap the text around.

                Their places are those in the text before it wraps around them: an object
                that pushes its own line away would follow it for ever.
                """
                if not any(follows_text(fb.item) for fb in anchored_boxes):
                    return laid
                page = ctx.current_page
                left, top = c.left + page.body_left, _para_origin_y(c)

                def _lay_out() -> ParagraphLayout:
                    return layout_paragraph(
                        p=p_seg,
                        container_width=c.width,
                        section_props=sect,
                        doc=doc,
                        is_page_top=c.used_height == 0.0,
                        float_boxes=page.wrap_obstacles(),
                        y_offset=top,
                        col_left=left,
                        _p_pr=p_pr,
                    )

                early = ctx.early_floats
                following = [fb.item for fb in anchored_boxes if follows_text(fb.item)]
                kept = [fb for fb in page.float_boxes if early is not None and early.holds(fb.item)]
                _remove_floats(page, following)
                laid = _lay_out()
                for i, fb in enumerate(anchored_boxes):
                    if not follows_text(fb.item):
                        continue
                    ax, ay = anchor_place(laid, p_seg, fb.item) or (0.0, 0.0)
                    new = resolve_float_box(
                        item=fb.item,
                        page_dims=(sect.pg_w, sect.pg_h),
                        margin_dims=_body_margins(page, sect),
                        col_dims=(left, c.width),
                        para_top=top,
                        anchor_x=left + ax,
                        anchor_y=top + ay,
                        odd_page=page.page_number % 2 == 1,
                    )
                    keep_apart(new, ctx.settled_obstacles(), page)
                    given = next((k for k in kept if k.item is fb.item), None)
                    if early is not None:
                        early.wanted[id(fb.item)] = new
                    anchored_boxes[i] = given or new  # an early one stays where it was put
                    page.float_boxes.append(anchored_boxes[i])
                return _lay_out()

            wrap_obs = ctx.current_page.wrap_obstacles()
            if block_cache is not None and p_seg is block:
                p_layout = block_cache.get_paragraph(
                    p=p_seg,
                    container_width=col_w,
                    sect=sect,
                    doc=doc,
                    is_page_top=is_top,
                    float_boxes=wrap_obs,
                    y_offset=_para_origin_y(col) if wrap_obs else 0.0,
                    col_left=(col.left if col else 0.0) + ctx.current_page.body_left,
                    p_pr=p_pr,
                    trust_cached_content=trust_untouched_cache,
                    readonly_layout=True,
                    _pfp=pre_pfp,
                )
            else:
                p_layout = layout_paragraph(
                    p=p_seg,
                    container_width=col_w,
                    section_props=sect,
                    doc=doc,
                    is_page_top=is_top,
                    float_boxes=wrap_obs,
                    y_offset=_para_origin_y(col),
                    col_left=(col.left if col else 0.0) + ctx.current_page.body_left,
                    _p_pr=p_pr,
                )

            if anchored_boxes and col is not None:
                p_layout = _settle_anchors(col, p_layout)

            # Check if paragraph has footnote references and calculate needed space
            if all_plain_text:
                fn_refs_in_p: list[Any] = []
            else:
                fn_refs_in_p = [
                    r
                    for r in getattr(p_seg, "runs", [])
                    if isinstance(r, NoteRefItem) and r.kind == "fn"
                ]
            if fn_refs_in_p and sync_fn is not None:
                return True, None
            if fn_refs_in_p and col and col.fragments:
                needed_fn_h = 0.0
                for fn_ref in fn_refs_in_p:
                    fn_id = str(fn_ref.note_id)
                    if fn_id in doc.fn:
                        already_on_page = (
                            ctx.current_page.footnote_area is not None
                            and fn_id in ctx.current_page.footnote_area.note_ids
                        )
                        if not already_on_page:
                            fn_story = doc.fn[fn_id]
                            if (
                                ctx.current_page.footnote_area is None
                                or not ctx.current_page.footnote_area.fragments
                            ):
                                needed_fn_h += _separator_area(
                                    doc, ctx.current_page, sect
                                ).separator_height
                            for fn_b in getattr(fn_story, "blocks", []):
                                if isinstance(fn_b, Paragraph):
                                    fn_pl = layout_paragraph(
                                        p=fn_b,
                                        container_width=ctx.current_page.body_width,
                                        section_props=sect,
                                        doc=doc,
                                    )
                                    needed_fn_h += (
                                        fn_pl.height + fn_pl.space_before + fn_pl.space_after
                                    )
                                elif isinstance(fn_b, Table):
                                    fn_tl = _footnote_table(doc, fn_b, ctx.current_page)
                                    needed_fn_h += fn_tl.height if fn_tl is not None else 0.0
                                elif isinstance(fn_b, str):
                                    needed_fn_h += 14.0

                avail_h_now = col.height - col.used_height
                if p_layout.height + p_layout.effective_space_before + needed_fn_h > avail_h_now:
                    ctx.advance_column_or_page(si, sect)
                    col = ctx.current_column()
                    is_top = True
                    if col is not None:
                        _follow_anchor(col)
                    if block_cache is not None and p_seg is block:
                        p_layout = block_cache.get_paragraph(
                            p=p_seg,
                            container_width=col.width if col else ctx.current_page.body_width,
                            sect=sect,
                            doc=doc,
                            is_page_top=is_top,
                            float_boxes=ctx.current_page.wrap_obstacles(),
                            y_offset=_para_origin_y(col),
                            col_left=(col.left if col else 0.0) + ctx.current_page.body_left,
                            p_pr=p_pr,
                        )
                    else:
                        p_layout = layout_paragraph(
                            p=p_seg,
                            container_width=col.width if col else ctx.current_page.body_width,
                            section_props=sect,
                            doc=doc,
                            is_page_top=is_top,
                            float_boxes=ctx.current_page.wrap_obstacles(),
                            y_offset=_para_origin_y(col),
                            col_left=(col.left if col else 0.0) + ctx.current_page.body_left,
                            _p_pr=p_pr,
                        )
                    if anchored_boxes and col is not None:
                        p_layout = _settle_anchors(col, p_layout)

            lines_to_place = p_layout.lines
            line_offset = 0
            layout_width = col.width if col else col_w
            layout_col = col
            full_columns = 0
            around_floats = bool(ctx.current_page.wrap_obstacles())
            line_slack_fn = _make_line_slack_fn(p_pr, sect)

            while lines_to_place:
                col = ctx.current_column()
                fresh_layout = False
                if col is not layout_col and line_offset == 0:
                    _follow_anchor(col)
                # Another column or page has other floats: break the lines anew for them.
                start_char = (
                    min(
                        (
                            pt.char_offset
                            for ln in lines_to_place
                            for pt in ln.portions
                            if pt.length > 0
                        ),
                        default=None,
                    )
                    if line_offset
                    else 0
                )
                # Without text left (an empty last line) there is nothing to break anew.
                if start_char is not None and (
                    abs(col.width - layout_width) > 0.01
                    or (
                        col is not layout_col
                        and (around_floats or bool(ctx.current_page.wrap_obstacles()))
                    )
                ):
                    p_layout = layout_paragraph(
                        p=p_seg,
                        container_width=col.width,
                        section_props=sect,
                        doc=doc,
                        is_page_top=col.used_height == 0.0,
                        float_boxes=ctx.current_page.wrap_obstacles(),
                        y_offset=ctx.current_page.body_top + col.top + col.used_height,
                        col_left=col.left + ctx.current_page.body_left,
                        start_char_offset=start_char,
                        _p_pr=p_pr,
                    )
                    if anchored_boxes and line_offset == 0:
                        p_layout = _settle_anchors(col, p_layout)
                    lines_to_place = p_layout.lines
                    layout_width = col.width
                    around_floats = bool(ctx.current_page.wrap_obstacles())
                    fresh_layout = True
                layout_col = col
                space_left = col.height - col.used_height

                sp_before = p_layout.effective_space_before if is_top else p_layout.space_before
                if col.used_height == 0.0:
                    sp_before = _kept_top_space(col) if line_offset == 0 else 0.0
                    if sp_before + lines_to_place[0].height > col.height:
                        sp_before = 0.0  # no room below it: the text stays on the page
                elif line_offset == 0 and col.fragments:
                    # Word: the larger of the previous paragraph's space after and this
                    # paragraph's space before separates them (a table adds none).
                    prev_frag = col.fragments[-1]
                    if prev_frag.table_layout is None and prev_frag.p_layout is not None:
                        sp_before = spacing_between(
                            prev_frag.p_layout,
                            p_layout,
                            prev_after=prev_frag.space_after,
                            cur_before=sp_before,
                        )
                    elif prev_frag.table_layout is None:
                        sp_before = max(sp_before, prev_frag.space_after)

                avail_h = space_left - sp_before
                # The rest of a paragraph starts at the column's top, unless its lines were
                # just broken for this column.
                first_top = lines_to_place[0].top if line_offset > 0 and not fresh_layout else 0.0

                # keep_lines rule
                if p_pr.keep_lines and col.fragments:
                    total_p_h = max(ln.top + ln.height for ln in lines_to_place) - first_top
                    last_slack = (
                        line_slack_fn(lines_to_place[-1])
                        if (line_slack_fn is not None and lines_to_place)
                        else 0.0
                    )
                    if total_p_h - last_slack > avail_h + 0.5:
                        restarted = _rollback_keep_chain_if_safe(ctx, si, sect)
                        if restarted is not None:
                            _remove_floats(anchor_page, [fb.item for fb in anchored_boxes])
                            b_idx = restarted
                            restarted_b_idx = True
                            break
                        ctx.advance_column_or_page(si, sect)
                        if seg_idx == 0 and line_offset == 0:
                            aborted, synced = _check_sync(b_idx)
                            if aborted:
                                return True, None
                            if synced is not None:
                                return False, synced
                        continue

                # Widow / Orphan cutoff (with Word multiple-spacing / docGrid bottom slack)
                k = _apply_widow_orphan_rules(
                    lines_to_place,
                    avail_h,
                    p_pr.widow_control,
                    bool(col.fragments),
                    line_slack_fn=line_slack_fn,
                    first_top=first_top,
                )

                if (
                    k == 0
                    and not col.fragments
                    and lines_to_place[0].top - first_top > 0.0
                    and not anchored_boxes
                    and sync_fn is None
                    and full_columns < 3
                ):
                    full_columns += 1  # objects take up this whole column
                    ctx.advance_column_or_page(si, sect)
                    continue

                if k == 0:
                    is_last_col = ctx.current_region is None or ctx.current_col_idx + 1 >= len(
                        ctx.current_region.columns
                    )
                    if not col.fragments:
                        k = 1
                    elif (
                        is_empty_sect_para
                        and b_idx == num_blocks - 1
                        and seg_idx == 0
                        and line_offset == 0
                        and is_last_col
                        and _next_section_starts_page(ctx, si)
                    ):
                        # Keep a trailing empty section-break paragraph at the foot of the
                        # current page instead of creating a spurious blank page when the
                        # next section starts on a new page anyway.
                        k = len(lines_to_place)
                    else:
                        # Guarded KeepWithNext rollback check
                        restarted = _rollback_keep_chain_if_safe(ctx, si, sect)
                        if restarted is not None:
                            _remove_floats(anchor_page, [fb.item for fb in anchored_boxes])
                            b_idx = restarted
                            restarted_b_idx = True
                            break

                        ctx.advance_column_or_page(si, sect)
                        if seg_idx == 0 and line_offset == 0:
                            aborted, synced = _check_sync(b_idx)
                            if aborted:
                                return True, None
                            if synced is not None:
                                return False, synced
                        continue

                placed_lines = (
                    list(lines_to_place) if k == len(lines_to_place) else lines_to_place[:k]
                )
                # Continuation chunks restart at the column top. The first chunk keeps
                # a float-induced offset (lines pushed below a top-and-bottom drawing), and
                # so does a chunk whose lines were just broken for this column.
                if (
                    placed_lines
                    and line_offset > 0
                    and not fresh_layout
                    and placed_lines[0].top != 0.0
                ):
                    first_top = placed_lines[0].top
                    rebased_lines: list[LayoutLine] = []
                    for ln in placed_lines:
                        ln_copy = copy.copy(ln)
                        ln_copy.top -= first_top
                        ln_copy.bottom -= first_top
                        ln_copy.baseline -= first_top
                        rebased_lines.append(ln_copy)
                    placed_lines = rebased_lines
                if placed_lines:
                    ln0 = placed_lines[0]
                    frag_h = ln0.height
                    prev_end = ln0.top + ln0.height
                    bottom = prev_end
                    shares_rows = False
                    for ln in placed_lines[1:]:
                        lh = ln.height
                        frag_h += lh
                        end = ln.top + lh
                        if end > bottom:
                            bottom = end
                        if ln.top < prev_end - 0.01:
                            shares_rows = True
                        prev_end = end
                    # Lines side by side around a float share a row: height is the extent.
                    if shares_rows or bottom > frag_h:
                        frag_h = bottom
                else:
                    frag_h = 0.0

                if not col.fragments:
                    ctx.mark_page_first_block(
                        b_idx, is_clean=(seg_idx == 0 and line_offset == 0 and not own_page_top)
                    )

                frag = PageFragment(
                    paragraph=block,  # Keep reference to original block
                    line_start_idx=line_offset,
                    line_end_idx=line_offset + k,
                    lines=placed_lines,
                    top=col.used_height + sp_before,
                    height=frag_h,
                    space_before=sp_before,
                    space_after=p_layout.space_after if k == len(lines_to_place) else 0.0,
                    p_layout=p_layout,
                )
                col.fragments.append(frag)
                col.used_height += frag_h + sp_before

                # Check if placed lines contain footnote references and commit them
                if fn_refs_in_p:
                    placed_fn_refs = [
                        po.data
                        for ln in placed_lines
                        for po in ln.portions
                        if isinstance(getattr(po, "data", None), NoteRefItem)
                        and po.data.kind == "fn"
                    ]
                    for fn_item in placed_fn_refs:
                        fn_id = str(fn_item.note_id)
                        if fn_id in doc.fn:
                            if ctx.current_page.footnote_area is None:
                                ctx.current_page.footnote_area = _separator_area(
                                    doc, ctx.current_page, sect
                                )
                                ctx.invalidate_current_page_boundary()
                            if fn_id not in ctx.current_page.footnote_area.note_ids:
                                fn_story = doc.fn[fn_id]
                                fn_sep_h = ctx.current_page.footnote_area.separator_height
                                fn_cur_y = (
                                    fn_sep_h
                                    if not ctx.current_page.footnote_area.fragments
                                    else ctx.current_page.footnote_area.height
                                )
                                fn_added_h = (
                                    fn_sep_h
                                    if not ctx.current_page.footnote_area.fragments
                                    else 0.0
                                )
                                for fn_b in getattr(fn_story, "blocks", []):
                                    if isinstance(fn_b, Paragraph):
                                        fn_pl = layout_paragraph(
                                            p=fn_b,
                                            container_width=ctx.current_page.body_width,
                                            section_props=sect,
                                            doc=doc,
                                        )
                                        fn_frag = PageFragment(
                                            paragraph=fn_b,
                                            line_start_idx=0,
                                            line_end_idx=len(fn_pl.lines),
                                            lines=fn_pl.lines,
                                            top=fn_cur_y + fn_pl.space_before,
                                            height=fn_pl.height,
                                            space_before=fn_pl.space_before,
                                            space_after=fn_pl.space_after,
                                        )
                                        ctx.current_page.footnote_area.fragments.append(fn_frag)
                                        h_inc = (
                                            fn_pl.height + fn_pl.space_before + fn_pl.space_after
                                        )
                                        fn_cur_y += h_inc
                                        fn_added_h += h_inc
                                    elif isinstance(fn_b, Table):
                                        fn_tl = _footnote_table(doc, fn_b, ctx.current_page)
                                        if fn_tl is None:
                                            continue
                                        ctx.current_page.footnote_area.fragments.append(
                                            PageFragment(
                                                top=fn_cur_y,
                                                height=fn_tl.height,
                                                table_layout=fn_tl,
                                            )
                                        )
                                        fn_cur_y += fn_tl.height
                                        fn_added_h += fn_tl.height
                                ctx.current_page.footnote_area.note_ids.append(fn_id)
                                ctx.current_page.footnote_area.height += fn_added_h
                                ctx.current_page.footnote_area.y = (
                                    sect.pg_h - sect.mb - ctx.current_page.footnote_area.height
                                )
                                if col:
                                    col.height = max(
                                        10.0,
                                        sect.pg_h
                                        - sect.mt
                                        - sect.mb
                                        - ctx.current_page.footnote_area.height,
                                    )

                # Manage keepWithNext
                if p_pr.keep_next and k == len(lines_to_place):
                    ctx.keep_chain.append((b_idx, block, frag, col))
                else:
                    ctx.keep_chain.clear()

                line_offset += k
                if k == len(lines_to_place):
                    lines_to_place = []
                else:
                    lines_to_place = lines_to_place[k:]

                if lines_to_place:
                    ctx.advance_column_or_page(si, sect)
                    is_top = True

            if restarted_b_idx:
                break

            if hard_break in ("page", "column"):
                ctx.keep_chain.clear()
                is_last_col = ctx.current_region is None or ctx.current_col_idx + 1 >= len(
                    ctx.current_region.columns
                )
                suppress_break = False

                # Word 2010+ (compat >= 14): a trailing page (or last-column) break ending the
                # section's last paragraph does not create a blank page when the document ends
                # or the next section starts on a new page anyway.
                if (
                    _compat_version(doc) >= 14
                    and b_idx == num_blocks - 1
                    and _is_trailing_break_segment(segments, seg_idx)
                    and (hard_break == "page" or (hard_break == "column" and is_last_col))
                ):
                    if si + 1 >= len(ctx.sect_list):
                        suppress_break = True
                    else:
                        nxt_sect = ctx.sect_list[si + 1]["sect"]
                        nxt_type = (
                            getattr(nxt_sect, "sect_type", None)
                            or getattr(nxt_sect, "type", "nextPage")
                            or "nextPage"
                        )
                        if nxt_type not in ("continuous", "nextColumn"):
                            suppress_break = True

                # Trailing empty section-break paragraph immediately after a hard page break
                # (when it has no pageBreakBefore of its own and next section starts a new page)
                # stays on the current page rather than creating a blank page of its own.
                if (
                    not suppress_break
                    and hard_break == "page"
                    and b_idx == num_blocks - 2
                    and _is_trailing_break_segment(segments, seg_idx)
                    and _next_section_starts_page(ctx, si)
                ):
                    nxt_blk = blocks[num_blocks - 1]
                    if (
                        isinstance(nxt_blk, Paragraph)
                        and nxt_blk.sect is not None
                        and plen(nxt_blk) == 0
                    ):
                        nxt_p_pr = resolve_p_props_readonly(doc, nxt_blk)
                        if not nxt_p_pr.page_break_before:
                            suppress_break = True

                if suppress_break:
                    if b_idx == num_blocks - 1:
                        break
                elif hard_break == "page":
                    ctx.start_page(si, sect, first_of_section=False)
                elif hard_break == "column":
                    ctx.advance_column_or_page(si, sect)

        if restarted_b_idx:
            continue

        b_idx += 1

    return False, None


def _flow_linked_text_boxes_for_doc(doc: Document) -> dict[str, Any]:
    """Flow linked TextBoxItem/ShapeItem chains in ``doc`` via ``flow_linked_text_boxes``."""
    from atboffice.modules.writer.layout.shape_text import (
        _TEXTBOX_SECTION,
        invalidate_shape_text,
    )
    from atboffice.modules.writer.layout.wrap import flow_linked_text_boxes
    from atboffice.modules.writer.models.drawing import TextBoxItem
    from atboffice.modules.writer.models.text_links import linked_boxes

    def _scan_blocks(blocks: list[Any]) -> None:
        for blk in blocks:
            if isinstance(blk, Paragraph):
                for run in blk.runs:
                    if isinstance(run, (TextBoxItem, ShapeItem)):
                        if hasattr(run, "_linked_flow_story"):  # it may no longer be linked
                            del run._linked_flow_story
                            invalidate_shape_text(run)
            elif isinstance(blk, Table):
                for row in blk.rows:
                    for cell in row.cells:
                        _scan_blocks(cell.blocks)

    _scan_blocks(doc.main.blocks)
    for st in (doc.hf or {}).values():
        _scan_blocks(st.blocks)

    results: dict[str, Any] = {}
    for ordered in linked_boxes(doc):
        if len(ordered) < 2:
            continue
        head = ordered[0]
        src_story = getattr(head, "story", None)
        if src_story is None:
            continue

        def _layout_fn(p: Paragraph, w: float) -> ParagraphLayout:
            # As the text is drawn: without the line grid of the page (#897).
            return layout_paragraph(p=p, container_width=w, doc=doc, section_props=_TEXTBOX_SECTION)

        flow_res = flow_linked_text_boxes(ordered, src_story, line_layout_fn=_layout_fn)
        results.setdefault(head.chain.chain_id, flow_res)
        for box, placed in zip(ordered, flow_res.placed, strict=True):
            box._linked_flow_story = Story(kind="textbox", blocks=list(placed))  # type: ignore[attr-defined]
            if hasattr(box, "_text_layout_cache"):
                delattr(box, "_text_layout_cache")
    return results


#: How far down its line the rule of a separator with text is, as in Word's picture of one.
_RULE_IN_LINE = 0.6


def _separator_area(doc: Document, page: Page, sect: SectionProperties) -> PageFootnoteArea:
    """An empty footnote area with the separator of ``doc``, for the notes of ``page``."""
    area = PageFootnoteArea(y=0.0, height=0.0, separator_width=144.0)
    separator = doc.note_separators.get("separator")
    if separator is None:
        return area
    y, after = 0.0, 0.0
    area.rule_y = None
    for index, block in enumerate(separator.blocks):
        if isinstance(block, Table):
            table = _footnote_table(doc, block, page)
            if table is None:
                continue
            y, after = y + after, 0.0
            fragment = PageFragment(top=y, height=table.height, table_layout=table)
            line_h = table.height
        else:
            layout = layout_paragraph(
                p=block, container_width=page.body_width, section_props=sect, doc=doc
            )
            y, after = y + max(after, layout.space_before), layout.space_after
            fragment = PageFragment(
                paragraph=block,
                line_start_idx=0,
                line_end_idx=len(layout.lines),
                lines=layout.lines,
                top=y,
                height=layout.height,
            )
            line_h = layout.lines[0].height if layout.lines else layout.height
        if index == separator.rule_at:
            area.rule_y = y + line_h * _RULE_IN_LINE
        area.separator_fragments.append(fragment)
        y += fragment.height
    area.separator_height = y + after
    return area


_ENDNOTE_SEPARATOR_H = 14.0  # rule plus gap, as for the footnote separator


def endnote_order(doc: Document) -> list[str]:
    """Ids of the endnotes referenced from the body, in reference order (#519)."""
    if not doc.en:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for p in doc.main.paras or []:
        for r in p.runs:
            if isinstance(r, NoteRefItem) and r.kind == "en":
                nid = str(r.note_id)
                if nid in doc.en and nid not in seen:
                    seen.add(nid)
                    out.append(nid)
    return out


def _flow_endnotes(ctx: _PaginationContext) -> None:
    """Flow the endnote stories after the last body block, below a separator rule.

    Word's default endnote position is the end of the document (``w:endPr`` docEnd).
    """
    doc = ctx.doc
    ids = endnote_order(doc)
    if not ids or not ctx.sect_list or ctx.current_page is None:
        return
    si = len(ctx.sect_list) - 1
    sect = ctx.sect_list[si]["sect"]
    col = ctx.current_column()
    if col is None:
        return
    if col.used_height > 0.0 and col.height - col.used_height < _ENDNOTE_SEPARATOR_H + 14.0:
        ctx.advance_column_or_page(si, sect)
        col = ctx.current_column()
        if col is None or ctx.current_page is None:
            return
    page = ctx.current_page
    page.endnote_separators.append(
        (page.body_left + col.left, page.body_top + col.top + col.used_height + 4.0)
    )
    col.used_height += _ENDNOTE_SEPARATOR_H
    blocks = [b for nid in ids for b in doc.en[nid].blocks]
    _flow_section_blocks(ctx, si, sect, blocks)


def _execute_single_pagination_pass(
    doc: Document,
    *,
    block_cache: _BlockLayoutCache | None = None,
    hf_flags: dict[int, tuple[bool, bool, bool, bool]] | None = None,
    static_hf_cache: dict[tuple[Any, ...], tuple[list[PageFragment], float, list[FloatBox]]]
    | None = None,
    sect_list: list[dict[str, Any]] | None = None,
    early_floats: EarlyFloats | None = None,
) -> PaginationResult:
    """Execute complete multi-page pagination for a Document without field backfill."""
    t0 = time.perf_counter()
    with style_resolution_scope(doc):
        linked_flows = _flow_linked_text_boxes_for_doc(doc)
        ctx = _PaginationContext(
            doc,
            sect_list=sect_list,
            block_cache=block_cache,
            hf_flags=hf_flags,
            static_hf_cache=static_hf_cache,
            early_floats=early_floats,
        )

        for si, sec_info in enumerate(ctx.sect_list):
            sect = sec_info["sect"]
            start_num = (
                getattr(sect.pg_num, "start", None) if getattr(sect, "pg_num", None) else None
            )

            if si == 0:
                ctx.start_page(si, sect, first_of_section=True)
            else:
                prev_sect = ctx.sect_list[si - 1]["sect"]
                s_type = (
                    getattr(sect, "sect_type", None)
                    or getattr(sect, "type", "nextPage")
                    or "nextPage"
                )
                same_geom = (
                    abs(sect.pg_w - prev_sect.pg_w) < 1.0 and abs(sect.pg_h - prev_sect.pg_h) < 1.0
                )

                is_valid_continuous = (
                    s_type == "continuous"
                    and same_geom
                    and ctx.current_page
                    and not ctx.current_page.is_blank
                )
                if is_valid_continuous:
                    _balance_multicolumn_region(ctx.current_region, ctx.current_page)
                    bottom_y = ctx.get_current_region_bottom()
                    avail_h = ctx.current_page.body_height - bottom_y
                    if avail_h >= 20.0:
                        ctx.start_region(si, sect, top=bottom_y, height=avail_h)
                    else:
                        ctx.restart_numbering(start_num)
                        ctx.start_page(si, sect, first_of_section=True)
                elif s_type == "nextColumn":
                    if ctx.current_region and ctx.current_col_idx + 1 < len(
                        ctx.current_region.columns
                    ):
                        ctx.current_col_idx += 1
                    else:
                        ctx.restart_numbering(start_num)
                        ctx.start_page(si, sect, first_of_section=True)
                elif s_type in ("oddPage", "evenPage"):
                    next_pno = ctx.page_number + ctx.side_offset
                    if s_type == "oddPage" and (next_pno % 2 == 0):
                        ctx.start_page(si - 1, prev_sect, first_of_section=False, is_blank=True)
                    elif s_type == "evenPage" and (next_pno % 2 != 0):
                        ctx.start_page(si - 1, prev_sect, first_of_section=False, is_blank=True)
                    ctx.restart_numbering(start_num)
                    ctx.start_page(si, sect, first_of_section=True)
                else:  # "nextPage"
                    ctx.restart_numbering(start_num)
                    ctx.start_page(si, sect, first_of_section=True)

            from_idx = sec_info["from"]
            to_idx = sec_info["to"]
            blocks = doc.main.blocks[from_idx:to_idx]
            _flow_section_blocks(ctx, si, sect, blocks)

        _flow_endnotes(ctx)

    total_pgs = len(ctx.pages)
    sec_pages: list[int] = [0] * len(ctx.sect_list)
    for pg in ctx.pages:
        seen_secs: set[int] = set()
        if 0 <= pg.section_index < len(sec_pages):
            seen_secs.add(pg.section_index)
        for reg in pg.regions:
            if 0 <= reg.section_index < len(sec_pages):
                seen_secs.add(reg.section_index)
        for s_idx in seen_secs:
            sec_pages[s_idx] += 1

    has_hf_styleref = any(f[2] for f in ctx.hf_flags.values())
    dur = (time.perf_counter() - t0) * 1000.0
    return PaginationResult(
        pages=ctx.pages,
        total_pages=total_pgs,
        section_pages=sec_pages,
        duration_ms=dur,
        _page_start_states=ctx.page_start_states,
        _doc_id=id(doc),
        _block_count=len(doc.main.blocks),
        _web_layout_width=getattr(doc, "_web_layout_width", None),
        _sect_ranges=[(s["from"], s["to"]) for s in ctx.sect_list],
        _sect_list=ctx.sect_list,
        _has_hf_styleref=has_hf_styleref,
        linked_textbox_flows=linked_flows,
    )


def _snapshot_body_field_runs(doc: Document) -> list[tuple[int, tuple[str, ...]]]:
    """Capture cached text of paragraphs in body/notes stories containing dynamic fields."""
    snap: list[tuple[int, tuple[str, ...]]] = []
    stories: list[Story] = [doc.main, *doc.fn.values(), *doc.en.values()]
    for st in stories:
        for p in st.paras:
            if any(isinstance(r, FieldBeginItem) for r in p.runs):
                snap.append((p.id, tuple(r.text for r in p.runs if isinstance(r, TextItem))))
    return snap


def _try_incremental_pagination(
    doc: Document,
    prev_result: PaginationResult,
    dirty_para_ids: set[int],
    block_cache: _BlockLayoutCache,
    t0: float,
) -> PaginationResult | None:
    """Attempt O(1)-page incremental splice pagination for ``dirty_para_ids``.

    Returns a spliced ``PaginationResult`` when the edited page(s) reconverge onto an
    exact existing page boundary (or section end) with identical page count; otherwise
    returns ``None`` so the caller falls back cleanly to cache-accelerated full pagination.
    """
    if not prev_result.pages or not dirty_para_ids:
        return None
    if endnote_order(doc):
        return None  # endnotes flow after the body; page start states do not cover them
    if prev_result._doc_id != id(doc):
        return None
    if prev_result._web_layout_width != getattr(doc, "_web_layout_width", None):
        return None
    if len(doc.main.blocks) != prev_result._block_count:
        return None
    if len(prev_result._page_start_states) != len(prev_result.pages):
        return None

    sect_list = prev_result._sect_list
    if not sect_list or len(sect_list) != len(prev_result._sect_ranges):
        sect_list = _web_layout(doc, sections(doc))
        if [(s["from"], s["to"]) for s in sect_list] != prev_result._sect_ranges:
            return None

    # Locate affected pages via O(1) para_page_map and validate each dirty paragraph
    affected_pages: list[int] = []
    idx_map = getattr(doc, "_idx", None) or {}
    tbl_ids_to_invalidate: set[int] = set()

    with style_resolution_scope(doc):
        for pid in dirty_para_ids:
            pgs = prev_result.find_para_pages(pid)
            if not pgs:
                return None
            affected_pages.extend(pgs)

            p_info = idx_map.get(pid)
            p_obj: Paragraph | None = p_info["p"] if p_info and "p" in p_info else None
            if p_obj is None:
                return None

            # Verify paragraph is in main story (not header/footer/footnote)
            if p_info.get("story") is not doc.main:
                return None

            # If a dirty paragraph carries a section break, fall back to full pagination
            if p_obj.sect is not None:
                return None

            # Check for features that require full pagination or list recomputation
            p_pr = resolve_p_props_readonly(doc, p_obj)
            if p_pr.frame_pr is not None:
                return None
            if prev_result._has_hf_styleref and (p_pr.style or "Normal") != "Normal":
                return None

            # Check whether numbering changed (requiring compute_lists)
            cur_num = (str(p_pr.num.id), p_pr.num.lvl) if p_pr.num is not None else None
            prev_num = block_cache.para_nums.get(pid, _UNSET)
            if prev_num is _UNSET or prev_num != cur_num:
                return None

            # Check runs for layout fields, footnotes, hard breaks, or floating drawings
            for run in p_obj.runs:
                if isinstance(run, (FieldBeginItem, NoteRefItem)):
                    return None
                if isinstance(run, BreakItem) and run.break_type in ("page", "column"):
                    return None
                float_pr = getattr(run, "float_pr", None)
                if float_pr is not None and getattr(float_pr, "wrap", None) not in (
                    WrapMode.INLINE,
                    "inline",
                    None,
                ):
                    return None

            # Invalidate dirty paragraph and any enclosing table(s) in the block cache
            block_cache.paras.pop(pid, None)
            for parent in p_info.get("parents") or ():
                tbl = parent.get("tbl")
                if tbl is not None:
                    tbl_ids_to_invalidate.add(tbl.id)

        for tid in tbl_ids_to_invalidate:
            block_cache.tables.pop(tid, None)

        first_pg_idx = min(affected_pages)
        last_pg_idx = max(affected_pages)
        si = prev_result.pages[first_pg_idx].section_index
        if prev_result.pages[last_pg_idx].section_index != si:
            return None
        if not (0 <= si < len(sect_list)):
            return None

        sect = sect_list[si]["sect"]
        if sect.cols.num > 1:
            return None

        # Conservative step-back: if the dirty block is the first fragment on first_pg_idx,
        # or all preceding fragments on first_pg_idx have keep_next, step back 1 page so
        # shrinking content or keep_next chains can pull back onto the preceding page.
        start_pg_idx = first_pg_idx
        if start_pg_idx > 0 and prev_result.pages[start_pg_idx - 1].section_index == si:
            first_pg = prev_result.pages[start_pg_idx]
            if len(first_pg.regions) == 1 and len(first_pg.regions[0].columns) == 1:
                frags = first_pg.regions[0].columns[0].fragments
                first_dirty_frag_idx = None
                for f_i, fr in enumerate(frags):
                    if fr.paragraph is not None and fr.paragraph.id in dirty_para_ids:
                        first_dirty_frag_idx = f_i
                        break
                    if (
                        fr.table_layout is not None
                        and fr.table_layout.table.id in tbl_ids_to_invalidate
                    ):
                        first_dirty_frag_idx = f_i
                        break
                if first_dirty_frag_idx == 0:
                    start_pg_idx -= 1
                elif first_dirty_frag_idx is not None:
                    all_keep_next = True
                    for prev_fr in frags[:first_dirty_frag_idx]:
                        if prev_fr.paragraph is None:
                            all_keep_next = False
                            break
                        if not resolve_p_props_readonly(doc, prev_fr.paragraph).keep_next:
                            all_keep_next = False
                            break
                    if all_keep_next:
                        start_pg_idx -= 1

        # Walk back until we hit a clean block boundary in the same section (bounded)
        steps_back = 0
        while (
            start_pg_idx > 0
            and prev_result.pages[start_pg_idx - 1].section_index == si
            and not prev_result._page_start_states[start_pg_idx].is_clean_block_boundary
            and steps_back < 4
        ):
            start_pg_idx -= 1
            steps_back += 1

        start_state = prev_result._page_start_states[start_pg_idx]
        if (
            not start_state.is_clean_block_boundary
            or start_state.section_index != si
            or start_state.block_idx < 0
            or prev_result.pages[start_pg_idx].is_blank
        ):
            return None

        # Find end of section si in prev_result.pages
        sec_end_pg_idx = start_pg_idx + 1
        while (
            sec_end_pg_idx < len(prev_result.pages)
            and prev_result.pages[sec_end_pg_idx].section_index == si
        ):
            sec_end_pg_idx += 1

        sec_info = sect_list[si]
        sec_blocks = doc.main.blocks[sec_info["from"] : sec_info["to"]]
        if start_state.block_idx >= len(sec_blocks):
            return None

        # Run incremental flow from start_pg_idx using prev_result for final page counts
        prev_last_pag = getattr(doc, "_last_pagination", None)
        doc._last_pagination = prev_result  # type: ignore[attr-defined]
        max_new_pages = (last_pg_idx - start_pg_idx + 1) + 4
        # When editing the final section with no headers/footers, body fields, or linked
        # textboxes, pages before start_pg_idx are invariant even if the edit ripples to
        # section end or changes total page count.
        can_tail_splice = (
            si == len(sect_list) - 1
            and sec_end_pg_idx == len(prev_result.pages)
            and not doc.hf
            and not prev_result._has_body_fields
            and not prev_result.linked_textbox_flows
        )

        ctx = _PaginationContext(
            doc,
            sect_list=sect_list,
            block_cache=block_cache,
            page_index_offset=start_pg_idx,
            reuse_hf_from_pages=prev_result.pages,
        )
        ctx.page_number = prev_result.pages[start_pg_idx].page_number
        ctx.side_offset = start_state.side_offset
        ctx.start_page(si, sect, first_of_section=start_state.first_of_section)

        def _sync_fn(next_b_idx: int) -> int | None:
            completed = len(ctx.pages) - 1
            if not can_tail_splice and completed > max_new_pages:
                return -1
            sync_idx = start_pg_idx + completed
            if sync_idx <= last_pg_idx:
                return None
            if sync_idx >= sec_end_pg_idx:
                # Overflowed past the previous section page count
                return None if can_tail_splice else -1
            target_st = prev_result._page_start_states[sync_idx]
            if (
                target_st.is_clean_block_boundary
                and target_st.section_index == si
                and target_st.block_idx == next_b_idx
                and not target_st.first_of_section
            ):
                return sync_idx
            return None

        aborted, synced_pg_idx = _flow_section_blocks(
            ctx,
            si,
            sect,
            sec_blocks,
            start_b_idx=start_state.block_idx,
            sync_fn=_sync_fn,
            trust_untouched_cache=True,
        )

        if aborted:
            doc._last_pagination = prev_last_pag  # type: ignore[attr-defined]
            return None

        if synced_pg_idx is not None:
            # Pop the trailing empty page that triggered sync
            new_pages = ctx.pages[:-1]
            new_states = ctx.page_start_states[:-1]
            if len(new_pages) != (synced_pg_idx - start_pg_idx):
                doc._last_pagination = prev_last_pag  # type: ignore[attr-defined]
                return None
        else:
            # Reached end of section si; verify section-end page count parity unless tail-splicing
            if not can_tail_splice and start_pg_idx + len(ctx.pages) != sec_end_pg_idx:
                doc._last_pagination = prev_last_pag  # type: ignore[attr-defined]
                return None
            synced_pg_idx = sec_end_pg_idx
            new_pages = ctx.pages
            new_states = ctx.page_start_states

        # Verify none of the new pages introduced footnotes/floats/multi-region changes
        for pg in new_pages:
            if (
                pg.footnote_area is not None
                or pg.float_boxes
                or pg.hf_wrap_boxes
                or pg.table_wrap_boxes
                or len(pg.regions) != 1
            ):
                doc._last_pagination = prev_last_pag  # type: ignore[attr-defined]
                return None

        # Splice pages and metadata cleanly without mutating prev_result
        spliced_pages = (
            prev_result.pages[:start_pg_idx] + new_pages + prev_result.pages[synced_pg_idx:]
        )
        spliced_states = (
            prev_result._page_start_states[:start_pg_idx]
            + new_states
            + prev_result._page_start_states[synced_pg_idx:]
        )
        spliced_para_map: dict[int, list[int]] | None = None
        if prev_result._para_page_map is not None:
            spliced_para_map = _splice_para_page_map(
                prev_result._para_page_map,
                prev_result.pages[start_pg_idx:synced_pg_idx],
                new_pages,
                start_pg_idx,
            )

        page_delta = len(new_pages) - (synced_pg_idx - start_pg_idx)
        new_section_pages = list(prev_result.section_pages)
        if page_delta != 0 and 0 <= si < len(new_section_pages):
            new_section_pages[si] += page_delta

        dur = (time.perf_counter() - t0) * 1000.0
        result = PaginationResult(
            pages=spliced_pages,
            total_pages=len(spliced_pages),
            section_pages=new_section_pages,
            duration_ms=dur,
            _para_page_map=spliced_para_map,
            _page_start_states=spliced_states,
            _doc_id=prev_result._doc_id,
            _block_count=prev_result._block_count,
            _web_layout_width=prev_result._web_layout_width,
            _sect_ranges=list(prev_result._sect_ranges),
            _sect_list=prev_result._sect_list,
            _has_hf_styleref=prev_result._has_hf_styleref,
            _has_body_fields=prev_result._has_body_fields,
            linked_textbox_flows=prev_result.linked_textbox_flows,
        )
        doc._last_pagination = result  # type: ignore[attr-defined]
        return result


WEB_MARGIN_PT = 18.0
WEB_PAGE_HEIGHT_PT = 1_000_000.0


def _web_layout(doc: Document, sect_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Web Layout view: text reflows to the window width on one endless page.

    ``doc._web_layout_width`` (points) is set by the canvas while Web Layout is active;
    the document's own section properties are never changed.
    """
    import dataclasses

    width = getattr(doc, "_web_layout_width", None)
    if not width:
        return sect_list
    out = []
    for info in sect_list:
        sect = info["sect"]
        web = dataclasses.replace(
            sect,
            pg_w=max(144.0, float(width)),
            pg_h=WEB_PAGE_HEIGHT_PT,
            ml=WEB_MARGIN_PT,
            mr=WEB_MARGIN_PT,
            mt=WEB_MARGIN_PT,
            mb=WEB_MARGIN_PT,
            gutter=0.0,
        )
        out.append({**info, "sect": web})
    return out


#: Layouts that may follow the first one until the footnote numbers of each page settle.
_MAX_NOTE_PASSES = 3


def paginate_document(
    doc: Document,
    max_passes: int = 4,
    *,
    prev_result: PaginationResult | None = None,
    dirty_para_ids: set[int] | None = None,
) -> PaginationResult:
    """Execute multi-page pagination with dynamic field evaluation and convergence loop.

    Iterates through pagination and layout-dependent field updates (PAGE, NUMPAGES,
    SECTIONPAGES, SECTION, TOC/PAGEREF) until layout geometry and field values stabilize,
    preventing circular layout oscillation loops. Other fields (DATE, TIME, ...) keep their
    stored result until an explicit ``update_fields``.

    When ``prev_result`` and ``dirty_para_ids`` are supplied for a localized edit,
    attempts O(1)-page incremental splicing before falling back to cache-accelerated
    full pagination.

    Footnotes that restart on each page are numbered by the pages of the layout; when that
    changes a mark, the document is laid out again.
    """
    t0 = time.perf_counter()
    res = _paginate_with_marks(
        doc, max_passes, prev_result=prev_result, dirty_para_ids=dirty_para_ids
    )
    for _ in range(_MAX_NOTE_PASSES):
        if not renumber_by_page(doc, res.pages):
            break
        res = _paginate_with_marks(doc, max_passes)
        res.duration_ms = (time.perf_counter() - t0) * 1000.0
    return res


def _paginate_with_marks(
    doc: Document,
    max_passes: int,
    *,
    prev_result: PaginationResult | None = None,
    dirty_para_ids: set[int] | None = None,
) -> PaginationResult:
    """:func:`paginate_document` with the note marks as they are counted now."""
    t0 = time.perf_counter()
    from atboffice.modules.writer.models.document import reindex
    from atboffice.modules.writer.models.field import LAYOUT_FIELD_TYPES, update_fields

    if not doc.main.paras and doc.main.blocks:
        reindex(doc)

    refresh_note_marks(doc)
    block_cache, style_matched = _get_block_layout_cache(doc)

    # Fast incremental path when prev_result + dirty_para_ids are provided and styles match
    if prev_result is not None and dirty_para_ids and style_matched:
        inc_res = _try_incremental_pagination(doc, prev_result, dirty_para_ids, block_cache, t0)
        if inc_res is not None:
            return inc_res

    # Explicitly invalidate any reported dirty paragraphs (and their enclosing tables)
    if dirty_para_ids:
        idx_map = getattr(doc, "_idx", None) or {}
        for pid in dirty_para_ids:
            block_cache.paras.pop(pid, None)
            p_info = idx_map.get(pid)
            if p_info:
                for parent in p_info.get("parents") or ():
                    tbl = parent.get("tbl")
                    if tbl is not None:
                        block_cache.tables.pop(tbl.id, None)

    with style_resolution_scope(doc):
        compute_lists(doc)

        seen_signatures: set[tuple[int, tuple[int, ...]]] = set()
        hf_flags: dict[int, tuple[bool, bool, bool, bool]] = {}
        static_hf_cache: dict[
            tuple[Any, ...], tuple[list[PageFragment], float, list[FloatBox]]
        ] = {}
        sect_list = _web_layout(doc, sections(doc))

        def _lay_out(early_floats: EarlyFloats | None = None) -> PaginationResult:
            return _execute_single_pagination_pass(
                doc,
                block_cache=block_cache,
                hf_flags=hf_flags,
                static_hf_cache=static_hf_cache,
                sect_list=sect_list,
                early_floats=early_floats,
            )

        # Pass 1: Initial layout
        res = settle_floats(_lay_out(), _lay_out)
        doc._last_pagination = res  # type: ignore[attr-defined]

        current_pass = 1
        while current_pass < max_passes:
            # Evaluate dynamic fields with current pagination geometry
            body_snap_before = _snapshot_body_field_runs(doc)
            has_body_fields = bool(body_snap_before)
            res._has_body_fields = has_body_fields
            has_hf = bool(doc.hf)
            if has_body_fields or has_hf:
                changed = update_fields(doc, res, types=LAYOUT_FIELD_TYPES)
                body_changed = changed and (_snapshot_body_field_runs(doc) != body_snap_before)
            else:
                body_changed = False

            has_styleref_hf = any(fl[2] for fl in hf_flags.values())
            needs_hf_stabilization = (
                has_hf and (res.total_pages > 1 or has_styleref_hf) and current_pass == 1
            )

            if not body_changed:
                if needs_hf_stabilization:
                    # Refresh only headers/footers that depend on final page/section counts
                    hf_geom_changed = _refresh_headers_footers_in_place(doc, res, hf_flags)
                    if not hf_geom_changed:
                        break
                else:
                    # Layout and dynamic fields have converged
                    break

            sig = (res.total_pages, tuple(res.section_pages))
            if sig in seen_signatures:
                # Circular layout loop detected across passes; break oscillation
                break
            seen_signatures.add(sig)

            # Repaginate with updated dynamic field text (reusing block layout cache)
            res_next = settle_floats(_lay_out(), _lay_out)
            res_next._has_body_fields = has_body_fields
            doc._last_pagination = res_next  # type: ignore[attr-defined]
            current_pass += 1

            # Check if geometry stabilized
            if (
                res_next.total_pages == res.total_pages
                and res_next.section_pages == res.section_pages
            ):
                body_snap_final = _snapshot_body_field_runs(doc)
                res_next._has_body_fields = bool(body_snap_final)
                changed_final = update_fields(doc, res_next, types=LAYOUT_FIELD_TYPES)
                body_changed_final = changed_final and (
                    _snapshot_body_field_runs(doc) != body_snap_final
                )
                res = res_next
                if not body_changed_final:
                    if has_hf and any(fl[2] for fl in hf_flags.values()):
                        _refresh_headers_footers_in_place(doc, res, hf_flags)
                    break
            else:
                res = res_next

    res.duration_ms = (time.perf_counter() - t0) * 1000.0
    return res
