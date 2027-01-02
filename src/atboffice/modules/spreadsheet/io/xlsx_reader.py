# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Pure Python Open Packaging Conventions (OPC) XLSX reader for ATBOffice Ledger."""

from __future__ import annotations

import copy
import io
import logging
import math
import re
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, BinaryIO

from atboffice.core.i18n import get_i18n_manager
from atboffice.drawing.dml import theme_map as dml_theme_map
from atboffice.drawing.locale_dates import display_format
from atboffice.drawing.numfmt import _is_date_format, format_value
from atboffice.modules.spreadsheet.calc.grid_spill import (
    DYNAMIC_ARRAYS,
    FILE_ARRAYS,
    adopt_file_arrays,
)
from atboffice.modules.spreadsheet.calc.references import (
    cell_name,
    parse_cell,
    parse_range,
    translate,
)
from atboffice.modules.spreadsheet.calc.solver import (
    save_solver_model,
    solver_params_from_defined_names,
)
from atboffice.modules.spreadsheet.io.xlsx_comments import (
    attach_comment_sources,
    note_shapes,
    notes_rel_id,
    strip_author_prefix,
    vml_text,
)
from atboffice.modules.spreadsheet.io.xlsx_diagrams import frame_content, parse_frame
from atboffice.modules.spreadsheet.io.xlsx_drawing_patch import ANCHOR_TAGS, remember_drawings
from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import (
    DrawingContext,
    drawings_signature,
    first_shape_element,
    number_objects,
    parse_shape_element,
    read_hidden,
    read_hyperlink,
)
from atboffice.modules.spreadsheet.io.xlsx_form_controls import parse_form_controls
from atboffice.modules.spreadsheet.io.xlsx_panes import active_selection, remember_panes
from atboffice.modules.spreadsheet.io.xlsx_pivot_refresh import fill_empty_pivots
from atboffice.modules.spreadsheet.io.xlsx_pivot_view import parse_pivot_views
from atboffice.modules.spreadsheet.io.xlsx_slicers import (
    SlicerInfo,
    fill_table_slicer_items,
    read_slicers,
    slicer_name,
)
from atboffice.modules.spreadsheet.io.xlsx_tables import (
    parse_table_styles,
    parse_worksheet_tables,
)
from atboffice.modules.spreadsheet.models import edit_ranges, sparklines
from atboffice.modules.spreadsheet.models.color_utils import (
    DEFAULT_INDEXED_PALETTE,
    DEFAULT_THEME_COLORS,
    normalize_hex_color,
    parse_color_element,
    parse_theme_xml,
    resolve_color_spec,
)
from atboffice.modules.spreadsheet.models.conditional_format import (
    CF_BORDERS,
    CFVO,
    X14_FORMULA_RULE_TYPES,
    CFRule,
    ColorScaleRule,
    ConditionalFormat,
    DataBarRule,
    IconSetRule,
)
from atboffice.modules.spreadsheet.models.excel_units import (
    COL_WIDTH_TEXT,
    body_row_face,
    default_col_px,
    excel_mdw,
    font_row_pt,
    pivot_indent_px,
    row_header_px,
    screen_scale,
    shorter_row_pt,
    taller_row_pt,
    width_to_px,
)
from atboffice.modules.spreadsheet.models.floating_object import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)
from atboffice.modules.spreadsheet.models.pivot_model import read_pivots_from_zip
from atboffice.modules.spreadsheet.models.row_heights import (
    STORED,
    THICK,
    record_auto,
    record_stored,
)
from atboffice.modules.spreadsheet.models.sheet_background import image_mime
from atboffice.modules.spreadsheet.models.sheet_model import (
    SHEET_VIEW_KEPT_ATTRS,
    BorderStyle,
    CellData,
    FormatDelta,
    RichTextRun,
    SheetDataModel,
)
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.utils.gc_pause import paused_gc
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import OleCompoundFileError, SourcePackage
from atboffice.vfs.xml_tree import find_all_local, find_local, parse_lxml

logger = logging.getLogger(__name__)

# Builtin OOXML number formats (ECMA-376 Part 1 §18.8.30)
BUILTIN_NUMFMTS: dict[int, str] = {
    0: "General",
    1: "0",
    2: "0.00",
    3: "#,##0",
    4: "#,##0.00",
    9: "0%",
    10: "0.00%",
    11: "0.00E+00",
    12: "# ?/?",
    13: "# ??/??",
    14: "m/d/yyyy",
    15: "d-mmm-yy",
    16: "d-mmm",
    17: "mmm-yy",
    18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM",
    20: "h:mm",
    21: "h:mm:ss",
    22: "m/d/yyyy h:mm",
    37: "#,##0 ;(#,##0)",
    38: "#,##0 ;[Red](#,##0)",
    39: "#,##0.00;(#,##0.00)",
    40: "#,##0.00;[Red](#,##0.00)",
    45: "mm:ss",
    46: "[h]:mm:ss",
    47: "mmss.0",
    48: "##0.0E+0",
    49: "@",
}

_RE_UNICODE_HEX = re.compile(r"_x([0-9a-fA-F]{4})_")


def _unescape_xml_text(s: str | None) -> str:
    """Unescape OOXML hex escapes like _x000D_ to actual characters."""
    if not s:
        return ""
    return _RE_UNICODE_HEX.sub(lambda m: chr(int(m.group(1), 16)), s)


def _clean_tag(tag: str) -> str:
    """Strip XML namespace from tag (e.g. '{http://...}sheetData' -> 'sheetData')."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _read_page_setup(root: ET.Element, sheet: Any) -> None:
    """Load page setup into ``sheet.extra["print_setup"]`` (+ a snapshot for round-trip)."""
    from atboffice.modules.spreadsheet.printing.setup import PAPER_CODES, SheetPrintSetup

    opts = _find_child(root, "printOptions")
    margins = _find_child(root, "pageMargins")
    page = _find_child(root, "pageSetup")
    hf = _find_child(root, "headerFooter")
    pr = _find_child(_find_child(root, "sheetPr"), "pageSetUpPr")
    if opts is None and margins is None and page is None and hf is None and pr is None:
        return

    def flag(el: ET.Element | None, name: str) -> bool:
        return (_attr(el, name) or "").lower() in ("1", "true")

    def num(el: ET.Element | None, name: str, default: float) -> float:
        try:
            return float(_attr(el, name) or default)
        except ValueError:
            return default

    st = SheetPrintSetup()
    st.center_h = flag(opts, "horizontalCentered")
    st.center_v = flag(opts, "verticalCentered")
    st.headings = flag(opts, "headings")
    st.gridlines = flag(opts, "gridLines")
    if margins is not None:
        st.margins = {
            key: num(margins, key, st.margins[key] / 72.0) * 72.0
            for key in ("left", "right", "top", "bottom", "header", "footer")
        }
    if page is not None:
        # A page setup without a paper size is for Letter, the schema's default (#990).
        code = int(num(page, "paperSize", 1))
        st.paper = next((n for n, c in PAPER_CODES.items() if c == code), "A4")
        st.orientation = "landscape" if _attr(page, "orientation") == "landscape" else "portrait"
        st.scale = max(10, min(400, int(num(page, "scale", 100))))
        st.fit_width = int(num(page, "fitToWidth", 1))
        st.fit_height = int(num(page, "fitToHeight", 1))
        st.black_white = flag(page, "blackAndWhite")
        st.page_order = (
            "over_then_down" if _attr(page, "pageOrder") == "overThenDown" else "down_then_over"
        )
        if flag(page, "useFirstPageNumber"):
            st.first_page_number = int(num(page, "firstPageNumber", 1))
    st.fit_to = flag(pr, "fitToPage")
    odd_header = _find_child(hf, "oddHeader")
    odd_footer = _find_child(hf, "oddFooter")
    st.header = (odd_header.text or "") if odd_header is not None else ""
    st.footer = (odd_footer.text or "") if odd_footer is not None else ""
    st.different_first = flag(hf, "differentFirst")
    st.different_odd_even = flag(hf, "differentOddEven")
    for key, tag in (
        ("first_header", "firstHeader"),
        ("first_footer", "firstFooter"),
        ("even_header", "evenHeader"),
        ("even_footer", "evenFooter"),
    ):
        el = _find_child(hf, tag)
        setattr(st, key, (el.text or "") if el is not None else "")
    data = st.to_dict()
    sheet.extra["print_setup"] = data
    sheet.extra["print_setup_loaded"] = SheetPrintSetup.from_dict(data).to_dict()


def _find_child(element: ET.Element | None, name: str) -> ET.Element | None:
    """Find first direct child with matching local tag name (case-insensitive)."""
    if element is None:
        return None
    target = name.lower()
    for child in element:
        if _clean_tag(child.tag).lower() == target:
            return child
    return None


def _find_children(element: ET.Element | None, name: str) -> list[ET.Element]:
    """Find all direct children with matching local tag name (case-insensitive)."""
    if element is None:
        return []
    target = name.lower()
    return [c for c in element if _clean_tag(c.tag).lower() == target]


def _attr(element: ET.Element | None, name: str, default: str | None = None) -> str | None:
    """Retrieve attribute by local name, ignoring XML namespace prefixes."""
    if element is None:
        return default
    target = name.lower()
    for k, v in element.attrib.items():
        local_k = k.split("}", 1)[1] if "}" in k else k
        if ":" in local_k:
            local_k = local_k.split(":", 1)[1]
        if local_k.lower() == target:
            return v
    return default


def _compile_shared_formula(text: str) -> tuple[Any, Any]:
    """Parse a shared master formula and build a fast (dr, dc) translator when possible.

    Returns ``(parsed_ast, compiled_parts)`` where ``compiled_parts`` is a tuple of
    static strings and relative reference descriptors for zero-AST-copy translation.
    """
    from atboffice.modules.spreadsheet.calc.parser import (
        AreaRefNode,
        CellRefNode,
        NameNode,
        parse,
        sheet_prefix,
        to_text,
    )
    from atboffice.modules.spreadsheet.calc.references import map_ast

    try:
        ast = parse(text)
    except Exception:
        return (None, None)

    if "__ATB_SHREF_" in text:
        return (ast, None)

    slots: list[tuple[Any, str]] = []

    def _replace(n: Any) -> Any:
        if isinstance(n, CellRefNode):
            if n.ra and n.ca:
                return None
            idx = len(slots)
            slots.append((n, sheet_prefix(n, {})))
            return NameNode(name=f"__ATB_SHREF_{idx}__")
        if isinstance(n, AreaRefNode):
            if (
                (n.kind == "cols" and n.ca1 and n.ca2)
                or (n.kind == "rows" and n.ra1 and n.ra2)
                or (n.kind == "cells" and n.ra1 and n.ca1 and n.ra2 and n.ca2)
            ):
                return None
            idx = len(slots)
            slots.append((n, sheet_prefix(n, {})))
            return NameNode(name=f"__ATB_SHREF_{idx}__")
        return None

    try:
        marked = map_ast(ast, _replace)
        if marked is None:
            return (ast, None)
        if not slots:
            static_text = to_text(marked)
            return (ast, (static_text,))
        marked_text = to_text(marked)
    except Exception:
        return (ast, None)

    tokens = re.split(r"(__ATB_SHREF_\d+__)", marked_text)
    parts: list[Any] = []
    for tok in tokens:
        if tok.startswith("__ATB_SHREF_") and tok.endswith("__"):
            slot_idx = int(tok[12:-2])
            parts.append(slots[slot_idx])
        elif tok:
            parts.append(tok)

    return (ast, tuple(parts))


def _eval_compiled_shared(parts: tuple[Any, ...], dr: int, dc: int) -> str:
    """Evaluate a compiled shared formula template at offset ``(dr, dc)``."""
    from atboffice.modules.spreadsheet.calc.parser import AreaRefNode, CellRefNode, col_name
    from atboffice.modules.spreadsheet.calc.references import MAXC, MAXR

    if len(parts) == 1 and isinstance(parts[0], str):
        return parts[0]

    out: list[str] = []
    for item in parts:
        if isinstance(item, str):
            out.append(item)
            continue
        node, pre = item
        if isinstance(node, CellRefNode):
            r = node.r if node.ra else node.r + dr
            c = node.c if node.ca else node.c + dc
            if r < 0 or r >= MAXR or c < 0 or c >= MAXC:
                out.append(f"{pre}#REF!")
            else:
                out.append(
                    f"{pre}{'$' if node.ca else ''}{col_name(c)}{'$' if node.ra else ''}{r + 1}"
                )
        elif isinstance(node, AreaRefNode):
            r1 = node.r1 if (node.kind == "cols" or node.ra1) else node.r1 + dr
            r2 = node.r2 if (node.kind == "cols" or node.ra2) else node.r2 + dr
            c1 = node.c1 if (node.kind == "rows" or node.ca1) else node.c1 + dc
            c2 = node.c2 if (node.kind == "rows" or node.ca2) else node.c2 + dc
            if (
                r1 < 0
                or r2 >= MAXR
                or c1 < 0
                or c2 >= MAXC
                or r2 < 0
                or c2 < 0
                or r1 >= MAXR
                or c1 >= MAXC
            ):
                out.append(f"{pre}#REF!")
            elif node.kind == "cols":
                out.append(
                    f"{pre}{'$' if node.ca1 else ''}{col_name(c1)}:"
                    f"{'$' if node.ca2 else ''}{col_name(c2)}"
                )
            elif node.kind == "rows":
                out.append(
                    f"{pre}{'$' if node.ra1 else ''}{r1 + 1}:{'$' if node.ra2 else ''}{r2 + 1}"
                )
            else:
                c1_s = f"{'$' if node.ca1 else ''}{col_name(c1)}{'$' if node.ra1 else ''}{r1 + 1}"
                c2_s = f"{'$' if node.ca2 else ''}{col_name(c2)}{'$' if node.ra2 else ''}{r2 + 1}"
                out.append(f"{pre}{c1_s}:{c2_s}")
    return "".join(out)


def _cell_formula(
    f_el: ET.Element, r: int, c: int, shared: dict[str, tuple[int, int, str, Any, Any]]
) -> str | None:
    """Return the formula text of a ``<c><f>`` element.

    Shared formulas (``t="shared"``) store their text only on the master cell; every other
    cell in the group carries just ``si``. Those cells get the master formula translated by
    their offset from the master, caching a compiled template per group so large fills
    translate without re-parsing or copying the AST.
    """
    text = (f_el.text or "").strip().lstrip("=")
    if _attr(f_el, "t") != "shared":
        return text or None
    si = _attr(f_el, "si")
    if text:
        if si is not None:
            ast, compiled = _compile_shared_formula(text)
            shared[si] = (r, c, text, ast, compiled)
        return text
    master = shared.get(si) if si is not None else None
    if master is None:
        return None
    mr, mc, mtext, master_ast, compiled = master
    dr = r - mr
    dc = c - mc
    if dr == 0 and dc == 0:
        return mtext
    if compiled is not None:
        return _eval_compiled_shared(compiled, dr, dc)
    if master_ast is not None:
        from atboffice.modules.spreadsheet.calc.parser import to_text
        from atboffice.modules.spreadsheet.calc.references import shift

        try:
            return to_text(shift(master_ast, dr, dc))
        except Exception:
            return mtext
    return translate(mtext, dr, dc)


_COL_INDEX_CACHE: dict[str, int] = {}


def _parse_cell_fast(ref: str) -> tuple[int, int] | None:
    """Parse an A1-style cell reference into zero-based ``(row, col)`` without dict allocation."""
    n = len(ref)
    if n < 2:
        return None
    i = 0
    while i < n and "A" <= ref[i] <= "Z":
        i += 1
    if i == 0 or i >= n:
        parsed = parse_cell(ref)
        return (parsed["r"], parsed["c"]) if parsed else None
    row_str = ref[i:]
    if not row_str.isdigit():
        parsed = parse_cell(ref)
        return (parsed["r"], parsed["c"]) if parsed else None
    col_str = ref[:i]
    c = _COL_INDEX_CACHE.get(col_str)
    if c is None:
        val = 0
        for ch in col_str:
            val = val * 26 + (ord(ch) - 64)
        c = val - 1
        if len(_COL_INDEX_CACHE) < 32768:
            _COL_INDEX_CACHE[col_str] = c
    r = int(row_str) - 1
    if r < 0 or c < 0:
        return None
    return (r, c)


def _bulk_add_merges(sheet: SheetDataModel, rects: list[tuple[int, int, int, int]]) -> None:
    """Add parsed merge rectangles to ``sheet`` in O(M) time while preserving overlap semantics."""
    if not rects:
        return
    if sheet.merges or len(rects) <= 32:
        for r1, c1, r2, c2 in rects:
            sheet.add_merge(r1, c1, r2, c2)
        return

    norm = [
        (
            r1 if r1 <= r2 else r2,
            c1 if c1 <= c2 else c2,
            r2 if r1 <= r2 else r1,
            c2 if c1 <= c2 else c1,
        )
        for r1, c1, r2, c2 in rects
    ]
    active = [True] * len(norm)
    occupied: dict[tuple[int, int], int] = {}
    large_indices: list[int] = []

    for idx, (r1, c1, r2, c2) in enumerate(norm):
        for lj in large_indices:
            if not active[lj]:
                continue
            lr1, lc1, lr2, lc2 = norm[lj]
            if r1 <= lr2 and r2 >= lr1 and c1 <= lc2 and c2 >= lc1:
                active[lj] = False

        area = (r2 - r1 + 1) * (c2 - c1 + 1)
        if area > 4096:
            for prev_idx in range(idx):
                if not active[prev_idx]:
                    continue
                pr1, pc1, pr2, pc2 = norm[prev_idx]
                if r1 <= pr2 and r2 >= pr1 and c1 <= pc2 and c2 >= pc1:
                    active[prev_idx] = False
            large_indices.append(idx)
        else:
            for rr in range(r1, r2 + 1):
                for cc in range(c1, c2 + 1):
                    prev = occupied.get((rr, cc))
                    if prev is not None and active[prev]:
                        active[prev] = False
                    occupied[(rr, cc)] = idx

    sheet.dirty = True
    sheet.merges.extend(rect for idx, rect in enumerate(norm) if active[idx])


def _resolve_rel_path(base_file: str, target: str) -> str:
    """Normalize relative target path against base file directory in zip archive."""
    target_clean = target.replace("\\", "/")
    if target_clean.startswith("/"):
        return target_clean.lstrip("/")

    base_parts = base_file.split("/")
    base_parts.pop()  # remove file name

    for seg in target_clean.split("/"):
        if seg == "..":
            if base_parts:
                base_parts.pop()
        elif seg and seg != ".":
            base_parts.append(seg)

    return "/".join(base_parts)


def _parse_rels(zip_file: zipfile.ZipFile, rels_path: str) -> dict[str, tuple[str, str]]:
    """Parse a .rels XML relationship file into {rel_id: (rel_type, target_path)}."""
    rels: dict[str, tuple[str, str]] = {}
    try:
        content = zip_file.read(rels_path)
    except KeyError:
        return rels

    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return rels

    # "_rels/.rels" describes the package root; "dir/_rels/part.xml.rels" describes
    # "dir/part.xml". Targets resolve relative to the source part's directory.
    if rels_path.lstrip("/") == "_rels/.rels":
        base_dir = ""
    else:
        base_dir = rels_path.replace("_rels/", "").rsplit(".rels", 1)[0]
    for rel in _find_children(root, "Relationship"):
        r_id = _attr(rel, "Id")
        r_type = _attr(rel, "Type", "") or ""
        r_target = _attr(rel, "Target")
        target_mode = _attr(rel, "TargetMode", "Internal")

        if r_id and r_target:
            clean_type = r_type.rsplit("/", 1)[-1]
            if target_mode == "External" or r_target.startswith("#"):
                resolved_target = r_target  # outside the package, or a place in the workbook
            else:
                resolved_target = _resolve_rel_path(base_dir, r_target)
            rels[r_id] = (clean_type, resolved_target)

    return rels


class SharedString(str):
    """String subclass that optionally carries parsed RichTextRun formatting."""

    rich_runs: list[RichTextRun] | None = None


def _parse_rpr(
    rpr_el: ET.Element | None,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Parse <rPr> font and style properties for a rich text run."""
    props: dict[str, Any] = {}
    if rpr_el is None:
        return props

    font_el = _find_child(rpr_el, "rFont")
    if font_el is None:
        font_el = _find_child(rpr_el, "name")
    if font_el is not None:
        val = _attr(font_el, "val")
        if val:
            props["font_family"] = val

    sz_el = _find_child(rpr_el, "sz")
    if sz_el is not None:
        val = _attr(sz_el, "val")
        if val:
            try:
                props["font_size"] = float(val)
            except ValueError:
                logger.debug("Ignoring malformed font size", exc_info=True)

    b_el = _find_child(rpr_el, "b")
    if b_el is not None:
        val = _attr(b_el, "val")
        props["bold"] = val is None or val.strip().lower() in ("1", "true")

    i_el = _find_child(rpr_el, "i")
    if i_el is not None:
        val = _attr(i_el, "val")
        props["italic"] = val is None or val.strip().lower() in ("1", "true")

    u_el = _find_child(rpr_el, "u")
    if u_el is not None:
        val = _attr(u_el, "val")
        u_val = val if val is not None else "single"
        if u_val != "none":
            props["underline"] = True
            props["underline_style"] = u_val

    strike_el = _find_child(rpr_el, "strike")
    if strike_el is not None:
        val = _attr(strike_el, "val")
        props["strike"] = val is None or val.strip().lower() in ("1", "true")

    color_el = _find_child(rpr_el, "color")
    if color_el is not None:
        col, col_spec = _parse_color_and_spec(color_el, theme_colors, palette)
        if col:
            props["fg_color"] = col
        if col_spec is not None:
            props["fg_color_spec"] = col_spec

    va_el = _find_child(rpr_el, "vertAlign")
    if va_el is not None:
        val = _attr(va_el, "val")
        if val and val.strip().lower() != "baseline":
            props["vert_align"] = val.strip().lower()

    return props


def _parse_rich_runs(
    container_el: ET.Element,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
) -> tuple[str, list[RichTextRun] | None]:
    """Parse child <r> elements from <si> or <is> into (full_text, runs_list)."""
    runs = _find_children(container_el, "r")
    if not runs:
        t_el = _find_child(container_el, "t")
        text = _unescape_xml_text(t_el.text or "") if t_el is not None else ""
        return text, None

    parts: list[str] = []
    rich_runs: list[RichTextRun] = []
    has_any_styling = False

    for r_el in runs:
        t_el = _find_child(r_el, "t")
        run_text = _unescape_xml_text(t_el.text or "") if t_el is not None else ""
        parts.append(run_text)

        rpr_el = _find_child(r_el, "rPr")
        props = _parse_rpr(rpr_el, theme_colors, palette)
        if props:
            has_any_styling = True

        rich_runs.append(
            RichTextRun(
                text=run_text,
                font_family=props.get("font_family"),
                font_size=props.get("font_size"),
                bold=props.get("bold"),
                italic=props.get("italic"),
                underline=props.get("underline"),
                underline_style=props.get("underline_style"),
                strike=props.get("strike"),
                fg_color=props.get("fg_color"),
                fg_color_spec=props.get("fg_color_spec"),
                vert_align=props.get("vert_align"),
            )
        )

    full_text = "".join(parts)
    return full_text, rich_runs if (rich_runs and has_any_styling) else None


def _parse_shared_strings(
    zip_file: zipfile.ZipFile,
    sst_path: str,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
) -> list[str]:
    """Parse xl/sharedStrings.xml into a list of strings."""
    sst: list[str] = []
    try:
        content = zip_file.read(sst_path)
    except KeyError:
        return sst

    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return sst

    for si in _find_children(root, "si"):
        text, runs = _parse_rich_runs(si, theme_colors, palette)
        s = SharedString(text)
        if runs:
            s.rich_runs = runs
        sst.append(s)

    return sst


def _parse_color_and_spec(
    el: ET.Element | None,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
    auto: str | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    """Extract resolved '#RRGGBB' color and original OOXML color spec from element."""
    spec = parse_color_element(el)
    if spec is None:
        return None, None
    resolved = resolve_color_spec(spec, theme_colors=theme_colors, palette=palette, auto=auto)
    return resolved, spec


def _parse_color(
    el: ET.Element | None,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
    auto: str | None = None,
) -> str | None:
    """Resolve SpreadsheetML color element (theme > rgb > indexed + tint) to '#RRGGBB'."""
    resolved, _ = _parse_color_and_spec(el, theme_colors=theme_colors, palette=palette, auto=auto)
    return resolved


def _parse_border_side(
    side_el: ET.Element | None,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
) -> BorderStyle | None:
    """Parse single border side element (left, right, top, bottom, etc.)."""
    if side_el is None:
        return None
    style = _attr(side_el, "style")
    if not style or style == "none":
        return None
    col, col_spec = _parse_color_and_spec(_find_child(side_el, "color"), theme_colors, palette)
    return BorderStyle(style=style, color=col, color_spec=col_spec)


def _parse_cell_gradient(
    el: ET.Element | None, theme_colors: Sequence[str], palette: Sequence[str]
) -> dict[str, Any] | None:
    """``<gradientFill>`` as ``CellData.gradient``; None without at least one colour."""
    if el is None:
        return None

    def number(owner: ET.Element, name: str) -> float:
        try:
            value = float(_attr(owner, name, "0") or "0")
        except ValueError:
            return 0.0
        return value if math.isfinite(value) else 0.0

    stops = []
    for stop in _find_children(el, "stop"):
        color, spec = _parse_color_and_spec(_find_child(stop, "color"), theme_colors, palette)
        if color:
            stops.append((max(0.0, min(1.0, number(stop, "position"))), color, spec))
    if not stops:
        return None
    return {
        "type": "path" if _attr(el, "type") == "path" else "linear",
        **{name: number(el, name) for name in ("degree", "left", "right", "top", "bottom")},
        "stops": stops,
    }


class StyleBundle(list):
    """List of FormatDelta objects with attached dxfs."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.dxfs: list[dict[str, Any]] = []
        self.table_styles: list[dict[str, Any]] = []
        #: Whether the workbook's default font is its theme's body font.
        self.body_font_default = False


def _norm_hex(col: str | None) -> str | None:
    """Normalize color hex to standard #RRGGBB."""
    return normalize_hex_color(col)


def _parse_dxf(
    dxf_el: ET.Element, active_theme: Sequence[str] | None, active_palette: Sequence[str] | None
) -> dict[str, Any]:
    """What a ``<dxf>`` (or the ``<x14:dxf>`` inside a rule) changes about a cell."""
    d_info: dict[str, Any] = {}
    nf_el = _find_child(dxf_el, "numFmt")
    if nf_el is not None and (code := _attr(nf_el, "formatCode")):
        d_info["number_format"] = code
    f_el = _find_child(dxf_el, "font")
    if f_el is not None:
        b_el = _find_child(f_el, "b")
        if b_el is not None:
            val = _attr(b_el, "val")
            d_info["bold"] = val is None or val in ("1", "true")
        i_el = _find_child(f_el, "i")
        if i_el is not None:
            val = _attr(i_el, "val")
            d_info["italic"] = val is None or val in ("1", "true")
        c_el = _find_child(f_el, "color")
        if c_el is not None:
            fg_hex, fg_spec = _parse_color_and_spec(c_el, active_theme, active_palette)
            d_info["fg_color"] = fg_hex
            d_info["fg_color_spec"] = fg_spec
    fill_el = _find_child(dxf_el, "fill")
    if fill_el is not None:
        pf = _find_child(fill_el, "patternFill")
        if pf is not None:
            fg_hex, fg_spec = _parse_color_and_spec(
                _find_child(pf, "fgColor"), active_theme, active_palette
            )
            bg_hex, bg_spec = _parse_color_and_spec(
                _find_child(pf, "bgColor"), active_theme, active_palette
            )
            d_info["bg_color"] = fg_hex if fg_spec is not None else bg_hex
            d_info["bg_color_spec"] = fg_spec if fg_spec is not None else bg_spec
            pt = _attr(pf, "patternType")
            if pt:
                d_info["pattern_type"] = pt
    border_el = _find_child(dxf_el, "border")
    if border_el is not None:
        d_borders: dict[str, BorderStyle] = {}
        for side in ("left", "right", "top", "bottom", "horizontal", "vertical"):
            bs = _parse_border_side(_find_child(border_el, side), active_theme, active_palette)
            if bs is not None:
                d_borders[side] = bs
        if d_borders:
            d_info["borders"] = d_borders
    return d_info


def _parse_styles(
    zip_file: zipfile.ZipFile,
    styles_path: str,
    theme_colors: list[str] | None = None,
    palette: list[str] | None = None,
    workbook: WorkbookModel | None = None,
) -> list[FormatDelta]:
    """Parse xl/styles.xml into a list of FormatDelta objects indexed by xfId."""
    deltas = StyleBundle()
    try:
        content = zip_file.read(styles_path)
    except KeyError:
        deltas.append(FormatDelta())
        return deltas

    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        deltas.append(FormatDelta())
        return deltas

    active_theme = list(theme_colors) if theme_colors else list(DEFAULT_THEME_COLORS)
    active_palette = list(palette) if palette else list(DEFAULT_INDEXED_PALETTE)

    # 0. Optional custom colors (<colors><indexedColors> / 2006 preview <themeColors>)
    colors_el = _find_child(root, "colors")
    if colors_el is not None:
        if "http://schemas.microsoft.com/office/excel/2006/2" in root.tag:
            tc_el = _find_child(colors_el, "themeColors")
            if tc_el is not None:
                for idx, rgb_el in enumerate(_find_children(tc_el, "rgbColor")):
                    rgb_val = _attr(rgb_el, "rgb")
                    norm = normalize_hex_color(rgb_val)
                    if norm and idx < len(active_theme):
                        active_theme[idx] = norm
                if workbook is not None:
                    workbook.theme_colors = list(active_theme)

        idx_colors_el = _find_child(colors_el, "indexedColors")
        if idx_colors_el is not None:
            for idx, rgb_el in enumerate(_find_children(idx_colors_el, "rgbColor")):
                rgb_val = _attr(rgb_el, "rgb")
                norm = normalize_hex_color(rgb_val)
                if norm and idx < len(active_palette):
                    # Excel ignores the alpha byte of palette entries: "00C0C0C0" (as
                    # written by POI and old converters) is an opaque silver.
                    active_palette[idx] = f"#{norm[-6:]}"
            if workbook is not None:
                workbook.indexed_palette = list(active_palette)

    # 1. Number formats
    num_fmts: dict[int, str] = dict(BUILTIN_NUMFMTS)
    num_fmts_el = _find_child(root, "numFmts")
    if num_fmts_el is not None:
        for nf in _find_children(num_fmts_el, "numFmt"):
            fid = _attr(nf, "numFmtId")
            code = _attr(nf, "formatCode")
            if fid is not None and code is not None:
                try:
                    num_fmts[int(fid)] = code
                except ValueError:
                    logger.debug("Ignoring malformed number format id", exc_info=True)

    # 2. Fonts
    fonts: list[dict[str, any]] = []
    fonts_el = _find_child(root, "fonts")
    if fonts_el is not None:
        for f in _find_children(fonts_el, "font"):
            font_info: dict[str, any] = {}
            name_el = _find_child(f, "name")
            if name_el is None:
                name_el = _find_child(f, "rFont")
            if name_el is not None and _attr(name_el, "val"):
                font_info["name"] = _attr(name_el, "val")
            font_info["scheme"] = _attr(_find_child(f, "scheme"), "val")
            sz_el = _find_child(f, "sz")
            if sz_el is not None and _attr(sz_el, "val"):
                try:
                    font_info["sz"] = int(float(_attr(sz_el, "val")))
                except ValueError:
                    logger.debug("Ignoring malformed font size", exc_info=True)
            b_el = _find_child(f, "b")
            if b_el is not None:
                val = _attr(b_el, "val")
                font_info["b"] = val is None or val in ("1", "true")
            i_el = _find_child(f, "i")
            if i_el is not None:
                val = _attr(i_el, "val")
                font_info["i"] = val is None or val in ("1", "true")
            u_el = _find_child(f, "u")
            if u_el is not None:
                u_val = _attr(u_el, "val", "single")
                font_info["u"] = u_val != "none"
                font_info["u_style"] = u_val
            strike_el = _find_child(f, "strike")
            if strike_el is not None:
                val = _attr(strike_el, "val")
                font_info["strike"] = val is None or val in ("1", "true")
            c_el = _find_child(f, "color")
            if c_el is not None:
                col, col_spec = _parse_color_and_spec(c_el, active_theme, active_palette)
                if col:
                    font_info["color"] = col
                if col_spec is not None:
                    font_info["color_spec"] = col_spec
            fonts.append(font_info)

    # 3. Fills
    fills: list[dict[str, any]] = []
    fills_el = _find_child(root, "fills")
    if fills_el is not None:
        for fill_el in _find_children(fills_el, "fill"):
            fill_info: dict[str, any] = {}
            pf = _find_child(fill_el, "patternFill")
            if pf is not None:
                ptype = _attr(pf, "patternType")
                if ptype and ptype != "none":
                    fill_info["pattern"] = ptype
                    fg_hex, fg_spec = _parse_color_and_spec(
                        _find_child(pf, "fgColor"), active_theme, active_palette
                    )
                    bg_hex, bg_spec = _parse_color_and_spec(
                        _find_child(pf, "bgColor"), active_theme, active_palette
                    )
                    if ptype == "solid":
                        fill_info["bg_color"] = fg_hex if fg_spec is not None else bg_hex
                        fill_info["bg_color_spec"] = fg_spec if fg_spec is not None else bg_spec
                    else:
                        fill_info["pattern_color"] = fg_hex
                        fill_info["pattern_color_spec"] = fg_spec
                        fill_info["bg_color"] = bg_hex
                        fill_info["bg_color_spec"] = bg_spec
            gradient = _parse_cell_gradient(
                _find_child(fill_el, "gradientFill"), active_theme, active_palette
            )
            if gradient is not None:
                fill_info["pattern"] = "gradient"
                fill_info["gradient"] = gradient
            fills.append(fill_info)

    # 4. Borders
    borders: list[dict[str, BorderStyle | None]] = []
    borders_el = _find_child(root, "borders")
    if borders_el is not None:
        for b_el in _find_children(borders_el, "border"):
            b_info = {
                "top": _parse_border_side(_find_child(b_el, "top"), active_theme, active_palette),
                "bottom": _parse_border_side(
                    _find_child(b_el, "bottom"), active_theme, active_palette
                ),
                "left": _parse_border_side(_find_child(b_el, "left"), active_theme, active_palette),
                "right": _parse_border_side(
                    _find_child(b_el, "right"), active_theme, active_palette
                ),
            }
            # One line style serves both diagonals; the flags say which are drawn.
            diagonal = _parse_border_side(
                _find_child(b_el, "diagonal"), active_theme, active_palette
            )
            for name, flag in (("diag_up", "diagonalUp"), ("diag_down", "diagonalDown")):
                b_info[name] = diagonal if _attr(b_el, flag) in ("1", "true") else None
            borders.append(b_info)

    # 5. Cell formats (<cellXfs>)
    cell_xfs_el = _find_child(root, "cellXfs")
    if cell_xfs_el is not None:
        for xf in _find_children(cell_xfs_el, "xf"):
            delta = FormatDelta()
            # Font
            font_id_str = _attr(xf, "fontId")
            if font_id_str is not None:
                try:
                    fid = int(font_id_str)
                    if 0 <= fid < len(fonts):
                        finfo = fonts[fid]
                        if "name" in finfo:
                            delta.font_family = finfo["name"]
                        if not deltas:
                            deltas.body_font_default = finfo["scheme"] == "minor"
                        if "sz" in finfo:
                            delta.font_size = finfo["sz"]
                        if "b" in finfo:
                            delta.bold = finfo["b"]
                        if "i" in finfo:
                            delta.italic = finfo["i"]
                        if "u" in finfo:
                            delta.underline = finfo["u"]
                            delta.underline_style = finfo.get("u_style", "single")
                        if "strike" in finfo:
                            delta.strike = finfo["strike"]
                        if "color" in finfo:
                            delta.fg_color = finfo["color"]
                        if "color_spec" in finfo:
                            delta.fg_color_spec = finfo["color_spec"]
                except ValueError:
                    logger.debug("Ignoring malformed font id", exc_info=True)

            # Fill
            fill_id_str = _attr(xf, "fillId")
            if fill_id_str is not None:
                try:
                    fill_id = int(fill_id_str)
                    if 0 <= fill_id < len(fills):
                        fl = fills[fill_id]
                        if fl.get("bg_color") is not None:
                            delta.bg_color = fl["bg_color"]
                        if fl.get("bg_color_spec") is not None:
                            delta.bg_color_spec = fl["bg_color_spec"]
                        if fl.get("pattern_color") is not None:
                            delta.pattern_color = fl["pattern_color"]
                        if fl.get("pattern_color_spec") is not None:
                            delta.pattern_color_spec = fl["pattern_color_spec"]
                        if "pattern" in fl:
                            delta.pattern = fl["pattern"]
                        if "gradient" in fl:
                            delta.gradient = fl["gradient"]
                except ValueError:
                    logger.debug("Ignoring malformed fill id", exc_info=True)

            # Border
            border_id_str = _attr(xf, "borderId")
            if border_id_str is not None:
                try:
                    bid = int(border_id_str)
                    if 0 <= bid < len(borders):
                        bdata = borders[bid]
                        delta.border_top = bdata["top"]
                        delta.border_bottom = bdata["bottom"]
                        delta.border_left = bdata["left"]
                        delta.border_right = bdata["right"]
                        delta.border_diag_up = bdata["diag_up"]
                        delta.border_diag_down = bdata["diag_down"]
                except ValueError:
                    logger.debug("Ignoring malformed border id", exc_info=True)

            # Number Format
            num_fmt_id_str = _attr(xf, "numFmtId")
            if num_fmt_id_str is not None:
                try:
                    nf_id = int(num_fmt_id_str)
                    delta.format_code = num_fmts.get(nf_id, "General")
                except ValueError:
                    logger.debug("Ignoring malformed number format id", exc_info=True)

            # Alignment
            align_el = _find_child(xf, "alignment")
            if align_el is not None:
                h = _attr(align_el, "horizontal")
                if h and h != "general":
                    delta.align_h = h
                v = _attr(align_el, "vertical")
                if v and v != "bottom":
                    delta.align_v = v
                wrap = _attr(align_el, "wrapText")
                if wrap in ("1", "true"):
                    delta.wrap_text = True
                shrink = _attr(align_el, "shrinkToFit")
                if shrink in ("1", "true"):
                    delta.shrink_to_fit = True
                rot = _attr(align_el, "textRotation")
                if rot:
                    try:
                        delta.text_rotation = int(rot)
                    except ValueError:
                        logger.debug("Ignoring malformed text rotation", exc_info=True)
                indent = _attr(align_el, "indent")
                if indent:
                    try:
                        delta.indent = int(indent)
                    except ValueError:
                        logger.debug("Ignoring malformed indent", exc_info=True)
                ro = _attr(align_el, "readingOrder")
                if ro == "1":
                    delta.text_direction = "ltr"
                elif ro == "2":
                    delta.text_direction = "rtl"
                elif ro == "0":
                    delta.text_direction = "context"

            if (_attr(xf, "quotePrefix") or "0") in ("1", "true"):
                delta.quote_prefix = True
            deltas.append(delta)

    # 6. Differential formats (<dxfs>)
    dxfs_el = _find_child(root, "dxfs")
    if dxfs_el is not None:
        for dxf_el in _find_children(dxfs_el, "dxf"):
            deltas.dxfs.append(_parse_dxf(dxf_el, active_theme, active_palette))

    # 7. Custom table styles (<tableStyles>)
    deltas.table_styles = parse_table_styles(root)
    if workbook is not None and deltas.table_styles:
        workbook.extra["table_styles"] = deltas.table_styles

    if not deltas:
        deltas.append(FormatDelta())

    return deltas


def _parse_cell_value(val_str: str | None, cell_type: str | None, sst: list[str]) -> any:
    """Parse string text from cell according to OOXML type code."""
    if cell_type == "s":
        if val_str is None or not val_str.strip():
            return ""
        try:
            idx = int(val_str)
            return sst[idx] if 0 <= idx < len(sst) else ""
        except ValueError:
            return ""

    if cell_type == "b":
        return val_str in ("1", "true")

    if cell_type in ("str", "inlineStr"):
        return _unescape_xml_text(val_str or "")

    if cell_type == "e":
        return val_str or "#ERROR!"

    if cell_type == "d":
        return val_str or ""

    # Default: numeric
    if val_str is None or val_str == "":
        return None

    try:
        if "." in val_str or "e" in val_str.lower():
            return float(val_str)
        return int(val_str)
    except ValueError:
        return _unescape_xml_text(val_str)


def _parse_int_attr(element: ET.Element | None, name: str) -> int | None:
    """Return attribute ``name`` as a positive int, or None when missing/invalid."""
    raw = _attr(element, name)
    if not raw:
        return None
    try:
        val = int(float(raw))
    except ValueError:
        return None
    return val if val > 0 else None


def _parse_sheet_view_state(sv_el: ET.Element, sheet: SheetDataModel) -> None:
    """Fill ``sheet.view_state`` from a ``<sheetView>`` element (ledger/js/xlsx-read.js:591)."""
    vs = sheet.view_state
    vs.show_grid_lines = _attr(sv_el, "showGridLines", "1") not in ("0", "false")
    vs.show_formulas = _attr(sv_el, "showFormulas", "0") in ("1", "true")
    vs.show_zeros = _attr(sv_el, "showZeros", "1") not in ("0", "false")
    vs.show_headers = _attr(sv_el, "showRowColHeaders", "1") not in ("0", "false")
    view = _attr(sv_el, "view", "normal")
    vs.view = view if view in ("normal", "pageBreakPreview", "pageLayout") else "normal"
    zoom = _parse_int_attr(sv_el, "zoomScale")
    if vs.view == "pageBreakPreview":
        zoom = _parse_int_attr(sv_el, "zoomScaleSheetLayoutView") or zoom or 60
    if zoom is not None:
        vs.zoom_scale = zoom
        sheet.extra["zoom"] = zoom
    vs.source_zoom = (vs.view, vs.zoom_scale)
    vs.source_attrs = {
        name: value for name in SHEET_VIEW_KEPT_ATTRS if (value := _attr(sv_el, name))
    }
    vs.top_left_cell = _attr(sv_el, "topLeftCell") or None

    # The selection belonging to the active pane wins; otherwise the last one.
    sels = _find_children(sv_el, "selection")
    pane_el = _find_child(sv_el, "pane")
    remember_panes(vs, pane_el, sels, _attr)
    if sels:
        sel_el = sels[active_selection(vs.source_selections, _attr(pane_el, "activePane"))]
        vs.active_cell = _attr(sel_el, "activeCell") or None
        vs.sqref = _attr(sel_el, "sqref") or vs.active_cell


def _read_custom_views(
    wb_root: ET.Element, wb: WorkbookModel, sheet_entries: list[tuple[str, Any, dict[str, Any]]]
) -> None:
    """Assemble View > Custom Views from workbook.xml and each sheet's part (#768)."""
    from atboffice.modules.spreadsheet.models.custom_views import CustomView

    cwv_el = _find_child(wb_root, "customWorkbookViews")
    id_to_name = {meta.get("sheet_id"): name for name, _part, meta in sheet_entries}
    views = []
    for el in _find_children(cwv_el, "customWorkbookView"):
        name = _attr(el, "name") or ""
        guid = (_attr(el, "guid") or "").upper()
        if not name or not guid:
            continue
        view = CustomView(
            name=name, guid=guid, active_sheet=id_to_name.get(_attr(el, "activeSheetId"))
        )
        for sheet in wb.sheets:
            sheet_view = (sheet.extra.get("custom_sheet_views") or {}).get(guid)
            if sheet_view is not None:
                view.sheets[sheet.name] = sheet_view
        views.append(view)
    for sheet in wb.sheets:
        sheet.extra.pop("custom_sheet_views", None)
    if views:
        wb.extra["custom_views"] = views


def _parse_breaks(breaks_el: ET.Element | None) -> list[int]:
    """Return sorted break ids of ``<rowBreaks>``/``<colBreaks>`` (first index of the next page)."""
    out: set[int] = set()
    for brk in _find_children(breaks_el, "brk"):
        val = _parse_int_attr(brk, "id")
        if val is not None:
            out.add(val)
    return sorted(out)


def _est_text_width_pt(text: str, font_size: float) -> float:
    """Estimate single-line text width in points for CJK and ASCII characters."""
    w = 0.0
    for ch in text:
        w += font_size * (1.05 if ord(ch) >= 0x2E80 else 0.56)
    return w


# Advance widths of ASCII 32-126 in Arial, in thousandths of an em.
_ARIAL_WIDTHS = (
    *(278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278),
    *(556,) * 10,
    *(278, 278, 584, 584, 584, 556, 1015),
    *(667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833),
    *(722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611),
    *(278, 278, 278, 469, 556, 333),
    *(556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833),
    *(556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500),
    *(334, 260, 334, 584),
)
# Faces no wider than Arial.
_ARIAL_WIDE = frozenset({"arial", "calibri", "aptos narrow", "helvetica"})
# Faces where every one of these characters is half an em wide.
_HALF_EM = frozenset({"宋体", "simsun", "新宋体", "nsimsun"})


def _fits_on_one_line(text: str, family: str, size: float, bold: bool, avail_pt: float) -> bool:
    """Whether ASCII text surely fits a wrapped cell without wrapping (#989).

    The estimate below takes 0.56 em for any character, too much for text full of commas
    and brackets, and gave its row a second line. False where the widths are not known.
    """
    if not all(" " <= ch <= "~" for ch in text):
        return False
    name = family.strip().lower()
    if name in _ARIAL_WIDE:
        em = sum(_ARIAL_WIDTHS[ord(ch) - 32] for ch in text) / 1000
    elif name in _HALF_EM:
        em = len(text) * 0.5
    else:
        return False
    return em * size * (1.1 if bold else 1.0) <= avail_pt


def _shown_number(cell: Any, value: float) -> tuple[str, bool]:
    """A number as its cell shows it, and whether that text can wrap (#1153).

    Excel breaks a number at the line breaks of its format, or between the words a format
    adds to it. The number itself, or a date, stays on one line however narrow the cell.
    """
    code = display_format(cell.format_code or "General")
    try:
        text = format_value(value, code).text.strip(" ")
    except (ValueError, ArithmeticError):
        logger.debug("Could not format %r as %r", value, code, exc_info=True)
        return str(value), False
    words = " " in text and any(ch.isalpha() for ch in text) and not _is_date_format(code)
    return text, words


def _whole_sheet_style_row_px(
    root: ET.Element, default_height: str | None, style_deltas: list[FormatDelta]
) -> int:
    """Row height of a style given to every column of the sheet, or 0 (#989).

    An empty row is as tall as the fonts of its columns need. Excel states that height as
    the sheet's default; it measures it again, so the font's own height counts here.
    """
    cols_el = _find_child(root, "cols")
    for col_el in _find_children(cols_el, "col") if cols_el is not None else ():
        try:
            if int(_attr(col_el, "min") or 0) != 1 or int(_attr(col_el, "max") or 0) < 16384:
                continue
            style = style_deltas[int(_attr(col_el, "style") or 0)]
            stated = float(default_height or 0)
        except (IndexError, ValueError):
            logger.debug("Ignoring malformed whole-sheet column style", exc_info=True)
            continue
        if style.font_family and style.font_size:
            return int(round(min(stated, font_row_pt(style.font_family, style.font_size)) / 0.75))
    return 0


def _auto_fit_loaded_rows(
    sheet: SheetDataModel,
    def_family: str,
    def_size: float,
    base_row_pt: float,
    explicit_custom_rows: set[int],
    def_row_family: str | None = None,
) -> None:
    """Estimate row heights for non-custom rows with large fonts, wrapped lines, or zeroHeight."""
    if not sheet.cells or max((r for r, _ in sheet.cells), default=0) > 20000:
        return

    row_max_px: dict[int, int] = {}
    zero_h = sheet.geometry.zero_height
    hidden_rows = sheet.geometry.hidden_rows
    merge_by_anchor = {(m[0], m[1]): m for m in sheet.merges}
    # Excel leaves merged cells out of a row's automatic height: every cell of a merge
    # spanning rows, and the covered (non-anchor) cells of a one-row merge.
    skip_spans: dict[int, list[tuple[int, int, bool]]] = {}
    for m in sheet.merges:
        r1, c1, r2, c2 = m[0], m[1], m[2], m[3]
        if r2 - r1 > 20000:
            continue
        for mr in range(r1, r2 + 1):
            skip_spans.setdefault(mr, []).append((c1, c2, r1 == r2))

    def _in_merge(r: int, c: int) -> bool:
        for c1, c2, one_row in skip_spans.get(r, ()):
            if c1 <= c <= c2 and not (one_row and c == c1):
                return True
        return False

    for (r, c), cell in sheet.cells.items():
        if r in explicit_custom_rows or r in hidden_rows:
            continue
        if skip_spans and _in_merge(r, c):
            continue

        fam = cell.font_family or def_family
        sz = float(cell.font_size or def_size)
        if cell.rich_runs:
            for run in cell.rich_runs:
                if run.font_size is not None and float(run.font_size) > sz:
                    sz = float(run.font_size)
                    if run.font_family:
                        fam = run.font_family

        val = cell.get_display_value()
        has_val = val is not None and val != ""
        if not has_val:
            if sz <= def_size:
                continue
            need_pt = font_row_pt(fam, sz)
        else:
            text = str(val)
            rot = cell.text_rotation or 0
            if not (zero_h or sz > def_size or cell.wrap_text or rot or "\n" in text):
                continue

            merge = merge_by_anchor.get((r, c))
            if merge is None and sheet.merges and (cell.wrap_text or rot or "\n" in text):
                merge = sheet.get_merge_range(r, c)
            if merge is not None:
                r1, c1, r2, c2 = merge
                is_vert_merge = r1 != r2
                col_px = sum(sheet.geometry.col_size(mc) for mc in range(c1, c2 + 1))
            else:
                is_vert_merge = False
                col_px = sheet.geometry.col_size(c)

            avail_pt = max(6.0, (col_px - 6) * 0.75)
            wraps = cell.wrap_text
            if isinstance(val, (int, float)) and not isinstance(val, bool) and (wraps or rot):
                text, words = _shown_number(cell, val)
                if not wraps:
                    text = text.replace("\n", "")
                wraps = wraps and words
            if wraps and not is_vert_merge:
                lines = sum(
                    1
                    if not p or _fits_on_one_line(p, fam, sz, cell.bold, avail_pt)
                    else max(1, math.ceil(_est_text_width_pt(p, sz) / avail_pt))
                    for p in text.split("\n")
                )
            elif "\n" in text and not is_vert_merge:
                lines = text.count("\n") + 1
            else:
                lines = 1

            rot_pt = 0.0
            if rot and not is_vert_merge:
                if rot == 255:
                    stacked = max(1, len(text.replace("\n", "")))
                    rot_pt = stacked * (sz * 1.2) + 4.0
                else:
                    angle = rot if rot <= 90 else (rot - 90)
                    rad = math.radians(max(0, min(90, angle)))
                    max_w_pt = max(
                        (_est_text_width_pt(p, sz) for p in text.split("\n")),
                        default=0.0,
                    )
                    rot_pt = (
                        max_w_pt * abs(math.sin(rad))
                        + (lines * sz * 1.25) * abs(math.cos(rad))
                        + 4.0
                    )

            row_fam = def_row_family if def_row_family and fam == def_family else fam
            base_pt = font_row_pt(row_fam, sz)
            if zero_h:
                base_pt = max(base_pt, base_row_pt)
            need_pt = max(base_pt, lines * (sz * 1.25) + 4.0) if lines > 1 else base_pt
            need_pt = max(need_pt, rot_pt)

        need_px = int(round(need_pt / 0.75))
        current_px = 0 if zero_h else sheet.geometry.row_size(r)
        if need_px > current_px and need_px > row_max_px.get(r, 0):
            row_max_px[r] = need_px

    if row_max_px:
        for r, px in row_max_px.items():
            sheet.geometry.set_row_height(r, px)
            record_auto(sheet, r, px)


def _grow_stored_rows(sheet: SheetDataModel) -> None:
    """Show automatic rows as tall as Excel measures them on this screen (#920).

    The file's own height text is kept, so saving does not change it.
    """
    stored = sheet.extra.get(STORED) or {}
    if screen_scale() == 1.0 or not stored:
        return
    heights = sheet.geometry.custom_row_heights
    for (r, _c), cell in sheet.cells.items():
        px, text, fixed = stored.get(r, (0, "", True))
        if fixed or heights.get(r) != px:
            continue
        grown = taller_row_pt(cell.font_family, cell.font_size, float(text))
        grown_px = int(round(grown / 0.75))
        if grown_px > px:
            sheet.geometry.set_row_height(r, grown_px)
            record_stored(sheet, r, grown_px, text, fixed=False)
    _shrink_stored_rows(sheet, stored)


def _shrink_stored_rows(sheet: SheetDataModel, stored: dict[int, tuple[int, str, bool]]) -> None:
    """Show automatic rows Excel measures shorter on this screen at that height (#967)."""
    heights = sheet.geometry.custom_row_heights
    # Only rows with such a font at its cached height are looked at cell by cell.
    rows = {
        r
        for (r, _c), cell in sheet.cells.items()
        if (kept := stored.get(r)) is not None
        and not kept[2]
        and heights.get(r) == kept[0]
        and shorter_row_pt([(cell.font_family, cell.font_size)], float(kept[1])) is not None
    }
    if not rows:
        return
    # A merge over rows does not count for their automatic height.
    tall = [m for m in sheet.merges if m[0] != m[2]]
    fonts: dict[int, set[tuple[str | None, float | None]]] = {r: set() for r in rows}
    for (r, c), cell in sheet.cells.items():
        if r not in rows or any(m[0] <= r <= m[2] and m[1] <= c <= m[3] for m in tall):
            continue
        if cell.wrap_text or cell.text_rotation or "\n" in str(cell.value or ""):
            fonts.pop(r)  # as tall as its text, whatever the font
            rows.discard(r)
            continue
        fonts[r].add((cell.font_family, cell.font_size))
        fonts[r].update(
            (run.font_family or cell.font_family, run.font_size or cell.font_size)
            for run in cell.rich_runs or ()
        )
    for r, row_fonts in fonts.items():
        text = stored[r][1]
        shorter = shorter_row_pt(row_fonts, float(text))
        if shorter is not None:
            px = int(round(shorter / 0.75))
            sheet.geometry.set_row_height(r, px)
            record_stored(sheet, r, px, text, fixed=False)


_RE_EMPTY_CELL_SAMPLE = re.compile(rb'<c\s+r="[A-Z]+\d+"\s+s="(\d+)"\s*/>')
_RE_CELL_MISSING_R = re.compile(rb"<c(?=[\s/>])(?![^>]*\br=)")


def _strip_massive_empty_cells(
    content: bytes,
    undecorated_s_bytes: set[bytes],
) -> bytes:
    """Drop self-closing empty undecorated ``<c>`` tags from multi-MB sheets before XML parse.

    Only runs when ``content`` exceeds 1 MB, contains no CDATA sections, and every ``<c>``
    carries an explicit ``r`` attribute, preserving ``curr_c`` numbering and all cell data.
    """
    if len(content) <= 1_000_000 or b"<![CDATA[" in content:
        return content
    if _RE_CELL_MISSING_R.search(content):
        return content

    # Collect dominant undecorated style IDs from a sample across the sheet so the regex
    # alternation stays tiny and runs at pure C speed.
    sample = content[:524_288]
    if len(content) > 1_048_576:
        mid = len(content) // 2
        sample = sample + content[mid : mid + 262_144]
    matched_ids = sorted(
        {
            m.group(1)
            for m in _RE_EMPTY_CELL_SAMPLE.finditer(sample)
            if m.group(1) in undecorated_s_bytes
        },
        key=int,
    )[:64]

    if matched_ids:
        alt = b"|".join(matched_ids)
        if b"customFormat" not in content:
            pat = re.compile(rb'<c\s+r="[A-Z]+\d+"(?:\s+s="(?:' + alt + rb')")?\s*/>')
        else:
            pat = re.compile(rb'<c\s+r="[A-Z]+\d+"\s+s="(?:' + alt + rb')"\s*/>')
        return pat.sub(b"", content)
    if b"customFormat" not in content:
        pat = re.compile(rb'<c\s+r="[A-Z]+\d+"\s*/>')
        return pat.sub(b"", content)
    return content


def _parse_worksheet(
    zip_file: zipfile.ZipFile,
    sheet_path: str,
    sheet: SheetDataModel,
    sst: list[str],
    style_deltas: list[FormatDelta],
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
    theme_fmt: Mapping[str, list[Any]] | None = None,
    aliased_xfs: frozenset[int] = frozenset(),
    hans_body_face: str = "",
) -> None:
    """Parse a single worksheet XML part into SheetDataModel.

    ``aliased_xfs`` are cell formats that look like an earlier format to the model (they
    differ only in attributes it does not keep, such as ``pivotButton``); the cells that
    use them are recorded so a save writes the same format back.
    """
    try:
        content = zip_file.read(sheet_path)
    except KeyError:
        return

    style_has_decor = [
        bool(
            d.bg_color
            or d.bg_color_spec
            or d.pattern
            or d.pattern_color
            or d.border_top
            or d.border_bottom
            or d.border_left
            or d.border_right
            or d.border_diag_up
            or d.border_diag_down
        )
        for d in style_deltas
    ]
    if len(content) > 1_000_000:
        undecorated_s_bytes = {
            str(idx).encode("ascii")
            for idx, has_decor in enumerate(style_has_decor)
            if not has_decor
        }
        content = _strip_massive_empty_cells(content, undecorated_s_bytes)

    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return

    if _clean_tag(root.tag) == "chartsheet":
        sheet.extra["sheet_kind"] = "chartsheet"

    # 0. Sheet properties & Protection
    spr = _find_child(root, "sheetPr")
    outline_pr = _find_child(spr, "outlinePr") if spr is not None else None
    if outline_pr is not None:
        sheet.extra["outline_pr"] = {_clean_tag(k): v for k, v in outline_pr.attrib.items()}
    tab_rgb = _attr(_find_child(spr, "tabColor"), "rgb") if spr is not None else None
    if tab_rgb and len(tab_rgb) >= 6:
        sheet.extra["tab_color"] = "#" + tab_rgb[-6:].upper()
        sheet.extra["tab_color_loaded"] = sheet.extra["tab_color"]
    if spr is not None:
        c_name = _attr(spr, "codeName")
        if c_name:
            sheet.code_name = c_name
            sheet.extra["code_name"] = c_name

    ranges_el = _find_child(root, "protectedRanges")
    if ranges_el is not None:
        sheet.edit_ranges = edit_ranges.from_attributes(
            {_clean_tag(k): v for k, v in el.attrib.items()}
            for el in _find_children(ranges_el, "protectedRange")
        )
        sheet.extra["edit_ranges_loaded"] = edit_ranges.to_xml(sheet.edit_ranges)
    sp = _find_child(root, "sheetProtection")
    if sp is not None:
        raw_sp = dict(sp.attrib)
        sheet.protection = dict(raw_sp)
        # A chart sheet locks its "content" where a worksheet locks the "sheet".
        lock = "content" if sheet.is_chartsheet else "sheet"
        sheet.protection["enabled"] = raw_sp.get(lock, "0") in ("1", "true")
        sheet.protection["locked"] = sheet.protection["enabled"]
        sheet.protection["attrs"] = dict(raw_sp)
        sheet.extra["protection"] = dict(raw_sp)

    scs = _find_child(root, "scenarios")
    if scs is not None:
        scenarios = []
        for sc in _find_children(scs, "scenario"):
            values = {
                (_attr(ic, "r") or ""): (_attr(ic, "val") or "")
                for ic in _find_children(sc, "inputCells")
                if _attr(ic, "r")
            }
            scenarios.append(
                {
                    "name": _attr(sc, "name") or "",
                    "changing_cells": ",".join(values),
                    "comment": _attr(sc, "comment") or "",
                    "prevent_changes": (_attr(sc, "locked") or "0") in ("1", "true"),
                    "hide": (_attr(sc, "hidden") or "0") in ("1", "true"),
                    "values": values,
                }
            )
        if scenarios:
            sheet.extra["scenarios"] = scenarios

    af = _find_child(root, "autoFilter")
    if af is not None:
        sheet.extra["auto_filter_xml"] = ET.tostring(af, encoding="utf-8").decode("utf-8")
        ref_str = _attr(af, "ref")
        if ref_str:
            rg = parse_range(ref_str)
            if rg is not None:
                from atboffice.modules.spreadsheet.models.filter_model import AutoFilter

                sheet.auto_filter = AutoFilter(
                    r1=rg["r1"],
                    c1=rg["c1"],
                    r2=rg["r2"],
                    c2=rg["c2"],
                    cols=_filter_columns(af),
                    sort_cols=sort_columns(af, rg["c1"]),
                )
            else:
                sheet.auto_filter = None
        else:
            sheet.auto_filter = None

    # 0b. Sheet Views (freeze panes, zoom, gridlines, view mode, selection)
    svs_el = _find_child(root, "sheetViews")
    if svs_el is not None:
        sv_el = _find_child(svs_el, "sheetView")
        if sv_el is not None:
            _parse_sheet_view_state(sv_el, sheet)
            pane_el = _find_child(sv_el, "pane")
            if pane_el is not None:
                p_state = _attr(pane_el, "state", "split")
                xs_str = _attr(pane_el, "xSplit", "0")
                ys_str = _attr(pane_el, "ySplit", "0")
                if p_state in ("frozen", "frozenSplit"):
                    try:
                        sheet.freeze_cols = max(0, int(float(xs_str or 0)))
                        sheet.freeze_rows = max(0, int(float(ys_str or 0)))
                    except ValueError:
                        logger.debug("Ignoring malformed freeze pane split", exc_info=True)
                    sheet.view_state.pane_top_left_cell = _attr(pane_el, "topLeftCell") or None
                elif p_state == "split":
                    try:
                        x_split = float(xs_str or 0)
                        y_split = float(ys_str or 0)
                    except ValueError:
                        logger.debug("Ignoring malformed split pane coordinates", exc_info=True)
                    else:
                        if x_split > 0 or y_split > 0:
                            sheet.extra["split_pane"] = {
                                "x_split": x_split,
                                "y_split": y_split,
                                "top_left_cell": _attr(pane_el, "topLeftCell"),
                                "active_pane": _attr(pane_el, "activePane"),
                            }

    # 0b1. View > Custom Views: this sheet's part of each named view, by guid.
    csv_el = _find_child(root, "customSheetViews")
    if csv_el is not None:
        from atboffice.modules.spreadsheet.models.custom_views import parse_custom_sheet_view

        parsed_views = {}
        for cv_el in _find_children(csv_el, "customSheetView"):
            guid, sheet_view = parse_custom_sheet_view(cv_el, _attr, _find_child)
            if guid:
                parsed_views[guid.upper()] = sheet_view
        if parsed_views:
            sheet.extra["custom_sheet_views"] = parsed_views

    # 0b2. Stored manual page breaks (<rowBreaks>/<colBreaks>)
    sheet.view_state.row_breaks = _parse_breaks(_find_child(root, "rowBreaks"))
    sheet.view_state.col_breaks = _parse_breaks(_find_child(root, "colBreaks"))

    # 0b3. File > Page Setup (printOptions, pageMargins, pageSetup, headerFooter)
    _read_page_setup(root, sheet)

    # 0c. Sheet format (default row height & default col width). Both follow the workbook
    # default font (cellXfs[0]); a stored defaultRowHeight only counts with customHeight=1.
    def_font = style_deltas[0] if style_deltas else None
    def_family = getattr(def_font, "font_family", None) or "Calibri"
    def_size = getattr(def_font, "font_size", None) or 11.0
    mdw = excel_mdw(def_family, def_size)
    sheet.extra["excel_mdw"] = mdw
    row_family = body_row_face(def_family, hans_body_face)
    row_h_px = int(round(font_row_pt(row_family, def_size) / 0.75))
    def_col_w: float | None = None
    base_col_w: float | None = None
    # Column headers are as tall as a row of the default font, whatever the sheet's rows are.
    sheet.extra["header_row_height"] = row_h_px
    sheet.extra["row_header_px"] = row_header_px(def_family, def_size)
    sheet.extra["pivot_indent_px"] = pivot_indent_px(row_family)
    zero_height = False
    sfp = _find_child(root, "sheetFormatPr")
    if sfp is not None:
        zero_height = _attr(sfp, "zeroHeight") in ("1", "true")
        def_row_h = _attr(sfp, "defaultRowHeight")
        fixed_h = _attr(sfp, "customHeight") in ("1", "true")
        if def_row_h and (fixed_h or zero_height):
            try:
                def_pt = float(def_row_h)
                if not fixed_h:
                    def_pt = taller_row_pt(def_family, def_size, def_pt)
                # points to pixels: pt * 96 / 72 = pt / 0.75
                h_px = int(round(def_pt / 0.75))
                if h_px > 0:
                    row_h_px = h_px
            except ValueError:
                logger.debug("Ignoring malformed default row height", exc_info=True)
        try:
            def_col_w = float(_attr(sfp, "defaultColWidth") or "")
            sheet.extra["default_col_width"] = def_col_w
        except ValueError:
            def_col_w = None
        try:
            base_col_w = float(_attr(sfp, "baseColWidth") or "")
        except ValueError:
            base_col_w = None
        if not fixed_h and not zero_height:
            row_h_px = max(row_h_px, _whole_sheet_style_row_px(root, def_row_h, style_deltas))
    base_row_pt = float(row_h_px) * 0.75
    if zero_height:
        sheet.geometry.zero_height = True
        sheet.geometry.default_row_height = 0
        sheet.extra["default_row_height"] = 0
    elif row_h_px > 0:
        sheet.geometry.default_row_height = row_h_px
        sheet.extra["default_row_height"] = row_h_px
    sheet.geometry.default_col_width = default_col_px(mdw, def_col_w, base_col_w)

    # 1. Custom column widths, hidden columns, and column style ranges
    col_style_ranges: list[tuple[int, int, int]] = []
    cols_el = _find_child(root, "cols")
    if cols_el is not None:
        width_texts = sheet.extra.setdefault(COL_WIDTH_TEXT, {})
        for col_el in _find_children(cols_el, "col"):
            min_c_str = _attr(col_el, "min")
            max_c_str = _attr(col_el, "max")
            width_str = _attr(col_el, "width")
            hidden = _attr(col_el, "hidden") in ("1", "true")
            col_style_str = _attr(col_el, "style")
            col_outline_str = _attr(col_el, "outlineLevel")

            if min_c_str and max_c_str:
                try:
                    c1 = max(0, int(min_c_str) - 1)
                    c2 = max(c1, int(max_c_str) - 1)
                    w_px = width_to_px(float(width_str), mdw) if width_str else None
                    col_outline = 0
                    if col_outline_str:
                        try:
                            col_outline = max(0, int(col_outline_str))
                        except ValueError:
                            col_outline = 0

                    if col_style_str:
                        try:
                            cs_idx = int(col_style_str)
                            if 0 <= cs_idx < len(style_deltas):
                                cs_c2 = min(c2, sheet.geometry.max_cols - 1)
                                col_style_ranges.append((c1, cs_c2, cs_idx))
                                sheet.extra.setdefault("xlsx_col_xfs", []).append(
                                    (c1, cs_c2, cs_idx)
                                )
                                cs_fill = style_deltas[cs_idx].bg_color
                                if cs_fill:
                                    sheet.col_fills.append((c1, cs_c2, cs_fill))
                        except ValueError:
                            logger.debug("Ignoring malformed column style index", exc_info=True)

                    for c in range(c1, min(c2 + 1, sheet.geometry.max_cols)):
                        if w_px is not None:
                            sheet.geometry.set_col_width(c, w_px)
                            width_texts[c] = (max(0, w_px), str(width_str).strip())
                        if hidden:
                            sheet.geometry.hidden_cols.add(c)
                        if col_outline > 0:
                            sheet.extra.setdefault("outline_cols", {})[c] = col_outline
                except ValueError:
                    logger.debug("Ignoring malformed column range", exc_info=True)

    # 2. Sheet data (rows and cells)
    explicit_custom_rows: set[int] = set()
    sd_el = _find_child(root, "sheetData")
    if sd_el is not None:
        row_elements = _find_children(sd_el, "row")
        total_c_elems = sum(len(row_el) for row_el in row_elements)
        # Massive sparse/legacy workbooks often serialize millions of empty formatted <c> cells
        # across rows; skip empty cells that carry neither content nor visible border/fill.
        skip_undecorated_empty = total_c_elems > 20_000

        num_styles = len(style_deltas)
        undecorated_s_strs = {
            str(idx) for idx, has_decor in enumerate(style_has_decor) if not has_decor
        }
        style_idx_by_str = {str(idx): idx for idx in range(num_styles)}
        ns_prefix = root.tag[: root.tag.index("}") + 1] if "}" in root.tag else ""
        c_tag = ns_prefix + "c"
        v_tag = ns_prefix + "v"
        f_tag = ns_prefix + "f"
        is_tag = ns_prefix + "is"
        style_template_dicts: list[dict[str, Any] | None] = [None] * num_styles
        base_cell_tmpl = CellData(
            font_family=sheet.default_font_family,
            font_size=sheet.default_font_size,
        )
        apply_delta_to = sheet.apply_delta_to

        def _get_style_template_dict(idx: int) -> dict[str, Any]:
            tdict = style_template_dicts[idx]
            if tdict is None:
                tmpl = apply_delta_to(copy.copy(base_cell_tmpl), style_deltas[idx])
                tdict = tmpl.__dict__
                style_template_dicts[idx] = tdict
            return tdict

        curr_r = 0
        shared_formulas: dict[str, tuple[int, int, str, Any, Any]] = {}
        sheet_cells = sheet.cells
        use_iterchildren = hasattr(sd_el, "iterchildren")
        for row_el in row_elements:
            r_str = row_el.get("r")
            if r_str is None and row_el.attrib:
                r_str = _attr(row_el, "r")
            if r_str:
                try:
                    curr_r = int(r_str) - 1
                except ValueError:
                    logger.debug("Ignoring malformed row number", exc_info=True)

            fixed_height = (row_el.get("customHeight") or _attr(row_el, "customHeight")) in (
                "1",
                "true",
            )
            ht_str = row_el.get("ht") or _attr(row_el, "ht")
            if ht_str:
                try:
                    # points to pixels like ledger/js M.ptToPx: round(pt * 96 / 72)
                    ht_px = int(round(float(ht_str) / 0.75))
                    sheet.geometry.set_row_height(curr_r, ht_px)
                    record_stored(sheet, curr_r, max(0, ht_px), ht_str.strip(), fixed=fixed_height)
                    explicit_custom_rows.add(curr_r)
                except (ValueError, OverflowError):
                    logger.debug("Ignoring malformed row height", exc_info=True)

            if fixed_height:
                explicit_custom_rows.add(curr_r)

            thick = "".join(
                f' {name}="1"'
                for name in ("thickTop", "thickBot")
                if row_el.get(name) in ("1", "true")
            )
            if thick:
                sheet.extra.setdefault(THICK, {})[curr_r] = thick

            if (row_el.get("hidden") or _attr(row_el, "hidden")) in ("1", "true"):
                sheet.geometry.hidden_rows.add(curr_r)
                saf = sheet.auto_filter
                if saf is not None and saf.cols and saf.r1 < curr_r <= saf.r2:
                    saf.filtered_rows.add(curr_r)  # hidden by the saved filter

            row_outline_str = row_el.get("outlineLevel") or _attr(row_el, "outlineLevel")
            if row_outline_str:
                try:
                    row_outline = int(row_outline_str)
                    if row_outline > 0:
                        sheet.extra.setdefault("outline_rows", {})[curr_r] = row_outline
                except ValueError:
                    logger.debug("Ignoring malformed row outline level", exc_info=True)

            row_style_idx: int | None = None
            row_has_decor = False
            row_s_str = row_el.get("s") or _attr(row_el, "s")
            if row_s_str and (row_el.get("customFormat") or _attr(row_el, "customFormat")) in (
                "1",
                "true",
            ):
                try:
                    rs = int(row_s_str)
                    if 0 <= rs < num_styles:
                        row_style_idx = rs
                        sheet.extra.setdefault("xlsx_row_xfs", {})[curr_r] = rs
                        row_formats = sheet.extra.setdefault("xlsx_row_formats", {})
                        if rs not in row_formats:  # what new cells in the row start from
                            row_formats[rs] = CellData(**_get_style_template_dict(rs))
                        row_has_decor = style_has_decor[rs]
                        rs_fill = style_deltas[rs].bg_color
                        if rs_fill:
                            sheet.row_fills[curr_r] = rs_fill
                except ValueError:
                    logger.debug("Ignoring malformed row style index", exc_info=True)

            curr_c = -1
            skipped_ref: str | None = None
            c_iter = row_el.iterchildren(c_tag) if use_iterchildren else row_el
            for c_el in c_iter:
                if (
                    not use_iterchildren
                    and c_el.tag != c_tag
                    and not c_el.tag.endswith("}c")
                    and c_el.tag != "c"
                ):
                    continue

                has_children = len(c_el) > 0
                style_idx_str = c_el.get("s")

                if not has_children and (
                    not style_idx_str
                    or (
                        skip_undecorated_empty
                        and (
                            style_idx_str in undecorated_s_strs
                            or (style_idx_str not in style_idx_by_str and not row_has_decor)
                        )
                    )
                ):
                    skip_r = c_el.get("r")
                    if skip_r is not None:
                        skipped_ref = skip_r
                    elif skipped_ref is not None:
                        rc = _parse_cell_fast(skipped_ref)
                        curr_c = (rc[1] + 1) if rc is not None else (curr_c + 1)
                        skipped_ref = None
                    else:
                        curr_c += 1
                    continue

                ref = c_el.get("r")
                if ref:
                    skipped_ref = None
                    rc = _parse_cell_fast(ref)
                    if rc is not None:
                        r, c = rc
                    else:
                        r = curr_r
                        curr_c += 1
                        c = curr_c
                else:
                    if skipped_ref is not None:
                        rc = _parse_cell_fast(skipped_ref)
                        curr_c = (rc[1] + 1) if rc is not None else (curr_c + 1)
                        skipped_ref = None
                    else:
                        curr_c += 1
                    r = curr_r
                    c = curr_c

                curr_c = c
                s_idx = style_idx_by_str.get(style_idx_str) if style_idx_str else None
                cell_type = c_el.get("t")

                # Parse child elements (<f>, <v>, <is>) in a single pass
                formula_el = None
                v_el = None
                is_el = None
                if has_children:
                    for ch in c_el:
                        ch_tag = ch.tag
                        if ch_tag == v_tag or ch_tag == "v" or ch_tag.endswith("}v"):
                            v_el = ch
                        elif ch_tag == f_tag or ch_tag == "f" or ch_tag.endswith("}f"):
                            formula_el = ch
                        elif ch_tag == is_tag or ch_tag == "is" or ch_tag.endswith("}is"):
                            is_el = ch

                formula_str: str | None = None
                if formula_el is not None:
                    formula_str = _cell_formula(formula_el, r, c, shared_formulas)
                    if formula_str and formula_el.get("t") == "array":
                        sheet.extra.setdefault(FILE_ARRAYS, {})[(r, c)] = (
                            formula_el.get("ref") or cell_name(r, c),
                            formula_str,
                        )
                        if c_el.get("cm"):
                            sheet.extra.setdefault(DYNAMIC_ARRAYS, set()).add((r, c))

                val_str: str | None = None
                cell_rich_runs: list[RichTextRun] | None = None
                if cell_type == "inlineStr":
                    if is_el is not None:
                        val_str, cell_rich_runs = _parse_rich_runs(is_el, theme_colors, palette)
                        parsed_value: Any = val_str
                    else:
                        parsed_value = ""
                else:
                    if v_el is not None:
                        val_str = v_el.text
                    if v_el is None and formula_str is None:
                        parsed_value = None  # no value stored: a blank cell, whatever its type
                    else:
                        parsed_value = _parse_cell_value(val_str, cell_type, sst)
                    if (
                        cell_type == "s"
                        and isinstance(parsed_value, SharedString)
                        and parsed_value.rich_runs
                    ):
                        cell_rich_runs = parsed_value.rich_runs

                # Skip completely empty cells without formula or style
                if parsed_value is None and formula_str is None and not style_idx_str:
                    continue

                if s_idx is None:
                    if row_style_idx is not None:
                        s_idx = row_style_idx
                    elif col_style_ranges:
                        for cs_c1, cs_c2, cs_idx in reversed(col_style_ranges):
                            if cs_c1 <= c <= cs_c2:
                                s_idx = cs_idx
                                break
                if s_idx is None and num_styles:
                    s_idx = 0

                if (
                    skip_undecorated_empty
                    and parsed_value is None
                    and formula_str is None
                    and cell_rich_runs is None
                    and (s_idx is None or not style_has_decor[s_idx])
                ):
                    continue

                cached_val = parsed_value if formula_str is not None else None
                if s_idx is not None:
                    cell = CellData.__new__(CellData)
                    cell.__dict__ = _get_style_template_dict(s_idx).copy()
                    cell.value = parsed_value
                    cell.formula = formula_str
                    cell.cached_value = cached_val
                    cell.rich_runs = cell_rich_runs
                else:
                    cell = CellData(
                        value=parsed_value,
                        formula=formula_str,
                        cached_value=cached_val,
                        rich_runs=cell_rich_runs,
                    )

                sheet_cells[(r, c)] = cell
                if s_idx in aliased_xfs:
                    sheet.extra.setdefault("xlsx_cell_xfs", {})[(r, c)] = s_idx

    adopt_file_arrays(sheet)

    # 3. Merged cells
    merges_el = _find_child(root, "mergeCells")
    if merges_el is not None:
        merge_rects: list[tuple[int, int, int, int]] = []
        for m_el in _find_children(merges_el, "mergeCell"):
            ref = m_el.attrib.get("ref") or _attr(m_el, "ref")
            if ref:
                rg = parse_range(ref)
                if rg:
                    merge_rects.append((rg["r1"], rg["c1"], rg["r2"], rg["c2"]))
        _bulk_add_merges(sheet, merge_rects)

    _auto_fit_loaded_rows(
        sheet, def_family, def_size, base_row_pt, explicit_custom_rows, row_family
    )
    _grow_stored_rows(sheet)

    # 4. Conditional Formatting (<conditionalFormatting>)
    dxfs = getattr(style_deltas, "dxfs", [])
    x14_bars = _x14_data_bars(root)
    for cf_el in _find_children(root, "conditionalFormatting"):
        sqref = _attr(cf_el, "sqref", "") or ""
        ranges: list[tuple[int, int, int, int]] = []
        for part in sqref.split():
            rg = parse_range(part)
            if rg:
                ranges.append((rg["r1"], rg["c1"], rg["r2"], rg["c2"]))
        rules: list[CFRule] = []
        for r_el in _find_children(cf_el, "cfRule"):
            rtype = _attr(r_el, "type", "cellIs")
            op = _attr(r_el, "operator")
            priority = 1
            try:
                priority = int(_attr(r_el, "priority", "1"))
            except ValueError:
                logger.debug("Ignoring malformed conditional format priority", exc_info=True)
            stop_if_true = _attr(r_el, "stopIfTrue") in ("1", "true")
            text_val = _attr(r_el, "text")
            formulas = [
                f.text.strip() for f in _find_children(r_el, "formula") if f.text is not None
            ]

            look: dict[str, Any] = {}
            dxf_id_str = _attr(r_el, "dxfId")
            if dxf_id_str is not None:
                try:
                    dxf_id = int(dxf_id_str)
                    if 0 <= dxf_id < len(dxfs):
                        look = _cf_look(dxfs[dxf_id])
                except ValueError:
                    logger.debug("Ignoring malformed differential format id", exc_info=True)

            # Color scale
            scale_rule = None
            cs_el = _find_child(r_el, "colorScale")
            if cs_el is not None:
                cfvos = []
                for vo_el in _find_children(cs_el, "cfvo"):
                    cfvos.append(CFVO(type=_attr(vo_el, "type", "min"), val=_attr(vo_el, "val")))
                colors = []
                color_specs = []
                for col_el in _find_children(cs_el, "color"):
                    c_val, c_spec = _parse_color_and_spec(col_el, theme_colors, palette)
                    colors.append(_norm_hex(c_val) or "#FFFFFF")
                    color_specs.append(c_spec)
                scale_rule = ColorScaleRule(cfvos=cfvos, colors=colors, color_specs=color_specs)

            # Data bar
            bar_rule = None
            db_el = _find_child(r_el, "dataBar")
            if db_el is not None:
                cfvos = []
                for vo_el in _find_children(db_el, "cfvo"):
                    cfvos.append(CFVO(type=_attr(vo_el, "type", "min"), val=_attr(vo_el, "val")))
                c_val, c_spec = _parse_color_and_spec(
                    _find_child(db_el, "color"), theme_colors, palette
                )
                color_hex = _norm_hex(c_val) or "#638EC6"
                min_len_attr = _attr(db_el, "minLength")
                max_len_attr = _attr(db_el, "maxLength")
                min_len = (
                    float(min_len_attr) / 100.0 if min_len_attr and min_len_attr.isdigit() else 0.1
                )
                max_len = (
                    float(max_len_attr) / 100.0 if max_len_attr and max_len_attr.isdigit() else 0.9
                )
                show_val = _attr(db_el, "showValue") not in ("0", "false")
                # Without an Excel 2010 extension the bar is drawn Excel 2007 style:
                # a gradient with no border.
                bar_rule = DataBarRule(
                    cfvos=cfvos,
                    color=color_hex,
                    color_spec=c_spec,
                    min_len=min_len,
                    max_len=max_len,
                    show_value=show_val,
                    border=False,
                    axis_position="none",
                )
                x14_el = x14_bars.get(_x14_rule_id(r_el) or "")
                if x14_el is not None:
                    _apply_x14_data_bar(bar_rule, x14_el, theme_colors, palette)

            # Icon set
            icon_rule = _parse_icon_set(_find_child(r_el, "iconSet"))

            above_avg_attr = _attr(r_el, "aboveAverage")
            above_avg = above_avg_attr != "0"
            equal_avg = _attr(r_el, "equalAverage") in ("1", "true")
            std_dev_attr = _attr(r_el, "stdDev")
            std_dev = int(std_dev_attr) if std_dev_attr and std_dev_attr.isdigit() else None
            rank_attr = _attr(r_el, "rank")
            rank = int(rank_attr) if rank_attr and rank_attr.isdigit() else 10
            bottom = _attr(r_el, "bottom") in ("1", "true")
            percent = _attr(r_el, "percent") in ("1", "true")

            rule = CFRule(
                type=rtype,
                operator=op,
                formula=formulas,
                text=text_val,
                priority=priority,
                stop_if_true=stop_if_true,
                **look,
                color_scale=scale_rule,
                data_bar=bar_rule,
                icon_set=icon_rule,
                above_average=above_avg,
                equal_average=equal_avg,
                std_dev=std_dev,
                rank=rank,
                bottom=bottom,
                percent=percent,
            )
            rules.append(rule)

        cf = ConditionalFormat(sqref=sqref, ranges=ranges, rules=rules)
        sheet.add_conditional_format(cf)

    # 4b. x14 extension rules (2009 icon sets, rules that refer to other sheets)
    sheet.sparklines = _parse_sparklines(root, theme_colors, palette)
    if sheet.sparklines:
        sheet.extra["sparklines_loaded"] = sparklines.to_xml(sheet.sparklines)
    for cf in _parse_x14_formats(root, theme_colors, palette):
        sheet.add_conditional_format(cf)

    # 5. Data Validations (<dataValidations>)
    dvs_el = _find_child(root, "dataValidations")
    if dvs_el is not None:
        for dv_el in _find_children(dvs_el, "dataValidation"):
            v_type = _attr(dv_el, "type", "any")
            if v_type == "none":  # the file format's name for "any value"
                v_type = "any"
            op = _attr(dv_el, "operator", "between")
            allow_blank = _attr(dv_el, "allowBlank") not in ("0", "false")
            # ECMA-376 inverts the name: showDropDown="1" *suppresses* the in-cell list arrow.
            show_dropdown = _attr(dv_el, "showDropDown") not in ("1", "true")
            show_input_msg = _attr(dv_el, "showInputMessage") in ("1", "true")
            show_err_alert = _attr(dv_el, "showErrorMessage") not in ("0", "false")
            err_style = _attr(dv_el, "errorStyle", "stop")
            prompt_title = _unescape_xml_text(_attr(dv_el, "promptTitle", ""))
            prompt = _unescape_xml_text(_attr(dv_el, "prompt", ""))
            err_title = _unescape_xml_text(_attr(dv_el, "errorTitle", ""))
            err_msg = _unescape_xml_text(_attr(dv_el, "error", ""))
            sqref = _attr(dv_el, "sqref", "") or ""

            f1_el = _find_child(dv_el, "formula1")
            f2_el = _find_child(dv_el, "formula2")
            f1 = f1_el.text.strip() if f1_el is not None and f1_el.text else None
            f2 = f2_el.text.strip() if f2_el is not None and f2_el.text else None

            ranges = []
            for part in sqref.split():
                rg = parse_range(part)
                if rg:
                    ranges.append((rg["r1"], rg["c1"], rg["r2"], rg["c2"]))

            dv = DataValidation(
                type=v_type,
                operator=op,
                allow_blank=allow_blank,
                show_dropdown=show_dropdown,
                show_input_message=show_input_msg,
                input_title=prompt_title,
                input_message=prompt,
                show_error_alert=show_err_alert,
                error_style=err_style,
                error_title=err_title,
                error_message=err_msg,
                formula1=f1,
                formula2=f2,
                sqref=sqref,
                ranges=ranges,
            )
            sheet.add_data_validation(dv)

    # 5b. Excel tables (ListObjects). The default (cellXfs[0]) font colour is recorded so
    # the renderer can tell unformatted cells, which take the table font, from cells
    # with a deliberate font colour.
    if style_deltas and style_deltas[0].fg_color:
        sheet.extra["default_font_color"] = style_deltas[0].fg_color
    sheet_dir = sheet_path.rsplit("/", 1)[0] if "/" in sheet_path else ""
    sheet_file = sheet_path.rsplit("/", 1)[-1]
    ws_rels_path = (
        f"{sheet_dir}/_rels/{sheet_file}.rels" if sheet_dir else f"_rels/{sheet_file}.rels"
    )
    ws_rels = _parse_rels(zip_file, ws_rels_path)
    # Page Layout > Background: <picture r:id> names the tiled sheet background image.
    pic_el = _find_child(root, "picture")
    if pic_el is not None:
        pic_rid = next(
            (v for k, v in pic_el.attrib.items() if k == "id" or k.endswith("}id")), None
        )
        pic_target = ws_rels[pic_rid][1] if (pic_rid and pic_rid in ws_rels) else ""
        try:
            pic_data = zip_file.read(pic_target) if pic_target else b""
        except KeyError:
            pic_data = b""
        mime = image_mime(pic_data)
        if mime:
            sheet.extra["background"] = {"data": pic_data, "mime": mime}
    hl_container = _find_child(root, "hyperlinks")
    if hl_container is not None:
        for hl_el in _find_children(hl_container, "hyperlink"):
            ref_str = _attr(hl_el, "ref") or ""
            rid = next(
                (v for k, v in hl_el.attrib.items() if k == "id" or k.endswith("}id")),
                None,
            )
            target = ws_rels[rid][1] if (rid and rid in ws_rels) else ""
            location = _attr(hl_el, "location") or ""
            display = _attr(hl_el, "display") or ""
            tooltip = _attr(hl_el, "tooltip") or ""
            rg = parse_range(ref_str) if ref_str else None
            r = rg["r1"] if rg is not None else 0
            c = rg["c1"] if rg is not None else 0
            if not display and (r, c) in sheet.cells:
                display = str(sheet.cells[(r, c)].value or "")
            sheet.links.append(
                {
                    "r": r,
                    "c": c,
                    "ref": ref_str,
                    "target": target,
                    "location": location,
                    "display": display,
                    "tooltip": tooltip,
                }
            )
    parse_worksheet_tables(
        zip_file,
        root,
        sheet,
        ws_rels,
        theme_colors=theme_colors,
        custom_styles=getattr(style_deltas, "table_styles", None),
        dxfs=getattr(style_deltas, "dxfs", None),
    )
    pivot_parts = [t for typ, t in ws_rels.values() if typ == "pivotTable"]
    if pivot_parts:
        sheet.pivot_views = parse_pivot_views(zip_file, pivot_parts, theme_colors)

    # 6. Floating drawings
    _parse_worksheet_drawings(zip_file, sheet_path, sheet, theme_colors, theme_fmt=theme_fmt)
    number_objects(sheet.drawings)
    sheet.extra["xlsx_drawings_signature"] = drawings_signature(sheet.drawings)
    remember_drawings(sheet)
    try:
        sheet.form_controls = parse_form_controls(zip_file, sheet_path, root)
    except Exception:
        logger.warning("Could not read the form controls of %s", sheet_path, exc_info=True)

    # 7. Worksheet comments
    _parse_worksheet_comments(zip_file, sheet_path, sheet)
    sheet.extra["xlsx_comments_signature"] = comments_signature(sheet.comments)


def _parse_worksheet_drawings(
    zip_file: zipfile.ZipFile,
    sheet_path: str,
    sheet: SheetDataModel,
    theme_colors: Sequence[str] | None = None,
    theme_fmt: Mapping[str, list[Any]] | None = None,
) -> None:
    """Parse Drawings / Floating Objects associated with sheet_path."""
    sheet_dir = sheet_path.rsplit("/", 1)[0] if "/" in sheet_path else ""
    sheet_file = sheet_path.rsplit("/", 1)[-1]
    rels_path = f"{sheet_dir}/_rels/{sheet_file}.rels" if sheet_dir else f"_rels/{sheet_file}.rels"
    sheet_rels = _parse_rels(zip_file, rels_path)

    slicers: dict[str, SlicerInfo] | None = None
    drawing_path: str | None = None
    for _, (rel_type, target) in sheet_rels.items():
        if rel_type in ("drawing", "spreadsheetDrawing") or rel_type.endswith("/drawing"):
            drawing_path = target
            break

    if not drawing_path or drawing_path not in zip_file.namelist():
        return

    try:
        drw_content = zip_file.read(drawing_path)
        drw_root = ET.fromstring(drw_content)
    except (KeyError, ET.ParseError):
        return

    # Parse drawing rels for images
    drw_dir = drawing_path.rsplit("/", 1)[0] if "/" in drawing_path else ""
    drw_file = drawing_path.rsplit("/", 1)[-1]
    drw_rels_path = f"{drw_dir}/_rels/{drw_file}.rels" if drw_dir else f"_rels/{drw_file}.rels"
    drw_rels = _parse_rels(zip_file, drw_rels_path)

    if not hasattr(sheet, "drawings") or sheet.drawings is None:
        sheet.drawings = []

    drawing_ctx = DrawingContext(
        zip_file=zip_file,
        rels=drw_rels,
        theme=dml_theme_map(theme_colors),
        theme_fmt=theme_fmt,
    )

    anchor_els = [el for el in drw_root if _clean_tag(el.tag) in ANCHOR_TAGS]
    for file_anchor, anchor_el in enumerate(anchor_els):
        tag = _clean_tag(anchor_el.tag)
        abs_rect = (0, 0, 120, 80)
        if tag == "oneCellAnchor":
            anchor_type = AnchorType.ONE_CELL
            ext_el = _find_child(anchor_el, "ext")
            if ext_el is not None:
                cx_str = _attr(ext_el, "cx", "0")
                cy_str = _attr(ext_el, "cy", "0")
                try:
                    abs_w = max(4, int(cx_str) // 9525)
                    abs_h = max(4, int(cy_str) // 9525)
                    abs_rect = (0, 0, abs_w, abs_h)
                except ValueError:
                    logger.debug("Ignoring malformed drawing extent", exc_info=True)
        elif tag == "absoluteAnchor":
            anchor_type = AnchorType.ABSOLUTE
            pos_el = _find_child(anchor_el, "pos")
            ext_el = _find_child(anchor_el, "ext")
            pos_x = int(_attr(pos_el, "x", "0")) // 9525 if pos_el is not None else 0
            pos_y = int(_attr(pos_el, "y", "0")) // 9525 if pos_el is not None else 0
            abs_w = int(_attr(ext_el, "cx", "0")) // 9525 if ext_el is not None else 120
            abs_h = int(_attr(ext_el, "cy", "0")) // 9525 if ext_el is not None else 80
            abs_rect = (pos_x, pos_y, max(4, abs_w), max(4, abs_h))
        else:
            edit_as_str = _attr(anchor_el, "editAs", "twoCell")
            try:
                anchor_type = AnchorType(edit_as_str)
            except ValueError:
                anchor_type = AnchorType.TWO_CELL

        from_pt = CellAnchorPoint()
        from_el = _find_child(anchor_el, "from")
        if from_el is not None:
            c_el = _find_child(from_el, "col")
            co_el = _find_child(from_el, "colOff")
            r_el = _find_child(from_el, "row")
            ro_el = _find_child(from_el, "rowOff")
            from_pt.col = int(c_el.text) if c_el is not None and c_el.text else 0
            from_pt.col_off = (int(co_el.text) // 9525) if co_el is not None and co_el.text else 0
            from_pt.row = int(r_el.text) if r_el is not None and r_el.text else 0
            from_pt.row_off = (int(ro_el.text) // 9525) if ro_el is not None and ro_el.text else 0

        to_pt = CellAnchorPoint()
        to_el = _find_child(anchor_el, "to")
        if to_el is not None:
            c_el = _find_child(to_el, "col")
            co_el = _find_child(to_el, "colOff")
            r_el = _find_child(to_el, "row")
            ro_el = _find_child(to_el, "rowOff")
            to_pt.col = int(c_el.text) if c_el is not None and c_el.text else 0
            to_pt.col_off = (int(co_el.text) // 9525) if co_el is not None and co_el.text else 0
            to_pt.row = int(r_el.text) if r_el is not None and r_el.text else 0
            to_pt.row_off = (int(ro_el.text) // 9525) if ro_el is not None and ro_el.text else 0

        content_el = first_shape_element(anchor_el)
        if content_el is None:
            continue

        # twoCellAnchor places the object by its from/to cells; editAs only governs how it
        # reacts to later cell edits. The stored xfrm can be out of date, and Excel ignores
        # it (issue #848). The layer turns the cells into a size with the sheet geometry.
        anchor_resolved = tag != "twoCellAnchor" or anchor_type == AnchorType.TWO_CELL

        gf_el = content_el if _clean_tag(content_el.tag) == "graphicFrame" else None
        if gf_el is None:
            shape_obj = parse_shape_element(content_el, drawing_ctx)
            if shape_obj is None:
                continue
            shape_obj.anchor_type = anchor_type
            shape_obj.from_point = from_pt
            shape_obj.to_point = to_pt
            shape_obj.abs_rect = abs_rect
            shape_obj.anchor_resolved = anchor_resolved
            shape_obj.file_anchor = file_anchor
            shape_obj.z_index = len(sheet.drawings)
            sheet.drawings.append(shape_obj)

        elif (sl_name := slicer_name(gf_el)) is not None:
            if slicers is None:
                wb_rels = _parse_rels(zip_file, "xl/_rels/workbook.xml.rels")
                slicers = read_slicers(
                    zip_file,
                    [t for typ, t in sheet_rels.values() if typ == "slicer"],
                    {rid: target for rid, (_typ, target) in wb_rels.items()},
                    theme_colors,
                    BUILTIN_NUMFMTS,
                )
            nv_frame = _find_child(_find_child(gf_el, "nvGraphicFramePr"), "cNvPr")
            id_str = _attr(nv_frame, "id") if nv_frame is not None else ""
            sheet.drawings.append(
                FloatingObject(
                    id=int(id_str) if id_str and id_str.isdigit() else 1,
                    name=sl_name,
                    kind="slicer",
                    anchor_type=anchor_type,
                    from_point=from_pt,
                    to_point=to_pt,
                    abs_rect=abs_rect,
                    z_index=len(sheet.drawings),
                    anchor_resolved=anchor_resolved,
                    file_anchor=file_anchor,
                    hidden=read_hidden(gf_el),
                    slicer=slicers.get(sl_name) or SlicerInfo(caption=sl_name),
                )
            )
        elif frame_content(gf_el, "chart") is None:
            if tag == "twoCellAnchor":
                geom = sheet.geometry
                width = geom.col_pos(to_pt.col) + to_pt.col_off
                width -= geom.col_pos(from_pt.col) + from_pt.col_off
                height = geom.row_pos(to_pt.row) + to_pt.row_off
                height -= geom.row_pos(from_pt.row) + from_pt.row_off
            else:
                width, height = abs_rect[2:]
            frame_obj = parse_frame(gf_el, drawing_ctx, drawing_path, width, height)
            frame_obj.anchor_type = anchor_type
            frame_obj.from_point = from_pt
            frame_obj.to_point = to_pt
            frame_obj.abs_rect = abs_rect
            frame_obj.anchor_resolved = anchor_resolved
            frame_obj.file_anchor = file_anchor
            frame_obj.z_index = len(sheet.drawings)
            sheet.drawings.append(frame_obj)
        else:
            obj_id = 1
            obj_name = "Chart"
            chart_dict: dict[str, Any] | None = None
            uncached = False

            chart_link = read_hyperlink(gf_el, drw_rels)
            nv_gf = _find_child(gf_el, "nvGraphicFramePr")
            if nv_gf is not None:
                c_nv = _find_child(nv_gf, "cNvPr")
                if c_nv is not None:
                    id_val = _attr(c_nv, "id")
                    if id_val and id_val.isdigit():
                        obj_id = int(id_val)
                    obj_name = _attr(c_nv, "name", "Chart") or "Chart"

            graphic_el = _find_child(gf_el, "graphic")
            if graphic_el is not None:
                graphic_data = _find_child(graphic_el, "graphicData")
                if graphic_data is not None:
                    chart_el = _find_child(graphic_data, "chart")
                    if chart_el is not None:
                        r_id = _attr(chart_el, "id")
                        if not r_id:
                            for k, v in chart_el.attrib.items():
                                if k.endswith("}id") or k == "id":
                                    r_id = v
                                    break
                        if r_id and r_id in drw_rels:
                            chart_target = drw_rels[r_id][1]
                            if chart_target in zip_file.namelist():
                                try:
                                    from atboffice.modules.presentation.chart.io import (
                                        parse_chart_xml,
                                    )

                                    chart_bytes = zip_file.read(chart_target)
                                    accents = (
                                        list(theme_colors[4:10])
                                        if theme_colors and len(theme_colors) >= 10
                                        else None
                                    )
                                    parsed_chart = parse_chart_xml(
                                        chart_bytes,
                                        worksheet_defaults=True,
                                        theme_accents=accents,
                                        part_of=_chart_parts(zip_file, chart_target),
                                    )
                                    chart_dict = parsed_chart.to_dict()
                                    from atboffice.modules.spreadsheet.tools.chart_builder import (
                                        source_from_chart_xml,
                                    )

                                    source = source_from_chart_xml(chart_bytes, parsed_chart.kind)
                                    if source is not None:
                                        chart_dict["source"] = source
                                        uncached = b"Cache" not in chart_bytes
                                except Exception:
                                    logger.warning("Failed to parse chart XML %s", chart_target)

            obj = FloatingObject(
                id=obj_id,
                name=obj_name,
                kind="chart",
                hyperlink=chart_link,
                anchor_type=anchor_type,
                from_point=from_pt,
                to_point=to_pt,
                abs_rect=abs_rect,
                z_index=len(sheet.drawings),
                chart_data=chart_dict,
                anchor_resolved=anchor_resolved,
                file_anchor=file_anchor,
                hidden=read_hidden(gf_el),
            )
            sheet.drawings.append(obj)
            if uncached:
                sheet.extra.setdefault(_UNCACHED_CHARTS, []).append(chart_dict)


def _chart_parts(zip_file: zipfile.ZipFile, chart_part: str) -> Callable[[str], bytes | None]:
    """Reads the parts a chart names by relationship id, such as the shapes drawn on it."""

    def part_of(r_id: str) -> bytes | None:
        folder, name = chart_part.rsplit("/", 1)
        rel = _parse_rels(zip_file, f"{folder}/_rels/{name}.rels").get(r_id)
        if rel is None or rel[1] not in zip_file.namelist():
            return None
        return zip_file.read(rel[1])

    return part_of


#: ``sheet.extra`` key, while a workbook is read: its charts that store no numbers.
_UNCACHED_CHARTS = "uncached_charts"


def _fill_uncached_charts(wb: WorkbookModel) -> None:
    """Read the numbers of charts that store ranges only from the cells, as Excel does (#1151)."""
    from atboffice.modules.spreadsheet.tools.chart_builder import refresh_chart_data

    for sheet in wb.sheets:
        for chart in sheet.extra.pop(_UNCACHED_CHARTS, ()):
            try:
                refresh_chart_data(chart, wb, sheet)
            except Exception:  # the chart is shown empty; the workbook still opens
                logger.exception("A chart of %r could not be read from its cells", sheet.name)


def sort_columns(af: ET.Element, first_col: int) -> dict[int, bool]:
    """Columns an ``<autoFilter>``'s ``<sortState>`` sorts by: offset -> descending."""
    out: dict[int, bool] = {}
    for st in _find_children(af, "sortState"):
        for cond in _find_children(st, "sortCondition"):
            rg = parse_range(_attr(cond, "ref") or "")
            if rg is None or _attr(cond, "sortBy") not in (None, "value"):
                continue  # colour and icon sorts show no arrow
            out[rg["c1"] - first_col] = _attr(cond, "descending") in ("1", "true")
    return out


def _filter_columns(af: ET.Element) -> dict[int, Any]:
    """``<filterColumn>`` criteria of an ``<autoFilter>`` as ColumnFilter objects."""
    from atboffice.modules.spreadsheet.models.filter_model import ColumnFilter

    cols: dict[int, Any] = {}
    for fc in _find_children(af, "filterColumn"):
        try:
            col = int(_attr(fc, "colId") or "0")
        except ValueError:
            continue
        crit = ColumnFilter()
        filters = _find_child(fc, "filters")
        if filters is not None:
            crit.values = {_attr(f, "val") or "" for f in _find_children(filters, "filter")}
            crit.blank = (_attr(filters, "blank") or "0") in ("1", "true")
        custom = _find_child(fc, "customFilters")
        if custom is not None:
            crit.custom_list = [
                (_attr(cf, "operator") or "equal", _attr(cf, "val") or "")
                for cf in _find_children(custom, "customFilter")
            ]
            crit.custom_and = (_attr(custom, "and") or "0") in ("1", "true")
        top = _find_child(fc, "top10")
        if top is not None:
            crit.top10_top = (_attr(top, "top") or "1") in ("1", "true")
            crit.top10_percent = (_attr(top, "percent") or "0") in ("1", "true")
            try:
                crit.top10_val = int(float(_attr(top, "val") or "10"))
            except ValueError:
                crit.top10_val = 10
        if crit.has_criteria():
            cols[col] = crit
    return cols


_NOTE_VISIBLE_RE = re.compile(
    r"<x:Visible\s*/>|<x:Visible>True</x:Visible>|visibility:\s*visible", re.IGNORECASE
)


def comments_signature(comments: dict[Any, Any] | None) -> tuple[Any, ...]:
    """Return a hashable signature of worksheet comments for dirty-tracking on save."""
    if not comments:
        return ()
    return tuple(
        sorted(
            (
                r,
                c,
                getattr(cm, "text", ""),
                getattr(cm, "author", ""),
                bool(getattr(cm, "visible", False)),
            )
            for (r, c), cm in comments.items()
        )
    )


def _parse_worksheet_comments(
    zip_file: zipfile.ZipFile,
    sheet_path: str,
    sheet: SheetDataModel,
) -> None:
    """Parse comments and associated VML notes for sheet_path."""
    sheet_dir = sheet_path.rsplit("/", 1)[0] if "/" in sheet_path else ""
    sheet_file = sheet_path.rsplit("/", 1)[-1]
    rels_path = f"{sheet_dir}/_rels/{sheet_file}.rels" if sheet_dir else f"_rels/{sheet_file}.rels"
    sheet_rels = _parse_rels(zip_file, rels_path)

    comments_path = next(
        (target for kind, target in sheet_rels.values() if kind.endswith("comments")), None
    )
    vml_ids = [rid for rid, (kind, _t) in sheet_rels.items() if kind.endswith("vmlDrawing")]
    notes_id = notes_rel_id(zip_file.read(sheet_path), vml_ids) if vml_ids else None
    vml_path = sheet_rels[notes_id][1] if notes_id else None

    if not comments_path or comments_path not in zip_file.namelist():
        return

    try:
        c_content = zip_file.read(comments_path)
        c_root = ET.fromstring(c_content)
    except (KeyError, ET.ParseError):
        return

    # 1. Parse Authors
    authors: list[str] = []
    authors_el = _find_child(c_root, "authors")
    if authors_el is not None:
        for a_el in _find_children(authors_el, "author"):
            authors.append(a_el.text or "")

    # 2. Parse VML Note Visibility if available
    vml_visible_cells: set[tuple[int, int]] = set()
    vml_bytes: bytes | None = None
    if vml_path and vml_path in zip_file.namelist():
        try:
            vml_bytes = zip_file.read(vml_path)
            for cell, shape in note_shapes(vml_text(vml_bytes)).items():
                if _NOTE_VISIBLE_RE.search(shape):
                    vml_visible_cells.add(cell)
        except Exception:
            logger.warning("Could not read the VML comment shapes %s", vml_path, exc_info=True)

    # 3. Parse Comments
    cl_el = _find_child(c_root, "commentList")
    if cl_el is not None:
        for c_el in _find_children(cl_el, "comment"):
            ref = _attr(c_el, "ref")
            if not ref:
                continue
            parsed_loc = parse_cell(ref)
            if not parsed_loc:
                continue
            r, c = parsed_loc["r"], parsed_loc["c"]

            author_id_str = _attr(c_el, "authorId", "0")
            author = ""
            try:
                aid = int(author_id_str or 0)
                if 0 <= aid < len(authors):
                    author = authors[aid]
            except ValueError:
                logger.debug("Ignoring malformed comment author id", exc_info=True)

            text_parts: list[str] = []
            txt_el = _find_child(c_el, "text")
            if txt_el is not None:
                for elem in txt_el.iter():
                    if _clean_tag(elem.tag) == "t" and elem.text:
                        text_parts.append(elem.text)
            text = strip_author_prefix("".join(text_parts), author)
            is_visible = (r, c) in vml_visible_cells

            sheet.set_comment(r, c, text, author=author, visible=is_visible)
        attach_comment_sources(sheet.comments, c_content, vml_bytes)


class _PartNames(list[str]):
    """Entry names of a package; ``in`` also finds a part written in another case (#1151)."""

    def __init__(self, names: list[str], pkg: SourcePackage) -> None:
        super().__init__(names)
        self._exact = frozenset(names)
        self._pkg = pkg

    def __contains__(self, name: object) -> bool:
        return name in self._exact or (isinstance(name, str) and self._pkg.has_part(name))


class _PackageArchive:
    """Read-only ``zipfile.ZipFile`` look-alike over an already parsed SourcePackage.

    The parsing helpers only need ``read`` and ``namelist``. Serving them from the
    SourcePackage means the archive is inflated once, under the package size limits.
    Parts are found whatever the case of their name, as OPC requires.
    """

    def __init__(self, pkg: SourcePackage) -> None:
        self._pkg = pkg
        self._names = _PartNames([pkg.zip_name(p) for p in pkg.parts()], pkg)
        self._lookup = {name: part for name, part in zip(self._names, pkg.parts())}

    def namelist(self) -> list[str]:
        return self._names

    def read(self, name: str) -> bytes:
        part = self._lookup.get(name, name)
        try:
            return self._pkg.read_part(part)
        except KeyError:
            raise KeyError(f"There is no item named {name!r} in the archive") from None

    def __enter__(self) -> _PackageArchive:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _open_zip(source: str | Path | bytes | BinaryIO) -> zipfile.ZipFile:
    """Open a ZipFile from file path, bytes, or binary file stream."""
    if isinstance(source, (str, Path)):
        p = Path(source)
        if not p.exists() or not p.is_file():
            raise ValueError(f"File not found: {source}")
        try:
            return zipfile.ZipFile(p, "r")
        except zipfile.BadZipFile as err:
            raise ValueError(f"File '{source}' is not a valid XLSX archive.") from err

    if isinstance(source, bytes):
        try:
            return zipfile.ZipFile(io.BytesIO(source), "r")
        except zipfile.BadZipFile as err:
            raise ValueError("Provided data is not a valid XLSX archive.") from err

    if hasattr(source, "read"):
        try:
            return zipfile.ZipFile(source, "r")
        except zipfile.BadZipFile as err:
            raise ValueError("Provided stream is not a valid XLSX archive.") from err

    raise ValueError(f"Unsupported source type: {type(source)}")


def _parse_icon_set(is_el: ET.Element | None, x14: bool = False) -> IconSetRule | None:
    """Parse ``<iconSet>`` (main namespace) or ``<x14:iconSet>`` into an IconSetRule.

    Main-namespace cfvos carry ``val``; x14 cfvos carry an ``<xm:f>`` child
    (see ``ledger/js/xlsx-read.js:810`` and ``:885-889``).
    """
    if is_el is None:
        return None
    cfvos: list[CFVO] = []
    for vo_el in _find_children(is_el, "cfvo"):
        val: Any = _attr(vo_el, "val")
        f_el = _find_child(vo_el, "f")
        if f_el is not None and f_el.text is not None:
            val = f_el.text.strip()
        cfvos.append(
            CFVO(
                type=_attr(vo_el, "type", "percent") or "percent",
                val=val,
                gte=_attr(vo_el, "gte") not in ("0", "false"),
            )
        )
    custom: list[tuple[str, int]] = []
    for ci_el in _find_children(is_el, "cfIcon"):
        try:
            icon_id = int(_attr(ci_el, "iconId", "0") or 0)
        except ValueError:
            icon_id = 0
        custom.append((_attr(ci_el, "iconSet", "") or "", icon_id))
    return IconSetRule(
        set_name=_attr(is_el, "iconSet") or "3TrafficLights1",
        cfvos=cfvos,
        reverse=_attr(is_el, "reverse") in ("1", "true"),
        show_value=_attr(is_el, "showValue") not in ("0", "false"),
        percent=_attr(is_el, "percent") not in ("0", "false"),
        custom=custom,
        x14=x14,
    )


def _x14_data_bars(root: ET.Element) -> dict[str, ET.Element]:
    """``<x14:dataBar>`` elements of the worksheet extLst, by their cfRule id."""
    out: dict[str, ET.Element] = {}
    ext_lst = _find_child(root, "extLst")
    for ext_el in _find_children(ext_lst, "ext"):
        for cfs_el in _find_children(ext_el, "conditionalFormattings"):
            for cf_el in _find_children(cfs_el, "conditionalFormatting"):
                for r_el in _find_children(cf_el, "cfRule"):
                    db_el = _find_child(r_el, "dataBar")
                    rid = _attr(r_el, "id")
                    if db_el is not None and rid:
                        out[rid] = db_el
    return out


def _x14_rule_id(r_el: ET.Element) -> str | None:
    """The ``<x14:id>`` that links a main-namespace cfRule to its Excel 2010 extension."""
    for ext_el in _find_children(_find_child(r_el, "extLst"), "ext"):
        id_el = _find_child(ext_el, "id")
        if id_el is not None and id_el.text:
            return id_el.text.strip()
    return None


def _apply_x14_data_bar(
    bar: DataBarRule, db_el: ET.Element, theme_colors: Any, palette: Any
) -> None:
    """Excel 2010 data bar options: lengths, border, gradient, axis and colours."""
    for name, attr in (("min_len", "minLength"), ("max_len", "maxLength")):
        val = _attr(db_el, attr)
        if val is not None and val.isdigit():
            setattr(bar, name, int(val) / 100.0)
        elif attr == "minLength":
            bar.min_len = 0.1
        else:
            bar.max_len = 0.9
    # The main rule can only say min and max for the ends Excel 2010 chooses itself.
    ends = [_attr(el, "type") for el in _find_children(db_el, "cfvo")]
    if len(ends) == len(bar.cfvos) == 2:
        for place, kind in enumerate(ends):
            if kind in ("autoMin", "autoMax"):
                bar.cfvos[place] = CFVO(type=kind)
    bar.border = _attr(db_el, "border") in ("1", "true")
    bar.gradient = _attr(db_el, "gradient") not in ("0", "false")
    border_val, _spec = _parse_color_and_spec(
        _find_child(db_el, "borderColor"), theme_colors, palette
    )
    bar.border_color = _norm_hex(border_val) if border_val else None
    neg_val, _spec = _parse_color_and_spec(
        _find_child(db_el, "negativeFillColor"), theme_colors, palette
    )
    if neg_val:
        bar.neg_color = _norm_hex(neg_val) or bar.neg_color
    position = _attr(db_el, "axisPosition")
    bar.axis_position = position if position in ("middle", "none") else "automatic"
    bar.neg_same_as_pos = _attr(db_el, "negativeBarColorSameAsPositive") in ("1", "true")
    same_border = _attr(db_el, "negativeBarBorderColorSameAsPositive")
    bar.neg_border_same_as_pos = same_border not in ("0", "false")
    for name, tag in (("axis_color", "axisColor"), ("neg_border_color", "negativeBorderColor")):
        value, _spec = _parse_color_and_spec(_find_child(db_el, tag), theme_colors, palette)
        setattr(bar, name, _norm_hex(value) if value else None)


def _parse_sparklines(
    root: ET.Element,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
) -> list[sparklines.SparklineGroup]:
    """``<x14:sparklineGroups>`` of the worksheet's ``extLst`` (#970)."""
    groups = []
    for ext_el in _find_children(_find_child(root, "extLst"), "ext"):
        for group_el in _find_children(_find_child(ext_el, "sparklineGroups"), "sparklineGroup"):
            group = sparklines.SparklineGroup(
                {k: v for k, v in group_el.items() if "}" not in k}  # not its xr2:uid
            )
            for tag in sparklines.COLOR_TAGS:
                color_el = _find_child(group_el, tag)
                if color_el is not None:
                    group.colors[tag] = dict(color_el.items())
                    shown = _parse_color(color_el, theme_colors, palette)
                    if shown:
                        group.shown[tag] = shown
            group.date_range = _child_text(group_el, "f")
            for el in _find_children(_find_child(group_el, "sparklines"), "sparkline"):
                item = sparklines.Sparkline(_child_text(el, "f"), _child_text(el, "sqref"))
                group.items.append(item)
            groups.append(group)
    return groups


def _child_text(el: ET.Element, tag: str) -> str:
    found = _find_child(el, tag)
    return (found.text or "").strip() if found is not None else ""


def _cf_look(dinfo: dict[str, Any]) -> dict[str, Any]:
    """The ``CFRule`` fields for the look a differential format gives a cell."""
    look: dict[str, Any] = {
        "bg_color": _norm_hex(dinfo.get("bg_color")),
        "fg_color": _norm_hex(dinfo.get("fg_color")),
    }
    for name in ("bg_color_spec", "fg_color_spec", "bold", "italic", "number_format"):
        look[name] = dinfo.get(name)
    for side, border in dinfo.get("borders", {}).items():
        if f"border_{side}" in CF_BORDERS:
            look[f"border_{side}"] = border.clone()
    return look


def _parse_x14_formats(
    root: ET.Element,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
) -> list[ConditionalFormat]:
    """Read the rules stored only in the worksheet x14 ``extLst``.

    Those are icon sets and the rules whose formula refers to another sheet (#1191). The
    data bars there belong to a rule of the main part, and other kinds are only preserved.
    """
    out: list[ConditionalFormat] = []
    ext_lst = _find_child(root, "extLst")
    for ext_el in _find_children(ext_lst, "ext"):
        for cfs_el in _find_children(ext_el, "conditionalFormattings"):
            for cf_el in _find_children(cfs_el, "conditionalFormatting"):
                sq_el = _find_child(cf_el, "sqref")
                sqref = (sq_el.text or "").strip() if sq_el is not None else ""
                ranges: list[tuple[int, int, int, int]] = []
                for part in sqref.split():
                    rg = parse_range(part)
                    if rg:
                        ranges.append((rg["r1"], rg["c1"], rg["r2"], rg["c2"]))
                if not ranges:
                    continue
                parsed = (
                    _parse_x14_rule(r_el, theme_colors, palette)
                    for r_el in _find_children(cf_el, "cfRule")
                )
                rules = [rule for rule in parsed if rule is not None]
                if rules:
                    out.append(ConditionalFormat(sqref=sqref, ranges=ranges, rules=rules))
    return out


def _parse_x14_rule(
    r_el: ET.Element, theme_colors: Sequence[str] | None, palette: Sequence[str] | None
) -> CFRule | None:
    """One ``<x14:cfRule>``; None for the kinds that are not handled here."""
    kind = _attr(r_el, "type") or ""
    try:
        priority = int(_attr(r_el, "priority", "1") or 1)
    except ValueError:
        priority = 1
    stop_if_true = _attr(r_el, "stopIfTrue") in ("1", "true")
    if kind == "iconSet":
        icon_rule = _parse_icon_set(_find_child(r_el, "iconSet"), x14=True)
        if icon_rule is None:
            return None
        return CFRule(type=kind, priority=priority, stop_if_true=stop_if_true, icon_set=icon_rule)
    if kind not in X14_FORMULA_RULE_TYPES:
        return None
    dxf_el = _find_child(r_el, "dxf")
    look = _cf_look(_parse_dxf(dxf_el, theme_colors, palette)) if dxf_el is not None else {}
    return CFRule(
        type=kind,
        operator=_attr(r_el, "operator"),
        formula=[f.text.strip() for f in _find_children(r_el, "f") if f.text is not None],
        text=_attr(r_el, "text"),
        priority=priority,
        stop_if_true=stop_if_true,
        x14=True,
        x14_source=ET.tostring(r_el, encoding="unicode"),
        **look,
    )


@paused_gc()
def read_xlsx(
    source: str | Path | bytes | BinaryIO,
    workbook: WorkbookModel | None = None,
) -> WorkbookModel:
    """Read an OpenXML spreadsheet (.xlsx / .xlsm) into a WorkbookModel.

    Args:
        source: Path to file, raw bytes, or readable binary stream.
        workbook: Existing WorkbookModel to populate. If None, a new instance is created.

    Returns:
        WorkbookModel populated with worksheets and cell data.

    Raises:
        ValueError: If the file is not a valid or readable XLSX archive.
    """
    wb = workbook if workbook is not None else WorkbookModel()

    # Capture SourcePackage for lossless Part-level Carry
    try:
        if isinstance(source, bytes):
            source_pkg = SourcePackage.from_bytes(source)
        elif isinstance(source, (str, Path)):
            source_pkg = SourcePackage.open(source)
        elif hasattr(source, "read"):
            pos = source.tell() if hasattr(source, "tell") else 0
            buf = source.read()
            if hasattr(source, "seek"):
                source.seek(pos)
            source_pkg = SourcePackage.from_bytes(buf)
        else:
            source_pkg = None
    except OleCompoundFileError:
        raise
    except ValueError as exc:
        if "too large" in str(exc) or "compression ratio" in str(exc):
            raise
        source_pkg = None
    except Exception:
        source_pkg = None

    if source_pkg is not None:
        wb._source_package = source_pkg
        wb.extra["source_package"] = source_pkg
        if source_pkg.has_part("xl/vbaProject.bin") or source_pkg.get_content_type(
            "xl/workbook.xml"
        ) in (
            "application/vnd.ms-excel.sheet.macroEnabled.main+xml",
            "application/vnd.ms-excel.template.macroEnabled.main+xml",
        ):
            wb.extra["is_macro_enabled"] = True
        if (source_pkg.get_content_type("xl/workbook.xml") or "").endswith(
            (".template.main+xml", ".template.macroEnabled.main+xml")
        ):
            wb.extra["is_template"] = True

    with _PackageArchive(source_pkg) if source_pkg is not None else _open_zip(source) as z:
        # 1. Discover workbook.xml via _rels/.rels
        root_rels = _parse_rels(z, "_rels/.rels")
        wb_part = "xl/workbook.xml"
        for _, (rel_type, target) in root_rels.items():
            if rel_type in ("officeDocument", "workbook"):
                wb_part = target
                break

        # Fallback check
        if wb_part not in z.namelist():
            for name in z.namelist():
                if name.lower().endswith("workbook.xml"):
                    wb_part = name
                    break

        wb.extra["xlsx_workbook_part"] = wb_part
        try:
            wb_xml_content = z.read(wb_part)
            wb_root = ET.fromstring(wb_xml_content)
        except (KeyError, ET.ParseError) as err:
            raise ValueError(f"Archive is damaged: missing or invalid '{wb_part}'.") from err

        # Extract workbook properties and codeName
        wpr_el = _find_child(wb_root, "workbookPr")
        if wpr_el is not None:
            c_name = _attr(wpr_el, "codeName")
            if c_name:
                wb.code_name = c_name
                wb.extra["code_name"] = c_name
            if _attr(wpr_el, "date1904") in ("1", "true"):
                wb.extra["date1904"] = True

        # Calculation settings (manual mode, iteration): kept so a save writes them back.
        calc_el = _find_child(wb_root, "calcPr")
        if calc_el is not None:
            calc_pr = {_clean_tag(k): v for k, v in calc_el.attrib.items()}
            wb.extra["calc_pr"] = calc_pr
            wb.extra["calc_pr_loaded"] = dict(calc_pr)

        fv_el = _find_child(wb_root, "fileVersion")
        if fv_el is not None and _attr(fv_el, "codeName"):
            wb.extra["file_version_code_name"] = _attr(fv_el, "codeName")

        wp_el = _find_child(wb_root, "workbookProtection")
        if wp_el is not None:
            wb.extra["protection"] = dict(wp_el.attrib)

        # Password to modify (#782); the writer carries <fileSharing> as it was.
        fs_el = _find_child(wb_root, "fileSharing")
        if fs_el is not None:
            wb.extra["file_sharing"] = {_clean_tag(k): v for k, v in fs_el.attrib.items()}

        parsed_defined_names: list[tuple[str, int | None, str]] = []
        lxml_wb_root = parse_lxml(wb_xml_content)
        lxml_dn = find_local(lxml_wb_root, "definedNames")
        if lxml_dn is not None:
            for dn_child in find_all_local(lxml_dn, "definedName"):
                dn_name = dn_child.get("name") or ""
                if not dn_name:
                    continue
                ls_raw = dn_child.get("localSheetId")
                ls_id: int | None = None
                if ls_raw is not None and ls_raw != "":
                    try:
                        ls_id = int(ls_raw)
                    except ValueError:
                        ls_id = None
                parsed_defined_names.append((dn_name, ls_id, dn_child.text or ""))

            dn_m = re.search(
                r"(<(?:\w+:)?definedNames\b.*?</(?:\w+:)?definedNames>)",
                wb_xml_content.decode("utf-8", "ignore"),
                re.DOTALL,
            )
            if dn_m:
                dn_raw = dn_m.group(1)
                # Normalize to default namespace tags (<definedNames>, <definedName>)
                dn_clean = re.sub(
                    r"</?([a-zA-Z0-9_]+):(definedNames?)\b",
                    lambda m: ("</" if m.group(0).startswith("</") else "<") + m.group(2),
                    dn_raw,
                )
                wb.extra["defined_names"] = dn_clean
                wb.extra["defined_names_loaded"] = dn_clean

        # 2. Parse workbook relationships
        wb_dir = wb_part.rsplit("/", 1)[0] if "/" in wb_part else ""
        wb_file_name = wb_part.rsplit("/", 1)[-1]
        if wb_dir:
            wb_rels_path = f"{wb_dir}/_rels/{wb_file_name}.rels"
        else:
            wb_rels_path = f"_rels/{wb_part}.rels"
        wb_rels = _parse_rels(z, wb_rels_path)

        # Locate sharedStrings, styles, and theme
        sst_path: str | None = None
        styles_path: str | None = None
        theme_path: str | None = None
        for _, (rel_type, target) in wb_rels.items():
            if rel_type == "sharedStrings":
                sst_path = target
            elif rel_type == "styles":
                styles_path = target
            elif rel_type == "theme":
                theme_path = target

        if not sst_path:
            for name in z.namelist():
                if name.lower().endswith("sharedstrings.xml"):
                    sst_path = name
                    break

        if not styles_path:
            for name in z.namelist():
                if name.lower().endswith("styles.xml"):
                    styles_path = name
                    break

        if not theme_path or theme_path not in z.namelist():
            if "xl/theme/theme1.xml" in z.namelist():
                theme_path = "xl/theme/theme1.xml"
            else:
                theme_path = next(
                    (n for n in z.namelist() if n.lower().endswith("theme1.xml")),
                    None,
                )

        # 3. Parse theme, styles (including custom palette), and shared strings
        if theme_path and theme_path in z.namelist():
            try:
                parsed_theme = parse_theme_xml(z.read(theme_path))
                wb.theme_colors = list(parsed_theme["colors"])
                wb.theme_name = parsed_theme["name"]
                wb.theme_major_font = parsed_theme["major"]
                wb.theme_minor_font = parsed_theme["minor"]
                wb.extra["theme"] = parsed_theme
                wb.extra["theme_part"] = theme_path
            except KeyError:
                logger.debug(
                    "Theme part %s is missing; using the default theme", theme_path, exc_info=True
                )

        style_deltas = (
            _parse_styles(
                z,
                styles_path,
                theme_colors=wb.theme_colors,
                palette=wb.indexed_palette,
                workbook=wb,
            )
            if styles_path
            else [FormatDelta()]
        )
        if styles_path:
            # The writer appends to the original stylesheet on save, so that style
            # indices carried in untouched XML (cols, rows, CF dxfIds) stay valid.
            wb.extra["xlsx_styles_part"] = styles_path
            wb.extra["xlsx_style_deltas"] = style_deltas
        # The body font in the theme's Chinese face, as Chinese Excel shows it.
        hans_body_face = ""
        body_font_default = getattr(style_deltas, "body_font_default", False)
        if body_font_default and get_i18n_manager().current_locale == "zh-CN":
            hans_body_face = (wb.extra.get("theme") or {}).get("minor_hans", "")
        from atboffice.modules.spreadsheet.io.xlsx_writer import aliased_xf_indices

        aliased_xfs = aliased_xf_indices(style_deltas) if styles_path else frozenset()
        active_palette = wb.indexed_palette or DEFAULT_INDEXED_PALETTE
        sst = (
            _parse_shared_strings(z, sst_path, theme_colors=wb.theme_colors, palette=active_palette)
            if sst_path
            else []
        )

        # 4. Parse sheets list from workbook.xml
        sheets_el = _find_child(wb_root, "sheets")
        if sheets_el is None:
            raise ValueError("Workbook XML contains no <sheets> definition.")

        sheet_entries: list[tuple[str, str | None, dict[str, str | None]]] = []
        for s_el in _find_children(sheets_el, "sheet"):
            s_name = _unescape_xml_text(_attr(s_el, "name", "Sheet1"))
            r_id = _attr(s_el, "id")
            s_part = wb_rels.get(r_id, (None, None))[1] if r_id else None
            meta = {
                "sheet_id": _attr(s_el, "sheetId"),
                "sheet_state": _attr(s_el, "state"),
                "sheet_rel_id": r_id,
            }
            sheet_entries.append((s_name, s_part, meta))

        if not sheet_entries:
            raise ValueError("No worksheets found in workbook.")

        # Determine active tab
        active_tab_idx = 0
        window_pt: tuple[float, float] | None = None
        bv_el = _find_child(wb_root, "bookViews")
        if bv_el is not None:
            wv_el = _find_child(bv_el, "workbookView")
            if wv_el is not None:
                win_w = _parse_int_attr(wv_el, "windowWidth")
                win_h = _parse_int_attr(wv_el, "windowHeight")
                if win_w is not None and win_h is not None:
                    window_pt = (win_w / 20.0, win_h / 20.0)
                at_str = _attr(wv_el, "activeTab")
                if at_str:
                    try:
                        active_tab_idx = max(0, int(at_str))
                    except ValueError:
                        logger.debug("Ignoring malformed active sheet index", exc_info=True)

        # Clear existing sheets if workbook already had default sheet
        while len(wb) > 0:
            if len(wb) == 1 and wb[0].name == sheet_entries[0][0]:
                # Reuse the existing sheet if the name matches
                break
            if len(wb) > 1:
                wb.remove_sheet(0)
            else:
                # Rename the only remaining sheet to first sheet name
                wb.rename_sheet(0, sheet_entries[0][0])
                break

        # 5. Populate sheets
        for idx, (s_name, s_part, meta) in enumerate(sheet_entries):
            if idx == 0 and len(wb) == 1 and wb[0].name == s_name:
                sheet_model = wb[0]
            else:
                sheet_model = wb.add_sheet(name=s_name)
            for key, value in meta.items():
                if value:
                    sheet_model.extra[key] = value

            if s_part:
                sheet_model._ooxml_part = s_part
                sheet_model.extra["ooxml_part"] = s_part
                _parse_worksheet(
                    z,
                    s_part,
                    sheet_model,
                    sst,
                    style_deltas,
                    theme_colors=wb.theme_colors,
                    palette=active_palette,
                    theme_fmt=(wb.extra.get("theme") or {}).get("fmt_scheme"),
                    aliased_xfs=aliased_xfs,
                    hans_body_face=hans_body_face,
                )
            if parsed_defined_names:
                solver_params = solver_params_from_defined_names(parsed_defined_names, idx, s_name)
                if solver_params is not None:
                    save_solver_model(sheet_model, solver_params)
            sheet_model.view_state.excel_window_pt = window_pt
            sheet_model.dirty = False
        fill_table_slicer_items(list(wb))
        _read_custom_views(wb_root, wb, sheet_entries)

        # Set active sheet index
        if 0 <= active_tab_idx < len(wb):
            wb.set_active_sheet_index(active_tab_idx)

        # 6. Parse and preserve Pivot Tables & Pivot Caches if present
        pivots = read_pivots_from_zip(z, wb)
        if pivots is not None:
            wb.extra["pivots"] = pivots
            fill_empty_pivots(wb)

        wb.dirty = False

    from atboffice.modules.spreadsheet.models.defined_names import apply_print_names

    apply_print_names(wb)
    if wb.lacks_calc_engine():
        try:
            wb.recalculate()
        except Exception:  # the workbook still opens, with the results it stores
            logger.exception("The workbook could not be calculated on opening")
            wb.adopt_stored_values()
        for sheet_model in wb:
            sheet_model.dirty = False
        wb.dirty = False
    else:
        wb.adopt_stored_values()
    _fill_uncached_charts(wb)
    return wb
