# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Pure Python Open Packaging Conventions (OPC) XLSX writer for ATBOffice Ledger."""

from __future__ import annotations

import logging
import math
import re
import uuid
from collections.abc import Container, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, BinaryIO
from urllib.parse import quote

from atboffice.drawing.text_effects_xml import effect_list_xml
from atboffice.modules.spreadsheet.calc.errors import ExcelError
from atboffice.modules.spreadsheet.calc.formula_checks import formula_missing_argument
from atboffice.modules.spreadsheet.calc.grid_spill import DYNAMIC_ARRAYS, FILE_ARRAYS, spills
from atboffice.modules.spreadsheet.calc.references import MAXC, MAXR, cell_name
from atboffice.modules.spreadsheet.calc.solver import (
    load_solver_model,
    solver_params_to_defined_names,
)
from atboffice.modules.spreadsheet.io.xlsx_comments import (
    comments_part_xml,
    comments_vml,
    notes_rel_id,
    vml_has_non_note_shapes,
    vml_without_notes,
)
from atboffice.modules.spreadsheet.io.xlsx_diagrams import frame_xml
from atboffice.modules.spreadsheet.io.xlsx_drawing_patch import patched_drawing
from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import drawings_signature
from atboffice.modules.spreadsheet.io.xlsx_panes import panes_xml
from atboffice.modules.spreadsheet.io.xlsx_pivot_export import sync_ledger_pivots
from atboffice.modules.spreadsheet.io.xlsx_reader import BUILTIN_NUMFMTS, comments_signature
from atboffice.modules.spreadsheet.io.xlsx_shape_text import shape_text_body_xml
from atboffice.modules.spreadsheet.io.xlsx_strict import (
    is_strict_workbook,
    restore_strict,
    transitional_view,
)
from atboffice.modules.spreadsheet.io.xlsx_tables import patch_table_part, table_part_xml
from atboffice.modules.spreadsheet.models import custom_views as cviews
from atboffice.modules.spreadsheet.models import (
    edit_ranges,
    sparklines,
    theme_effects,
    workbook_links,
)
from atboffice.modules.spreadsheet.models.color_utils import (
    DEFAULT_INDEXED_PALETTE,
    DEFAULT_THEME_COLORS,
    normalize_hex_color,
    resolve_color_spec,
)
from atboffice.modules.spreadsheet.models.conditional_format import (
    CF_BORDERS,
    X14_FORMULA_RULE_TYPES,
)
from atboffice.modules.spreadsheet.models.excel_units import (
    COL_WIDTH_TEXT,
    DEFAULT_MDW,
    px_to_width,
)
from atboffice.modules.spreadsheet.models.pivot_model import write_pivots_to_package
from atboffice.modules.spreadsheet.models.row_heights import THICK, height_attrs
from atboffice.modules.spreadsheet.models.sheet_background import MEDIA_EXT, background_of
from atboffice.modules.spreadsheet.models.sheet_model import (
    SHEET_PROTECTION_DEFAULTS,
    SHEET_VIEW_ZOOM_ATTRS,
    BorderStyle,
    CellData,
    RichTextRun,
    SheetDataModel,
    SheetViewState,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.printing.header_footer import normalize_field_codes
from atboffice.modules.spreadsheet.tools.tables import unique_name
from atboffice.vfs.opc import PackageWriter, SourcePackage, get_rels_path, relative_part_uri
from atboffice.vfs.xml_tree import (
    LET,
    ensure_child,
    find_all_local,
    find_local,
    insert_in_order,
    namespace_of,
    parse_fragment,
    parse_lxml,
    serialize_lxml,
)

logger = logging.getLogger(__name__)

# Media part extensions for metafile pictures (everything else is saved as PNG or JPEG).
_MEDIA_EXT = {"image/x-emf": "emf", "image/x-wmf": "wmf", "image/bmp": "bmp"}

XML_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
NS_CORE = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
NS_DC = "http://purl.org/dc/elements/1.1/"
NS_DCTERMS = "http://purl.org/dc/terms/"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
NS_EXT_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
NS_VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"

CT_WORKBOOK = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
CT_WORKBOOK_MACRO = "application/vnd.ms-excel.sheet.macroEnabled.main+xml"
CT_TEMPLATE = "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml"
CT_TEMPLATE_MACRO = "application/vnd.ms-excel.template.macroEnabled.main+xml"
CT_WORKSHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
CT_CHARTSHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.chartsheet+xml"
CT_STYLES = "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"
CT_SHARED_STRINGS = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"
CT_CORE_PROPS = "application/vnd.openxmlformats-package.core-properties+xml"
CT_APP_PROPS = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
CT_RELATIONSHIPS = "application/vnd.openxmlformats-package.relationships+xml"
CT_TABLE = "application/vnd.openxmlformats-officedocument.spreadsheetml.table+xml"
CT_DRAWING = "application/vnd.openxmlformats-officedocument.drawing+xml"
CT_CHART = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
CT_COMMENTS = "application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml"
CT_VML_DRAWING = "application/vnd.openxmlformats-officedocument.vmlDrawing"

REL_OFFICE_DOC = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
)
REL_WORKSHEET = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
REL_CHARTSHEET = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chartsheet"
REL_STYLES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"
REL_SHARED_STRINGS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings"
)
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
REL_CORE_PROPS = (
    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
)
REL_APP_PROPS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties"
)
REL_TABLE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/table"
REL_DRAWING = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing"
REL_CHART = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart"
REL_COMMENTS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
REL_VML_DRAWING = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/vmlDrawing"
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
REL_HYPERLINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
REL_PIVOT_TABLE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/pivotTable"
REL_PIVOT_CACHE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/pivotCacheDefinition"
)

RE_UNSAFE_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
BUILTIN_CODE_TO_ID: dict[str, int] = {v: k for k, v in BUILTIN_NUMFMTS.items()}


# Error values every Excel version accepts in <c t="e">; anything else makes it repair
# or refuse the file. Excel 2010 refuses #SPILL! and #CALC! (issue #1054).
XLSX_ERROR_CODES = frozenset(
    {
        "#NULL!",
        "#DIV/0!",
        "#VALUE!",
        "#REF!",
        "#NAME?",
        "#NUM!",
        "#N/A",
        "#GETTING_DATA",
    }
)
# Other errors and the standard code saved in their place. Excel reports a circular
# reference that cannot converge as #NUM!; Excel 365 itself stores #VALUE! for the
# errors of dynamic arrays.
_ERROR_ON_SAVE = {"#CYCLE!": "#NUM!", "#SPILL!": "#VALUE!", "#CALC!": "#VALUE!"}


def _xlsx_error_code(value: Any, *, result: bool = True) -> str | None:
    """The standard error code to save for ``value``, or None if it is not an error.

    ``result`` is True for a formula result; typed text such as "#CYCLE!" is
    an error only if it is already a standard code.
    """
    if isinstance(value, ExcelError):
        code = value.code
    elif isinstance(value, str):
        code = value
    else:
        return None
    if result or isinstance(value, ExcelError):
        code = _ERROR_ON_SAVE.get(code, code)
    return code if code in XLSX_ERROR_CODES else None


def _is_not_a_number(value: Any) -> bool:
    """Whether ``value`` is NaN or infinite, which a cell can only store as an error."""
    return isinstance(value, float) and not math.isfinite(value)


def _xml_escape(s: str) -> str:
    """Escape XML characters &, <, >, \", ' and the control characters XML does not allow."""
    return (
        _clean_text(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _clean_text(s: str) -> str:
    """Replace control characters not permitted in standard XML."""
    return RE_UNSAFE_XML.sub(lambda m: f"_x{ord(m.group(0)):04X}_", s)


def _text_element(s: str, tag: str = "t") -> str:
    """Format a text node preserving whitespace if necessary."""
    clean = _clean_text(str(s))
    escaped = _xml_escape(clean)
    if clean and (clean[0].isspace() or clean[-1].isspace() or "\n" in clean or "\r" in clean):
        return f'<{tag} xml:space="preserve">{escaped}</{tag}>'
    return f"<{tag}>{escaped}</{tag}>"


def _color_hex(c: str | None) -> str | None:
    """Normalize color to 8-character ARGB uppercase hex string."""
    if not c:
        return None
    val = str(c).strip().lstrip("#").upper()
    if len(val) == 6:
        return "FF" + val
    if len(val) == 8:
        return val
    return None


def _spec_key(spec: dict[str, Any] | None) -> tuple[tuple[str, Any], ...] | None:
    """Convert an OOXML color spec dict into a hashable cache key."""
    if not spec:
        return None
    return tuple(sorted(spec.items()))


def _color_element(
    tag: str,
    hex_color: str | None,
    spec: dict[str, Any] | None = None,
    theme_colors: Sequence[str] | None = None,
    palette: Sequence[str] | None = None,
) -> str:
    """Serialize an OOXML color element, preserving theme/indexed/tint/auto when valid."""
    if spec:
        if spec.get("auto") and hex_color is None:
            return f'<{tag} auto="1"/>'
        if hex_color is not None:
            expected = resolve_color_spec(spec, theme_colors=theme_colors, palette=palette)
            norm_cur = normalize_hex_color(hex_color)
            if expected and norm_cur and expected.upper() == norm_cur.upper():
                attrs: list[str] = []
                if "theme" in spec and spec["theme"] is not None:
                    attrs.append(f'theme="{spec["theme"]}"')
                elif spec.get("rgb"):
                    attrs.append(f'rgb="{spec["rgb"]}"')
                elif "indexed" in spec and spec["indexed"] is not None:
                    attrs.append(f'indexed="{spec["indexed"]}"')
                if attrs:
                    if spec.get("tint"):
                        attrs.append(f'tint="{spec["tint"]}"')
                    return f"<{tag} {' '.join(attrs)}/>"
    c_hex = _color_hex(hex_color)
    if c_hex:
        return f'<{tag} rgb="{c_hex}"/>'
    return ""


class SharedStringsManager:
    """Manages unique shared strings for xl/sharedStrings.xml."""

    def __init__(
        self,
        theme_colors: Sequence[str] | None = None,
        palette: Sequence[str] | None = None,
    ) -> None:
        self.strings: list[str | tuple[str, list[RichTextRun]]] = []
        self.index_map: dict[Any, int] = {}
        self.total_count: int = 0
        self.theme_colors = list(theme_colors) if theme_colors else list(DEFAULT_THEME_COLORS)
        self.palette = list(palette) if palette else list(DEFAULT_INDEXED_PALETTE)

    def add(self, s: str, runs: list[RichTextRun] | None = None) -> int:
        self.total_count += 1
        has_runs = bool(
            runs
            and any(
                r.font_family
                or r.font_size
                or r.bold
                or r.italic
                or r.underline
                or r.strike
                or r.fg_color
                or r.vert_align
                for r in runs
            )
        )
        if has_runs and runs:
            key = (
                "rich",
                s,
                tuple(
                    (
                        r.text,
                        r.font_family,
                        r.font_size,
                        r.bold,
                        r.italic,
                        r.underline,
                        r.underline_style,
                        r.strike,
                        r.fg_color,
                        _spec_key(getattr(r, "fg_color_spec", None)),
                        r.vert_align,
                    )
                    for r in runs
                ),
            )
            entry: str | tuple[str, list[RichTextRun]] = (s, list(runs))
        else:
            key = ("plain", s)
            entry = s

        idx = self.index_map.get(key)
        if idx is not None:
            return idx
        idx = len(self.strings)
        self.strings.append(entry)
        self.index_map[key] = idx
        return idx

    def to_xml(self) -> bytes:
        if not self.strings:
            return b""
        parts = [
            XML_HEADER,
            f'<sst xmlns="{NS_MAIN}" count="{self.total_count}" uniqueCount="{len(self.strings)}">',
        ]
        for entry in self.strings:
            if isinstance(entry, tuple):
                _, runs = entry
                si_parts = ["<si>"]
                for r in runs:
                    # In the order Excel writes them; it drops what follows the font name.
                    rpr_parts: list[str] = []
                    if r.bold:
                        rpr_parts.append("<b/>")
                    if r.italic:
                        rpr_parts.append("<i/>")
                    if r.strike:
                        rpr_parts.append("<strike/>")
                    if r.underline:
                        u_style = r.underline_style or "single"
                        if u_style == "single":
                            rpr_parts.append("<u/>")
                        else:
                            rpr_parts.append(f'<u val="{_xml_escape(u_style)}"/>')
                    if r.vert_align:
                        rpr_parts.append(f'<vertAlign val="{_xml_escape(r.vert_align)}"/>')
                    if r.font_size:
                        rpr_parts.append(f'<sz val="{r.font_size}"/>')
                    if r.fg_color or getattr(r, "fg_color_spec", None):
                        col_xml = _color_element(
                            "color",
                            r.fg_color,
                            getattr(r, "fg_color_spec", None),
                            self.theme_colors,
                            self.palette,
                        )
                        if col_xml:
                            rpr_parts.append(col_xml)
                    if r.font_family:
                        rpr_parts.append(f'<rFont val="{_xml_escape(r.font_family)}"/>')

                    rpr_xml = f"<rPr>{''.join(rpr_parts)}</rPr>" if rpr_parts else ""
                    t_xml = _text_element(r.text)
                    si_parts.append(f"<r>{rpr_xml}{t_xml}</r>")
                si_parts.append("</si>")
                parts.append("".join(si_parts))
            else:
                truncated = entry[:32767] if len(entry) > 32767 else entry
                parts.append(f"<si>{_text_element(truncated)}</si>")
        parts.append("</sst>")
        return "".join(parts).encode("utf-8")


_STYLESHEET_ORDER = [
    "numFmts",
    "fonts",
    "fills",
    "borders",
    "cellStyleXfs",
    "cellXfs",
    "cellStyles",
    "dxfs",
    "tableStyles",
    "colors",
    "extLst",
]


def _freeze(value: Any) -> Any:
    """Turn nested dicts/lists into hashable tuples for signature keys."""
    if isinstance(value, dict):
        return tuple(sorted((k, _freeze(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    if hasattr(value, "__dataclass_fields__"):
        return tuple((k, _freeze(getattr(value, k))) for k in value.__dataclass_fields__)
    return value


_SIGNATURE_FIELDS = (
    "quote_prefix",
    "format_code",
    "bold",
    "italic",
    "underline",
    "underline_style",
    "strike",
    "vert_align",
    "font_size",
    "font_family",
    "fg_color",
    "fg_color_spec",
    "bg_color",
    "bg_color_spec",
    "align_h",
    "align_v",
    "indent",
    "wrap_text",
    "shrink_to_fit",
    "text_rotation",
    "text_direction",
    "border_top",
    "border_bottom",
    "border_left",
    "border_right",
    "border_diag_up",
    "border_diag_down",
    "pattern",
    "pattern_color",
    "pattern_color_spec",
    "gradient",
    "locked",
    "hidden",
)


def _format_signature(cell: CellData) -> tuple[Any, ...]:
    """Everything about a cell that its ``<xf>`` record determines."""
    return tuple(_freeze(getattr(cell, name, None)) for name in _SIGNATURE_FIELDS)


def _xf_signatures(style_deltas: Sequence[Any]) -> list[tuple[Any, ...]]:
    """The model signature of each original cell format, in ``cellXfs`` order."""
    probe = SheetDataModel()
    sigs = []
    for delta in style_deltas:
        probe.cells.clear()
        sigs.append(_format_signature(probe.apply_format_delta(0, 0, delta)))
    return sigs


def aliased_xf_indices(style_deltas: Sequence[Any]) -> frozenset[int]:
    """Cell formats whose model signature an earlier format already has.

    The writer maps a cell to the first format with its signature, so cells using one of
    these would silently switch format on save unless the reader records them.
    """
    seen: set[tuple[Any, ...]] = set()
    aliased = set()
    for idx, sig in enumerate(_xf_signatures(style_deltas)):
        if sig in seen:
            aliased.add(idx)
        seen.add(sig)
    return frozenset(aliased)


class StyleManager:
    """Manages styles and generates xl/styles.xml."""

    def __init__(
        self,
        theme_colors: Sequence[str] | None = None,
        indexed_palette: Sequence[str] | None = None,
    ) -> None:
        self.theme_colors = list(theme_colors) if theme_colors else list(DEFAULT_THEME_COLORS)
        self.indexed_palette = list(indexed_palette) if indexed_palette else None
        self.palette = list(indexed_palette) if indexed_palette else list(DEFAULT_INDEXED_PALETTE)

        self.fonts: list[str] = []
        self.font_map: dict[tuple[Any, ...], int] = {}

        self.fills: list[str] = []
        self.fill_map: dict[tuple[Any, ...], int] = {}

        self.borders: list[str] = []
        self.border_map: dict[tuple[Any, ...], int] = {}

        self.num_fmts: list[tuple[int, str]] = []
        self.num_fmt_map: dict[str, int] = {}
        self._next_num_fmt_id = 164

        # Baseline styles per ECMA-376:
        # Font 0: default font
        self._get_or_add_font("Arial", 10, False, False, False, False, None)

        # Fill 0: none, Fill 1: gray125
        self.fills.append('<fill><patternFill patternType="none"/></fill>')
        self.fills.append('<fill><patternFill patternType="gray125"/></fill>')

        # Border 0: empty
        self.borders.append("<border><left/><right/><top/><bottom/><diagonal/></border>")

        # CellXfs
        self.cell_xfs: list[dict[str, Any]] = []
        self.cell_xf_map: dict[tuple[Any, ...], int] = {}
        self.dxfs: list[dict[str, Any]] = []

        # Default normal cellXf at index 0
        self.cell_xfs.append(
            {
                "numFmtId": 0,
                "fontId": 0,
                "fillId": 0,
                "borderId": 0,
                "align": None,
            }
        )
        self.cell_xf_map[(0, 0, 0, 0, None)] = 0

        # Set by from_source(): the original stylesheet that new records are appended to.
        self._source_root: Any = None
        self._base_counts: dict[str, int] = {}
        self._source_xf_by_signature: dict[tuple[Any, ...], int] = {}
        self._source_signature_by_xf: dict[int, tuple[Any, ...]] = {}
        self._ns = NS_MAIN

    @classmethod
    def from_source(
        cls,
        styles_xml: bytes,
        style_deltas: Sequence[Any],
        theme_colors: Sequence[str] | None = None,
        indexed_palette: Sequence[str] | None = None,
    ) -> StyleManager:
        """Build a manager that appends to an existing ``styles.xml``.

        Every original font, fill, border, number format, cell format and differential
        format keeps its index, so style references carried verbatim in worksheet XML
        (``<col style>``, ``<row s>``, conditional-format ``dxfId``) stay valid. Cells whose
        formatting still matches an original cell format reuse that format's index; only
        genuinely new formatting is appended.
        """
        mgr = cls(theme_colors=theme_colors, indexed_palette=indexed_palette)
        root = parse_lxml(styles_xml)
        ns = namespace_of(root)

        def count(container: str, item: str) -> int:
            return len(find_all_local(find_local(root, container), item))

        mgr._source_root = root
        mgr._base_counts = {
            "fonts": count("fonts", "font"),
            "fills": count("fills", "fill"),
            "borders": count("borders", "border"),
            "cellXfs": count("cellXfs", "xf"),
            "dxfs": count("dxfs", "dxf"),
        }
        # Placeholders keep new records' indices after the original ones.
        mgr.fonts = [""] * mgr._base_counts["fonts"]
        mgr.fills = [""] * max(mgr._base_counts["fills"], 2)
        mgr.borders = [""] * max(mgr._base_counts["borders"], 1)
        mgr.cell_xfs = [{}] * max(mgr._base_counts["cellXfs"], 1)
        mgr.dxfs = [{}] * mgr._base_counts["dxfs"]
        mgr.font_map, mgr.fill_map, mgr.border_map, mgr.cell_xf_map = {}, {}, {}, {}
        mgr._base_counts = {
            "fonts": len(mgr.fonts),
            "fills": len(mgr.fills),
            "borders": len(mgr.borders),
            "cellXfs": len(mgr.cell_xfs),
            "dxfs": len(mgr.dxfs),
        }
        if not mgr.fonts:
            mgr._get_or_add_font("Arial", 10, False, False, False, False, None)

        mgr.num_fmts, mgr.num_fmt_map = [], {}
        max_id = 163
        for nf in find_all_local(find_local(root, "numFmts"), "numFmt"):
            try:
                fid = int(nf.get("numFmtId", ""))
            except ValueError:
                continue
            code = nf.get("formatCode")
            if code is not None:
                mgr.num_fmt_map.setdefault(code, fid)
            max_id = max(max_id, fid)
        mgr._next_num_fmt_id = max_id + 1

        for idx, sig in enumerate(_xf_signatures(style_deltas)):
            mgr._source_xf_by_signature.setdefault(sig, idx)
            mgr._source_signature_by_xf[idx] = sig
        mgr._ns = ns
        return mgr

    def has_new_records(self) -> bool:
        """True when this save created styles that the original stylesheet lacks."""
        if self._source_root is None:
            return True
        b = self._base_counts
        return bool(
            self.num_fmts
            or len(self.fonts) > b["fonts"]
            or len(self.fills) > b["fills"]
            or len(self.borders) > b["borders"]
            or len(self.cell_xfs) > b["cellXfs"]
            or len(self.dxfs) > b["dxfs"]
        )

    def _merge_into_source(self) -> bytes:
        """Append the records created during this save to the original stylesheet."""
        root = self._source_root
        ns = self._ns
        sections = [
            (
                "numFmts",
                "numFmt",
                [
                    f'<numFmt numFmtId="{fid}" formatCode="{_xml_escape(code)}"/>'
                    for fid, code in self.num_fmts
                ],
            ),
            ("fonts", "font", self.fonts[self._base_counts["fonts"] :]),
            ("fills", "fill", self.fills[self._base_counts["fills"] :]),
            ("borders", "border", self.borders[self._base_counts["borders"] :]),
            (
                "cellXfs",
                "xf",
                [self._xf_xml(xf) for xf in self.cell_xfs[self._base_counts["cellXfs"] :]],
            ),
            ("dxfs", "dxf", [self._dxf_xml(d) for d in self.dxfs[self._base_counts["dxfs"] :]]),
        ]
        for container_name, item_name, items in sections:
            items = [x for x in items if x]
            if not items:
                continue
            container = ensure_child(root, container_name, _STYLESHEET_ORDER)
            for el in parse_fragment("".join(items), ns):
                container.append(el)
            container.set("count", str(len(find_all_local(container, item_name))))
        return serialize_lxml(root)

    def _get_or_add_font(
        self,
        name: str,
        sz: int,
        bold: bool,
        italic: bool,
        underline: bool,
        strike: bool,
        color: str | None,
        color_spec: dict[str, Any] | None = None,
    ) -> int:
        c_hex = _color_hex(color)
        s_key = _spec_key(color_spec)
        key = (
            name or "Arial",
            sz or 10,
            bool(bold),
            bool(italic),
            bool(underline),
            bool(strike),
            c_hex,
            s_key,
        )
        if key in self.font_map:
            return self.font_map[key]

        parts = []
        if bold:
            parts.append("<b/>")
        if italic:
            parts.append("<i/>")
        if strike:
            parts.append("<strike/>")
        if underline:
            parts.append('<u val="single"/>')
        parts.append(f'<sz val="{sz or 10}"/>')
        col_xml = _color_element("color", color, color_spec, self.theme_colors, self.palette)
        if col_xml:
            parts.append(col_xml)
        parts.append(f'<name val="{_xml_escape(name or "Arial")}"/>')
        parts.append('<family val="2"/>')

        xml = f"<font>{''.join(parts)}</font>"
        idx = len(self.fonts)
        self.fonts.append(xml)
        self.font_map[key] = idx
        return idx

    def _get_or_add_fill(
        self,
        bg_color: str | None,
        pattern: str | None = None,
        bg_color_spec: dict[str, Any] | None = None,
        pattern_color: str | None = None,
        pattern_color_spec: dict[str, Any] | None = None,
        gradient: dict[str, Any] | None = None,
    ) -> int:
        if gradient is not None:
            key = ("gradient", _freeze(gradient))
            if key not in self.fill_map:
                self.fill_map[key] = len(self.fills)
                self.fills.append(self._gradient_xml(gradient))
            return self.fill_map[key]
        if pattern == "gradient":  # replaced by a colour, or gone
            pattern = "solid" if bg_color or bg_color_spec else None
        if (
            not bg_color
            and not bg_color_spec
            and not pattern_color
            and not pattern_color_spec
            and (not pattern or pattern == "none")
        ):
            return 0
        c_hex = _color_hex(bg_color)
        p_hex = _color_hex(pattern_color)
        key = (
            c_hex,
            _spec_key(bg_color_spec),
            p_hex,
            _spec_key(pattern_color_spec),
            pattern or "solid",
        )
        if key in self.fill_map:
            return self.fill_map[key]

        ptype = pattern or "solid"
        if ptype == "solid":
            fg_xml = _color_element(
                "fgColor", bg_color, bg_color_spec, self.theme_colors, self.palette
            )
            bg_xml = _color_element(
                "bgColor", bg_color, bg_color_spec, self.theme_colors, self.palette
            )
            if fg_xml or bg_xml:
                xml = (
                    f'<fill><patternFill patternType="{_xml_escape(ptype)}">'
                    f"{fg_xml}{bg_xml}</patternFill></fill>"
                )
            else:
                xml = f'<fill><patternFill patternType="{_xml_escape(ptype)}"/></fill>'
        else:
            fg_xml = _color_element(
                "fgColor", pattern_color, pattern_color_spec, self.theme_colors, self.palette
            )
            bg_xml = _color_element(
                "bgColor", bg_color, bg_color_spec, self.theme_colors, self.palette
            )
            xml = f'<fill><patternFill patternType="{ptype}">{fg_xml}{bg_xml}</patternFill></fill>'
        idx = len(self.fills)
        self.fills.append(xml)
        self.fill_map[key] = idx
        return idx

    def _gradient_xml(self, gradient: dict[str, Any]) -> str:
        names = ["degree"]
        attrs = ""
        if gradient.get("type") == "path":
            attrs = ' type="path"'
            names = ["left", "right", "top", "bottom"]
        for name in names:
            if gradient.get(name):
                attrs += f' {name}="{float(gradient[name]):.15g}"'
        stops = "".join(
            f'<stop position="{float(pos):.15g}">'
            f"{_color_element('color', color, spec, self.theme_colors, self.palette)}</stop>"
            for pos, color, spec in gradient["stops"]
        )
        return f"<fill><gradientFill{attrs}>{stops}</gradientFill></fill>"

    def _border_side_xml(self, tag: str, side: BorderStyle | None) -> str:
        if not side or not side.style or side.style == "none":
            return f"<{tag}/>"
        c_xml = _color_element(
            "color",
            side.color,
            getattr(side, "color_spec", None),
            self.theme_colors,
            self.palette,
        )
        return f'<{tag} style="{_xml_escape(side.style)}">{c_xml}</{tag}>'

    def _get_or_add_border(
        self,
        top: BorderStyle | None,
        bottom: BorderStyle | None,
        left: BorderStyle | None,
        right: BorderStyle | None,
        diag_up: BorderStyle | None = None,
        diag_down: BorderStyle | None = None,
    ) -> int:
        def _side_key(side: BorderStyle | None) -> tuple[Any, ...] | None:
            if not side:
                return None
            return (
                side.style,
                _color_hex(side.color),
                _spec_key(getattr(side, "color_spec", None)),
            )

        top_k = _side_key(top)
        bot_k = _side_key(bottom)
        left_k = _side_key(left)
        right_k = _side_key(right)
        key = (top_k, bot_k, left_k, right_k, _side_key(diag_up), _side_key(diag_down))
        if not any(key):
            return 0
        if key in self.border_map:
            return self.border_map[key]

        l_xml = self._border_side_xml("left", left)
        r_xml = self._border_side_xml("right", right)
        t_xml = self._border_side_xml("top", top)
        b_xml = self._border_side_xml("bottom", bottom)
        d_xml = self._border_side_xml("diagonal", diag_down or diag_up)
        flags = ' diagonalUp="1"' if diag_up else ""
        flags += ' diagonalDown="1"' if diag_down else ""

        xml = f"<border{flags}>{l_xml}{r_xml}{t_xml}{b_xml}{d_xml}</border>"
        idx = len(self.borders)
        self.borders.append(xml)
        self.border_map[key] = idx
        return idx

    def _get_or_add_num_fmt(self, code: str | None) -> int:
        if not code or code == "General":
            return 0
        if code in BUILTIN_CODE_TO_ID:
            return BUILTIN_CODE_TO_ID[code]
        if code in self.num_fmt_map:
            return self.num_fmt_map[code]
        fid = self._next_num_fmt_id
        self._next_num_fmt_id += 1
        self.num_fmts.append((fid, code))
        self.num_fmt_map[code] = fid
        return fid

    def get_style_index(self, cell: CellData | None, source_xf: int | None = None) -> int:
        """The ``cellXfs`` index for ``cell``.

        ``source_xf`` is the format the cell had in the opened file; it is kept while the
        cell's formatting still matches it, so formats that differ only in attributes the
        model does not keep (``pivotButton``, ``xfId``) survive a save.
        """
        if cell is None:
            return 0
        if source_xf is not None and self._source_signature_by_xf.get(
            source_xf
        ) == _format_signature(cell):
            return source_xf
        if self._source_xf_by_signature:
            original = self._source_xf_by_signature.get(_format_signature(cell))
            if original is not None:
                return original

        has_font = bool(
            cell.bold
            or cell.italic
            or cell.underline
            or cell.strike
            or cell.font_size != 10
            or cell.font_family != "Arial"
            or cell.fg_color
            or getattr(cell, "fg_color_spec", None)
        )
        has_fill = bool(
            cell.bg_color
            or getattr(cell, "bg_color_spec", None)
            or cell.pattern_color
            or getattr(cell, "pattern_color_spec", None)
            or (cell.pattern and cell.pattern != "none")
        )
        has_border = bool(
            cell.border_top
            or cell.border_bottom
            or cell.border_left
            or cell.border_right
            or cell.border_diag_up
            or cell.border_diag_down
        )
        has_num_fmt = bool(cell.format_code and cell.format_code != "General")
        has_align = bool(
            (cell.align_h and cell.align_h != "general")
            or (cell.align_v and cell.align_v != "bottom")
            or cell.wrap_text
            or cell.text_rotation
            or cell.shrink_to_fit
            or cell.indent
            or (cell.text_direction and cell.text_direction != "context")
        )

        quote = bool(getattr(cell, "quote_prefix", False))
        if not (has_font or has_fill or has_border or has_num_fmt or has_align or quote):
            return 0

        font_id = (
            self._get_or_add_font(
                cell.font_family,
                cell.font_size,
                cell.bold,
                cell.italic,
                cell.underline,
                cell.strike,
                cell.fg_color,
                color_spec=getattr(cell, "fg_color_spec", None),
            )
            if has_font
            else 0
        )
        fill_id = (
            self._get_or_add_fill(
                cell.bg_color,
                cell.pattern,
                bg_color_spec=getattr(cell, "bg_color_spec", None),
                pattern_color=cell.pattern_color,
                pattern_color_spec=getattr(cell, "pattern_color_spec", None),
                gradient=cell.active_gradient(),
            )
            if has_fill
            else 0
        )
        border_id = (
            self._get_or_add_border(
                cell.border_top,
                cell.border_bottom,
                cell.border_left,
                cell.border_right,
                cell.border_diag_up,
                cell.border_diag_down,
            )
            if has_border
            else 0
        )
        num_fmt_id = self._get_or_add_num_fmt(cell.format_code) if has_num_fmt else 0

        align_key = None
        if has_align:
            ro_val = None
            if cell.text_direction == "ltr":
                ro_val = "1"
            elif cell.text_direction == "rtl":
                ro_val = "2"
            align_key = (
                cell.align_h if cell.align_h != "general" else None,
                cell.align_v if cell.align_v != "bottom" else None,
                bool(cell.wrap_text),
                bool(cell.shrink_to_fit),
                int(cell.text_rotation or 0),
                int(cell.indent or 0),
                ro_val,
            )

        xf_key = (font_id, fill_id, border_id, num_fmt_id, align_key, quote)
        if xf_key in self.cell_xf_map:
            return self.cell_xf_map[xf_key]

        idx = len(self.cell_xfs)
        self.cell_xfs.append(
            {
                "numFmtId": num_fmt_id,
                "fontId": font_id,
                "fillId": fill_id,
                "borderId": border_id,
                "align": align_key,
                "quotePrefix": quote,
            }
        )
        self.cell_xf_map[xf_key] = idx
        return idx

    def add_dxf(
        self,
        bg_color: str | None = None,
        fg_color: str | None = None,
        bold: bool | None = None,
        italic: bool | None = None,
        bg_color_spec: dict[str, Any] | None = None,
        fg_color_spec: dict[str, Any] | None = None,
        borders: dict[str, BorderStyle] | None = None,
        number_format: str | None = None,
    ) -> int:
        """Register differential formatting record for conditional formatting."""
        self.dxfs.append(
            self._dxf_record(
                bg_color=bg_color,
                fg_color=fg_color,
                bold=bold,
                italic=italic,
                bg_color_spec=bg_color_spec,
                fg_color_spec=fg_color_spec,
                borders=borders,
                number_format=number_format,
            )
        )
        return len(self.dxfs) - 1

    def dxf_children_xml(self, **look: Any) -> str:
        """What a ``<dxf>`` of the same arguments as :meth:`add_dxf` holds, for a rule that
        carries its own."""
        xml = self._dxf_xml(self._dxf_record(**look))
        return xml.removeprefix("<dxf>").removesuffix("</dxf>")

    def _dxf_record(
        self,
        *,
        bg_color: str | None = None,
        fg_color: str | None = None,
        bold: bool | None = None,
        italic: bool | None = None,
        bg_color_spec: dict[str, Any] | None = None,
        fg_color_spec: dict[str, Any] | None = None,
        borders: dict[str, BorderStyle] | None = None,
        number_format: str | None = None,
    ) -> dict[str, Any]:
        dxf: dict[str, Any] = {
            "bg_color": bg_color,
            "fg_color": fg_color,
            "bg_color_spec": bg_color_spec,
            "fg_color_spec": fg_color_spec,
            "bold": bold,
            "italic": italic,
            "borders": borders,
        }
        if number_format:
            dxf["num_fmt"] = (self._get_or_add_num_fmt(number_format), number_format)
        return dxf

    def _xf_xml(self, xf: dict[str, Any]) -> str:
        """Serialize one ``<xf>`` record of ``cellXfs``."""
        attrs = [
            f'numFmtId="{xf["numFmtId"]}"',
            f'fontId="{xf["fontId"]}"',
            f'fillId="{xf["fillId"]}"',
            f'borderId="{xf["borderId"]}"',
            'xfId="0"',
        ]
        if xf["numFmtId"] != 0:
            attrs.append('applyNumberFormat="1"')
        if xf["fontId"] != 0:
            attrs.append('applyFont="1"')
        if xf["fillId"] != 0:
            attrs.append('applyFill="1"')
        if xf["borderId"] != 0:
            attrs.append('applyBorder="1"')
        if xf.get("quotePrefix"):
            attrs.append('quotePrefix="1"')

        align_attrs = []
        if xf["align"]:
            h, v, wrap, shrink, rot, ind, ro = xf["align"]
            if h:
                align_attrs.append(f'horizontal="{h}"')
            if v:
                align_attrs.append(f'vertical="{v}"')
            if wrap:
                align_attrs.append('wrapText="1"')
            if shrink:
                align_attrs.append('shrinkToFit="1"')
            if rot:
                align_attrs.append(f'textRotation="{rot}"')
            if ind:
                align_attrs.append(f'indent="{ind}"')
            if ro:
                align_attrs.append(f'readingOrder="{ro}"')

        if align_attrs:
            attrs.append('applyAlignment="1"')
            return f"<xf {' '.join(attrs)}><alignment {' '.join(align_attrs)}/></xf>"
        return f"<xf {' '.join(attrs)}/>"

    def _dxf_xml(self, d: dict[str, Any]) -> str:
        """Serialize one ``<dxf>`` differential format."""
        parts = ["<dxf>"]
        font_parts = []
        if d.get("bold"):
            font_parts.append('<b val="1"/>')
        if d.get("italic"):
            font_parts.append('<i val="1"/>')
        if d.get("fg_color") or d.get("fg_color_spec"):
            col_xml = _color_element(
                "color", d.get("fg_color"), d.get("fg_color_spec"), self.theme_colors, self.palette
            )
            if col_xml:
                font_parts.append(col_xml)
        if font_parts:
            parts.append(f"<font>{''.join(font_parts)}</font>")
        if num_fmt := d.get("num_fmt"):
            fid, code = num_fmt
            parts.append(f'<numFmt numFmtId="{fid}" formatCode="{_xml_escape(code)}"/>')
        if d.get("bg_color") or d.get("bg_color_spec"):
            fg_xml = _color_element(
                "fgColor",
                d.get("bg_color"),
                d.get("bg_color_spec"),
                self.theme_colors,
                self.palette,
            )
            if fg_xml:
                parts.append(
                    f'<fill><patternFill patternType="solid">{fg_xml}</patternFill></fill>'
                )
        if borders := d.get("borders"):
            sides = ("left", "right", "top", "bottom")
            xml = "".join(self._border_side_xml(side, borders.get(side)) for side in sides)
            parts.append(f"<border>{xml}</border>")
        parts.append("</dxf>")
        return "".join(parts)

    def to_styles_xml(self) -> bytes:
        if self._source_root is not None:
            return self._merge_into_source()
        parts = [XML_HEADER, f'<styleSheet xmlns="{NS_MAIN}">']

        # 1. numFmts
        if self.num_fmts:
            parts.append(f'<numFmts count="{len(self.num_fmts)}">')
            for fid, code in self.num_fmts:
                parts.append(f'<numFmt numFmtId="{fid}" formatCode="{_xml_escape(code)}"/>')
            parts.append("</numFmts>")

        # 2. fonts
        parts.append(f'<fonts count="{len(self.fonts)}">')
        parts.extend(self.fonts)
        parts.append("</fonts>")

        # 3. fills
        parts.append(f'<fills count="{len(self.fills)}">')
        parts.extend(self.fills)
        parts.append("</fills>")

        # 4. borders
        parts.append(f'<borders count="{len(self.borders)}">')
        parts.extend(self.borders)
        parts.append("</borders>")

        # 5. cellStyleXfs (1 normal default)
        parts.append(
            '<cellStyleXfs count="1">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
            "</cellStyleXfs>"
        )

        # 6. cellXfs
        parts.append(f'<cellXfs count="{len(self.cell_xfs)}">')
        parts.extend(self._xf_xml(xf) for xf in self.cell_xfs)
        parts.append("</cellXfs>")

        # 7. cellStyles
        parts.append(
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        )

        # 8. dxfs
        if not self.dxfs:
            parts.append('<dxfs count="0"/>')
        else:
            parts.append(f'<dxfs count="{len(self.dxfs)}">')
            parts.extend(self._dxf_xml(d) for d in self.dxfs)
            parts.append("</dxfs>")

        # 9. tableStyles
        parts.append(
            '<tableStyles count="0" defaultTableStyle="TableStyleMedium2" '
            'defaultPivotStyle="PivotStyleLight16"/>'
        )

        # 10. Optional custom indexedColors
        if self.indexed_palette:
            idx_xml = "".join(
                f'<rgbColor rgb="{_color_hex(c) or "FF000000"}"/>'
                for c in self.indexed_palette[:64]
            )
            parts.append(f"<colors><indexedColors>{idx_xml}</indexedColors></colors>")

        parts.append("</styleSheet>")
        return "".join(parts).encode("utf-8")


def _serialize_sheet_data(
    sheet: SheetDataModel,
    style_manager: StyleManager,
    sst_manager: SharedStringsManager,
) -> str:
    """Serialize the <sheetData>...</sheetData> XML block for a worksheet."""
    parts = ["<sheetData>"]
    rows_dict: dict[int, list[tuple[int, CellData]]] = {}
    for (r, c), cell in sheet.cells.items():
        if r not in rows_dict:
            rows_dict[r] = []
        rows_dict[r].append((c, cell))

    thick_rows: dict[int, str] = sheet.extra.get(THICK) or {}
    outline_rows = sheet.extra.get("outline_rows") or {}
    cell_xfs: dict[tuple[int, int], int] = sheet.extra.get("xlsx_cell_xfs") or {}
    row_xfs: dict[int, int] = sheet.extra.get("xlsx_row_xfs") or {}
    array_formulas: dict[tuple[int, int], tuple[str, str]] = sheet.extra.get(FILE_ARRAYS) or {}
    dynamic_arrays: set[tuple[int, int]] = sheet.extra.get(DYNAMIC_ARRAYS) or set()
    spilled = spills(sheet)
    row_styles = getattr(sheet, "row_styles", None) or {}
    all_row_indices = (
        set(rows_dict.keys())
        | set(sheet.geometry.custom_row_heights.keys())
        | set(sheet.geometry.hidden_rows)
        | set(outline_rows.keys())
        | set(row_styles.keys())
        | set(row_xfs.keys())
        | set(thick_rows.keys())
    )

    for r in sorted(all_row_indices):
        c_list = sorted(rows_dict.get(r, []), key=lambda x: x[0])
        r_1 = r + 1

        row_attrs = [f'r="{r_1}"']
        if c_list:
            min_c = c_list[0][0] + 1
            max_c = c_list[-1][0] + 1
            row_attrs.append(f'spans="{min_c}:{max_c}"')

        size_attrs = height_attrs(sheet, r) + thick_rows.get(r, "")
        if size_attrs:
            row_attrs.append(size_attrs.strip())

        if r in sheet.geometry.hidden_rows:
            row_attrs.append('hidden="1"')

        row_outline = int(outline_rows.get(r, 0) or 0)
        if row_outline > 0:
            row_attrs.append(f'outlineLevel="{row_outline}"')

        # Row format (<row s customFormat>): one set in Ledger, else the file's own.
        row_s: int | None = None
        if r in row_styles:
            row_s = style_manager.get_style_index(row_styles[r], row_xfs.get(r))
        elif r in row_xfs:
            row_s = row_xfs[r]
        if row_s is not None:
            row_attrs.append(f's="{row_s}" customFormat="1"')

        if not c_list:
            parts.append(f"<row {' '.join(row_attrs)}/>")
            continue

        parts.append(f"<row {' '.join(row_attrs)}>")
        for c, cell in c_list:
            c_ref = cell_name(r, c)
            s_idx = style_manager.get_style_index(cell, cell_xfs.get((r, c)))
            # In a formatted row a cell without its own format says so.
            s_attr = f' s="{s_idx}"' if s_idx != 0 or row_s else ""

            formula = cell.formula
            if formula and (fn_name := formula_missing_argument(formula)) is not None:
                # Excel refuses a workbook holding "=SUM()" (-2146827284, issue #778):
                # the cell is saved with its value only.
                logger.warning(
                    "Cell %s!%s: %s() is missing its required argument; saved as a value",
                    sheet.name,
                    c_ref,
                    fn_name,
                )
                formula = ""
            if formula:
                f_text = formula.lstrip("=")
                array = array_formulas.get((r, c))
                if array is not None and array[1].lstrip("=") == f_text:
                    # Array (CSE) formula from the file, still unedited.
                    ref = array[0]
                    if (r, c) in dynamic_arrays and (r, c) in spilled:
                        ref = f"{c_ref}:{cell_name(*spilled[(r, c)])}"  # its size now
                    f_xml = f'<f t="array" ref="{ref}">{_xml_escape(f_text)}</f>'
                else:
                    f_xml = f"<f>{_xml_escape(f_text)}</f>"
                v_xml = ""
                t_attr = ""
                if cell.value is not None:
                    if isinstance(cell.value, bool):
                        t_attr = ' t="b"'
                        v_xml = f"<v>{1 if cell.value else 0}</v>"
                    elif _is_not_a_number(cell.value):
                        t_attr = ' t="e"'
                        v_xml = "<v>#NUM!</v>"
                    elif isinstance(cell.value, (int, float)):
                        v_xml = f"<v>{cell.value}</v>"
                    elif (err := _xlsx_error_code(cell.value)) is not None:
                        t_attr = ' t="e"'
                        v_xml = f"<v>{_xml_escape(err)}</v>"
                    elif isinstance(cell.value, str):
                        t_attr = ' t="str"'
                        v_xml = f"<v>{_xml_escape(cell.value)}</v>"
                parts.append(f'<c r="{c_ref}"{s_attr}{t_attr}>{f_xml}{v_xml}</c>')
            else:
                if cell.value is None:
                    if s_attr:
                        parts.append(f'<c r="{c_ref}"{s_attr}/>')
                elif isinstance(cell.value, bool):
                    parts.append(
                        f'<c r="{c_ref}"{s_attr} t="b"><v>{1 if cell.value else 0}</v></c>'
                    )
                elif _is_not_a_number(cell.value):
                    parts.append(f'<c r="{c_ref}"{s_attr} t="e"><v>#NUM!</v></c>')
                elif isinstance(cell.value, (int, float)):
                    parts.append(f'<c r="{c_ref}"{s_attr}><v>{cell.value}</v></c>')
                elif (err := _xlsx_error_code(cell.value, result=False)) is not None:
                    parts.append(f'<c r="{c_ref}"{s_attr} t="e"><v>{_xml_escape(err)}</v></c>')
                elif isinstance(cell.value, str):
                    sst_id = sst_manager.add(cell.value, cell.rich_runs)
                    parts.append(f'<c r="{c_ref}"{s_attr} t="s"><v>{sst_id}</v></c>')
                else:
                    sst_id = sst_manager.add(str(cell.value), cell.rich_runs)
                    parts.append(f'<c r="{c_ref}"{s_attr} t="s"><v>{sst_id}</v></c>')

        parts.append("</row>")

    parts.append("</sheetData>")
    return "".join(parts)


_X14_CF_EXT_URI = "{78C0D931-6437-407d-A8EE-F0AAD7539E65}"
_X14_CF_RULE_EXT_URI = "{B025F937-C7B1-47D3-B67F-A62EFF666E3E}"
_NS_X14 = "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main"
#: The x14 rules the model holds, besides the data bars that belong to a main rule.
_X14_MODELLED_TYPES = X14_FORMULA_RULE_TYPES | {"iconSet"}
_NS_XM = "http://schemas.microsoft.com/office/excel/2006/main"


def _icon_set_attrs(ic: Any, x14: bool) -> str:
    attrs = [f'iconSet="{_xml_escape(ic.set_name)}"']
    if not ic.show_value:
        attrs.append('showValue="0"')
    if not ic.percent:
        attrs.append('percent="0"')
    if ic.reverse:
        attrs.append('reverse="1"')
    if x14 and ic.custom:
        attrs.append('custom="1"')
    return " ".join(attrs)


def _icon_set_rule_xml(rule: Any) -> str:
    """Serialize a main-namespace ``<cfRule type="iconSet">``."""
    ic = rule.icon_set
    stop = ' stopIfTrue="1"' if rule.stop_if_true else ""
    out = [f'<cfRule type="iconSet" priority="{rule.priority}"{stop}>']
    out.append(f"<iconSet {_icon_set_attrs(ic, False)}>")
    for cfvo in ic.cfvos:
        v_attr = f' val="{_xml_escape(str(cfvo.val))}"' if cfvo.val is not None else ""
        g_attr = ' gte="0"' if not getattr(cfvo, "gte", True) else ""
        out.append(f'<cfvo type="{cfvo.type}"{v_attr}{g_attr}/>')
    out.append("</iconSet></cfRule>")
    return "".join(out)


def _new_x14_id() -> str:
    return "{" + str(uuid.uuid4()).upper() + "}"


# Ends of a data bar only Excel 2010 knows, and what the main rule says instead.
_X14_ENDS = {"autoMin": "min", "autoMax": "max"}


def _x14_data_bar_needed(db: Any) -> bool:
    """Whether a data bar has Excel 2010 options (border, solid fill, automatic ends, an
    axis) that need the x14 ext."""
    return (
        bool(getattr(db, "border", False))
        or not getattr(db, "gradient", True)
        or db.axis_position != "none"
        or any(cfvo.type in _X14_ENDS for cfvo in db.cfvos)
    )


def _x14_data_bar_xml(rule: Any, rid: str, style_manager: StyleManager) -> str:
    """``<x14:cfRule type="dataBar">`` carrying a bar's Excel 2010 options."""
    db = rule.data_bar

    def colour(tag: str, value: str | None) -> str:
        xml = _color_element(tag, value, None, style_manager.theme_colors, style_manager.palette)
        return xml.replace(f"<{tag} ", f"<x14:{tag} ") if xml else ""

    border = ' border="1"' if db.border else ""
    gradient = ' gradient="0"' if not db.gradient else ""
    options = ""
    if db.neg_same_as_pos:
        options += ' negativeBarColorSameAsPositive="1"'
    if not db.neg_border_same_as_pos:
        options += ' negativeBarBorderColorSameAsPositive="0"'
    if db.axis_position in ("middle", "none"):
        options += f' axisPosition="{db.axis_position}"'
    out = [
        f'<x14:cfRule type="dataBar" id="{rid}">'
        f'<x14:dataBar minLength="{int(db.min_len * 100)}" maxLength="{int(db.max_len * 100)}"'
        f"{border}{gradient}{options}>"
    ]
    for cfvo in db.cfvos:
        if cfvo.val is not None and cfvo.type not in ("min", "max"):
            out.append(
                f'<x14:cfvo type="{cfvo.type}"><xm:f>{_xml_escape(str(cfvo.val))}</xm:f></x14:cfvo>'
            )
        else:
            out.append(f'<x14:cfvo type="{cfvo.type}"/>')
    if db.border:
        out.append(colour("borderColor", db.border_color or db.color))
    out.append(colour("negativeFillColor", db.neg_color))
    if db.border and not db.neg_border_same_as_pos:
        out.append(colour("negativeBorderColor", db.neg_border_color or db.neg_color))
    out.append(colour("axisColor", db.axis_color))
    out.append("</x14:dataBar></x14:cfRule>")
    return "".join(out)


def _cf_rule_look(rule: Any) -> dict[str, Any]:
    """The arguments of ``StyleManager.add_dxf`` for the look of a rule."""
    return {
        "bg_color": rule.bg_color,
        "fg_color": rule.fg_color,
        "bold": rule.bold,
        "italic": rule.italic,
        "bg_color_spec": getattr(rule, "bg_color_spec", None),
        "fg_color_spec": getattr(rule, "fg_color_spec", None),
        "borders": {
            name.removeprefix("border_"): border
            for name in CF_BORDERS
            if (border := getattr(rule, name, None)) is not None
        },
        "number_format": getattr(rule, "number_format", None),
    }


def _x14_formula_rule_xml(rule: Any, rid: str, style_manager: StyleManager) -> str:
    """A ``<x14:cfRule>`` with formulas; it carries its look instead of pointing to a dxf."""
    if rule.x14_source:
        return str(rule.x14_source)
    attrs = f'type="{rule.type}" priority="{rule.priority}"'
    if rule.stop_if_true:
        attrs += ' stopIfTrue="1"'
    if rule.operator:
        attrs += f' operator="{rule.operator}"'
    if rule.text:
        attrs += f' text="{_xml_escape(rule.text)}"'
    formulas = "".join(f"<xm:f>{_xml_escape(str(f))}</xm:f>" for f in rule.formula)
    look = style_manager.dxf_children_xml(**_cf_rule_look(rule))
    return f'<x14:cfRule {attrs} id="{rid}">{formulas}<x14:dxf>{look}</x14:dxf></x14:cfRule>'


def _x14_icon_set_ext_xml(
    formats: list[tuple[str, list[tuple[Any, str]]]], style_manager: StyleManager
) -> str:
    """Serialize the x14-only rules and data bar options into a worksheet ``<extLst>``."""
    out = [
        f'<extLst><ext uri="{_X14_CF_EXT_URI}" xmlns:x14="{_NS_X14}">',
        "<x14:conditionalFormattings>",
    ]
    for sqref, rules in formats:
        out.append(f'<x14:conditionalFormatting xmlns:xm="{_NS_XM}">')
        for rule, rid in rules:
            if rule.data_bar is not None:
                out.append(_x14_data_bar_xml(rule, rid, style_manager))
                continue
            if rule.icon_set is None:
                out.append(_x14_formula_rule_xml(rule, rid, style_manager))
                continue
            ic = rule.icon_set
            stop = ' stopIfTrue="1"' if rule.stop_if_true else ""
            out.append(f'<x14:cfRule type="iconSet" priority="{rule.priority}"{stop} id="{rid}">')
            out.append(f"<x14:iconSet {_icon_set_attrs(ic, True)}>")
            for cfvo in ic.cfvos:
                g_attr = ' gte="0"' if not getattr(cfvo, "gte", True) else ""
                if cfvo.val is not None:
                    out.append(
                        f'<x14:cfvo type="{cfvo.type}"{g_attr}>'
                        f"<xm:f>{_xml_escape(str(cfvo.val))}</xm:f></x14:cfvo>"
                    )
                else:
                    out.append(f'<x14:cfvo type="{cfvo.type}"{g_attr}/>')
            for c_set, c_id in ic.custom:
                out.append(f'<x14:cfIcon iconSet="{_xml_escape(c_set)}" iconId="{c_id}"/>')
            out.append("</x14:iconSet></x14:cfRule>")
        out.append(f"<xm:sqref>{_xml_escape(sqref)}</xm:sqref></x14:conditionalFormatting>")
    out.append("</x14:conditionalFormattings></ext></extLst>")
    return "".join(out)


#: Attribute order of ``CT_SheetView``.
_SHEET_VIEW_ATTR_ORDER = (
    "windowProtection",
    "showFormulas",
    "showGridLines",
    "showRowColHeaders",
    "showZeros",
    "rightToLeft",
    "tabSelected",
    "showRuler",
    "showOutlineSymbols",
    "defaultGridColor",
    "showWhiteSpace",
    "view",
    "topLeftCell",
    "colorId",
    *SHEET_VIEW_ZOOM_ATTRS,
)


def _sheet_view_zooms(vs: SheetViewState) -> dict[str, str]:
    """The zoom attributes of ``<sheetView>``.

    While the view and its zoom are as read they are the file's own. A new zoom is also
    the zoom of the view it was set in; the other views keep theirs.
    """
    kept = {k: vs.source_attrs[k] for k in SHEET_VIEW_ZOOM_ATTRS if k in vs.source_attrs}
    if vs.source_zoom is not None:
        view, zoom = vs.source_zoom
        if (view, zoom or 100) == (vs.view, vs.zoom_scale or 100):
            return kept
    kept.pop("zoomScale", None)
    scale = str(max(10, min(400, int(vs.zoom_scale)))) if vs.zoom_scale else ""
    if scale:
        kept["zoomScale"] = scale
    if vs.view == "pageBreakPreview":
        # Without this attribute the preview opens at 60%.
        kept["zoomScaleSheetLayoutView"] = scale or "100"
    else:
        own = "zoomScalePageLayoutView" if vs.view == "pageLayout" else "zoomScaleNormal"
        if own in kept:
            kept[own] = scale or "100"
    return kept


def _sheet_views_xml(sheet: SheetDataModel, is_active: bool) -> str:
    """Serialize ``<sheetViews>`` from ``sheet.view_state`` (attributes in CT_SheetView order)."""
    vs = sheet.view_state
    values = {**vs.source_attrs}
    for name in SHEET_VIEW_ZOOM_ATTRS:
        values.pop(name, None)
    values.update(_sheet_view_zooms(vs))
    if vs.show_formulas:
        values["showFormulas"] = "1"
    if not vs.show_grid_lines:
        values["showGridLines"] = "0"
    if not vs.show_headers:
        values["showRowColHeaders"] = "0"
    if not vs.show_zeros:
        values["showZeros"] = "0"
    if is_active:
        values["tabSelected"] = "1"
    if vs.view in ("pageBreakPreview", "pageLayout"):
        values["view"] = vs.view
    if vs.top_left_cell and vs.top_left_rc() is not None:
        values["topLeftCell"] = vs.top_left_cell
    attrs = [f'{k}="{_xml_escape(values[k])}"' for k in _SHEET_VIEW_ATTR_ORDER if k in values]
    attrs.append('workbookViewId="0"')
    attr_str = "".join(f" {a}" for a in attrs)
    inner_xml = panes_xml(sheet)
    if inner_xml:
        return f"<sheetViews><sheetView{attr_str}>{inner_xml}</sheetView></sheetViews>"
    return f"<sheetViews><sheetView{attr_str}/></sheetViews>"


_RE_SHEET_VIEW_TAG = re.compile(rb"<(?:\w+:)?sheetView\b[^>]*>")
_RE_TAB_SELECTED = re.compile(rb"""\stabSelected\s*=\s*(["'])(.*?)\1""")
_RE_FIRST_WINDOW = re.compile(rb"""\sworkbookViewId\s*=\s*(["'])0\1""")


def _first_window_view(ws_bytes: bytes) -> re.Match[bytes] | None:
    """The ``<sheetView>`` tag of the workbook window whose ``activeTab`` Ledger writes."""
    end = ws_bytes.find(b"sheetData")  # the views come before the cells
    head = ws_bytes if end < 0 else ws_bytes[:end]
    return next(
        (m for m in _RE_SHEET_VIEW_TAG.finditer(head) if _RE_FIRST_WINDOW.search(m.group(0))),
        None,
    )


def _is_tab_selected(ws_bytes: bytes) -> bool:
    """Whether a worksheet part says its tab is selected."""
    view = _first_window_view(ws_bytes)
    selected = _RE_TAB_SELECTED.search(view.group(0)) if view else None
    return selected is not None and selected.group(2) in (b"1", b"true")


def _with_tab_selected(ws_bytes: bytes, selected: bool) -> bytes:
    """``ws_bytes`` with its tab selected or not; nothing else in the part changes."""
    view = _first_window_view(ws_bytes)
    if view is None or _is_tab_selected(ws_bytes) == selected:
        return ws_bytes
    tag = _RE_TAB_SELECTED.sub(b"", view.group(0))
    if selected:
        tag = re.sub(rb"(sheetView)\b", rb'\1 tabSelected="1"', tag, count=1)
    return ws_bytes[: view.start()] + tag + ws_bytes[view.end() :]


def _breaks_xml(tag: str, breaks: list[int], max_index: int) -> str:
    """Serialize stored manual page breaks as ``<rowBreaks>``/``<colBreaks>``."""
    ids = sorted({b for b in breaks if b > 0})
    if not ids:
        return ""
    brks = "".join(f'<brk id="{b}" max="{max_index}" man="1"/>' for b in ids)
    return f'<{tag} count="{len(ids)}" manualBreakCount="{len(ids)}">{brks}</{tag}>'


def _cf_sqref(cf: Any) -> str:
    """Return ``cf.sqref``, falling back to formatted ``cf.ranges`` if empty."""
    sqref = getattr(cf, "sqref", "") or ""
    if sqref.strip():
        return sqref.strip()
    parts: list[str] = []
    for r1, c1, r2, c2 in getattr(cf, "ranges", []) or []:
        parts.append(
            f"{cell_name(r1, c1)}:{cell_name(r2, c2)}"
            if (r1, c1) != (r2, c2)
            else cell_name(r1, c1)
        )
    return " ".join(parts) or "A1"


_CF_TWO_FORMULA_OPERATORS = frozenset({"between", "notBetween"})
_CF_FORMULA_TYPES = frozenset({"cellIs", "expression"})


def _cf_rule_missing_formula(rule: Any) -> str | None:
    """Why a cellIs/expression rule cannot be written, or None when it is complete.

    ``between`` and ``notBetween`` need both ``<formula>`` bounds; other cellIs and
    expression rules need one.
    """
    if rule.type not in _CF_FORMULA_TYPES:
        return None
    count = sum(1 for f in rule.formula if str(f).strip())
    if rule.type == "cellIs" and rule.operator in _CF_TWO_FORMULA_OPERATORS:
        return None if count >= 2 else f"operator {rule.operator} needs 2 formulas, has {count}"
    return None if count >= 1 else "no formula"


def _serialize_conditional_formatting_blocks(
    sheet: SheetDataModel,
    style_manager: StyleManager,
) -> tuple[list[str], list[tuple[str, list[Any]]]]:
    """Serialize ``<conditionalFormatting>`` blocks and collect the x14-only rules."""
    parts: list[str] = []
    x14_icon_formats: list[tuple[str, list[tuple[Any, str]]]] = []
    for cf in getattr(sheet, "conditional_formats", []):
        sqref = _cf_sqref(cf)
        x14_entries: list[tuple[Any, str]] = []
        x14_icon_formats.append((sqref, x14_entries))
        main_rules = []
        for rule in cf.rules:
            kept_as_is = bool(rule.x14 and rule.x14_source)
            if not kept_as_is and (missing := _cf_rule_missing_formula(rule)) is not None:
                # A malformed rule (``between`` with one bound) makes Excel repair the
                # file, so it is not written (issue #778).
                logger.warning(
                    "Conditional format %s on %s: %s; rule not saved", rule.type, sqref, missing
                )
                continue
            if rule.needs_x14():
                x14_entries.append((rule, _new_x14_id()))
            else:
                main_rules.append(rule)
        if not main_rules:
            continue
        parts.append(f'<conditionalFormatting sqref="{_xml_escape(sqref)}">')
        for rule in main_rules:
            if rule.icon_set is not None:
                parts.append(_icon_set_rule_xml(rule))
            elif rule.color_scale:
                parts.append(f'<cfRule type="colorScale" priority="{rule.priority}">')
                parts.append("<colorScale>")
                for cfvo in rule.color_scale.cfvos:
                    v_attr = f' val="{_xml_escape(str(cfvo.val))}"' if cfvo.val is not None else ""
                    parts.append(f'<cfvo type="{cfvo.type}"{v_attr}/>')
                color_specs = getattr(rule.color_scale, "color_specs", None) or []
                for idx_col, col in enumerate(rule.color_scale.colors):
                    spec = color_specs[idx_col] if idx_col < len(color_specs) else None
                    col_xml = _color_element(
                        "color",
                        col,
                        spec,
                        style_manager.theme_colors,
                        style_manager.palette,
                    )
                    parts.append(col_xml or '<color rgb="FFFFFFFF"/>')
                parts.append("</colorScale>")
                parts.append("</cfRule>")
            elif rule.data_bar:
                db = rule.data_bar
                show_attr = ' showValue="0"' if not getattr(db, "show_value", True) else ""
                parts.append(
                    f'<cfRule type="dataBar" priority="{rule.priority}">'
                    f'<dataBar minLength="{int(db.min_len * 100)}" '
                    f'maxLength="{int(db.max_len * 100)}"{show_attr}>'
                )
                for cfvo in db.cfvos:
                    v_attr = f' val="{_xml_escape(str(cfvo.val))}"' if cfvo.val is not None else ""
                    kind = _X14_ENDS.get(cfvo.type, cfvo.type)
                    parts.append(f'<cfvo type="{kind}"{v_attr}/>')
                col_xml = _color_element(
                    "color",
                    db.color,
                    getattr(db, "color_spec", None),
                    style_manager.theme_colors,
                    style_manager.palette,
                )
                parts.append(col_xml or '<color rgb="FF638EC6"/>')
                parts.append("</dataBar>")
                if _x14_data_bar_needed(db):
                    rid = _new_x14_id()
                    parts.append(
                        f'<extLst><ext uri="{_X14_CF_RULE_EXT_URI}" xmlns:x14="{_NS_X14}">'
                        f"<x14:id>{rid}</x14:id></ext></extLst>"
                    )
                    x14_entries.append((rule, rid))
                parts.append("</cfRule>")
            else:
                dxf_id = style_manager.add_dxf(**_cf_rule_look(rule))
                r_attrs = [
                    f'type="{rule.type}"',
                    f'priority="{rule.priority}"',
                    f'dxfId="{dxf_id}"',
                ]
                if rule.operator:
                    r_attrs.append(f'operator="{rule.operator}"')
                if rule.stop_if_true:
                    r_attrs.append('stopIfTrue="1"')
                if rule.text:
                    r_attrs.append(f'text="{_xml_escape(rule.text)}"')
                parts.append(f"<cfRule {' '.join(r_attrs)}>")
                for f in rule.formula:
                    parts.append(f"<formula>{_xml_escape(str(f))}</formula>")
                parts.append("</cfRule>")
        parts.append("</conditionalFormatting>")
    return parts, [(sqref, entries) for sqref, entries in x14_icon_formats if entries]


def _sheet_format_pr_xml(sheet: SheetDataModel) -> str:
    """``<sheetFormatPr>``; a changed Standard Width is written as ``defaultColWidth``."""
    from atboffice.modules.spreadsheet.models.excel_units import default_col_px, px_to_width

    mdw = float(sheet.extra.get("excel_mdw") or DEFAULT_MDW)  # as <cols> widths are written
    px = sheet.geometry.default_col_width
    if px == default_col_px(mdw, None, None):
        return '<sheetFormatPr defaultRowHeight="20"/>'
    return f'<sheetFormatPr defaultColWidth="{px_to_width(px, mdw):g}" defaultRowHeight="20"/>'


def _cols_xml(sheet: SheetDataModel, style_manager: StyleManager | None = None) -> str:
    """Serialize ``<cols>``: custom widths, hidden columns, outline levels and column formats.

    Neighbouring columns with the same settings share one ``<col min max>`` record, as
    Excel writes them, so a format applied to a whole column range stays one record.
    """
    outline_cols = sheet.extra.get("outline_cols") or {}
    col_styles = getattr(sheet, "col_styles", None) or {}
    src_styles: dict[int, int] = {}
    for c1, c2, idx in sheet.extra.get("xlsx_col_xfs") or ():
        for c in range(c1, c2 + 1):
            src_styles[c] = idx
    style_cols = set(src_styles) | (set(col_styles) if style_manager is not None else set())
    col_indices = sorted(
        set(sheet.geometry.custom_col_widths.keys())
        | set(sheet.geometry.hidden_cols)
        | set(outline_cols.keys())
        | style_cols
    )
    if not col_indices:
        return ""
    mdw = float(sheet.extra.get("excel_mdw") or DEFAULT_MDW)
    # The file's own text for the widths it had: pixels do not always convert back to it.
    stored_widths: dict[int, tuple[int, str]] = sheet.extra.get(COL_WIDTH_TEXT) or {}
    style_cache: dict[int, int] = {}

    def col_attrs(c: int) -> tuple[str, ...]:
        attrs: list[str] = []
        style = None
        if style_manager is not None and c in col_styles:
            tmpl = col_styles[c]
            key = id(tmpl)
            if key not in style_cache:
                style_cache[key] = style_manager.get_style_index(tmpl, src_styles.get(c))
            style = style_cache[key]
        elif c in src_styles:
            style = src_styles[c]
        # Excel writes a width on every <col>; a formatted column keeps its current one.
        if c in sheet.geometry.custom_col_widths or style:
            # A hidden column keeps the width it has when it is shown again.
            px = sheet.geometry.custom_col_widths.get(c, sheet.geometry.default_col_width)
            stored_px, text = stored_widths.get(c, (None, ""))
            width = text if stored_px == px and text else f"{px_to_width(px, mdw):.8g}"
            attrs.append(f'width="{width}"')
        if c in sheet.geometry.custom_col_widths:
            attrs.append('customWidth="1"')
        if style:
            attrs.append(f'style="{style}"')
        if c in sheet.geometry.hidden_cols:
            attrs.append('hidden="1"')
        col_outline = int(outline_cols.get(c, 0) or 0)
        if col_outline > 0:
            attrs.append(f'outlineLevel="{col_outline}"')
        return tuple(attrs)

    parts = ["<cols>"]
    run_start = run_end = col_indices[0]
    run_attrs = col_attrs(run_start)
    for c in col_indices[1:]:
        attrs = col_attrs(c)
        if c == run_end + 1 and attrs == run_attrs:
            run_end = c
            continue
        parts.append(f'<col min="{run_start + 1}" max="{run_end + 1}" {" ".join(run_attrs)}/>')
        run_start = run_end = c
        run_attrs = attrs
    parts.append(f'<col min="{run_start + 1}" max="{run_end + 1}" {" ".join(run_attrs)}/>')
    parts.append("</cols>")
    return "".join(parts)


_PYTHON_PROTECTION_KEYS = {
    "enabled",
    "locked",
    "permissions",
    "has_password",
    "password_hash",
    "attrs",
}


def _scenarios_xml(sheet: SheetDataModel) -> str:
    """``<scenarios>`` from Tools > Scenarios (``sheet.extra["scenarios"]``)."""
    items = sheet.extra.get("scenarios") or []
    out = []
    for sc in items:
        values = sc.get("values") or {}
        if not values:
            continue
        cells = "".join(
            f'<inputCells r="{_xml_escape(str(ref).replace("$", ""))}" '
            f'val="{_xml_escape(str(v))}"/>'
            for ref, v in values.items()
        )
        attrs = f'name="{_xml_escape(str(sc.get("name", "")))}"'
        attrs += ' locked="1"' if sc.get("prevent_changes", True) else ""
        attrs += ' hidden="1"' if sc.get("hide") else ""
        attrs += f' count="{len(values)}"'
        if sc.get("comment"):
            attrs += f' comment="{_xml_escape(str(sc["comment"]))}"'
        out.append(f"<scenario {attrs}>{cells}</scenario>")
    if not out:
        return ""
    return f'<scenarios current="0" show="0">{"".join(out)}</scenarios>'


def _sheet_protection_xml(sheet: SheetDataModel) -> str:
    """Serialize ``<sheetProtection .../>`` if worksheet protection is active."""
    prot = getattr(sheet, "protection", None)
    if not isinstance(prot, dict) or not prot:
        return ""
    active = bool(prot.get("enabled") or prot.get("locked") or prot.get("sheet") in ("1", "true"))
    if not active:
        return ""
    raw_attrs = prot.get("attrs") if isinstance(prot.get("attrs"), dict) else prot
    attrs: dict[str, str] = {}
    for k, v in raw_attrs.items():
        if k in _PYTHON_PROTECTION_KEYS or v is None:
            continue
        attrs[str(k)] = str(v)
    attrs.setdefault("sheet", "1")
    if "permissions" in prot:  # protected here: like Excel, state only what is not the default
        attrs = {k: v for k, v in attrs.items() if SHEET_PROTECTION_DEFAULTS.get(k) != v}
    attr_str = " ".join(f'{k}="{_xml_escape(v)}"' for k, v in attrs.items())
    return f"<sheetProtection {attr_str}/>"


def _auto_filter_xml(sheet: SheetDataModel) -> str:
    """Serialize ``<autoFilter .../>`` and any active column filter criteria."""
    af = getattr(sheet, "auto_filter", None)
    if af is None:
        return ""
    ref_str = f"{cell_name(af.r1, af.c1)}:{cell_name(af.r2, af.c2)}"
    cols = getattr(af, "cols", None) or {}
    if not cols:
        raw_af = sheet.extra.get("auto_filter_xml")
        if raw_af:
            try:
                af_el = parse_lxml(raw_af.encode("utf-8"))
                af_el.set("ref", ref_str)
                return re.sub(
                    r'\s+xmlns="[^"]*"', "", LET.tostring(af_el, encoding="unicode"), count=1
                )
            except Exception:
                logger.debug(
                    "Stored autoFilter XML is malformed; writing a plain autoFilter", exc_info=True
                )
        return f'<autoFilter ref="{ref_str}"/>'

    parts = [f'<autoFilter ref="{ref_str}">']
    for col_offset, cf in sorted(cols.items()):
        if not cf.has_criteria():
            continue
        parts.append(f'<filterColumn colId="{int(col_offset)}">')
        if cf.values is not None or cf.blank:
            blank_attr = ' blank="1"' if cf.blank else ""
            if cf.values:
                parts.append(f"<filters{blank_attr}>")
                for val in sorted(cf.values):
                    parts.append(f'<filter val="{_xml_escape(str(val))}"/>')
                parts.append("</filters>")
            else:
                parts.append(f"<filters{blank_attr}/>")
        elif cf.custom_list:
            and_attr = ' and="1"' if cf.custom_and else ""
            parts.append(f"<customFilters{and_attr}>")
            for op, val in cf.custom_list:
                op_esc = _xml_escape(str(op))
                val_esc = _xml_escape(str(val))
                parts.append(f'<customFilter operator="{op_esc}" val="{val_esc}"/>')
            parts.append("</customFilters>")
        elif cf.top10_top is not None:
            top_v = "1" if cf.top10_top else "0"
            pct_v = "1" if cf.top10_percent else "0"
            parts.append(f'<top10 top="{top_v}" percent="{pct_v}" val="{int(cf.top10_val)}"/>')
        parts.append("</filterColumn>")
    parts.append("</autoFilter>")
    return "".join(parts)


def _prepare_sheet_hyperlinks(
    sheet: SheetDataModel,
    reserved_rids: set[str],
) -> tuple[list[dict[str, str]], list[tuple[str, str, str, str]]]:
    """Prepare ``<hyperlinks>`` entries and external ``REL_HYPERLINK`` relationships."""
    entries: list[dict[str, str]] = []
    rels: list[tuple[str, str, str, str]] = []
    for link in getattr(sheet, "links", None) or []:
        if not isinstance(link, dict):
            continue
        ref = str(link.get("ref") or "").strip()
        if not ref and "r" in link and "c" in link:
            ref = cell_name(int(link["r"]), int(link["c"]))
        if not ref:
            continue
        target = str(link.get("target") or "").strip()
        location = str(link.get("location") or "").strip()
        display = str(link.get("display") or "").strip()
        tooltip = str(link.get("tooltip") or "").strip()
        rid = ""
        if target:
            rid = _unique_id(reserved_rids)
            reserved_rids.add(rid)
            rels.append((rid, REL_HYPERLINK, target, "External"))
        entries.append(
            {
                "ref": ref,
                "r_id": rid,
                "location": location,
                "display": display,
                "tooltip": tooltip,
            }
        )
    return entries, rels


def _hyperlinks_xml(entries: Sequence[dict[str, str]] | None) -> str:
    """Serialize ``<hyperlinks>...</hyperlinks>`` element."""
    if not entries:
        return ""
    parts = ["<hyperlinks>"]
    for e in entries:
        attrs = [f'ref="{_xml_escape(e["ref"])}"']
        if e.get("r_id"):
            attrs.append(f'r:id="{_xml_escape(e["r_id"])}"')
        if e.get("location"):
            attrs.append(f'location="{_xml_escape(e["location"])}"')
        if e.get("tooltip"):
            attrs.append(f'tooltip="{_xml_escape(e["tooltip"])}"')
        if e.get("display"):
            attrs.append(f'display="{_xml_escape(e["display"])}"')
        parts.append(f"<hyperlink {' '.join(attrs)}/>")
    parts.append("</hyperlinks>")
    return "".join(parts)


def _serialize_worksheet(
    sheet: SheetDataModel,
    style_manager: StyleManager,
    sst_manager: SharedStringsManager,
    is_active: bool,
    drawing_rid: str | None = None,
    legacy_drawing_rid: str | None = None,
    hyperlink_entries: Sequence[dict[str, str]] | None = None,
) -> bytes:
    """Serialize a single worksheet to SpreadsheetML XML."""
    coords = list(sheet.cells.keys())
    for m in sheet.merges:
        coords.append((m[0], m[1]))
        coords.append((m[2], m[3]))

    if coords:
        min_r = min(r for r, _ in coords)
        max_r = max(r for r, _ in coords)
        min_c = min(c for _, c in coords)
        max_c = max(c for _, c in coords)
        dim_ref = f"{cell_name(min_r, min_c)}:{cell_name(max_r, max_c)}"
    else:
        dim_ref = "A1"

    parts = [
        XML_HEADER,
        f'<worksheet xmlns="{NS_MAIN}" xmlns:r="{NS_R}">',
        _sheet_pr_xml(sheet),
        f'<dimension ref="{dim_ref}"/>',
        _sheet_views_xml(sheet, is_active),
        _sheet_format_pr_xml(sheet),
    ]

    # Columns (<cols>)
    cols_xml = _cols_xml(sheet, style_manager)
    if cols_xml:
        parts.append(cols_xml)

    # Rows and cells (<sheetData>)
    parts.append(_serialize_sheet_data(sheet, style_manager, sst_manager))

    # Worksheet protection (<sheetProtection>) and AutoFilter (<autoFilter>)
    sp_xml = _sheet_protection_xml(sheet)
    if sp_xml:
        parts.append(sp_xml)
    parts.append(edit_ranges.to_xml(sheet.edit_ranges))
    sc_xml = _scenarios_xml(sheet)
    if sc_xml:
        parts.append(sc_xml)
    af_xml = _auto_filter_xml(sheet)
    if af_xml:
        parts.append(af_xml)

    # Merged cells (<mergeCells>)
    if sheet.merges:
        parts.append(f'<mergeCells count="{len(sheet.merges)}">')
        for m in sheet.merges:
            ref = f"{cell_name(m[0], m[1])}:{cell_name(m[2], m[3])}"
            parts.append(f'<mergeCell ref="{ref}"/>')
        parts.append("</mergeCells>")

    # Conditional Formatting (<conditionalFormatting>)
    cf_parts, x14_icon_formats = _serialize_conditional_formatting_blocks(sheet, style_manager)
    parts.extend(cf_parts)

    # Data Validations (<dataValidations>)
    dvs = getattr(sheet, "data_validations", [])
    if dvs:
        parts.append(f'<dataValidations count="{len(dvs)}">')
        for dv in dvs:
            # "Any value" is the default, and the format does not know the name "any".
            dv_attrs = [] if dv.type == "any" else [f'type="{dv.type}"']
            if dv.operator:
                dv_attrs.append(f'operator="{dv.operator}"')
            # Said either way: Ledger reads a rule without it as allowing blanks.
            dv_attrs.append(f'allowBlank="{int(dv.allow_blank)}"')
            if not dv.show_dropdown:  # showDropDown="1" hides the in-cell arrow (ECMA-376)
                dv_attrs.append('showDropDown="1"')
            if dv.show_input_message:
                dv_attrs.append('showInputMessage="1"')
            if dv.show_error_alert:
                dv_attrs.append('showErrorMessage="1"')
            if dv.error_style:
                dv_attrs.append(f'errorStyle="{dv.error_style}"')
            if dv.input_title:
                dv_attrs.append(f'promptTitle="{_xml_escape(dv.input_title)}"')
            if dv.input_message:
                dv_attrs.append(f'prompt="{_xml_escape(dv.input_message)}"')
            if dv.error_title:
                dv_attrs.append(f'errorTitle="{_xml_escape(dv.error_title)}"')
            if dv.error_message:
                dv_attrs.append(f'error="{_xml_escape(dv.error_message)}"')
            if dv.sqref:
                dv_attrs.append(f'sqref="{dv.sqref}"')
            parts.append(f"<dataValidation {' '.join(dv_attrs)}>")
            if dv.formula1:
                parts.append(f"<formula1>{_xml_escape(str(dv.formula1))}</formula1>")
            if dv.formula2:
                parts.append(f"<formula2>{_xml_escape(str(dv.formula2))}</formula2>")
            parts.append("</dataValidation>")
        parts.append("</dataValidations>")

    # Hyperlinks (<hyperlinks>)
    hl_xml = _hyperlinks_xml(hyperlink_entries)
    if hl_xml:
        parts.append(hl_xml)

    # Print options, margins, page setup and header/footer (File > Page Setup)
    parts.append(_page_setup_block_xml(sheet))
    parts.append(_breaks_xml("rowBreaks", sheet.view_state.row_breaks, MAXC - 1))
    parts.append(_breaks_xml("colBreaks", sheet.view_state.col_breaks, MAXR - 1))
    if drawing_rid:
        parts.append(f'<drawing r:id="{drawing_rid}"/>')
    if legacy_drawing_rid:
        parts.append(f'<legacyDrawing r:id="{legacy_drawing_rid}"/>')
    exts = _x14_icon_set_ext_xml(x14_icon_formats, style_manager) if x14_icon_formats else ""
    if spark_xml := sparklines.to_xml(sheet.sparklines):
        exts = f"{exts.removesuffix('</extLst>') or '<extLst>'}{spark_xml}</extLst>"
    parts.append(exts)
    parts.append("</worksheet>")

    return "".join(parts).encode("utf-8")


def _page_setup(sheet: Any) -> Any:
    from atboffice.modules.spreadsheet.printing.setup import get_print_setup

    return get_print_setup(sheet)


def _tab_color_xml(sheet: Any) -> str:
    color = (getattr(sheet, "extra", {}) or {}).get("tab_color")
    return f'<tabColor rgb="FF{_hex6(color, "FFFFFF")}"/>' if color else ""


def _sheet_pr_xml(sheet: Any) -> str:
    inner = _tab_color_xml(sheet)
    outline_pr = (getattr(sheet, "extra", {}) or {}).get("outline_pr")
    if outline_pr:  # schema order: tabColor, outlinePr, pageSetUpPr
        attrs = " ".join(f'{k}="{_xml_escape(str(v))}"' for k, v in outline_pr.items())
        inner += f"<outlinePr {attrs}/>"
    if _page_setup(sheet).fit_to:
        inner += '<pageSetUpPr fitToPage="1"/>'
    return f"<sheetPr>{inner}</sheetPr>" if inner else ""


def _page_setup_block_xml(sheet: Any) -> str:
    """``printOptions``, ``pageMargins``, ``pageSetup`` and ``headerFooter`` (schema order)."""
    from atboffice.modules.spreadsheet.printing.setup import PAPER_CODES

    st = _page_setup(sheet)
    out: list[str] = []
    opts = []
    if st.center_h:
        opts.append('horizontalCentered="1"')
    if st.center_v:
        opts.append('verticalCentered="1"')
    if st.headings:
        opts.append('headings="1"')
    if st.gridlines:
        opts.append('gridLines="1"')
    if opts:
        out.append(f"<printOptions {' '.join(opts)}/>")
    m = {k: round(v / 72.0, 4) for k, v in st.margins.items()}
    out.append(
        f'<pageMargins left="{m["left"]}" right="{m["right"]}" top="{m["top"]}" '
        f'bottom="{m["bottom"]}" header="{m["header"]}" footer="{m["footer"]}"/>'
    )
    ps = [f'paperSize="{PAPER_CODES.get(st.paper, 9)}"']
    if st.fit_to:
        ps.append(f'fitToWidth="{st.fit_width}"')
        ps.append(f'fitToHeight="{st.fit_height}"')
    elif st.scale != 100:
        ps.append(f'scale="{st.scale}"')
    if st.first_page_number is not None:
        ps.append(f'firstPageNumber="{st.first_page_number}"')
    if st.page_order == "over_then_down":
        ps.append('pageOrder="overThenDown"')
    ps.append(f'orientation="{st.orientation}"')
    if st.black_white:
        ps.append('blackAndWhite="1"')
    if st.first_page_number is not None:
        ps.append('useFirstPageNumber="1"')
    out.append(f"<pageSetup {' '.join(ps)}/>")
    texts = (
        ("oddHeader", st.header),
        ("oddFooter", st.footer),
        ("evenHeader", st.even_header),
        ("evenFooter", st.even_footer),
        ("firstHeader", st.first_header),
        ("firstFooter", st.first_footer),
    )
    if any(text for _tag, text in texts) or st.different_first or st.different_odd_even:
        attrs = ' differentOddEven="1"' if st.different_odd_even else ""
        attrs += ' differentFirst="1"' if st.different_first else ""
        hf = f"<headerFooter{attrs}>"
        for tag, text in texts:
            if text:
                hf += f"<{tag}>{_xml_escape(normalize_field_codes(text))}</{tag}>"
        out.append(hf + "</headerFooter>")
    return "".join(out)


_PAGE_ELEMENTS = re.compile(
    r"<(printOptions|pageMargins|pageSetup|headerFooter)\b(?:[^>]*/>|[^>]*>.*?</\1>)",
    re.DOTALL,
)
_AFTER_PAGE = re.compile(
    r"<(rowBreaks|colBreaks|customProperties|cellWatches|ignoredErrors|smartTags|drawing|"
    r"legacyDrawing|legacyDrawingHF|picture|oleObjects|controls|webPublishItems|tableParts|"
    r"extLst)\b|</worksheet>"
)


def _patch_page_setup(xml: str, sheet: Any) -> str:
    """Rewrite page-setup elements of preserved XML only when the user changed them."""
    from atboffice.modules.spreadsheet.printing.setup import get_print_setup

    extra = getattr(sheet, "extra", {}) or {}
    if "print_setup" not in extra:
        return xml
    if extra.get("print_setup_loaded") == get_print_setup(sheet).to_dict():
        return xml
    xml = _PAGE_ELEMENTS.sub("", xml)
    m = _AFTER_PAGE.search(xml)
    if m is None:
        return xml
    xml = xml[: m.start()] + _page_setup_block_xml(sheet) + xml[m.start() :]
    fit = get_print_setup(sheet).fit_to
    if re.search(r"<pageSetUpPr\b", xml):
        xml = re.sub(
            r"<pageSetUpPr\b[^>]*/>",
            '<pageSetUpPr fitToPage="1"/>' if fit else "",
            xml,
            count=1,
        )
    elif fit:
        if re.search(r"<sheetPr\b[^>]*/>", xml):
            xml = re.sub(
                r"<sheetPr\b([^>]*)/>",
                r'<sheetPr\1><pageSetUpPr fitToPage="1"/></sheetPr>',
                xml,
                count=1,
            )
        elif "</sheetPr>" in xml:
            # pageSetUpPr is the last child of sheetPr (after tabColor, outlinePr)
            xml = xml.replace("</sheetPr>", '<pageSetUpPr fitToPage="1"/></sheetPr>', 1)
        else:
            xml = re.sub(
                r"(<worksheet\b[^>]*>)",
                r'\1<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>',
                xml,
                count=1,
            )
    return xml


_GROUP_CHILD_EXTENT = 1_000_000  # virtual child coordinate space for written groups


def _iter_drawings(drawings: list[Any], whole: Container[int] = ()) -> Iterator[Any]:
    """Yield drawings depth-first, including the children of group shapes.

    The children of an object whose ``id()`` is in ``whole`` are left out.
    """
    for obj in drawings:
        yield obj
        if id(obj) not in whole:
            yield from _iter_drawings(getattr(obj, "children", None) or [])


def _hex6(color: str | None, default: str) -> str:
    clean = (color or "").lstrip("#").upper() or default
    return clean[:6]


def _src_rect_xml(obj: Any) -> str:
    """``<a:srcRect>`` of a picture that is saved whole and shown cropped."""
    crop = getattr(obj, "source_crop", None)
    if crop is None:
        return ""
    sides = zip("ltrb", (round(side * 100000) for side in crop), strict=True)
    return f"<a:srcRect{''.join(f' {name}="{side}"' for name, side in sides if side)}/>"


def _drawing_fill_xml(obj: Any, image_rids: dict[int, str] | None = None) -> str:
    """spPr fill for a floating object (solid, none, gradient, pattern or blip)."""
    fill_type = getattr(obj, "fill_type", "solid")
    if fill_type == "none":
        return "<a:noFill/>"
    if fill_type == "blip" and image_rids and getattr(obj, "id", None) in image_rids:
        rid = image_rids[obj.id]
        tile_xml = (
            "<a:tile/>"
            if getattr(obj, "blip_tile", False)
            else "<a:stretch><a:fillRect/></a:stretch>"
        )
        return f'<a:blipFill><a:blip xmlns:r="{NS_R}" r:embed="{rid}"/>{tile_xml}</a:blipFill>'
    stops = getattr(obj, "gradient_stops", None) or []
    if fill_type == "gradient" and stops:
        gs = "".join(
            f'<a:gs pos="{round(pos * 100000)}"><a:srgbClr val="{_hex6(col, "000000")}">'
            + (f'<a:alpha val="{round(alpha * 100000)}"/>' if alpha < 1.0 else "")
            + "</a:srgbClr></a:gs>"
            for pos, col, alpha in stops
        )
        gtype = getattr(obj, "gradient_type", "lin") or "lin"
        if gtype == "lin":
            ang = round(getattr(obj, "gradient_angle", 0.0) * 60000)
            geom_part = f'<a:lin ang="{ang}"/>'
        else:
            ftr = getattr(obj, "gradient_fill_to_rect", None)
            ftr_xml = ""
            if ftr is not None:
                ftr_xml = (
                    f'<a:fillToRect l="{round(ftr[0] * 100000)}" t="{round(ftr[1] * 100000)}" '
                    f'r="{round(ftr[2] * 100000)}" b="{round(ftr[3] * 100000)}"/>'
                )
            geom_part = f'<a:path path="{_xml_escape(gtype)}">{ftr_xml}</a:path>'
        return f"<a:gradFill><a:gsLst>{gs}</a:gsLst>{geom_part}</a:gradFill>"
    if fill_type == "pattern":
        prst = _xml_escape(getattr(obj, "pattern", "") or "pct50")
        fg_alpha = float(getattr(obj, "fill_alpha", 1.0) or 1.0)
        bg_alpha = float(getattr(obj, "pattern_bg_alpha", 1.0) or 1.0)
        fg_ax = f'<a:alpha val="{round(max(0.0, fg_alpha) * 100000)}"/>' if fg_alpha < 1.0 else ""
        bg_ax = f'<a:alpha val="{round(max(0.0, bg_alpha) * 100000)}"/>' if bg_alpha < 1.0 else ""
        fg_hex = _hex6(obj.fill_color, "000000")
        bg_hex = _hex6(getattr(obj, "pattern_bg", ""), "FFFFFF")
        return (
            f'<a:pattFill prst="{prst}">'
            f'<a:fgClr><a:srgbClr val="{fg_hex}">{fg_ax}</a:srgbClr></a:fgClr>'
            f'<a:bgClr><a:srgbClr val="{bg_hex}">{bg_ax}</a:srgbClr>'
            f"</a:bgClr></a:pattFill>"
        )
    alpha = float(getattr(obj, "fill_alpha", 1.0) or 0.0)
    alpha_xml = f'<a:alpha val="{round(max(0.0, alpha) * 100000)}"/>' if alpha < 1.0 else ""
    return (
        f'<a:solidFill><a:srgbClr val="{_hex6(obj.fill_color, "4F81BD")}">{alpha_xml}'
        f"</a:srgbClr></a:solidFill>"
    )


def _custom_geom_xml(custom: dict[str, Any]) -> str:
    """``a:custGeom`` for a ``custom_path`` (the reader's ``parse_cust_geom`` format)."""

    def pt(x: float, y: float) -> str:
        return f'<a:pt x="{round(x)}" y="{round(y)}"/>'

    paths = []
    for p in custom.get("paths") or []:
        cmds = []
        for c in p.get("cmds") or []:
            op = c[0]
            if op == "M":
                cmds.append(f"<a:moveTo>{pt(c[1], c[2])}</a:moveTo>")
            elif op == "L":
                cmds.append(f"<a:lnTo>{pt(c[1], c[2])}</a:lnTo>")
            elif op == "C":
                cmds.append(
                    f"<a:cubicBezTo>{pt(c[1], c[2])}{pt(c[3], c[4])}{pt(c[5], c[6])}</a:cubicBezTo>"
                )
            elif op == "Q":
                cmds.append(f"<a:quadBezTo>{pt(c[1], c[2])}{pt(c[3], c[4])}</a:quadBezTo>")
            elif op == "A":
                cmds.append(
                    f'<a:arcTo wR="{round(c[1])}" hR="{round(c[2])}" '
                    f'stAng="{round(c[3] * 60000)}" swAng="{round(c[4] * 60000)}"/>'
                )
            elif op == "Z":
                cmds.append("<a:close/>")
        fill = p.get("fill", "norm")
        fill_attr = f' fill="{_xml_escape(fill)}"' if fill != "norm" else ""
        paths.append(
            f'<a:path w="{round(p.get("w", 0))}" h="{round(p.get("h", 0))}"{fill_attr}>'
            f"{''.join(cmds)}</a:path>"
        )
    return (
        "<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/>"
        '<a:rect l="0" t="0" r="r" b="b"/>'
        f"<a:pathLst>{''.join(paths)}</a:pathLst></a:custGeom>"
    )


def _drawing_line_xml(obj: Any) -> str:
    """spPr outline for a floating object, including dash, cap, join, cmpd and arrow ends."""
    if not getattr(obj, "line_visible", True):
        return "<a:ln><a:noFill/></a:ln>"
    lw_emu = int(max(0.5, getattr(obj, "line_width", 1.0)) * 12700)
    attrs = [f'w="{lw_emu}"']
    cap = getattr(obj, "line_cap", "flat")
    if cap in ("flat", "rnd", "sq") and cap != "flat":
        attrs.append(f'cap="{cap}"')
    cmpd = getattr(obj, "line_cmpd", "sng")
    if cmpd and cmpd != "sng":
        attrs.append(f'cmpd="{_xml_escape(cmpd)}"')

    l_alpha = float(getattr(obj, "line_alpha", 1.0) or 1.0)
    alpha_xml = f'<a:alpha val="{round(max(0.0, l_alpha) * 100000)}"/>' if l_alpha < 1.0 else ""
    l_hex = _hex6(obj.line_color, "385D8A")
    inner = f'<a:solidFill><a:srgbClr val="{l_hex}">{alpha_xml}</a:srgbClr></a:solidFill>'

    custom_dash = getattr(obj, "line_custom_dash", None)
    dash = getattr(obj, "line_dash", "solid") or "solid"
    if custom_dash:
        ds_parts = []
        for i in range(0, len(custom_dash), 2):
            dv = round(float(custom_dash[i]) * 100000)
            sp_raw = custom_dash[i + 1] if i + 1 < len(custom_dash) else custom_dash[i]
            ds_parts.append(f'<a:ds d="{dv}" sp="{round(float(sp_raw) * 100000)}"/>')
        inner += f"<a:custDash>{''.join(ds_parts)}</a:custDash>"
    elif dash != "solid":
        inner += f'<a:prstDash val="{_xml_escape(dash)}"/>'

    join = getattr(obj, "line_join", "miter")
    if join in ("round", "bevel"):
        inner += f"<a:{join}/>"

    for tag, attr, spec_attr in (
        ("headEnd", "head_end", "head_end_spec"),
        ("tailEnd", "tail_end", "tail_end_spec"),
    ):
        spec = getattr(obj, spec_attr, None)
        end_type = (spec.get("type") if isinstance(spec, dict) else None) or getattr(obj, attr, "")
        if end_type and end_type != "none":
            e_attrs = f'type="{_xml_escape(end_type)}"'
            if isinstance(spec, dict):
                for key in ("w", "len"):
                    if spec.get(key):
                        e_attrs += f' {key}="{_xml_escape(str(spec[key]))}"'
            inner += f"<a:{tag} {e_attrs}/>"

    return f"<a:ln {' '.join(attrs)}>{inner}</a:ln>"


def _drawing_effects_xml(obj: Any) -> str:
    """``a:effectLst`` of an object or its text: glow, outer shadow and reflection."""
    names = ("glow", "shadow", "reflection")
    return effect_list_xml({name: getattr(obj, name, None) for name in names})


def _drawing_geom_xml(obj: Any, geom_map: dict[str, str]) -> str:
    """Preset geometry (with adjustments) for a floating object."""
    geometry = getattr(obj, "geometry", "")
    custom = getattr(obj, "custom_path", None)
    if geometry == "custom" and custom:
        return _custom_geom_xml(custom)
    if not geometry or geometry == "custom":
        geometry = geom_map.get(obj.kind, "rect")
        adj: dict[str, Any] = {}
    else:
        adj = getattr(obj, "geometry_adj", None) or {}
    gds = "".join(
        f'<a:gd name="{_xml_escape(str(name))}" fmla="val {round(float(val))}"/>'
        for name, val in adj.items()
        if isinstance(val, (int, float))
    )
    return f'<a:prstGeom prst="{_xml_escape(geometry)}"><a:avLst>{gds}</a:avLst></a:prstGeom>'


def _group_child_xfrm(obj: Any, tag: str = "a:xfrm") -> str:
    fx, fy, fw, fh = getattr(obj, "group_frac", None) or (0.0, 0.0, 1.0, 1.0)
    ext = _GROUP_CHILD_EXTENT
    flips = ""
    if getattr(obj, "flip_h", False):
        flips += ' flipH="1"'
    if getattr(obj, "flip_v", False):
        flips += ' flipV="1"'
    return (
        f'<{tag}{flips}><a:off x="{round(fx * ext)}" y="{round(fy * ext)}"/>'
        f'<a:ext cx="{round(fw * ext)}" cy="{round(fh * ext)}"/></{tag}>'
    )


def _flip_xfrm(obj: Any) -> str:
    """``a:xfrm`` carrying rotation and flips for a top-level shape (the anchor sets its frame)."""
    flips = ""
    rot = round(float(getattr(obj, "rotation", 0.0) or 0.0) * 60000) % 21600000
    if rot:
        flips += f' rot="{rot}"'
    if getattr(obj, "flip_h", False):
        flips += ' flipH="1"'
    if getattr(obj, "flip_v", False):
        flips += ' flipV="1"'
    if not flips:
        return ""
    # The extent before the rotation tells the reader how the anchor's cells hold it.
    cx, cy = (round(v * 9525) for v in (rot and getattr(obj, "xfrm_size", None)) or (0, 0))
    return f'<a:xfrm{flips}><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'


def _object_link_xml(obj: Any, link_rids: dict[int, str] | None) -> str:
    """The end of an object's ``cNvPr``, with its click hyperlink when it has one."""
    rid = (link_rids or {}).get(id(obj))
    if rid is None:
        return "/>"
    tip = (obj.hyperlink or {}).get("tooltip", "")
    tip_attr = f' tooltip="{_xml_escape(tip)}"' if tip else ""
    return f'><a:hlinkClick xmlns:r="{NS_R}" r:id="{rid}"{tip_attr}/></xdr:cNvPr>'


def _object_xml(
    obj: Any,
    image_rids: dict[int, str],
    geom_map: dict[str, str],
    in_group: bool = False,
    chart_rids: dict[int, str] | None = None,
    link_rids: dict[int, str] | None = None,
) -> str:
    """Serialize one floating object (picture, shape, chart or group) into DrawingML."""
    name_esc = _xml_escape(obj.name or f"Object {obj.id}")
    xfrm = _group_child_xfrm(obj) if in_group else ""
    hidden = ' hidden="1"' if obj.hidden else ""
    link = _object_link_xml(obj, link_rids)
    c_nv_pr = f'<xdr:cNvPr id="{obj.id}" name="{name_esc}"{hidden}{link}'

    if obj.kind == "chart" and chart_rids and obj.id in chart_rids:
        chart_rid = chart_rids[obj.id]
        return (
            '<xdr:graphicFrame macro="">'
            "<xdr:nvGraphicFramePr>"
            f"{c_nv_pr}"
            "<xdr:cNvGraphicFramePr/>"
            "</xdr:nvGraphicFramePr>"
            '<xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm>'
            "<a:graphic>"
            f'<a:graphicData uri="{NS_C}">'
            f'<c:chart xmlns:c="{NS_C}" xmlns:r="{NS_R}" r:id="{chart_rid}"/>'
            "</a:graphicData>"
            "</a:graphic>"
            "</xdr:graphicFrame>"
        )

    if obj.kind in ("group", "diagram"):
        ext = _GROUP_CHILD_EXTENT
        own = (
            _group_child_xfrm(obj)
            if in_group
            else f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{ext}" cy="{ext}"/>'
            f'<a:chOff x="0" y="0"/><a:chExt cx="{ext}" cy="{ext}"/></a:xfrm>'
        )
        if in_group:
            child_space = f'<a:chOff x="0" y="0"/><a:chExt cx="{ext}" cy="{ext}"/>'
            own = own.replace("</a:xfrm>", f"{child_space}</a:xfrm>")
        kids = "".join(
            _object_xml(
                c, image_rids, geom_map, in_group=True, chart_rids=chart_rids, link_rids=link_rids
            )
            for c in sorted(obj.children, key=lambda o: o.z_index)
        )
        return (
            f"<xdr:grpSp><xdr:nvGrpSpPr>{c_nv_pr}"
            f"<xdr:cNvGrpSpPr/></xdr:nvGrpSpPr><xdr:grpSpPr>{own}</xdr:grpSpPr>"
            f"{kids}</xdr:grpSp>"
        )

    if obj.kind == "image" and obj.id in image_rids:
        img_rid = image_rids[obj.id]
        locks = '<a:picLocks noChangeAspect="1"/>' if getattr(obj, "lock_aspect", False) else ""
        nv_pic_pr = f"<xdr:nvPicPr>{c_nv_pr}<xdr:cNvPicPr>{locks}</xdr:cNvPicPr></xdr:nvPicPr>"
        blip_fill = (
            f"<xdr:blipFill>"
            f'<a:blip xmlns:r="{NS_R}" r:embed="{img_rid}"/>{_src_rect_xml(obj)}'
            f"<a:stretch><a:fillRect/></a:stretch>"
            f"</xdr:blipFill>"
        )
        return (
            f"<xdr:pic>{nv_pic_pr}{blip_fill}"
            f"<xdr:spPr>{xfrm or _flip_xfrm(obj)}"
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            f"{_drawing_line_xml(obj)}{_drawing_effects_xml(obj)}</xdr:spPr>"
            f"</xdr:pic>"
        )

    is_tb = "1" if obj.kind == "textbox" else "0"

    # Text body
    tx_body = ""
    if getattr(obj, "text", "") or obj.kind == "textbox":
        tx_body = shape_text_body_xml(
            obj, lambda effects: _drawing_effects_xml(SimpleNamespace(**effects))
        )

    nv_sp_pr = f'<xdr:nvSpPr>{c_nv_pr}<xdr:cNvSpPr txBox="{is_tb}"/></xdr:nvSpPr>'
    return (
        f'<xdr:sp macro="" textlink="">'
        f"{nv_sp_pr}"
        f"<xdr:spPr>{xfrm or _flip_xfrm(obj)}"
        f"{_drawing_geom_xml(obj, geom_map)}"
        f"{_drawing_fill_xml(obj, image_rids)}{_drawing_line_xml(obj)}"
        f"{_drawing_effects_xml(obj)}"
        f"</xdr:spPr>"
        f"{tx_body}"
        f"</xdr:sp>"
    )


def _serialize_drawings(
    drawings: list[Any],
    image_rids: dict[int, str],
    chart_rids: dict[int, str] | None = None,
    link_rids: dict[int, str] | None = None,
    frames: Container[int] = (),
) -> bytes:
    """Serialize sheet drawings into SpreadsheetML DrawingML (xl/drawings/drawingN.xml).

    ``frames`` holds the ``id()`` of each object written as the graphic frame it was read
    from. SmartArt without its parts (a copy, say) is written as a group of its shapes.
    """
    parts = [
        XML_HEADER,
        f'<xdr:wsDr xmlns:xdr="{NS_XDR}" xmlns:a="{NS_A}">',
    ]

    geom_map = {
        "rect": "rect",
        "roundRect": "roundRect",
        "oval": "ellipse",
        "arrow": "rightArrow",
        "line": "line",
        "textbox": "rect",
        "chart": "rect",
    }

    for obj in drawings:
        if obj.kind == "slicer":
            # Slicers need their slicer and cache parts, which are not regenerated;
            # they survive a save only while the drawing part is kept as it was.
            continue
        if obj.kind == "diagram" and id(obj) not in frames and not obj.children:
            continue
        f_col = obj.from_point.col
        f_col_off = obj.from_point.col_off * 9525
        f_row = obj.from_point.row
        f_row_off = obj.from_point.row_off * 9525

        t_col = obj.to_point.col
        t_col_off = obj.to_point.col_off * 9525
        t_row = obj.to_point.row
        t_row_off = obj.to_point.row_off * 9525

        anchor_type_val = (
            obj.anchor_type.value if hasattr(obj.anchor_type, "value") else str(obj.anchor_type)
        )
        from_xml = (
            f"<xdr:from><xdr:col>{f_col}</xdr:col><xdr:colOff>{f_col_off}</xdr:colOff>"
            f"<xdr:row>{f_row}</xdr:row><xdr:rowOff>{f_row_off}</xdr:rowOff></xdr:from>"
        )
        ax, ay, aw, ah = (int(v) for v in (getattr(obj, "abs_rect", None) or (0, 0, 120, 80)))
        ext_xml = f'<xdr:ext cx="{max(1, aw) * 9525}" cy="{max(1, ah) * 9525}"/>'
        resolved = getattr(obj, "anchor_resolved", True)

        if anchor_type_val == "absolute" and resolved:
            # Placed by sheet position, not by cells (e.g. shapes split out of a group).
            tag = "absoluteAnchor"
            parts.append(f'<xdr:absoluteAnchor><xdr:pos x="{ax * 9525}" y="{ay * 9525}"/>{ext_xml}')
        elif anchor_type_val == "oneCell" and resolved:
            tag = "oneCellAnchor"
            parts.append(f"<xdr:oneCellAnchor>{from_xml}{ext_xml}")
        else:
            tag = "twoCellAnchor"
            parts.append(
                f'<xdr:twoCellAnchor editAs="{anchor_type_val}">{from_xml}'
                f"<xdr:to><xdr:col>{t_col}</xdr:col><xdr:colOff>{t_col_off}</xdr:colOff>"
                f"<xdr:row>{t_row}</xdr:row><xdr:rowOff>{t_row_off}</xdr:rowOff></xdr:to>"
            )

        if id(obj) in frames:
            parts.append(frame_xml(obj, (link_rids or {}).get(id(obj))))
        else:
            parts.append(
                _object_xml(obj, image_rids, geom_map, chart_rids=chart_rids, link_rids=link_rids)
            )

        parts.append(f"<xdr:clientData/></xdr:{tag}>")

    parts.append("</xdr:wsDr>")
    return "".join(parts).encode("utf-8")


_WORKBOOK_ORDER = [
    "fileVersion",
    "fileSharing",
    "workbookPr",
    "AlternateContent",
    "revisionPtr",
    "absPath",
    "workbookProtection",
    "bookViews",
    "sheets",
    "functionGroups",
    "externalReferences",
    "definedNames",
    "calcPr",
    "oleSize",
    "customWorkbookViews",
    "pivotCaches",
    "smartTagPr",
    "smartTagTypes",
    "webPublishing",
    "fileRecoveryPr",
    "webPublishObjects",
    "extLst",
]


@dataclass
class _SheetEntry:
    """Where one sheet lives in the written package."""

    sheet: SheetDataModel
    part: str
    rel_id: str
    sheet_id: str
    from_source: bool
    chartsheet: bool = False  # written as <chartsheet>, not <worksheet>


def _sheet_element_attrs(entry: _SheetEntry) -> list[tuple[str, str]]:
    attrs = [("name", entry.sheet.name), ("sheetId", entry.sheet_id)]
    state = entry.sheet.extra.get("sheet_state")
    if state and state != "visible":
        attrs.append(("state", state))
    return attrs


def _collect_solver_defined_names(entries: list[_SheetEntry]) -> list[tuple[str, int, str]]:
    """Collect Excel sheet-scoped ``solver_*`` defined names across all written sheets."""
    out: list[tuple[str, int, str]] = []
    for sheet_idx, entry in enumerate(entries):
        params = load_solver_model(entry.sheet)
        if params is not None:
            out.extend(solver_params_to_defined_names(params, sheet_idx))
    return out


def _merge_solver_into_defined_names_el(
    dn_el: Any,
    solver_entries: list[tuple[str, int, str]],
    ns: str,
) -> bool:
    """Replace ``solver_*`` children on ``dn_el`` while preserving all non-solver entries."""
    q = (lambda n: f"{{{ns}}}{n}") if ns else (lambda n: n)
    existing_solver: list[tuple[str, str, str, str]] = []
    to_remove: list[Any] = []
    for child in find_all_local(dn_el, "definedName"):
        cname = child.get("name") or ""
        if cname.lower().startswith("solver_"):
            existing_solver.append(
                (
                    cname,
                    child.get("localSheetId") or "",
                    child.get("hidden") or "",
                    child.text or "",
                )
            )
            to_remove.append(child)

    desired_solver = [(name, str(idx), "1", text) for name, idx, text in solver_entries]
    if existing_solver == desired_solver:
        return False

    for child in to_remove:
        dn_el.remove(child)
    for name, idx_str, hidden_val, text in desired_solver:
        el = LET.SubElement(
            dn_el,
            q("definedName"),
            name=name,
            hidden=hidden_val,
            localSheetId=idx_str,
        )
        if text:
            el.text = text
    return True


def _workbook_protection_attrs(workbook: WorkbookModel) -> dict[str, str]:
    """Return normalized OOXML ``<workbookProtection>`` attributes."""
    attrs: dict[str, str] = {}
    prot = workbook.extra.get("protection")
    if isinstance(prot, dict):
        for k, v in prot.items():
            if k not in _PYTHON_PROTECTION_KEYS and v is not None:
                attrs[str(k)] = str(v)
    wb_prot = getattr(workbook, "protection", None)
    if isinstance(wb_prot, dict) and not attrs:
        if wb_prot.get("structure"):
            attrs["lockStructure"] = "1"
        if wb_prot.get("windows"):
            attrs["lockWindows"] = "1"
    return attrs


def _serialize_workbook(workbook: WorkbookModel, entries: list[_SheetEntry]) -> bytes:
    """Serialize a new xl/workbook.xml (used when there is no source package)."""
    fv_code_name = workbook.extra.get("file_version_code_name")
    fv_attr = f' codeName="{_xml_escape(fv_code_name)}"' if fv_code_name else ""
    wb_code_name = getattr(workbook, "code_name", None) or workbook.extra.get("code_name")
    wpr_attrs = ['defaultThemeVersion="124226"']
    if wb_code_name:
        wpr_attrs.append(f'codeName="{_xml_escape(wb_code_name)}"')
    if workbook.extra.get("date1904"):
        wpr_attrs.append('date1904="1"')

    parts = [
        XML_HEADER,
        f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_R}">',
        f'<fileVersion appName="xl" lastEdited="4" lowestEdited="4" rupBuild="4505"{fv_attr}/>',
        f"<workbookPr {' '.join(wpr_attrs)}/>",
    ]

    prot_attrs = _workbook_protection_attrs(workbook)
    if prot_attrs:
        prot_str = " ".join(f'{k}="{_xml_escape(v)}"' for k, v in prot_attrs.items())
        parts.append(f"<workbookProtection {prot_str}/>")

    active_idx = workbook.active_sheet_index
    parts.append(f'<bookViews><workbookView activeTab="{active_idx}"/></bookViews>')
    parts.append("<sheets>")
    for entry in entries:
        attrs = " ".join(f'{k}="{_xml_escape(v)}"' for k, v in _sheet_element_attrs(entry))
        parts.append(f'<sheet {attrs} r:id="{entry.rel_id}"/>')
    parts.append("</sheets>")

    solver_entries = _collect_solver_defined_names(entries)
    def_names = workbook.extra.get("defined_names")
    if def_names or solver_entries:
        if def_names:
            dn_els = parse_fragment(def_names, NS_MAIN)
            dn_el = dn_els[0] if dn_els else LET.Element(f"{{{NS_MAIN}}}definedNames")
        else:
            dn_el = LET.Element(f"{{{NS_MAIN}}}definedNames")
        _merge_solver_into_defined_names_el(dn_el, solver_entries, NS_MAIN)
        if len(dn_el) > 0:
            dn_str = re.sub(
                r'\s+xmlns="[^"]*"', "", LET.tostring(dn_el, encoding="unicode"), count=1
            )
            parts.append(dn_str)

    parts.append(_calc_pr_xml(workbook))  # schema order: calcPr before pivotCaches
    pc_xml = _pivot_caches_xml(workbook)
    if pc_xml:
        parts.append(pc_xml)

    parts.append("</workbook>")
    return "".join(parts).encode("utf-8")


def _pivot_caches_xml(workbook: WorkbookModel) -> str:
    pivots = workbook.extra.get("pivots")
    if not pivots:
        return ""
    elems = [
        f'<pivotCache cacheId="{c.cache_id}" r:id="{c.rel_id}"/>'
        for c in pivots.caches
        if c.rel_id and pivots.cache_is_kept(c)
    ]
    return f"<pivotCaches>{''.join(elems)}</pivotCaches>" if elems else ""


_WORKBOOK_ELEM_ORDER = [
    "fileVersion",
    "fileSharing",
    "workbookPr",
    "workbookProtection",
    "bookViews",
    "sheets",
    "functionGroups",
    "externalReferences",
    "definedNames",
    "calcPr",
    "oleSize",
    "customWorkbookViews",
    "pivotCaches",
    "smartTagPr",
    "smartTagTypes",
    "webPublishing",
    "fileRecoveryPr",
    "webPublishObjects",
    "extLst",
]


def _calc_pr_xml(workbook: WorkbookModel) -> str:
    """``<calcPr>`` from the workbook's calculation settings (manual mode, iteration).

    Values cached in the cells are current, so ``fullCalcOnLoad`` is written only
    when the workbook asks for it.
    """
    attrs = dict(workbook.extra.get("calc_pr") or {"calcId": "191029"})
    return "<calcPr " + " ".join(f'{k}="{_xml_escape(str(v))}"' for k, v in attrs.items()) + "/>"


def _patch_workbook_xml(
    original: bytes, workbook: WorkbookModel, entries: list[_SheetEntry]
) -> bytes:
    """Update the original workbook.xml in place.

    Only the sheet list, the active tab, defined names (when edited) and pivot caches are
    model-driven; ``calcPr``, ``extLst``, ``fileSharing``, sheet visibility and anything
    else is carried as-is. Returns ``original`` unchanged when nothing differs.
    """
    root = parse_lxml(original)
    ns = namespace_of(root)
    q = (lambda n: f"{{{ns}}}{n}") if ns else (lambda n: n)
    r_id_attr = f"{{{NS_R}}}id"
    changed = False

    prot_attrs = _workbook_protection_attrs(workbook)
    old_wp = find_local(root, "workbookProtection")
    if prot_attrs:
        if old_wp is None or dict(old_wp.attrib) != prot_attrs:
            if old_wp is not None:
                root.remove(old_wp)
            wp_el = LET.Element(q("workbookProtection"))
            for k, v in prot_attrs.items():
                wp_el.set(k, v)
            insert_in_order(root, wp_el, _WORKBOOK_ELEM_ORDER)
            changed = True
    elif old_wp is not None and old_wp.attrib:
        # Unprotected here. An element without attributes protects nothing and stays.
        root.remove(old_wp)
        changed = True

    sheets_el = ensure_child(root, "sheets", _WORKBOOK_ORDER)
    old_by_rid: dict[str, Any] = {}
    for el in find_all_local(sheets_el, "sheet"):
        rid = el.get(r_id_attr) or next(
            (v for k, v in el.attrib.items() if k.endswith("}id")), None
        )
        if rid:
            old_by_rid[rid] = el
    old_order = [el.get(r_id_attr) for el in find_all_local(sheets_el, "sheet")]

    new_children = []
    for entry in entries:
        el = old_by_rid.get(entry.rel_id) if entry.from_source else None
        if el is None:
            el = LET.Element(q("sheet"))
            changed = True
        for key, value in _sheet_element_attrs(entry):
            if el.get(key) != value:
                el.set(key, value)
                changed = True
        if el.get(r_id_attr) != entry.rel_id:
            el.set(r_id_attr, entry.rel_id)
            changed = True
        new_children.append(el)
    if [e.rel_id for e in entries] != old_order:
        changed = True
    if changed:
        for el in find_all_local(sheets_el, "sheet"):
            sheets_el.remove(el)
        for el in new_children:
            sheets_el.append(el)

    views = ensure_child(root, "bookViews", _WORKBOOK_ORDER)
    view = find_local(views, "workbookView")
    if view is None:
        view = LET.SubElement(views, q("workbookView"))
    active = str(workbook.active_sheet_index)
    if (view.get("activeTab") or "0") != active:
        view.set("activeTab", active)
        changed = True

    names = workbook.extra.get("defined_names")
    if names != workbook.extra.get("defined_names_loaded"):
        old = find_local(root, "definedNames")
        if old is not None:
            root.remove(old)
        if names:
            for el in parse_fragment(names, ns):
                insert_in_order(root, el, _WORKBOOK_ORDER)
        changed = True

    solver_entries = _collect_solver_defined_names(entries)
    dn_el = find_local(root, "definedNames")
    if dn_el is not None:
        if _merge_solver_into_defined_names_el(dn_el, solver_entries, ns):
            if len(dn_el) == 0:
                root.remove(dn_el)
            changed = True
    elif solver_entries:
        dn_el = LET.Element(q("definedNames"))
        _merge_solver_into_defined_names_el(dn_el, solver_entries, ns)
        insert_in_order(root, dn_el, _WORKBOOK_ORDER)
        changed = True

    calc_pr = workbook.extra.get("calc_pr")
    if calc_pr is not None and calc_pr != workbook.extra.get("calc_pr_loaded"):
        old_calc = find_local(root, "calcPr")
        if old_calc is not None:
            root.remove(old_calc)
        calc_el = LET.Element(q("calcPr"))
        for k, v in calc_pr.items():
            calc_el.set(k, str(v))
        insert_in_order(root, calc_el, _WORKBOOK_ORDER)
        changed = True

    if workbook.extra.get("pivots"):
        pc_xml = _pivot_caches_xml(workbook)
        old = find_local(root, "pivotCaches")

        def _keys(parent: Any) -> list[tuple[str | None, str | None]]:
            return [
                (el.get("cacheId"), el.get(r_id_attr))
                for el in find_all_local(parent, "pivotCache")
            ]

        new_els = parse_fragment(pc_xml, ns, {"r": NS_R}) if pc_xml else []
        new_keys = _keys(new_els[0]) if new_els else []
        if new_keys != _keys(old):
            if old is not None:
                root.remove(old)
            for el in new_els:
                insert_in_order(root, el, _WORKBOOK_ORDER)
            changed = True

    return serialize_lxml(root) if changed else original


def _relationships_xml(rels: list[tuple[str, str, str, str]]) -> bytes:
    """Serialize a .rels part from ``(id, type, target, target_mode)`` tuples."""
    parts = [XML_HEADER, f'<Relationships xmlns="{NS_PKG_REL}">']
    for rid, rtype, target, mode in rels:
        mode_attr = f' TargetMode="{_xml_escape(mode)}"' if mode and mode != "Internal" else ""
        parts.append(
            f'<Relationship Id="{_xml_escape(rid)}" Type="{_xml_escape(rtype)}" '
            f'Target="{_xml_escape(target)}"{mode_attr}/>'
        )
    parts.append("</Relationships>")
    return "".join(parts).encode("utf-8")


def _unique_id(used: set[str], prefix: str = "rId") -> str:
    n = 1
    while f"{prefix}{n}" in used:
        n += 1
    rid = f"{prefix}{n}"
    used.add(rid)
    return rid


def _unique_part(pattern: str, used: set[str]) -> str:
    """Return ``pattern.format(n)`` for the smallest n not already in ``used``."""
    n = 1
    while pattern.format(n).lower() in used:
        n += 1
    name = pattern.format(n)
    used.add(name.lower())
    return name


def _serialize_root_rels() -> bytes:
    """Serialize _rels/.rels."""
    return (
        f"{XML_HEADER}"
        f'<Relationships xmlns="{NS_PKG_REL}">\n'
        f'  <Relationship Id="rId1" Type="{REL_OFFICE_DOC}" Target="xl/workbook.xml"/>\n'
        f'  <Relationship Id="rId2" Type="{REL_CORE_PROPS}" Target="docProps/core.xml"/>\n'
        f'  <Relationship Id="rId3" Type="{REL_APP_PROPS}" Target="docProps/app.xml"/>\n'
        f"</Relationships>"
    ).encode()


def _serialize_core_props() -> bytes:
    """Serialize docProps/core.xml."""
    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    return (
        f"{XML_HEADER}"
        f'<cp:coreProperties xmlns:cp="{NS_CORE}" xmlns:dc="{NS_DC}" '
        f'xmlns:dcterms="{NS_DCTERMS}" xmlns:xsi="{NS_XSI}">\n'
        f"  <dc:creator>ATBOffice Ledger</dc:creator>\n"
        f"  <cp:lastModifiedBy>ATBOffice Ledger</cp:lastModifiedBy>\n"
        f'  <dcterms:created xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:created>\n'
        f'  <dcterms:modified xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:modified>\n'
        f"</cp:coreProperties>"
    ).encode()


def _serialize_app_props(sheet_names: list[str]) -> bytes:
    """Serialize docProps/app.xml."""
    count = len(sheet_names)
    titles = "".join(f"<vt:lpstr>{_xml_escape(name)}</vt:lpstr>" for name in sheet_names)
    return (
        f"{XML_HEADER}"
        f'<Properties xmlns="{NS_EXT_PROPS}" xmlns:vt="{NS_VT}">\n'
        f"  <Application>ATBOffice Ledger</Application>\n"
        f"  <DocSecurity>0</DocSecurity>\n"
        f"  <ScaleCrop>false</ScaleCrop>\n"
        f'  <HeadingPairs><vt:vector size="2" baseType="variant">'
        f"<vt:variant><vt:lpstr>Worksheets</vt:lpstr></vt:variant>"
        f"<vt:variant><vt:i4>{count}</vt:i4></vt:variant>"
        f"</vt:vector></HeadingPairs>\n"
        f'  <TitlesOfParts><vt:vector size="{count}" baseType="lpstr">'
        f"{titles}</vt:vector></TitlesOfParts>\n"
        f"  <LinksUpToDate>false</LinksUpToDate>\n"
        f"  <SharedDoc>false</SharedDoc>\n"
        f"  <HyperlinksChanged>false</HyperlinksChanged>\n"
        f"  <AppVersion>12.0000</AppVersion>\n"
        f"</Properties>"
    ).encode()


def _serialize_theme() -> bytes:
    """Serialize standard Office Theme 1 xml.

    Every ``a:fmtScheme`` list holds three entries (subtle, moderate, intense), the least
    ECMA-376 allows: Excel 2010 refuses to open a workbook whose lists are shorter (#919).
    """
    solid = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    lines = "".join(f'<a:ln w="{w}">{solid}</a:ln>' for w in (9525, 25400, 38100))
    effect = "<a:effectStyle><a:effectLst/></a:effectStyle>"
    return (
        f"{XML_HEADER}"
        f'<a:theme xmlns:a="{NS_A}" name="Office Theme">\n'
        f"  <a:themeElements>\n"
        f'    <a:clrScheme name="Office">\n'
        f'      <a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>\n'
        f'      <a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>\n'
        f'      <a:dk2><a:srgbClr val="1F497D"/></a:dk2>\n'
        f'      <a:lt2><a:srgbClr val="EEECE1"/></a:lt2>\n'
        f'      <a:accent1><a:srgbClr val="4F81BD"/></a:accent1>\n'
        f'      <a:accent2><a:srgbClr val="C0504D"/></a:accent2>\n'
        f'      <a:accent3><a:srgbClr val="9BBB59"/></a:accent3>\n'
        f'      <a:accent4><a:srgbClr val="8064A2"/></a:accent4>\n'
        f'      <a:accent5><a:srgbClr val="4BACC6"/></a:accent5>\n'
        f'      <a:accent6><a:srgbClr val="F79646"/></a:accent6>\n'
        f'      <a:hlink><a:srgbClr val="0000FF"/></a:hlink>\n'
        f'      <a:folHlink><a:srgbClr val="800080"/></a:folHlink>\n'
        f"    </a:clrScheme>\n"
        f'    <a:fontScheme name="Office">\n'
        f"      <a:majorFont>\n"
        f'        <a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/>\n'
        f"      </a:majorFont>\n"
        f"      <a:minorFont>\n"
        f'        <a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/>\n'
        f"      </a:minorFont>\n"
        f"    </a:fontScheme>\n"
        f'    <a:fmtScheme name="Office">\n'
        f"      <a:fillStyleLst>{solid * 3}</a:fillStyleLst>\n"
        f"      <a:lnStyleLst>{lines}</a:lnStyleLst>\n"
        f"      <a:effectStyleLst>{effect * 3}</a:effectStyleLst>\n"
        f"      <a:bgFillStyleLst>{solid * 3}</a:bgFillStyleLst>\n"
        f"    </a:fmtScheme>\n"
        f"  </a:themeElements>\n"
        f"</a:theme>"
    ).encode()


def _write_links(
    writer: PackageWriter, workbook_xml: bytes, workbook: WorkbookModel, links: list[Any]
) -> bytes:
    """Write the external links that are left, and give workbook.xml their references."""
    kept = {link.rel_id for link in links}
    for old in workbook_links.file_links(workbook):
        if old.rel_id in kept or not old.part:
            continue
        writer.delete_part(old.part)
        writer.delete_part(get_rels_path(old.part))
    before = {link.rel_id: link for link in workbook_links.file_links(workbook)}
    for link in links:
        rels_part = get_rels_path(link.part) if link.part else ""
        if not rels_part or before.get(link.rel_id) == link:
            continue
        root = parse_lxml(writer.read_part(rels_part))
        for rel in find_all_local(root, "Relationship"):
            if rel.get("TargetMode") == "External":
                rel.set("Target", _link_uri(link.target))
        writer.replace_part(rels_part, serialize_lxml(root), CT_RELATIONSHIPS)
    root = parse_lxml(workbook_xml)
    listed = find_local(root, "externalReferences")
    if listed is not None:
        for el in find_all_local(listed, "externalReference"):
            if next((v for k, v in el.attrib.items() if k.endswith("}id")), "") not in kept:
                listed.remove(el)
        if len(listed) == 0:
            root.remove(listed)
    return serialize_lxml(root)


def _renumber_carried_links(
    writer: PackageWriter, workbook: WorkbookModel, sheet_parts: list[str]
) -> None:
    """Follow broken links in what the model does not hold: charts and sheet rules.

    Cell formulas and names were changed with the link; the formulas of charts,
    conditional formats and validations keep the numbers of the file until here.
    """
    before = [link.rel_id for link in workbook_links.file_links(workbook)]
    after = [link.rel_id for link in workbook.extra[workbook_links.KEY]]
    numbers = {
        n: after.index(rel_id) + 1 if rel_id in after else None
        for n, rel_id in enumerate(before, start=1)
    }
    if all(old == new for old, new in numbers.items()):
        return
    charts = [p for p in writer.part_names() if re.fullmatch(r"/?xl/charts/chart[^/]*\.xml", p)]
    for part in (*charts, *sheet_parts):
        data = writer.read_part(part)
        patched = workbook_links.renumber_part(data, numbers)
        if patched is not None:
            writer.set_content(part, patched)


def _link_uri(target: str) -> str:
    """The relationship target for a workbook's path: absolute paths are file: addresses."""
    if re.match(r"[A-Za-z]:[\\/]", target):
        return "file:///" + quote(target.replace("\\", "/"), safe="/:")
    if target.startswith("/"):
        return "file://" + quote(target, safe="/:")
    if "://" in target:
        return target
    return quote(target.replace("\\", "/"), safe="/:")


_WORKSHEET_ORDER = [
    "sheetPr",
    "dimension",
    "sheetViews",
    "sheetFormatPr",
    "cols",
    "sheetData",
    "sheetCalcPr",
    "sheetProtection",
    "protectedRanges",
    "scenarios",
    "autoFilter",
    "sortState",
    "dataConsolidate",
    "customSheetViews",
    "mergeCells",
    "phoneticPr",
    "conditionalFormatting",
    "dataValidations",
    "hyperlinks",
    "printOptions",
    "pageMargins",
    "pageSetup",
    "headerFooter",
    "rowBreaks",
    "colBreaks",
    "customProperties",
    "cellWatches",
    "ignoredErrors",
    "smartTags",
    "drawing",
    "legacyDrawing",
    "legacyDrawingHF",
    "drawingHF",
    "picture",
    "oleObjects",
    "controls",
    "webPublishItems",
    "tableParts",
    "extLst",
]


def _dimension_ref(sheet: SheetDataModel) -> str:
    coords = list(sheet.cells.keys())
    for m in sheet.merges:
        coords.append((m[0], m[1]))
        coords.append((m[2], m[3]))
    if not coords:
        return "A1"
    min_r = min(r for r, _ in coords)
    max_r = max(r for r, _ in coords)
    min_c = min(c for _, c in coords)
    max_c = max(c for _, c in coords)
    return f"{cell_name(min_r, min_c)}:{cell_name(max_r, max_c)}"


def _replace_worksheet_section(
    root: Any,
    tag: str,
    xml_fragment: str,
    ns: str | None,
    extra_ns: dict[str, str] | None = None,
) -> None:
    """Replace or remove a single worksheet-level child element in schema order."""
    old = find_local(root, tag)
    if old is not None:
        root.remove(old)
    if xml_fragment:
        for el in parse_fragment(xml_fragment, ns, extra_ns):
            insert_in_order(root, el, _WORKSHEET_ORDER)


def _splice_outline_pr(root: LET._Element, settings: dict[str, str], ns: str | None) -> None:
    """Bring ``<sheetPr><outlinePr>`` in line with the sheet's outline settings."""
    pr = find_local(root, "sheetPr")
    old = find_local(pr, "outlinePr") if pr is not None else None
    if (dict(old.attrib) if old is not None else {}) == settings:
        return
    prefix = f"{{{ns}}}" if ns else ""
    if pr is None:
        pr = LET.Element(f"{prefix}sheetPr")
        root.insert(0, pr)
    if old is not None:
        pr.remove(old)
    if settings:
        el = LET.Element(f"{prefix}outlinePr")
        for key, value in settings.items():
            el.set(key, str(value))
        # schema order: tabColor, outlinePr, pageSetUpPr
        pr.insert(1 if find_local(pr, "tabColor") is not None else 0, el)


def _splice_tab_color(root: LET._Element, extra: dict[str, Any], ns: str | None) -> None:
    """Bring ``<sheetPr><tabColor>`` in line with a tab colour that was changed."""
    if extra.get("tab_color") == extra.get("tab_color_loaded"):
        return
    pr = find_local(root, "sheetPr")
    if pr is None:
        pr = LET.Element(f"{{{ns}}}sheetPr" if ns else "sheetPr")
        root.insert(0, pr)
    old_tc = find_local(pr, "tabColor")
    if old_tc is not None:
        pr.remove(old_tc)
    if extra.get("tab_color"):
        tc = LET.Element(f"{{{ns}}}tabColor" if ns else "tabColor")
        tc.set("rgb", "FF" + _hex6(extra["tab_color"], "FFFFFF"))
        pr.insert(0, tc)  # tabColor is sheetPr's first child


_EMPTY_CHARTSHEET = (
    f'{XML_HEADER}<chartsheet xmlns="{NS_MAIN}" xmlns:r="{NS_R}"><sheetPr/>'
    '<sheetViews><sheetView workbookViewId="0" zoomToFit="1"/></sheetViews></chartsheet>'
).encode()
#: What ``<pageSetup>`` of a chart sheet (CT_CsPageSetup) lacks of a worksheet's.
_WORKSHEET_ONLY_PAGE_SETUP = ("scale", "fitToWidth", "fitToHeight", "pageOrder")


def _chartsheet_xml(
    source: bytes, workbook: WorkbookModel, sheet: SheetDataModel, drawing_rid: str | None
) -> bytes:
    """The ``<chartsheet>`` part ``source`` with what was changed in Ledger (#1150).

    A chart sheet has no cells, columns, filters or links, so only the elements it
    shares with a worksheet are updated; an unchanged one is returned as it was.
    """
    root = parse_lxml(source)
    before = LET.tostring(root)
    ns = namespace_of(root)
    _splice_tab_color(root, sheet.extra, ns)

    vs = sheet.view_state
    views = find_local(root, "sheetViews")
    view = find_local(views, "sheetView") if views is not None else None
    if view is not None and vs.zoom_scale and vs.source_zoom != (vs.view, vs.zoom_scale):
        if vs.source_zoom is not None or vs.zoom_scale != 100:
            view.set("zoomScale", str(max(10, min(400, int(vs.zoom_scale)))))
            view.attrib.pop("zoomToFit", None)  # it would override the chosen zoom

    stored = find_local(root, "sheetProtection")
    was_locked = stored is not None and stored.get("content") in ("1", "true")
    protection = sheet.protection or {}
    if not protection.get("enabled"):
        if was_locked:
            root.remove(stored)
    elif not was_locked or protection.get("attrs") != dict(stored.attrib):
        attrs = protection.get("attrs") or {}
        locks = {"content": "1", "objects": attrs.get("objects", "0")}
        for name in ("algorithmName", "hashValue", "saltValue", "spinCount", "password"):
            if attrs.get(name):
                locks[name] = attrs[name]
        text = " ".join(f'{k}="{_xml_escape(str(v))}"' for k, v in locks.items())
        _replace_worksheet_section(root, "sheetProtection", f"<sheetProtection {text}/>", ns)

    loaded = sheet.extra.get("print_setup_loaded")
    if "print_setup" in sheet.extra and loaded != _page_setup(sheet).to_dict():
        for el in parse_fragment(_page_setup_block_xml(sheet), ns):
            tag = LET.QName(el).localname
            if tag == "printOptions":
                continue
            old = find_local(root, tag)
            if tag == "pageSetup":
                for name in _WORKSHEET_ONLY_PAGE_SETUP:
                    el.attrib.pop(name, None)
                printer = old.get(f"{{{NS_R}}}id") if old is not None else None
                if printer:
                    el.set(f"{{{NS_R}}}id", printer)
            if old is not None:
                root.remove(old)
            insert_in_order(root, el, _WORKSHEET_ORDER)

    if _rewrite_custom_views(workbook):
        kept = {view.guid for view in cviews.custom_views(workbook)}
        section = find_local(root, "customSheetViews")
        if section is not None:
            for el in list(section):
                if el.get("guid") not in kept:
                    section.remove(el)
            if not len(section):
                root.remove(section)
    if drawing_rid and find_local(root, "drawing") is None:
        el = LET.Element(f"{{{ns}}}drawing" if ns else "drawing")
        el.set(f"{{{NS_R}}}id", drawing_rid)
        insert_in_order(root, el, _WORKSHEET_ORDER)
    return source if LET.tostring(root) == before else serialize_lxml(root)


def _splice_dirty_worksheet_extras(
    ws_bytes: bytes,
    sheet: SheetDataModel,
    is_active: bool,
    hyperlink_entries: Sequence[dict[str, str]],
    style_manager: StyleManager | None = None,
) -> bytes:
    """Update views, columns, protection, autofilter, and hyperlinks on a modified source sheet."""
    root = parse_lxml(ws_bytes)
    ns = namespace_of(root)
    _splice_tab_color(root, sheet.extra, ns)
    _splice_outline_pr(root, sheet.extra.get("outline_pr") or {}, ns)
    _replace_worksheet_section(root, "sheetViews", _sheet_views_xml(sheet, is_active), ns)
    _replace_worksheet_section(root, "cols", _cols_xml(sheet, style_manager), ns)
    protection_xml = _sheet_protection_xml(sheet)
    stored = find_local(root, "sheetProtection")
    if protection_xml or (stored is not None and stored.get("sheet") in ("1", "true")):
        _replace_worksheet_section(root, "sheetProtection", protection_xml, ns)
    # else: a sheet that is not protected may still state permissions, which stay (#924)
    edit_ranges_xml = edit_ranges.to_xml(sheet.edit_ranges)
    if edit_ranges_xml != sheet.extra.get("edit_ranges_loaded", ""):
        _replace_worksheet_section(root, "protectedRanges", edit_ranges_xml, ns)
    if "scenarios" in sheet.extra:
        _replace_worksheet_section(root, "scenarios", _scenarios_xml(sheet), ns)
    _replace_worksheet_section(root, "autoFilter", _auto_filter_xml(sheet), ns)
    _replace_worksheet_section(
        root, "hyperlinks", _hyperlinks_xml(hyperlink_entries), ns, {"r": NS_R}
    )
    return serialize_lxml(root)


_SHEET_DATA_OPEN = re.compile(rb"<((?:[\w.\-]+:)?)sheetData\b[^>]*?(/?)>")


def _without_rows(worksheet: bytes) -> bytes:
    """``worksheet`` with an empty ``<sheetData/>``, as given when it cannot be found as text."""
    m = _SHEET_DATA_OPEN.search(worksheet)
    if m is None:
        return worksheet
    end = m.end()
    if not m.group(2):
        close = b"</" + m.group(1) + b"sheetData>"
        end = worksheet.rfind(close) + len(close)
        if end < m.end():
            return worksheet
    return worksheet[: m.start()] + b"<" + m.group(1) + b"sheetData/>" + worksheet[end:]


def _splice_sheet_data(original: bytes, sheet_data_xml: str, dim_ref: str) -> bytes:
    """Replace ``<sheetData>`` (and the dimension) of an original worksheet, keeping the rest.

    Works on the parsed tree, so prefixed markup (``<x:sheetData>``) and Strict
    namespaces are handled and nothing outside ``sheetData`` is re-serialized by hand.
    Only the rows stay text, old and new: lxml takes minutes to take the hundreds of
    thousands of cells of a large sheet out of a tree or to put them into one (#882).
    """
    root = parse_lxml(_without_rows(original))
    ns = namespace_of(root)
    old = find_local(root, "sheetData")
    if old is None:
        old = LET.Element(f"{{{ns}}}sheetData" if ns else "sheetData")
        insert_in_order(root, old, _WORKSHEET_ORDER)
    mark = LET.Comment(f"sheetData {uuid.uuid4().hex}")
    root.replace(old, mark)
    dim = find_local(root, "dimension")
    if dim is not None:
        dim.set("ref", dim_ref)
    if ns and root.nsmap.get(None) != ns:  # the sheet's own elements carry a prefix
        sheet_data_xml = sheet_data_xml.replace("<sheetData", f'<sheetData xmlns="{ns}"', 1)
    return serialize_lxml(root).replace(
        LET.tostring(mark, with_tail=False), sheet_data_xml.encode("utf-8"), 1
    )


def _remove_modelled_x14_rules(root: Any) -> Any:
    """Take the x14 rules that the model holds out of a worksheet.

    Returns the ``<x14:conditionalFormattings>`` that keeps rules of other kinds, or None
    when nothing is left; its extension is then gone, and so is an empty ``<extLst>``.
    """
    ext_lst = find_local(root, "extLst")
    if ext_lst is None:
        return None
    bars = {(el.text or "").strip() for el in root.iter(f"{{{_NS_X14}}}id")}
    kept = None
    for ext in [e for e in ext_lst if e.get("uri") == _X14_CF_EXT_URI]:
        formats = find_local(ext, "conditionalFormattings")
        for cf in find_all_local(formats, "conditionalFormatting") if formats is not None else ():
            for rule in find_all_local(cf, "cfRule"):
                kind = rule.get("type")
                if kind in _X14_MODELLED_TYPES or (kind == "dataBar" and rule.get("id") in bars):
                    cf.remove(rule)
            if find_local(cf, "cfRule") is None:
                formats.remove(cf)
        if formats is not None and len(formats):
            kept = formats
        else:
            ext_lst.remove(ext)
    if not len(ext_lst):
        root.remove(ext_lst)
    return kept


def _splice_conditional_formatting(
    ws_bytes: bytes,
    sheet: SheetDataModel,
    style_manager: StyleManager,
) -> bytes:
    """Replace worksheet ``<conditionalFormatting>`` blocks when CF was edited."""
    root = parse_lxml(ws_bytes)
    ns = namespace_of(root)
    kept = _remove_modelled_x14_rules(root)
    for old_cf in find_all_local(root, "conditionalFormatting"):
        root.remove(old_cf)
    cf_parts, x14_icon_formats = _serialize_conditional_formatting_blocks(sheet, style_manager)
    for el in parse_fragment("".join(cf_parts), ns):  # the parts are pieces of one text
        insert_in_order(root, el, _WORKSHEET_ORDER)
    if x14_icon_formats:
        new = parse_fragment(_x14_icon_set_ext_xml(x14_icon_formats, style_manager), ns)[0]
        ext_lst = find_local(root, "extLst")
        if kept is not None:  # rules only the file knows stay beside the model's
            kept.extend(new[0][0])
        elif ext_lst is not None:
            ext_lst.insert(0, new[0])
        else:
            insert_in_order(root, new, _WORKSHEET_ORDER)
    return serialize_lxml(root)


#: Worksheet extensions Excel writes before the sparklines: conditional formats, validations.
_EXTS_BEFORE_SPARKLINES = (_X14_CF_EXT_URI, "{CCE6A557-97BC-4b89-ADB6-D9C93CAAB3DF}")


def _splice_sparklines(ws_bytes: bytes, sheet: SheetDataModel) -> bytes:
    """Replace the worksheet's sparklines with the model's."""
    root = parse_lxml(ws_bytes)
    xml = sparklines.to_xml(sheet.sparklines)
    ext_lst = find_local(root, "extLst")
    at = 0
    if ext_lst is not None:
        for i, ext in enumerate(list(ext_lst)):
            if ext.get("uri") in _EXTS_BEFORE_SPARKLINES:
                at = i + 1
        for ext in list(ext_lst):
            if (ext.get("uri") or "").upper() == sparklines.EXT_URI.upper():
                at = list(ext_lst).index(ext)
                ext_lst.remove(ext)
    if xml:
        new = parse_fragment(f"<extLst>{xml}</extLst>", namespace_of(root))[0]
        if ext_lst is None:
            insert_in_order(root, new, _WORKSHEET_ORDER)
        else:
            ext_lst.insert(at, new[0])
    elif ext_lst is not None and not len(ext_lst):
        root.remove(ext_lst)
    return serialize_lxml(root)


def _ensure_worksheet_rel_ref(ws_bytes: bytes, tag: str, rel_id: str) -> bytes:
    """Add ``<tag r:id>`` to a worksheet in schema order if not already present."""
    root = parse_lxml(ws_bytes)
    if find_local(root, tag) is not None:
        return ws_bytes
    ns = namespace_of(root)
    el = LET.Element(f"{{{ns}}}{tag}" if ns else tag)
    el.set(f"{{{NS_R}}}id", rel_id)
    insert_in_order(root, el, _WORKSHEET_ORDER)
    return serialize_lxml(root)


def _add_table_refs(ws_bytes: bytes, rel_ids: list[str]) -> bytes:
    """Add a ``<tablePart r:id>`` per id to the worksheet's ``<tableParts>``."""
    root = parse_lxml(ws_bytes)
    ns = namespace_of(root)
    prefix = f"{{{ns}}}" if ns else ""
    parts = find_local(root, "tableParts")
    if parts is None:
        parts = LET.Element(f"{prefix}tableParts")
        insert_in_order(root, parts, _WORKSHEET_ORDER)
    for rel_id in rel_ids:
        LET.SubElement(parts, f"{prefix}tablePart").set(f"{{{NS_R}}}id", rel_id)
    parts.set("count", str(len(parts)))
    return serialize_lxml(root)


def _ensure_drawing_ref(ws_bytes: bytes, rel_id: str) -> bytes:
    """Add ``<drawing r:id>`` to a worksheet that did not have drawings before."""
    return _ensure_worksheet_rel_ref(ws_bytes, "drawing", rel_id)


def _ensure_legacy_drawing_ref(ws_bytes: bytes, rel_id: str) -> bytes:
    """Add ``<legacyDrawing r:id>`` to a worksheet that did not have VML notes before."""
    return _ensure_worksheet_rel_ref(ws_bytes, "legacyDrawing", rel_id)


def _remove_worksheet_rel_ref(ws_bytes: bytes, tag: str) -> bytes:
    """Remove ``<tag .../>`` elements from a worksheet if present."""
    root = parse_lxml(ws_bytes)
    matches = find_all_local(root, tag)
    if not matches:
        return ws_bytes
    for el in matches:
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)
    return serialize_lxml(root)


def _rewrite_custom_views(workbook: WorkbookModel) -> bool:
    """Whether a save rewrites View > Custom Views instead of carrying the original."""
    return bool(workbook.extra.get("custom_views_changed"))


def _replace_section(xml_bytes: bytes, tag: str, fragment: str, order: list[str]) -> bytes:
    """Replace the ``<tag>`` child of the root with ``fragment`` ("" removes it)."""
    root = parse_lxml(xml_bytes)
    old = find_local(root, tag)
    if old is None and not fragment:
        return xml_bytes
    if old is not None:
        root.remove(old)
    if fragment:
        for el in parse_fragment(fragment, namespace_of(root)):
            insert_in_order(root, el, order)
    return serialize_lxml(root)


_TABLE_STYLE_FLAGS = (
    ("showFirstColumn", "show_first_column"),
    ("showLastColumn", "show_last_column"),
    ("showRowStripes", "show_row_stripes"),
    ("showColumnStripes", "show_column_stripes"),
)


def _patch_table_style_info(data: bytes, info: Any) -> bytes | None:
    """The table part with its ``<tableStyleInfo>`` flags set from ``info``.

    Everything else in the part is kept. Returns None when the part cannot be read.
    """
    try:
        root = LET.fromstring(data)
    except LET.XMLSyntaxError:
        logger.warning("Table part is not well-formed XML; its style options were not saved")
        return None
    ns = root.nsmap.get(None) or NS_MAIN
    si = root.find(f"{{{ns}}}tableStyleInfo")
    if info is None:
        return None
    if si is None:
        si = LET.SubElement(root, f"{{{ns}}}tableStyleInfo")
        ext = root.find(f"{{{ns}}}extLst")
        if ext is not None:  # schema order: tableStyleInfo before extLst
            ext.addprevious(si)
        if info.name:
            si.set("name", info.name)
    for attr, field_name in _TABLE_STYLE_FLAGS:
        si.set(attr, "1" if getattr(info, field_name, False) else "0")
    return LET.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _rel_type_is(rel_type: str, name: str) -> bool:
    return rel_type.rsplit("/", 1)[-1] == name


def _is_sheet_rel(rel_type: str) -> bool:
    """Whether a workbook relationship leads to a sheet Ledger shows as a tab."""
    return _rel_type_is(rel_type, "worksheet") or _rel_type_is(rel_type, "chartsheet")


def write_xlsx(
    workbook: WorkbookModel,
    output_path: str | Path | BinaryIO | None = None,
    source_opc: SourcePackage | bytes | str | Path | None = None,
) -> bytes:
    """Serialize a WorkbookModel to an OOXML .xlsx package.

    When the workbook came from a file, the original package is the starting point:
    parts the model does not own are carried byte-for-byte, and the parts it does own
    (worksheets, styles, workbook.xml) are edited in place so that unmodelled content
    survives. Original part names and relationship ids are kept.

    Args:
        workbook: WorkbookModel container holding one or more SheetDataModel instances.
        output_path: Target filesystem path (str/Path) or writable BinaryIO stream.
        source_opc: Optional source OPC package (SourcePackage, bytes, or path)
                    for Part-level Carry of unmodified parts.

    Returns:
        Complete serialized XLSX ZIP package as bytes.
    """
    from atboffice.modules.spreadsheet.models.defined_names import sync_print_names

    sync_print_names(workbook)  # Page Setup print area / titles -> _xlnm.* names
    sync_ledger_pivots(workbook)  # PivotTables built in Ledger get OOXML parts
    source_pkg: SourcePackage | None = None
    if source_opc is not None:
        if isinstance(source_opc, SourcePackage):
            source_pkg = source_opc
        elif isinstance(source_opc, bytes):
            source_pkg = SourcePackage.from_bytes(source_opc)
        elif isinstance(source_opc, (str, Path)):
            source_pkg = SourcePackage.open(source_opc)
    elif getattr(workbook, "_source_package", None) is not None:
        source_pkg = workbook._source_package
    elif workbook.extra.get("source_package") is not None:
        source_pkg = workbook.extra.get("source_package")

    wb_part = "xl/workbook.xml"
    if source_pkg is not None:
        src_wb = workbook.extra.get("xlsx_workbook_part")
        if src_wb and source_pkg.has_part(src_wb):
            wb_part = src_wb
        elif not source_pkg.has_part(wb_part):
            source_pkg = None  # unrelated package: write from scratch
    # A Strict package is written through a Transitional view and translated back.
    strict_source: SourcePackage | None = None
    if source_pkg is not None and is_strict_workbook(source_pkg, wb_part):
        strict_source = source_pkg
        source_pkg = transitional_view(source_pkg)
    wb_from_source = source_pkg is not None and source_pkg.has_part(wb_part)

    out_ext = (
        Path(str(output_path)).suffix.lower()
        if output_path is not None and not hasattr(output_path, "write")
        else ""
    )
    src_ct = (source_pkg.get_content_type(wb_part) or "") if wb_from_source else ""
    is_xlsm = False
    if out_ext in (".xlsm", ".xltm"):
        is_xlsm = True
    elif workbook.extra.get("is_macro_enabled"):
        is_xlsm = True
    elif source_pkg and (
        source_pkg.has_part("xl/vbaProject.bin") or src_ct in (CT_WORKBOOK_MACRO, CT_TEMPLATE_MACRO)
    ):
        is_xlsm = True
    # A template (.xltx / .xltm) keeps the template content type: by the target's
    # extension, else as the opened file had it.
    if out_ext:
        is_template = out_ext in (".xltx", ".xltm")
    else:
        is_template = bool(workbook.extra.get("is_template")) or src_ct in (
            CT_TEMPLATE,
            CT_TEMPLATE_MACRO,
        )

    if is_template:
        ct_workbook = CT_TEMPLATE_MACRO if is_xlsm else CT_TEMPLATE
    else:
        ct_workbook = CT_WORKBOOK_MACRO if is_xlsm else CT_WORKBOOK

    pkg_writer = PackageWriter(source_package=strict_source or source_pkg, ignore_case=True)
    used_parts: set[str] = {p.lower() for p in source_pkg.parts()} if source_pkg else set()

    # Original workbook relationships, resolved to part names.
    orig_wb_rels = source_pkg.get_relationships(wb_part) if wb_from_source else []

    def _orig_target(name: str) -> str | None:
        for r in orig_wb_rels:
            if _rel_type_is(r.type, name) and not r.is_external:
                return r.resolve_target(wb_part)
        return None

    styles_part = _orig_target("styles") or "xl/styles.xml"
    sst_part = _orig_target("sharedStrings") or "xl/sharedStrings.xml"
    theme_part = _orig_target("theme")

    wb_theme_colors = getattr(workbook, "theme_colors", None)
    wb_palette = getattr(workbook, "indexed_palette", None)
    sst_manager = SharedStringsManager(theme_colors=wb_theme_colors, palette=wb_palette)
    style_deltas = workbook.extra.get("xlsx_style_deltas")
    if source_pkg is not None and style_deltas and source_pkg.has_part(styles_part):
        style_manager = StyleManager.from_source(
            source_pkg.read_part(styles_part),
            style_deltas,
            theme_colors=wb_theme_colors,
            indexed_palette=wb_palette,
        )
    else:
        style_manager = StyleManager(theme_colors=wb_theme_colors, indexed_palette=wb_palette)
    any_dirty = bool(
        getattr(workbook, "dirty", False)
        or any(getattr(s, "dirty", False) for s in workbook.sheets)
    )

    # 0. Decide where every sheet lives and which relationship points at it.
    orig_sheet_rels = {
        r.id: r.resolve_target(wb_part)
        for r in orig_wb_rels
        if _is_sheet_rel(r.type) and not r.is_external
    }
    used_wb_rids = {r.id for r in orig_wb_rels}
    used_sheet_ids: set[str] = {
        str(s.extra["sheet_id"]) for s in workbook.sheets if s.extra.get("sheet_id")
    }
    entries: list[_SheetEntry] = []
    claimed_parts: set[str] = set()
    for sheet in workbook.sheets:
        ooxml_part = getattr(sheet, "_ooxml_part", None) or sheet.extra.get("ooxml_part")
        rel_id = sheet.extra.get("sheet_rel_id")
        from_source = bool(
            source_pkg
            and ooxml_part
            and source_pkg.has_part(ooxml_part)
            and ooxml_part not in claimed_parts
        )
        if from_source:
            part = ooxml_part
            if not rel_id or orig_sheet_rels.get(rel_id) != part:
                rel_id = next((k for k, v in orig_sheet_rels.items() if v == part), None)
            if not rel_id:
                rel_id = _unique_id(used_wb_rids)
        else:
            folder = "chartsheets" if sheet.is_chartsheet and sheet.drawings else "worksheets"
            part = _unique_part(f"xl/{folder}/sheet{{}}.xml", used_parts)
            rel_id = _unique_id(used_wb_rids)
        claimed_parts.add(part)
        sheet_id = str(sheet.extra.get("sheet_id") or "")
        if not sheet_id or (not from_source and sheet_id in used_sheet_ids):
            n = 1
            while str(n) in used_sheet_ids:
                n += 1
            sheet_id = str(n)
        used_sheet_ids.add(sheet_id)
        # Without its chart, a chart sheet that is not from the file is an empty worksheet.
        chartsheet = sheet.is_chartsheet and (from_source or bool(sheet.drawings))
        entries.append(_SheetEntry(sheet, part, rel_id, sheet_id, from_source, chartsheet))

    # Worksheets that were deleted from the model are removed from the package.
    kept_parts = {e.part for e in entries}
    for part in orig_sheet_rels.values():
        if part not in kept_parts and source_pkg.has_part(part):
            pkg_writer.delete_part(part)
            pkg_writer.delete_part(get_rels_path(part))

    pivots: Any = workbook.extra.get("pivots")

    # 1. Serialize each worksheet and associated drawings
    carried_tables = [
        t
        for e in entries
        if e.from_source
        for t in getattr(e.sheet, "tables", None) or []
        if t.part
    ]
    next_table_id = max((t.id for t in carried_tables), default=0)
    used_table_names = {n.lower() for t in carried_tables for n in (t.name, t.display_name) if n}
    used_table_names |= {str(n).lower() for n in workbook.extra.get("defined_names") or {}}

    # Excel opens a workbook with two selected tabs as a group and then edits both sheets.
    # While the file's own active tab is active its selection stands; once another tab is,
    # only that one is selected (#993).
    def tab_selected(entry: _SheetEntry) -> bool:
        return entry.from_source and _is_tab_selected(source_pkg.read_part(entry.part))

    active_idx = workbook.active_sheet_index
    tab_moved = not (0 <= active_idx < len(entries) and tab_selected(entries[active_idx])) and any(
        tab_selected(e) for i, e in enumerate(entries) if i != active_idx
    )

    for idx, entry in enumerate(entries):
        sheet = entry.sheet
        part_name = entry.part
        is_active = idx == workbook.active_sheet_index
        sheet_rels_part = get_rels_path(part_name)
        src_sheet_rels = source_pkg.get_relationships(part_name) if entry.from_source else []
        orig_drawing_rel = next(
            (r for r in src_sheet_rels if _rel_type_is(r.type, "drawing")), None
        )
        orig_comments_rel = next(
            (r for r in src_sheet_rels if _rel_type_is(r.type, "comments")), None
        )
        vml_rels = {r.id: r for r in src_sheet_rels if _rel_type_is(r.type, "vmlDrawing")}
        notes_id = (
            notes_rel_id(source_pkg.read_part(part_name), list(vml_rels)) if vml_rels else None
        )
        orig_vml_rel = vml_rels[notes_id] if notes_id else None
        reserved_rids: set[str] = {r.id for r in src_sheet_rels}
        has_drawings = bool(getattr(sheet, "drawings", None))
        drawings_unchanged = orig_drawing_rel is not None and sheet.extra.get(
            "xlsx_drawings_signature"
        ) == drawings_signature(sheet.drawings)
        regenerate_drawings = has_drawings and not drawings_unchanged
        if regenerate_drawings and orig_drawing_rel is not None:
            # Names, visibility and stacking order go into the original part.
            drawing_part = orig_drawing_rel.resolve_target(part_name)
            patched = patched_drawing(source_pkg.read_part(drawing_part), sheet)
            if patched is not None:
                pkg_writer.add_part(drawing_part, patched, CT_DRAWING)
                regenerate_drawings = False
        drawing_rid = None
        if regenerate_drawings:
            if orig_drawing_rel:
                drawing_rid = orig_drawing_rel.id
            elif "rIdDrawing" not in reserved_rids:
                drawing_rid = "rIdDrawing"
            else:
                drawing_rid = _unique_id(reserved_rids)
            reserved_rids.add(drawing_rid)

        sheet_comments = getattr(sheet, "comments", None) or {}
        has_comments = bool(sheet_comments)
        comments_unchanged = orig_comments_rel is not None and sheet.extra.get(
            "xlsx_comments_signature"
        ) == comments_signature(sheet_comments)
        regenerate_comments = has_comments and not comments_unchanged
        delete_comments = not has_comments and orig_comments_rel is not None
        has_ctrl_props = any(_rel_type_is(r.type, "ctrlProp") for r in src_sheet_rels)
        orig_vml_bytes: bytes | None = None
        if orig_vml_rel is not None and source_pkg is not None:
            vml_target = orig_vml_rel.resolve_target(part_name)
            if source_pkg.has_part(vml_target):
                orig_vml_bytes = source_pkg.read_part(vml_target)
        # The VML part also holds ActiveX and form-control shapes; it is only dropped
        # when comment notes were all it held.
        vml_has_others = orig_vml_bytes is not None and vml_has_non_note_shapes(orig_vml_bytes)
        delete_comments_vml = bool(
            delete_comments
            and orig_vml_rel is not None
            and not has_ctrl_props
            and not vml_has_others
        )
        comments_rid = None
        legacy_drawing_rid = None
        if regenerate_comments:
            comments_rid = orig_comments_rel.id if orig_comments_rel else _unique_id(reserved_rids)
            reserved_rids.add(comments_rid)
            if orig_vml_rel is None:
                legacy_drawing_rid = _unique_id(reserved_rids)
                reserved_rids.add(legacy_drawing_rid)

        # Page Layout > Background (<picture r:id>): rewritten when it changed or the
        # sheet is new; otherwise the original reference and image are carried.
        background = background_of(sheet)
        orig_picture_rel = next((r for r in src_sheet_rels if _rel_type_is(r.type, "image")), None)
        rewrite_background = (not entry.from_source and background is not None) or bool(
            entry.from_source and sheet.extra.get("background_changed")
        )
        background_rid = None
        if rewrite_background and background is not None:
            background_rid = _unique_id(reserved_rids)
            reserved_rids.add(background_rid)

        regenerate_hyperlinks = (not entry.from_source) or bool(getattr(sheet, "dirty", False))
        hyperlink_entries: list[dict[str, str]] = []
        hyperlink_rels: list[tuple[str, str, str, str]] = []
        if regenerate_hyperlinks:
            hyperlink_entries, hyperlink_rels = _prepare_sheet_hyperlinks(sheet, reserved_rids)

        if entry.chartsheet:
            source = source_pkg.read_part(part_name) if entry.from_source else _EMPTY_CHARTSHEET
            ws_bytes = _chartsheet_xml(source, workbook, sheet, drawing_rid)
        elif entry.from_source:
            if (
                not any_dirty
                and not sheet.extra.get("cf_dirty")
                and not regenerate_drawings
                and not regenerate_comments
                and not delete_comments_vml
            ):
                ws_bytes = source_pkg.read_part(part_name)
            else:
                if any_dirty:
                    ws_bytes = _splice_sheet_data(
                        source_pkg.read_part(part_name),
                        _serialize_sheet_data(sheet, style_manager, sst_manager),
                        _dimension_ref(sheet),
                    )
                    if getattr(sheet, "dirty", False):
                        ws_bytes = _splice_dirty_worksheet_extras(
                            ws_bytes, sheet, is_active, hyperlink_entries, style_manager
                        )
                    patched = _patch_page_setup(ws_bytes.decode("utf-8"), sheet)
                    ws_bytes = patched.encode("utf-8")
                else:
                    ws_bytes = source_pkg.read_part(part_name)
                if sheet.extra.get("cf_dirty"):
                    ws_bytes = _splice_conditional_formatting(ws_bytes, sheet, style_manager)
                if sparklines.to_xml(sheet.sparklines) != sheet.extra.get("sparklines_loaded", ""):
                    ws_bytes = _splice_sparklines(ws_bytes, sheet)
                if regenerate_drawings and orig_drawing_rel is None and drawing_rid:
                    ws_bytes = _ensure_drawing_ref(ws_bytes, drawing_rid)
                if regenerate_comments and orig_vml_rel is None and legacy_drawing_rid:
                    ws_bytes = _ensure_legacy_drawing_ref(ws_bytes, legacy_drawing_rid)
                if delete_comments_vml:
                    ws_bytes = _remove_worksheet_rel_ref(ws_bytes, "legacyDrawing")
        else:
            ws_bytes = _serialize_worksheet(
                sheet,
                style_manager,
                sst_manager,
                is_active,
                drawing_rid=drawing_rid,
                legacy_drawing_rid=legacy_drawing_rid,
                hyperlink_entries=hyperlink_entries,
            )
        # Tables made in Ledger, and those of a sheet that is not from the file.
        new_tables: list[tuple[str, str]] = []
        for table in getattr(sheet, "tables", None) or []:
            if entry.from_source and table.part:
                continue
            table_rid = _unique_id(reserved_rids)
            table_part = _unique_part("xl/tables/table{}.xml", used_parts)
            table_name = unique_name(table.display_name or table.name, used_table_names, "_")
            next_table_id += 1
            pkg_writer.add_part(
                table_part, table_part_xml(table, sheet, next_table_id, table_name), CT_TABLE
            )
            new_tables.append((table_rid, table_part))
        if new_tables:
            ws_bytes = _add_table_refs(ws_bytes, [rid for rid, _part in new_tables])
        if rewrite_background:
            ws_bytes = _remove_worksheet_rel_ref(ws_bytes, "picture")
            if background_rid:
                ws_bytes = _ensure_worksheet_rel_ref(ws_bytes, "picture", background_rid)
        if _rewrite_custom_views(workbook) and not entry.chartsheet:
            ws_bytes = _replace_section(
                ws_bytes,
                "customSheetViews",
                cviews.custom_sheet_views_xml(workbook, sheet.name),
                _WORKSHEET_ORDER,
            )
        if tab_moved:
            ws_bytes = _with_tab_selected(ws_bytes, is_active)
        pkg_writer.add_part(
            part_name, ws_bytes, CT_CHARTSHEET if entry.chartsheet else CT_WORKSHEET
        )

        sheet_rels: list[tuple[str, str, str, str]] = []
        used_sheet_rids: set[str] = set()
        for table_rid, table_part in new_tables:
            sheet_rels.append((table_rid, REL_TABLE, relative_part_uri(part_name, table_part), ""))
            used_sheet_rids.add(table_rid)
        for hl_rid, hl_type, hl_target, hl_mode in hyperlink_rels:
            sheet_rels.append((hl_rid, hl_type, hl_target, hl_mode))
            used_sheet_rids.add(hl_rid)

        if regenerate_drawings and drawing_rid:
            if orig_drawing_rel is not None:
                drawing_part = orig_drawing_rel.resolve_target(part_name)
                # Its old relationships (images, charts) are replaced below.
                pkg_writer.delete_part(get_rels_path(drawing_part))
            else:
                drawing_part = _unique_part("xl/drawings/drawing{}.xml", used_parts)

            image_rids: dict[int, str] = {}
            chart_rids: dict[int, str] = {}
            link_rids: dict[int, str] = {}  # by id(): shapes in a group may share an id
            drawing_rels: list[tuple[str, str, str, str]] = []
            used_drawing_rids: set[str] = set()
            frames: set[int] = set()  # by id(): objects written as the frame they were
            for obj in sheet.drawings:
                frame = obj.frame or {}
                rids = set(frame.get("rids") or ())
                if (
                    source_pkg is None
                    or orig_drawing_rel is None
                    or frame.get("part") != drawing_part
                    or rids & used_drawing_rids
                ):
                    continue
                frames.add(id(obj))
                used_drawing_rids |= rids
                for rel in source_pkg.get_relationships(drawing_part):
                    if rel.id in rids:
                        mode = "External" if rel.is_external else ""
                        drawing_rels.append((rel.id, rel.type, rel.target, mode))
            for obj in _iter_drawings(sheet.drawings, whole=frames):
                link = getattr(obj, "hyperlink", None) or {}
                if link.get("target") or link.get("location"):
                    link_rids[id(obj)] = rid = _unique_id(used_drawing_rids)
                    if link.get("target"):
                        drawing_rels.append((rid, REL_HYPERLINK, link["target"], "External"))
                    else:
                        drawing_rels.append((rid, REL_HYPERLINK, "#" + link["location"], ""))
                if (obj.kind == "image" or getattr(obj, "fill_type", "") == "blip") and getattr(
                    obj, "image_data", None
                ):
                    mime = getattr(obj, "image_mime", "image/png")
                    ext = _MEDIA_EXT.get(mime, "jpg" if "jpeg" in mime or "jpg" in mime else "png")
                    media_part = _unique_part(f"xl/media/image{{}}.{ext}", used_parts)
                    pkg_writer.add_part(media_part, obj.image_data, mime)
                    rid = _unique_id(used_drawing_rids)
                    image_rids[obj.id] = rid
                    drawing_rels.append(
                        (rid, REL_IMAGE, relative_part_uri(drawing_part, media_part), "")
                    )
                elif obj.kind == "chart":
                    from atboffice.modules.presentation.chart.io import chart_to_xml
                    from atboffice.modules.presentation.chart.user_shapes import (
                        CT_USER_SHAPES,
                        REL_USER_SHAPES,
                        user_shapes_part,
                    )

                    chart_part = _unique_part("xl/charts/chart{}.xml", used_parts)
                    from atboffice.modules.spreadsheet.tools.chart_builder import series_refs

                    cdata = obj.chart_data or {}
                    drawn = user_shapes_part(cdata.get("userShapes"))
                    chart_xml_str = chart_to_xml(
                        cdata,
                        series_refs(cdata, workbook, sheet),
                        user_shapes_rid="rId1" if drawn else "",
                    )
                    if drawn:
                        drawn_part = _unique_part("xl/drawings/drawing{}.xml", used_parts)
                        pkg_writer.add_part(drawn_part, drawn, CT_USER_SHAPES)
                        target = relative_part_uri(chart_part, drawn_part)
                        pkg_writer.add_part(
                            get_rels_path(chart_part),
                            _relationships_xml([("rId1", REL_USER_SHAPES, target, "")]),
                            CT_RELATIONSHIPS,
                        )
                    pkg_writer.add_part(chart_part, chart_xml_str.encode("utf-8"), CT_CHART)
                    rid = _unique_id(used_drawing_rids)
                    chart_rids[obj.id] = rid
                    drawing_rels.append(
                        (rid, REL_CHART, relative_part_uri(drawing_part, chart_part), "")
                    )

            pkg_writer.add_part(
                drawing_part,
                _serialize_drawings(sheet.drawings, image_rids, chart_rids, link_rids, frames),
                CT_DRAWING,
            )
            if drawing_rels:
                pkg_writer.add_part(
                    get_rels_path(drawing_part),
                    _relationships_xml(drawing_rels),
                    CT_RELATIONSHIPS,
                )
            sheet_rels.append(
                (drawing_rid, REL_DRAWING, relative_part_uri(part_name, drawing_part), "")
            )
            used_sheet_rids.add(drawing_rid)

        if rewrite_background and background is not None and background_rid:
            mime = str(background.get("mime") or "image/png")
            ext = MEDIA_EXT.get(mime, "png")
            media_part = _unique_part(f"xl/media/image{{}}.{ext}", used_parts)
            pkg_writer.add_part(media_part, background["data"], mime)
            sheet_rels.append(
                (background_rid, REL_IMAGE, relative_part_uri(part_name, media_part), "")
            )
            used_sheet_rids.add(background_rid)

        if regenerate_comments and comments_rid:
            comments_part = (
                orig_comments_rel.resolve_target(part_name)
                if orig_comments_rel is not None
                else _unique_part("xl/comments{}.xml", used_parts)
            )
            orig_comments_xml = (
                source_pkg.read_part(comments_part)
                if orig_comments_rel is not None and source_pkg.has_part(comments_part)
                else None
            )
            pkg_writer.add_part(
                comments_part, comments_part_xml(orig_comments_xml, sheet_comments), CT_COMMENTS
            )
            sheet_rels.append(
                (comments_rid, REL_COMMENTS, relative_part_uri(part_name, comments_part), "")
            )
            used_sheet_rids.add(comments_rid)
            if orig_vml_rel is None and legacy_drawing_rid:
                vml_part = _unique_part("xl/drawings/vmlDrawing{}.vml", used_parts)
                pkg_writer.add_part(
                    vml_part,
                    comments_vml(None, sheet_comments, sheet.geometry),
                    CT_VML_DRAWING,
                )
                vml_rel_uri = relative_part_uri(part_name, vml_part)
                sheet_rels.append((legacy_drawing_rid, REL_VML_DRAWING, vml_rel_uri, ""))
                used_sheet_rids.add(legacy_drawing_rid)
            elif orig_vml_rel is not None:
                pkg_writer.add_part(
                    orig_vml_rel.resolve_target(part_name),
                    comments_vml(orig_vml_bytes, sheet_comments, sheet.geometry),
                    CT_VML_DRAWING,
                )
        elif delete_comments and orig_comments_rel is not None:
            pkg_writer.delete_part(orig_comments_rel.resolve_target(part_name))
            if delete_comments_vml and orig_vml_rel is not None:
                vml_target = orig_vml_rel.resolve_target(part_name)
                if source_pkg is None or source_pkg.has_part(vml_target):
                    pkg_writer.delete_part(vml_target)
            elif orig_vml_rel is not None and orig_vml_bytes is not None:
                pkg_writer.add_part(
                    orig_vml_rel.resolve_target(part_name),
                    vml_without_notes(orig_vml_bytes),
                    CT_VML_DRAWING,
                )

        # Pivot tables attached to this sheet
        if pivots:
            for t in getattr(pivots, "tables", []):
                if not t.drop and t.sheet_name.lower() == sheet.name.lower():
                    t_rid = t.rel_id or f"rIdPivot{t.cache_id}"
                    sheet_rels.append(
                        (t_rid, REL_PIVOT_TABLE, relative_part_uri(part_name, t.part_name), "")
                    )
                    used_sheet_rids.add(t_rid)

        # Every other original sheet relationship is kept with its id.
        for r in src_sheet_rels:
            if _rel_type_is(r.type, "drawing") and regenerate_drawings:
                continue
            if _rel_type_is(r.type, "comments") and (regenerate_comments or delete_comments):
                continue
            if r is orig_vml_rel and delete_comments_vml:
                continue
            if _rel_type_is(r.type, "pivotTable") and pivots:
                continue
            if _rel_type_is(r.type, "hyperlink") and regenerate_hyperlinks:
                continue
            if r is orig_picture_rel and rewrite_background:
                continue
            r_id = r.id if r.id not in used_sheet_rids else _unique_id(used_sheet_rids)
            used_sheet_rids.add(r_id)
            sheet_rels.append((r_id, r.type, r.target, r.target_mode))

        if sheet_rels:
            new_rels = _relationships_xml(sheet_rels)
            unchanged = entry.from_source and [
                (a, b, c, d or "Internal") for a, b, c, d in sheet_rels
            ] == [(r.id, r.type, r.target, r.target_mode) for r in src_sheet_rels]
            if not unchanged:
                pkg_writer.add_part(sheet_rels_part, new_rels, CT_RELATIONSHIPS)
        elif entry.from_source and src_sheet_rels:
            pkg_writer.delete_part(sheet_rels_part)

    # 2. sharedStrings.xml (rebuilt from the cells that were serialized)
    sst_bytes = sst_manager.to_xml()
    if sst_bytes:
        pkg_writer.add_part(sst_part, sst_bytes, CT_SHARED_STRINGS)
    sst_present = bool(sst_bytes) or bool(source_pkg and source_pkg.has_part(sst_part))

    # 3. styles.xml: carried when nothing changed, otherwise the original is extended.
    if (
        source_pkg
        and source_pkg.has_part(styles_part)
        and not (any_dirty or style_manager.has_new_records())
    ):
        pass  # carried byte-for-byte
    else:
        pkg_writer.add_part(styles_part, style_manager.to_styles_xml(), CT_STYLES)

    # 4. Theme: generated for new workbooks. A file that came without one stays without,
    # unless theme effects were chosen, which need a theme to be stored in (#919).
    chosen_effects = workbook.extra.get(theme_effects.KEY)
    if not theme_part or not (source_pkg and source_pkg.has_part(theme_part)):
        if source_pkg and source_pkg.has_part("xl/theme/theme1.xml"):
            theme_part = "xl/theme/theme1.xml"
        elif wb_from_source and not theme_part and not chosen_effects:
            theme_part = None
        else:
            theme_part = "xl/theme/theme1.xml"
            pkg_writer.add_part(theme_part, _serialize_theme(), CT_THEME)
    if chosen_effects and theme_part:
        theme_xml = theme_effects.patch_theme(pkg_writer.read_part(theme_part), chosen_effects)
        pkg_writer.add_part(theme_part, theme_xml, CT_THEME)

    # 5. workbook.xml and its relationships
    if wb_from_source:
        wb_bytes = _patch_workbook_xml(source_pkg.read_part(wb_part), workbook, entries)
        if _rewrite_custom_views(workbook):
            wb_bytes = _replace_section(
                wb_bytes,
                "customWorkbookViews",
                cviews.custom_workbook_views_xml(
                    workbook, {e.sheet.name: e.sheet_id for e in entries}
                ),
                _WORKBOOK_ORDER,
            )
        new_links = workbook.extra.get(workbook_links.KEY)
        if new_links is not None:
            wb_bytes = _write_links(pkg_writer, wb_bytes, workbook, new_links)
        if (
            wb_bytes is not source_pkg.read_part(wb_part)
            or source_pkg.get_content_type(wb_part) != ct_workbook
        ):
            pkg_writer.replace_part(wb_part, wb_bytes, ct_workbook)
    else:
        wb_bytes = _serialize_workbook(workbook, entries)
        if _rewrite_custom_views(workbook):
            wb_bytes = _replace_section(
                wb_bytes,
                "customWorkbookViews",
                cviews.custom_workbook_views_xml(
                    workbook, {e.sheet.name: e.sheet_id for e in entries}
                ),
                _WORKBOOK_ORDER,
            )
        pkg_writer.add_part(wb_part, wb_bytes, ct_workbook)

    broken_link_ids: set[str] = set()
    if wb_from_source and workbook_links.KEY in workbook.extra:
        kept_ids = {link.rel_id for link in workbook.extra[workbook_links.KEY]}
        broken_link_ids = {link.rel_id for link in workbook_links.file_links(workbook)} - kept_ids
    wb_rels: list[tuple[str, str, str, str]] = []
    sheet_rel_ids = {e.rel_id for e in entries}
    for r in orig_wb_rels:
        if _is_sheet_rel(r.type) and r.id not in sheet_rel_ids:
            continue  # deleted sheet
        if _rel_type_is(r.type, "pivotCacheDefinition") and pivots:
            continue  # re-added from the model below
        if r.id in broken_link_ids:
            continue
        if _rel_type_is(r.type, "sharedStrings") and not sst_present:
            continue
        wb_rels.append((r.id, r.type, r.target, r.target_mode))
    have_types = {r[1].rsplit("/", 1)[-1] for r in wb_rels}
    have_ids = {r[0] for r in wb_rels} | used_wb_rids
    present = {r[0] for r in wb_rels}
    for e in entries:
        if e.rel_id not in present:
            rel_type = REL_CHARTSHEET if e.chartsheet else REL_WORKSHEET
            wb_rels.append((e.rel_id, rel_type, relative_part_uri(wb_part, e.part), ""))
    if "styles" not in have_types:
        wb_rels.append(
            (_unique_id(have_ids), REL_STYLES, relative_part_uri(wb_part, styles_part), "")
        )
    if theme_part and "theme" not in have_types:
        wb_rels.append(
            (_unique_id(have_ids), REL_THEME, relative_part_uri(wb_part, theme_part), "")
        )
    if sst_present and "sharedStrings" not in have_types:
        wb_rels.append(
            (_unique_id(have_ids), REL_SHARED_STRINGS, relative_part_uri(wb_part, sst_part), "")
        )
    if pivots:
        for c in pivots.caches:
            if c.rel_id and pivots.cache_is_kept(c):
                wb_rels.append(
                    (c.rel_id, REL_PIVOT_CACHE, relative_part_uri(wb_part, c.part_name), "")
                )
    wb_rels_part = get_rels_path(wb_part)
    wb_rels_unchanged = wb_from_source and [
        (a, b, c, d or "Internal") for a, b, c, d in wb_rels
    ] == [(r.id, r.type, r.target, r.target_mode) for r in orig_wb_rels]
    if not wb_rels_unchanged:
        pkg_writer.add_part(wb_rels_part, _relationships_xml(wb_rels), CT_RELATIONSHIPS)

    # 5b. Pivot parts (lossless carry or modified)
    if pivots:
        write_pivots_to_package(pkg_writer, workbook, pivots)

    # 5b2. Table Style Options changed in Ledger (#779)
    if source_pkg is not None:
        for sheet in workbook.sheets:
            for table in getattr(sheet, "tables", None) or []:
                part = getattr(table, "part", None)
                if not part or not source_pkg.has_part(part):
                    continue
                data = source_pkg.read_part(part)
                patched = patch_table_part(data, table, sheet)
                if getattr(table, "style_dirty", False):
                    patched = _patch_table_style_info(patched or data, table.style_info) or patched
                if patched is not None:
                    pkg_writer.replace_part(part, patched)

    # 5c. Preserve vbaProject.bin if XLSM
    if is_xlsm and source_pkg and source_pkg.has_part("xl/vbaProject.bin"):
        pkg_writer.replace_part(
            "xl/vbaProject.bin",
            source_pkg.read_part("xl/vbaProject.bin"),
            "application/vnd.ms-office.vbaProject",
        )

    # 6. Core package plumbing for new workbooks
    if not source_pkg or not source_pkg.has_part("docProps/core.xml"):
        pkg_writer.add_part("docProps/core.xml", _serialize_core_props(), CT_CORE_PROPS)

    sheet_names = [s.name for s in workbook.sheets]
    if not source_pkg or not source_pkg.has_part("docProps/app.xml"):
        pkg_writer.add_part("docProps/app.xml", _serialize_app_props(sheet_names), CT_APP_PROPS)

    if not source_pkg or not source_pkg.has_part("_rels/.rels"):
        pkg_writer.add_part("_rels/.rels", _serialize_root_rels(), CT_RELATIONSHIPS)

    if strict_source is not None and source_pkg is not None:
        restore_strict(pkg_writer, strict_source, source_pkg)

    # 7. Generate ZIP bytes
    if wb_from_source and workbook_links.KEY in workbook.extra:
        _renumber_carried_links(pkg_writer, workbook, [e.part for e in entries])
    payload = pkg_writer.to_bytes()

    # 8. Write to output if requested
    if output_path is not None:
        if hasattr(output_path, "write"):
            output_path.write(payload)
        else:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            pkg_writer.save(path)

    return payload
