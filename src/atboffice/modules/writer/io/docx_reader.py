# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 WordprocessingML reader for DOCX and DOCM files."""

from __future__ import annotations

import copy
import io
import json
import logging
import pickle
import re
from functools import partial
from pathlib import Path
from typing import Any

from atboffice.drawing.diagram_data import drawing_rel_id, smartart_text_colors
from atboffice.modules.writer.io.comment_marks import LIFT, tuck_comment_marks
from atboffice.modules.writer.io.docx_fonts import ThemeFonts, parse_theme_fonts
from atboffice.modules.writer.io.docx_graphics import (
    DiagramLook,
    read_chart,
    smartart_from_data,
    smartart_from_drawing,
)
from atboffice.modules.writer.io.docx_shapes import (
    is_vml_shape,
    load_theme_colors,
    load_theme_fmt,
    parse_document_background,
    parse_group,
    parse_vml_shape,
    parse_wsp,
)
from atboffice.modules.writer.io.drawing_patch import FITTED_WIDTH_KEY
from atboffice.modules.writer.io.markup_compat import read_ignorable
from atboffice.modules.writer.io.sources_part import read_sources
from atboffice.modules.writer.io.vml_style import (
    VML_LENGTH_KEYS,
    vml_css_length_pt,
    vml_float_properties,
    vml_rotation_deg,
)
from atboffice.modules.writer.layout.note_marks import note_counting, note_num_fmt
from atboffice.modules.writer.layout.shape_text import is_vertical
from atboffice.modules.writer.models.asian_layout import EqItem, parse_eq
from atboffice.modules.writer.models.document import (
    BookmarkEndItem,
    BookmarkStartItem,
    BreakItem,
    Cell,
    CommentRangeEnd,
    CommentRangeStart,
    CommentRefItem,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    MoveRangeItem,
    NoteRefItem,
    NoteSeparator,
    Paragraph,
    PermissionMarkItem,
    Row,
    RubyItem,
    RunItem,
    SdtEndItem,
    SdtStartItem,
    Story,
    SymbolItem,
    TabItem,
    Table,
    TextItem,
    normalize,
    plain_text,
)
from atboffice.modules.writer.models.drawing import (
    ChartItem,
    Crop,
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    ShapeItem,
    WrapDist,
    WrapMode,
    WrapSide,
)
from atboffice.modules.writer.models.merge_rules import NESTED_RE
from atboffice.modules.writer.models.omml import parse_omml
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    CellProperties,
    ColumnsProperties,
    DocGridProperties,
    IndentProperties,
    NumberingRef,
    PageNumberProperties,
    ParagraphProperties,
    RevisionStamp,
    RowProperties,
    RunProperties,
    SectionProperties,
    ShadingProperties,
    SpacingProperties,
    TableProperties,
    TabStop,
    jc_side,
)
from atboffice.modules.writer.models.protection import PROTECTION
from atboffice.modules.writer.models.styles import Style, builtin_styles
from atboffice.modules.writer.models.table_look import parse_look
from atboffice.modules.writer.models.text_effects import W14_ORDER
from atboffice.utils.gc_pause import paused_gc
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import Relationship, SourcePackage
from atboffice.vfs.strict_ooxml import STRICT_PREFIX, is_strict_part, transitional_view

logger = logging.getLogger(__name__)

# Common XML Namespaces
NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

# Run size Word uses when docDefaults/rPrDefault carries no w:sz (ECMA-376 §17.3.2.38).
DOCX_DEFAULT_SZ = 10.0
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
NS_XML = "http://www.w3.org/XML/1998/namespace"
NS_V = "urn:schemas-microsoft-com:vml"
NS_O = "urn:schemas-microsoft-com:office:office"
NS_W10 = "urn:schemas-microsoft-com:office:word"
NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
NS_W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
NS_W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
NS_WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
NS_WPG = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"

ET.register_namespace("w", NS_W)
ET.register_namespace("r", NS_R)
ET.register_namespace("m", NS_M)
ET.register_namespace("wp", NS_WP)
ET.register_namespace("a", NS_A)
ET.register_namespace("pic", NS_PIC)
ET.register_namespace("wps", NS_WPS)
ET.register_namespace("wpg", NS_WPG)
ET.register_namespace("mc", NS_MC)
_MC_ALTERNATE = f"{{{NS_MC}}}AlternateContent"
ET.register_namespace("v", NS_V)
ET.register_namespace("o", NS_O)
ET.register_namespace("w10", NS_W10)
ET.register_namespace("w14", NS_W14)
ET.register_namespace("w15", NS_W15)


# Dual Transitional & Strict Namespaces Sets (ISO/IEC 29500 & ECMA-376)
W_NAMESPACES = {
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
}
R_NAMESPACES = {
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "http://purl.oclc.org/ooxml/officeDocument/relationships",
}
M_NAMESPACES = {
    "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "http://purl.oclc.org/ooxml/officeDocument/math",
}
WP_NAMESPACES = {
    "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "http://purl.oclc.org/ooxml/drawingml/wordprocessingDrawing",
}
A_NAMESPACES = {
    "http://schemas.openxmlformats.org/drawingml/2006/main",
    "http://purl.oclc.org/ooxml/drawingml/main",
}
PIC_NAMESPACES = {
    "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "http://purl.oclc.org/ooxml/drawingml/picture",
}

CT_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
CT_DOCM = "application/vnd.ms-word.document.macroEnabled.main+xml"
CT_DOTX = "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"
CT_DOTM = "application/vnd.ms-word.template.macroEnabledTemplate.main+xml"

STRICT_TO_TRANSITIONAL: dict[str, str] = {
    "http://purl.oclc.org/ooxml/wordprocessingml/main": NS_W,
    "http://purl.oclc.org/ooxml/officeDocument/relationships": NS_R,
    "http://purl.oclc.org/ooxml/officeDocument/math": NS_M,
    "http://purl.oclc.org/ooxml/drawingml/wordprocessingDrawing": NS_WP,
    "http://purl.oclc.org/ooxml/drawingml/main": NS_A,
    "http://purl.oclc.org/ooxml/drawingml/picture": NS_PIC,
    "http://purl.oclc.org/ooxml/drawingml/chart": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "http://purl.oclc.org/ooxml/drawingml/diagram": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
}


def normalize_strict_namespaces(xml_str: str | None) -> str | None:
    """Normalize ISO/IEC 29500 Strict OpenXML namespace URIs to ECMA-376 Transitional."""
    if not xml_str or "http://purl.oclc.org/ooxml/" not in xml_str:
        return xml_str
    for strict_ns, trans_ns in STRICT_TO_TRANSITIONAL.items():
        xml_str = xml_str.replace(strict_ns, trans_ns)
    return xml_str


def _block_plain_text(block: Any) -> str:
    """Return plain text for a Paragraph or Table block inside a comment."""
    if isinstance(block, Paragraph):
        return plain_text(block)
    if isinstance(block, Table):
        return "\n".join(
            _block_plain_text(sub)
            for row in block.rows
            for cell in row.cells
            for sub in cell.blocks
        )
    return ""


def comments_signature(
    comments: dict[str, Any] | None,
) -> tuple[tuple[str, str, str, str, tuple[str, ...]], ...]:
    """Return a deterministic signature of ``doc.comments`` for change detection."""
    if not comments:
        return ()
    entries: list[tuple[str, str, str, str, tuple[str, ...]]] = []
    for cid, cm in sorted(comments.items(), key=lambda kv: str(kv[0])):
        if isinstance(cm, dict):
            author = str(cm.get("author", "") or "")
            initials = str(cm.get("initials", "") or "")
            date = str(cm.get("date", "") or "")
            blocks = cm.get("blocks")
            texts = (
                tuple(_block_plain_text(b) for b in blocks)
                if blocks is not None
                else (str(cm.get("text", "") or ""),)
            )
        else:
            author = str(getattr(cm, "author", "") or "")
            initials = str(getattr(cm, "initials", "") or "")
            date = str(getattr(cm, "date", "") or "")
            blocks = getattr(cm, "blocks", None) or []
            texts = tuple(_block_plain_text(b) for b in blocks)
        entries.append((str(cid), author, initials, date, texts))
    return tuple(entries)


_W_PREFIX = f"{{{NS_W}}}"
_W_VAL = f"{{{NS_W}}}val"
_W_W = f"{{{NS_W}}}w"
_W_TYPE = f"{{{NS_W}}}type"
_W_ID = f"{{{NS_W}}}id"
_W_SZ = f"{{{NS_W}}}sz"
_W_COLOR = f"{{{NS_W}}}color"
_W_FILL = f"{{{NS_W}}}fill"
_W_HRULE = f"{{{NS_W}}}hRule"
_W_AUTHOR = f"{{{NS_W}}}author"
_W_DATE = f"{{{NS_W}}}date"
_W_NAME = f"{{{NS_W}}}name"
_W_POS = f"{{{NS_W}}}pos"
_W_LEADER = f"{{{NS_W}}}leader"
_W_FLD_CHAR_TYPE = f"{{{NS_W}}}fldCharType"
_W_FONT = f"{{{NS_W}}}font"
_W_CHAR = f"{{{NS_W}}}char"
_W_EAST_ASIA = f"{{{NS_W}}}eastAsia"
_W_INSTR = f"{{{NS_W}}}instr"
_W_STYLE_ID = f"{{{NS_W}}}styleId"
_W_ILVL = f"{{{NS_W}}}ilvl"
_W_NUM_ID = f"{{{NS_W}}}numId"
_W_ABSTRACT_NUM_ID = f"{{{NS_W}}}abstractNumId"
_W_NUM_PIC_BULLET_ID = f"{{{NS_W}}}numPicBulletId"
_W_PARA_ID = f"{{{NS_W}}}paraId"
_W_PARA_ID_PARENT = f"{{{NS_W}}}paraIdParent"
_W_ANCHOR = f"{{{NS_W}}}anchor"
_W_DEFAULT = f"{{{NS_W}}}default"

_LOCAL_TAG_CACHE: dict[str, str] = {}
_NS_CACHE: dict[str, str] = {}
_TAG_NS_LOCAL_CACHE: dict[str, tuple[str, str]] = {}
_W_TAG_LOCAL_CACHE: dict[str, str] = {}
_W_ATTR_KEYS: dict[str, str] = {
    "val": _W_VAL,
    "w": _W_W,
    "type": _W_TYPE,
    "id": _W_ID,
    "sz": _W_SZ,
    "color": _W_COLOR,
    "fill": _W_FILL,
    "hRule": _W_HRULE,
    "author": _W_AUTHOR,
    "date": _W_DATE,
    "name": _W_NAME,
    "pos": _W_POS,
    "leader": _W_LEADER,
    "fldCharType": _W_FLD_CHAR_TYPE,
    "font": _W_FONT,
    "char": _W_CHAR,
    "eastAsia": _W_EAST_ASIA,
    "instr": _W_INSTR,
    "styleId": _W_STYLE_ID,
    "ilvl": _W_ILVL,
    "numId": _W_NUM_ID,
    "abstractNumId": _W_ABSTRACT_NUM_ID,
    "numPicBulletId": _W_NUM_PIC_BULLET_ID,
    "paraId": _W_PARA_ID,
    "paraIdParent": _W_PARA_ID_PARENT,
    "anchor": _W_ANCHOR,
    "default": _W_DEFAULT,
}
_EMPTY_ATTRS: dict[str, str] = {}

_HEX_RGB = re.compile(r"[0-9A-F]{6}")
_U_COLOR_ATTRS = ("color", "themeColor", "themeTint", "themeShade")
_JC_MAP: dict[str, str] = {
    "start": "left",
    "end": "right",
    "left": "left",
    "right": "right",
    "center": "center",
    "both": "both",
    "justify": "both",
    "distribute": "distribute",
}
_UNIT_TO_PT: dict[str, float] = {
    "pt": 1.0,
    "in": 72.0,
    "cm": 28.3465,
    "mm": 2.83465,
    "pi": 12.0,
}
_BOOL_FALSE_FAST = frozenset({"0", "false", "off", "no", "False", "FALSE", "OFF", "NO"})
_BOOL_TRUE_FAST = frozenset({"1", "true", "on", "yes", "True", "TRUE", "ON", "YES"})
_BOOL_FALSE_LOWER = frozenset({"0", "false", "off", "no"})
_VML_SHAPE_TAGS = frozenset(
    {
        "shape",
        "rect",
        "roundrect",
        "oval",
        "line",
        "polyline",
        "group",
        "image",
        "arc",
        "curve",
    }
)
_BLOCK_CONTAINER_TAGS = frozenset(
    {"sdtContent", "customXml", "ins", "del", "smartTag", "moveTo", "moveFrom"}
)
_INLINE_REV_TAGS = frozenset({"ins", "del", "moveTo", "moveFrom"})
_MOVE_RANGE_TAGS = frozenset(
    {"moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd"}
)
_INLINE_CONTAINER_TAGS = frozenset({"sdtContent", "customXml", "smartTag", "dir", "bdo"})
_ALT_CONTENT_TAGS = frozenset({"AlternateContent", "Choice", "Fallback"})
_SDT_CTRL_TYPES = (
    "text",
    "date",
    "dropDownList",
    "comboBox",
    "checkbox",
    "picture",
    "repeatingSection",
    "repeatingSectionItem",
)

# Children of w:rPr whose value is an object of its own, which runs must not share, or that
# the caller gets back as an element.
_NOT_PLAIN_R_PR = frozenset(
    {"shd", "bdr", "eastAsianLayout", "fitText", "rPrChange", *W14_ORDER}
    | {"ins", "del", "moveTo", "moveFrom"}
)

# Children of w:rPr, w:pPr and w:tblPr without a model, kept as XML (#998, #1000).
_KEPT_R_PR_TAGS = frozenset(
    {"outline", "shadow", "emboss", "imprint", "em", "effect"}
    | {"specVanish", "snapToGrid", "cs", "oMath"}
)
_KEPT_P_PR_TAGS = frozenset(
    {"suppressLineNumbers", "suppressAutoHyphens", "mirrorIndents", "suppressOverlap"}
    | {"textDirection", "textAlignment", "textboxTightWrap", "divId"}
)
_KEPT_TBL_PR_TAGS = frozenset({"tblCaption", "tblDescription"})

# Children of w:sectPr without a model, kept as XML (#982).
_KEPT_SECT_TAGS = frozenset({"footnotePr", "endnotePr", "paperSrc", "noEndnote", "bidi"})

# Notes that are the lines Word draws above the notes. Kept as XML by number (#984).
_NOTE_SPECIALS = frozenset({"separator", "continuationSeparator", "continuationNotice"})

#: The fields of RunProperties for the faces, and the w:rFonts attributes behind them.
THEME_FONT_SLOTS = (
    ("font", ("ascii", "hAnsi", "asciiTheme", "hAnsiTheme")),
    ("font_ea", ("eastAsia", "eastAsiaTheme")),
    ("font_cs", ("cs", "cstheme")),
)
_THEME_FONT_ATTRS = ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme")

_OBJ_NEW = object.__new__
_OBJ_SETATTR = object.__setattr__
_DEFAULT_R_PR_DICT: dict[str, Any] = RunProperties().__dict__.copy()


def _new_r_pr() -> RunProperties:
    """Fast RunProperties() construction bypassing per-field __setattr__ overhead."""
    obj = _OBJ_NEW(RunProperties)
    _OBJ_SETATTR(obj, "__dict__", _DEFAULT_R_PR_DICT.copy())
    return obj


def _split_tag_str(tag: str) -> tuple[str, str]:
    """Return (namespace_uri, local_name) for a Clark or prefixed tag string, cached."""
    res = _TAG_NS_LOCAL_CACHE.get(tag)
    if res is not None:
        return res
    if tag.startswith("{"):
        ns_part, local = tag.split("}", 1)
        ns = ns_part[1:]
    elif ":" in tag:
        ns = ""
        local = tag.split(":", 1)[1]
    else:
        ns = ""
        local = tag
    res = (ns, local)
    _TAG_NS_LOCAL_CACHE[tag] = res
    _LOCAL_TAG_CACHE[tag] = local
    _NS_CACHE[tag] = ns
    _W_TAG_LOCAL_CACHE[tag] = local if (not ns or ns in W_NAMESPACES) else ""
    return res


def _local_tag_str(tag: Any) -> str:
    """Extract local tag name from an element tag string, cached."""
    local = _LOCAL_TAG_CACHE.get(tag)
    if local is not None:
        return local
    if not isinstance(tag, str):
        return ""
    return _split_tag_str(tag)[1]


def _w_local_tag(tag: Any) -> str:
    """Return local tag name if ``tag`` is in W_NAMESPACES or unnamespaced, else ''."""
    local = _W_TAG_LOCAL_CACHE.get(tag)
    if local is not None:
        return local
    if not isinstance(tag, str):
        return ""
    _split_tag_str(tag)
    return _W_TAG_LOCAL_CACHE[tag]


def _local_tag(elem: ET.Element | str) -> str:
    """Extract tag name stripped of namespace or Clark notation."""
    tag = elem if isinstance(elem, str) else elem.tag
    local = _LOCAL_TAG_CACHE.get(tag)
    if local is not None:
        return local
    if not isinstance(tag, str):
        return ""
    return _split_tag_str(tag)[1]


def _elem_ns(elem: ET.Element | str) -> str:
    """Extract namespace URI stripped of Clark notation brackets."""
    tag = elem if isinstance(elem, str) else elem.tag
    ns = _NS_CACHE.get(tag)
    if ns is not None:
        return ns
    if not isinstance(tag, str):
        return ""
    return _split_tag_str(tag)[0]


def _find_elem(
    parent: ET.Element | None, tag: str, ns_set: set[str] | None = None
) -> ET.Element | None:
    """Find direct child element by local tag name and optional namespace set."""
    if parent is None:
        return None
    if ns_set is W_NAMESPACES:
        w_cache = _W_TAG_LOCAL_CACHE
        for child in parent:
            ctag = child.tag
            local = w_cache.get(ctag)
            if local is None:
                local = _w_local_tag(ctag)
            if local == tag:
                return child
        return None
    if ns_set is None:
        l_cache = _LOCAL_TAG_CACHE
        for child in parent:
            ctag = child.tag
            local = l_cache.get(ctag)
            if local is None:
                local = _local_tag_str(ctag)
            if local == tag:
                return child
        return None
    t_cache = _TAG_NS_LOCAL_CACHE
    for child in parent:
        ctag = child.tag
        pair = t_cache.get(ctag)
        if pair is None:
            if not isinstance(ctag, str):
                continue
            pair = _split_tag_str(ctag)
        if pair[1] == tag and (not pair[0] or pair[0] in ns_set):
            return child
    return None


def _findall_elems(
    parent: ET.Element | None, tag: str, ns_set: set[str] | None = None
) -> list[ET.Element]:
    """Find all direct child elements by local tag name and optional namespace set."""
    if parent is None:
        return []
    res: list[ET.Element] = []
    if ns_set is W_NAMESPACES:
        w_cache = _W_TAG_LOCAL_CACHE
        for child in parent:
            ctag = child.tag
            local = w_cache.get(ctag)
            if local is None:
                local = _w_local_tag(ctag)
            if local == tag:
                res.append(child)
        return res
    if ns_set is None:
        l_cache = _LOCAL_TAG_CACHE
        for child in parent:
            ctag = child.tag
            local = l_cache.get(ctag)
            if local is None:
                local = _local_tag_str(ctag)
            if local == tag:
                res.append(child)
        return res
    t_cache = _TAG_NS_LOCAL_CACHE
    for child in parent:
        ctag = child.tag
        pair = t_cache.get(ctag)
        if pair is None:
            if not isinstance(ctag, str):
                continue
            pair = _split_tag_str(ctag)
        if pair[1] == tag and (not pair[0] or pair[0] in ns_set):
            res.append(child)
    return res


def _find_desc(
    parent: ET.Element | None, tag: str, ns_set: set[str] | None = None
) -> ET.Element | None:
    """Find first descendant element by local tag name and optional namespace set."""
    if parent is None:
        return None
    if ns_set is W_NAMESPACES:
        w_cache = _W_TAG_LOCAL_CACHE
        for child in parent.iter():
            if child is parent:
                continue
            ctag = child.tag
            local = w_cache.get(ctag)
            if local is None:
                local = _w_local_tag(ctag)
            if local == tag:
                return child
        return None
    if ns_set is None:
        l_cache = _LOCAL_TAG_CACHE
        for child in parent.iter():
            if child is parent:
                continue
            ctag = child.tag
            local = l_cache.get(ctag)
            if local is None:
                local = _local_tag_str(ctag)
            if local == tag:
                return child
        return None
    t_cache = _TAG_NS_LOCAL_CACHE
    for child in parent.iter():
        if child is parent:
            continue
        ctag = child.tag
        pair = t_cache.get(ctag)
        if pair is None:
            if not isinstance(ctag, str):
                continue
            pair = _split_tag_str(ctag)
        if pair[1] == tag and (not pair[0] or pair[0] in ns_set):
            return child
    return None


def _get_attr(elem: ET.Element, name: str, default: str | None = None) -> str | None:
    """Get attribute value matching local name regardless of namespace."""
    val = elem.get(name)
    if val is not None:
        return val
    w_key = _W_ATTR_KEYS.get(name)
    if w_key is None:
        w_key = f"{_W_PREFIX}{name}"
        _W_ATTR_KEYS[name] = w_key
    val = elem.get(w_key)
    if val is not None:
        return val
    items = elem.items()
    if not items:
        return default
    l_cache = _LOCAL_TAG_CACHE
    for k, v in items:
        local = l_cache.get(k)
        if local is None:
            local = _split_tag_str(k)[1]
        if local == name:
            return v
    return default


def _custom_format(num_fmt: ET.Element | None) -> str | None:
    """``w:format`` of a ``w:numFmt`` with the value ``custom``."""
    if num_fmt is None or _get_w_attr(num_fmt, "val", _W_VAL) != "custom":
        return None
    return _get_w_attr(num_fmt, "format", f"{{{NS_W}}}format")


def _alternate_num_fmt(alternate: ET.Element) -> ET.Element | None:
    """The ``w:numFmt`` to use of an ``mc:AlternateContent`` in a list level (#1201).

    Word 2010 writes formats of its own, such as 0001, in ``mc:Choice`` and the nearest old
    format in ``mc:Fallback``, which is used for the ones not known here.
    """
    from atboffice.modules.writer.layout.pagination import zero_padded_width

    fallback = None
    for branch in alternate:
        local = _local_tag(branch)
        num_fmt = next((el for el in branch if _w_local_tag(el.tag) == "numFmt"), None)
        if num_fmt is None:
            continue
        if local == "Choice" and zero_padded_width(_custom_format(num_fmt)):
            return num_fmt
        if local == "Fallback":
            fallback = num_fmt
    return fallback


def _get_w_attr(elem: ET.Element, name: str, w_key: str, default: str | None = None) -> str | None:
    """Fast lookup for a WordprocessingML attribute with namespace-agnostic fallback."""
    val = elem.get(w_key)
    if val is not None:
        return val
    items = elem.items()
    if not items:
        return default
    val = elem.get(name)
    if val is not None:
        return val
    l_cache = _LOCAL_TAG_CACHE
    for k, v in items:
        local = l_cache.get(k)
        if local is None:
            local = _split_tag_str(k)[1]
        if local == name:
            return v
    return default


def _parse_wrap_polygon(wrap_el: ET.Element) -> list[tuple[float, float]] | None:
    """``wp:wrapPolygon`` points as fractions of the extent (21600 = full size)."""
    points: list[tuple[float, float]] = []
    for el in wrap_el.iter():
        if _local_tag_str(el.tag) in ("start", "lineTo"):
            try:
                points.append((float(el.get("x", 0)) / 21600.0, float(el.get("y", 0)) / 21600.0))
            except ValueError:
                return None
    return points if len(points) >= 3 else None


def _pct_attr(value: str | None) -> float:
    """A DrawingML percentage in thousandths (``70000`` = 70 %) as a fraction."""
    try:
        return max(-1.0, min(1.0, float(value or 0) / 100000.0))
    except ValueError:
        return 0.0


def _outer_shadow(
    container: ET.Element, theme: dict[str, str] | None = None
) -> dict[str, Any] | None:
    """The ``a:outerShdw`` drop shadow of a drawing, in points / degrees / alpha."""
    from atboffice.drawing.dml import first_color

    for el in container.iter():
        if _local_tag_str(el.tag) != "outerShdw":
            continue
        attrs = _local_attrs(el)
        res = first_color(el, theme or {})
        color, alpha = res if res is not None else ("#000000", 1.0)
        try:
            return {
                "blur": float(attrs.get("blurRad", 0) or 0) / 12700.0,
                "dist": float(attrs.get("dist", 0) or 0) / 12700.0,
                "angle": float(attrs.get("dir", 0) or 0) / 60000.0,
                "color": color,
                "alpha": alpha,
            }
        except ValueError:
            return None
    return None


def _glow(container: ET.Element, theme: dict[str, str]) -> dict[str, Any] | None:
    """The ``a:glow`` of a picture as radius (points), colour and alpha."""
    from atboffice.drawing.shape_style import parse_effect_lst

    sp_pr = next((el for el in container.iter() if _local_tag_str(el.tag) == "spPr"), None)
    effects = parse_effect_lst(sp_pr, theme)
    return effects.glow if effects is not None else None


def _picture_border(container: ET.Element, theme: dict[str, str]) -> Any:
    """The visible outline of a picture (``pic:spPr/a:ln``), or None (#872)."""
    from atboffice.drawing.shape_style import resolve_shape_line

    sp_pr = next((el for el in container.iter() if _local_tag_str(el.tag) == "spPr"), None)
    if sp_pr is None or not any(_local_tag_str(el.tag) == "ln" for el in sp_pr):
        return None
    line = resolve_shape_line(sp_pr, None, theme)
    return line if line is not None and line.visible else None


def _local_attrs(elem: ET.Element) -> dict[str, str]:
    """Map local attribute names to values in a single pass over ``elem.items()``."""
    items = elem.items()
    if not items:
        return _EMPTY_ATTRS
    res: dict[str, str] = {}
    l_cache = _LOCAL_TAG_CACHE
    for k, v in items:
        local = l_cache.get(k)
        if local is None:
            local = _split_tag_str(k)[1]
        if local not in res or k == local:
            res[local] = v
    return res


def _bool_val(elem: ET.Element | None, default: bool = False) -> bool:
    """Extract boolean value from OOXML element (w:val='1|true|on' or presence)."""
    if elem is None:
        return default
    items = elem.items()
    if not items:
        return True
    if len(items) == 1 and items[0][0] == _W_VAL:
        val: str | None = items[0][1]
    else:
        val = _get_w_attr(elem, "val", _W_VAL)
        if val is None:
            return True
    if val in _BOOL_FALSE_FAST:
        return False
    if val in _BOOL_TRUE_FAST:
        return True
    return val.strip().lower() not in _BOOL_FALSE_LOWER


def _twips_to_pt(val: str | int | float | None, default: float = 0.0) -> float:
    """Convert twips/dxa (1/20 of a pt) or explicit unit strings to points."""
    if val is None or val == "":
        return default
    try:
        return float(val) / 20.0
    except (ValueError, TypeError):
        pass  # Not bare twips: try the unit suffixes below.
    s = str(val).strip()
    if len(s) > 2:
        factor = _UNIT_TO_PT.get(s[-2:])
        if factor is not None:
            try:
                return float(s[:-2]) * factor
            except ValueError:
                return default
    return default


_TBL_BORDER_SIDES = ("top", "left", "bottom", "right", "insideH", "insideV")
_CELL_BORDER_SIDES = (
    "top",
    "left",
    "bottom",
    "right",
    "insideH",
    "insideV",
    "tl2br",
    "tr2bl",
)
_PARA_BORDER_SIDES = ("top", "left", "bottom", "right", "between", "bar")


def _parse_style_tbl_pr(elem: ET.Element, theme: dict[str, str]) -> dict[str, Any]:
    """Parse table-style ``w:tblPr`` into a dictionary for Style.tbl_pr or Style.cond."""
    out: dict[str, Any] = {}
    w_cache = _W_TAG_LOCAL_CACHE
    for child in elem:
        ctag = child.tag
        local = w_cache.get(ctag)
        if local is None:
            local = _w_local_tag(ctag)
        if local == "tblBorders" and "borders" not in out:
            out["borders"] = _parse_border_set(child, _TBL_BORDER_SIDES)
        elif local == "tblInd" and "ind" not in out:
            st_ind = _parse_tbl_ind_elem(child)
            if st_ind is not None:
                out["ind"] = st_ind
        elif local == "tblCellMar" and "cell_mar" not in out:
            st_mar = _parse_cell_mar(child)
            if st_mar:
                out["cell_mar"] = st_mar
        elif local == "jc" and "jc" not in out:
            st_jc = _get_w_attr(child, "val", _W_VAL)
            if st_jc:
                out["jc"] = st_jc
        elif local == "shd" and "shd" not in out:
            out["shd"] = _parse_shd(child, theme)
        elif local == "tblStyleRowBandSize" and "row_band" not in out:
            try:
                out["row_band"] = max(1, int(_get_w_attr(child, "val", _W_VAL, "1") or "1"))
            except ValueError:
                logger.debug("Ignoring malformed table style row band size", exc_info=True)
        elif local == "tblStyleColBandSize" and "col_band" not in out:
            try:
                out["col_band"] = max(1, int(_get_w_attr(child, "val", _W_VAL, "1") or "1"))
            except ValueError:
                logger.debug("Ignoring malformed table style column band size", exc_info=True)
    return out


def _parse_style_tc_pr(elem: ET.Element, theme: dict[str, str]) -> dict[str, Any]:
    """Parse table-style ``w:tcPr`` into a dictionary for Style.tc_pr or Style.cond."""
    out: dict[str, Any] = {}
    w_cache = _W_TAG_LOCAL_CACHE
    for child in elem:
        ctag = child.tag
        local = w_cache.get(ctag)
        if local is None:
            local = _w_local_tag(ctag)
        if local == "tcBorders" and "borders" not in out:
            out["borders"] = _parse_border_set(child, _CELL_BORDER_SIDES)
        elif local == "shd" and "shd" not in out:
            out["shd"] = _parse_shd(child, theme)
        elif local == "vAlign" and "v_align" not in out:
            va = _get_w_attr(child, "val", _W_VAL)
            if va:
                out["v_align"] = "center" if va == "both" else va
        elif local == "tcMar" and "tc_mar" not in out:
            mar = _parse_cell_mar(child)
            if mar:
                out["tc_mar"] = mar
    return out


# WordprocessingML theme colour names -> DrawingML theme slots
_W_THEME_SLOTS = {
    "background1": "lt1",
    "text1": "dk1",
    "background2": "lt2",
    "text2": "dk2",
    "light1": "lt1",
    "dark1": "dk1",
    "light2": "lt2",
    "dark2": "dk2",
    "followedHyperlink": "folHlink",
    "hyperlink": "hlink",
}
_SHD_THEME_ATTRS = (
    "themeFill",
    "themeFillTint",
    "themeFillShade",
    "themeColor",
    "themeTint",
    "themeShade",
)


def _parse_shd(elem: ET.Element, theme: dict[str, str]) -> ShadingProperties:
    """Parse ``w:shd`` (paragraph or run); a themeFill resolves through the theme."""
    attrs = _local_attrs(elem)
    fill = attrs.get("fill") or "auto"
    theme_attrs = {k: attrs[k] for k in _SHD_THEME_ATTRS if attrs.get(k)}
    theme_fill = theme_attrs.get("themeFill")
    if theme_fill:
        base = theme.get(_W_THEME_SLOTS.get(theme_fill, theme_fill))
        if base:
            fill = _apply_theme_tint(
                base, theme_attrs.get("themeFillTint"), theme_attrs.get("themeFillShade")
            )
    color = attrs.get("color") or "auto"
    return ShadingProperties(
        val=attrs.get("val") or "clear",
        color=color if color.lower() == "auto" else f"#{color.lstrip('#').upper()}",
        fill=fill if fill.lower() == "auto" else f"#{fill.lstrip('#').upper()}",
        theme_attrs=theme_attrs,
        explicit=True,
    )


def _apply_theme_tint(base: str, tint: str | None, shade: str | None) -> str:
    """Apply w:themeFillTint / w:themeFillShade (hex 00-FF) to ``#RRGGBB``."""
    rgb = [int(base.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    try:
        if tint:
            t = int(tint, 16) / 255.0
            rgb = [round(c * t + 255 * (1 - t)) for c in rgb]
        if shade:
            s = int(shade, 16) / 255.0
            rgb = [round(c * s) for c in rgb]
    except ValueError:
        logger.debug("Ignoring malformed theme colour tint", exc_info=True)
    return "".join(f"{c:02X}" for c in rgb)


def _parse_border_set(bds_elem: ET.Element, sides: tuple[str, ...]) -> dict[str, BorderProperties]:
    """Parse a w:tblBorders / w:tcBorders element into side -> BorderProperties.

    ``w:start`` / ``w:end`` (bidi-neutral names) are accepted as ``left`` / ``right``.
    """
    found: dict[str, ET.Element] = {}
    w_cache = _W_TAG_LOCAL_CACHE
    for child in bds_elem:
        ctag = child.tag
        local = w_cache.get(ctag)
        if local is None:
            local = _w_local_tag(ctag)
        if local and local not in found:
            found[local] = child
    if not found:
        return {}
    out: dict[str, BorderProperties] = {}
    for b_tag in sides:
        b_elem = found.get(b_tag)
        if b_elem is None:
            if b_tag == "left":
                b_elem = found.get("start")
            elif b_tag == "right":
                b_elem = found.get("end")
        if b_elem is not None:
            attrs = _local_attrs(b_elem)
            try:
                space = float(attrs.get("space") or 0.0)
            except ValueError:
                space = 0.0
            out[b_tag] = BorderProperties(
                val=attrs.get("val") or "none",
                sz=_eighths_to_pt(attrs.get("sz", "4")),
                color=attrs.get("color") or "auto",
                space=space,
                shadow=attrs.get("shadow") in _BOOL_TRUE_FAST,
                frame=attrs.get("frame") in _BOOL_TRUE_FAST,
            )
    return out


def _parse_cell_mar(mar_elem: ET.Element) -> dict[str, float]:
    """Parse w:tblCellMar or w:tcMar into a side->pt dict (supporting start/end aliases)."""
    found: dict[str, ET.Element] = {}
    w_cache = _W_TAG_LOCAL_CACHE
    for child in mar_elem:
        ctag = child.tag
        local = w_cache.get(ctag)
        if local is None:
            local = _w_local_tag(ctag)
        if local and local not in found:
            found[local] = child
    if not found:
        return {}
    margins: dict[str, float] = {}
    top = found.get("top")
    if top is not None:
        margins["t"] = _twips_to_pt(_get_w_attr(top, "w", _W_W, "0"))
    bottom = found.get("bottom")
    if bottom is not None:
        margins["b"] = _twips_to_pt(_get_w_attr(bottom, "w", _W_W, "0"))
    left = found.get("left")
    if left is None:
        left = found.get("start")
    if left is not None:
        margins["l"] = _twips_to_pt(_get_w_attr(left, "w", _W_W, "0"))
    right = found.get("right")
    if right is None:
        right = found.get("end")
    if right is not None:
        margins["r"] = _twips_to_pt(_get_w_attr(right, "w", _W_W, "0"))
    return margins


def _own_xml(elem: ET.Element) -> str:
    """``elem`` as XML that declares only the namespaces it uses."""
    alone = copy.deepcopy(elem)
    alone.tail = None
    ET.cleanup_namespaces(alone)
    text = str(ET.tostring(alone, encoding="unicode"))
    return normalize_strict_namespaces(text) or text


def _eq_item(state: dict[str, Any]) -> EqItem | None:
    """The one-character item for a finished EQ field Quire can draw, else None."""
    begin: FieldBeginItem = state["item"]
    if begin.field_type != "EQ" or begin.locked or begin.dirty or begin.ff_data:
        return None
    parts = [(text, r_pr) for text, r_pr in state["item"].instr_parts or [] if text]
    return EqItem(parts, begin.r_pr) if parse_eq(begin.instr) is not None else None


def parse_doc_grid(attrs: dict[str, str]) -> DocGridProperties:
    """The document grid of ``w:docGrid`` attributes given by local name."""
    try:
        char_space = int(attrs.get("charSpace") or 0)
    except ValueError:
        logger.debug("Ignoring malformed docGrid charSpace", exc_info=True)
        char_space = 0
    return DocGridProperties(
        # No w:type means the "default" grid: no line snapping (ECMA-376 17.6.5).
        type=attrs.get("type") or "default",
        line_pitch=_twips_to_pt(attrs.get("linePitch"), 15.6),
        char_space=char_space,
        src=dict(attrs),
    )


def _row_revision(elem: ET.Element) -> RevisionStamp:
    """The stamp of a table row's ``w:ins`` or ``w:del`` (#1174)."""
    attrs = _local_attrs(elem)
    try:
        number = int(attrs.get("id") or 0)
    except ValueError:
        logger.debug("Ignoring malformed table row revision id", exc_info=True)
        number = 0
    return RevisionStamp(
        id=number, author=attrs.get("author") or "Author", date=attrs.get("date") or ""
    )


def _parse_tbl_width(raw_w: str | None, w_type: str) -> float:
    """Parse OOXML w:tblW / w:tcW value respecting type ('pct' vs 'dxa'/'auto').

    For ``type="pct"``, OOXML stores width in fiftieths of a percent (5000 = 100%),
    or occasionally as a trailing-percent string like ``"100%"`` (normalized to 5000.0).
    For ``dxa`` (and other lengths), values are twips converted to points.
    """
    if not raw_w:
        return 0.0
    if w_type == "pct":
        s = str(raw_w).strip()
        if s.endswith("%"):
            try:
                return float(s[:-1]) * 50.0
            except ValueError:
                return 0.0
        try:
            return float(s)
        except ValueError:
            return 0.0
    return _twips_to_pt(raw_w)


def _parse_tbl_ind_elem(ind_elem: ET.Element) -> float | None:
    """Parse a single w:tblInd element into points, or None if not dxa."""
    attrs = _local_attrs(ind_elem)
    if (attrs.get("type", "dxa") or "dxa") not in ("dxa", ""):
        return None
    return _twips_to_pt(attrs.get("w", "0"))


def _parse_tbl_ind(tbl_pr_elem: ET.Element) -> float | None:
    """Return w:tblInd in points, or None when absent / not an absolute (dxa) width."""
    ind_elem = _find_elem(tbl_pr_elem, "tblInd", W_NAMESPACES)
    if ind_elem is None:
        return None
    return _parse_tbl_ind_elem(ind_elem)


def _chars_to_pt(val: str | None) -> float:
    """w:ind *Chars values: hundredths of a 10.5pt character."""
    try:
        return float(val or 0) / 100.0 * 10.5
    except ValueError:
        return 0.0


def _hp_to_pt(val: str | int | float | None, default: float = 12.0) -> float:
    """Convert half-points (1/2 pt) to points."""
    if val is None or val == "":
        return default
    try:
        return float(val) / 2.0
    except (ValueError, TypeError):
        return default


def _eighths_to_pt(val: str | int | float | None, default: float = 0.5) -> float:
    """Convert eighth-points (1/8 pt) to points."""
    if val is None or val == "":
        return default
    try:
        return float(val) / 8.0
    except (ValueError, TypeError):
        return default


def _emu_to_pt(val: str | int | float | None, default: float = 0.0) -> float:
    """Convert EMUs (English Metric Units, 1 pt = 12700 EMUs) to points."""
    if val is None or val == "":
        return default
    try:
        return float(val) / 12700.0
    except (ValueError, TypeError):
        return default


# Paragraph Asian typography elements -> ParagraphProperties field (#585).
ASIAN_TYPOGRAPHY_TAGS: dict[str, str] = {
    "kinsoku": "kinsoku",
    "wordWrap": "word_wrap",
    "overflowPunct": "overflow_punct",
    "topLinePunct": "top_line_punct",
    "autoSpaceDE": "auto_space_de",
    "autoSpaceDN": "auto_space_dn",
}

# settings.xml elements whose w:val is an ST_OnOff toggle.
_ON_OFF_SETTINGS = frozenset({"evenAndOddHeaders", "mirrorMargins", "gutterAtTop"})


def _parse_hyper_instr(instr: str) -> dict[str, Any] | None:
    """Parse a complex/simple ``HYPERLINK`` field instruction into an ``r_pr.link`` dict."""
    import re

    link: dict[str, Any] = {}
    m = re.search(r'HYPERLINK\s+(?:"([^"]*)"|(\S+))?', instr, re.IGNORECASE)
    if m:
        raw_target = m.group(1) if m.group(1) is not None else (m.group(2) or "")
        if raw_target and not raw_target.startswith("\\"):
            link["url"] = raw_target
    m_l = re.search(r'\\l\s+(?:"([^"]*)"|(\S+))', instr)
    if m_l:
        anchor = m_l.group(1) if m_l.group(1) is not None else (m_l.group(2) or "")
        if anchor:
            link["anchor"] = anchor
    m_o = re.search(r'\\o\s+"([^"]*)"', instr)
    if m_o:
        link["tip"] = m_o.group(1)
    if not link.get("url") and not link.get("anchor"):
        return None
    link["from_field"] = True
    return link


def _field_type_from_instr(instr: str) -> str:
    """Extract uppercase primary field keyword from an instruction string."""
    s = (instr or "").strip()
    if not s:
        return ""
    if s.startswith("="):
        return "="
    return s.split(None, 1)[0].upper()


def _parse_ff_data(ffd_elem: ET.Element) -> dict[str, Any]:
    """Parse ``<w:ffData>`` form-field metadata (checkbox, textInput, ddList)."""
    ff: dict[str, Any] = {}
    w_cache = _W_TAG_LOCAL_CACHE
    for child in ffd_elem:
        ctag = child.tag
        local = w_cache.get(ctag)
        if local is None:
            local = _w_local_tag(ctag)
        if local == "name":
            ff["name"] = _get_w_attr(child, "val", _W_VAL, "") or ""
        elif local == "helpText":
            ff["help"] = _get_w_attr(child, "val", _W_VAL, "") or ""
        elif local == "statusText":
            ff["status"] = _get_w_attr(child, "val", _W_VAL, "") or ""
        elif local == "checkBox":
            ff["type"] = "checkbox"
            default_val = False
            checked_val: bool | None = None
            size_val: float | None = None
            for sub in child:
                slocal = _w_local_tag(sub.tag)
                if slocal == "default":
                    default_val = _bool_val(sub, False)
                elif slocal == "checked":
                    checked_val = _bool_val(sub, True)
                elif slocal == "size":
                    size_val = _hp_to_pt(_get_w_attr(sub, "val", _W_VAL, "20"), 10.0)
            ff["default"] = default_val
            ff["checked"] = default_val if checked_val is None else checked_val
            if size_val is not None:
                ff["size"] = size_val
        elif local == "textInput":
            ff["type"] = "text"
            ff["default"] = ""
            ff["max_length"] = 0
            ff["format"] = ""
            ff["text_type"] = "regular"
            for sub in child:
                slocal = _w_local_tag(sub.tag)
                if slocal == "default":
                    ff["default"] = _get_w_attr(sub, "val", _W_VAL, "") or ""
                elif slocal == "maxLength":
                    try:
                        ff["max_length"] = int(_get_w_attr(sub, "val", _W_VAL, "0") or "0")
                    except ValueError:
                        logger.debug("Ignoring malformed form field maximum length", exc_info=True)
                elif slocal == "format":
                    ff["format"] = _get_w_attr(sub, "val", _W_VAL, "") or ""
                elif slocal == "type":
                    ff["text_type"] = _get_w_attr(sub, "val", _W_VAL, "regular") or "regular"
        elif local == "ddList":
            ff["type"] = "dropdown"
            entries: list[str] = []
            result_idx = 0
            for sub in child:
                slocal = _w_local_tag(sub.tag)
                if slocal == "listEntry":
                    entries.append(_get_w_attr(sub, "val", _W_VAL, "") or "")
                elif slocal == "result":
                    try:
                        result_idx = int(_get_w_attr(sub, "val", _W_VAL, "0") or "0")
                    except ValueError:
                        logger.debug("Ignoring malformed drop-down result index", exc_info=True)
            ff["entries"] = entries
            ff["result"] = result_idx
    return ff


class DocxReader:
    """Reads ECMA-376 WordprocessingML (.docx, .docm) into Quire Document."""

    def __init__(self, source_pkg: SourcePackage | str | Path | None = None) -> None:
        if isinstance(source_pkg, (str, Path)):
            self.pkg: SourcePackage | None = SourcePackage.open(str(source_pkg))
        else:
            self.pkg = source_pkg
        self.main_path = "word/document.xml"
        self.doc_format = "docx"
        self.rels: dict[str, Relationship] = {}
        self.cur_rels: dict[str, Relationship] = {}
        self._sdt_controls_map: dict[str, dict[str, Any]] = {}
        self._fstack: list[dict[str, Any]] = []
        # Shapes with mso-fit-shape-to-text or a:spAutoFit, resized to their text once styles exist
        self._fit_text_shapes: list[ShapeItem] = []
        self._fid_seq: int = 0
        # Parsed values by the XML they came from (#960)
        self._lifted_tables: list[ET.Element] = []  # tables found in a paragraph
        self._update_fields: bool | None = None
        self._known_r_pr: dict[tuple[Any, ...], dict[str, Any]] = {}
        self._known_tc_borders: dict[tuple[Any, ...], dict[str, BorderProperties]] = {}
        self._vml_shapetypes: dict[str, ET.Element] = {}  # v:shapetype by id
        self.theme_colors: dict[str, str] = load_theme_colors(None)
        self.theme_fmt: dict[str, list[ET.Element]] = load_theme_fmt(None)
        self.theme_fonts = ThemeFonts()
        self._settings_root: ET.Element | None = None
        self.doc = Document()
        if self.pkg is not None:
            self.doc._source_pkg = self.pkg  # type: ignore[attr-defined]
            self.doc.keep["source_pkg"] = self.pkg

    def _parse_sdt_control(self, sdt_elem: ET.Element) -> dict[str, Any]:
        """Extract content control (SDT) metadata and shell XML for roundtrip preservation."""
        shell = ET.Element(sdt_elem.tag, dict(sdt_elem.attrib))
        sdt_pr = None
        sdt_end_pr = None
        w_cache = _W_TAG_LOCAL_CACHE
        for child in sdt_elem:
            ctag = child.tag
            local = w_cache.get(ctag)
            if local is None:
                local = _w_local_tag(ctag)
            if local == "sdtPr" and sdt_pr is None:
                sdt_pr = child
            elif local == "sdtEndPr" and sdt_end_pr is None:
                sdt_end_pr = child
        alias_val = ""
        tag_val = ""
        id_val = ""
        ctrl_type = "richText"
        data_binding: dict[str, Any] | None = None
        if sdt_pr is not None:
            shell.append(copy.deepcopy(sdt_pr))
            pr_children: dict[str, ET.Element] = {}
            for child in sdt_pr:
                ctag = child.tag
                local = w_cache.get(ctag)
                if local is None:
                    local = _w_local_tag(ctag)
                if local and local not in pr_children:
                    pr_children[local] = child
            alias_elem = pr_children.get("alias")
            if alias_elem is not None:
                alias_val = _get_w_attr(alias_elem, "val", _W_VAL, "") or ""
            tag_elem = pr_children.get("tag")
            if tag_elem is not None:
                tag_val = _get_w_attr(tag_elem, "val", _W_VAL, "") or ""
            id_elem = pr_children.get("id")
            if id_elem is not None:
                id_val = _get_w_attr(id_elem, "val", _W_VAL, "") or ""
            for t in _SDT_CTRL_TYPES:
                if t in pr_children:
                    ctrl_type = t
                    break
            db_elem = pr_children.get("dataBinding")
            if db_elem is not None:
                db_attrs = _local_attrs(db_elem)
                data_binding = {
                    "storeItemID": db_attrs.get("storeItemID", "") or "",
                    "xpath": db_attrs.get("xpath", "") or "",
                    "prefixMappings": db_attrs.get("prefixMappings", "") or "",
                }
        if sdt_end_pr is not None:
            shell.append(copy.deepcopy(sdt_end_pr))
        ET.SubElement(shell, f"{{{NS_W}}}sdtContent")
        shell_xml = normalize_strict_namespaces(ET.tostring(shell, encoding="unicode"))
        key = f"sdt_{id(sdt_elem)}_{id_val or len(self.doc.keep.setdefault('controls', []))}"
        ctrl = {
            "key": key,
            "shell_xml": shell_xml,
            "alias": alias_val,
            "tag": tag_val,
            "id": id_val,
            "type": ctrl_type,
            "binding": data_binding,
        }
        self.doc.keep.setdefault("controls", []).append(ctrl)
        self._sdt_controls_map[key] = ctrl
        return ctrl

    def read(self, source: str | Path | None = None) -> Document:
        """Parse the complete package and return the populated Document."""
        if source is not None:
            self.pkg = SourcePackage.open(str(source))
            self.doc = Document()
            self.doc._source_pkg = self.pkg  # type: ignore[attr-defined]
            self.doc.keep["source_pkg"] = self.pkg

        if self.pkg is None:
            raise ValueError("No source package provided to DocxReader.")

        self._discover_main_part()
        self._use_transitional_view()
        self._load_document_relationships()
        self._load_theme()
        self._parse_styles()
        self._parse_numbering()
        self._parse_settings()
        self._parse_fonts()
        self._parse_body()
        self._parse_headers_footers()
        self._parse_footnotes()
        self._parse_endnotes()
        self._parse_comments()
        self._parse_sources()
        from atboffice.modules.writer.layout.portions import compute_lists

        compute_lists(self.doc)
        self._fit_shapes_to_text()
        self.doc.hide_spelling_errors = True
        self.doc._doc_format = self.doc_format  # type: ignore[attr-defined]
        return self.doc

    def _fit_shapes_to_text(self) -> None:
        """Give each ``mso-fit-shape-to-text`` VML shape the height of its text, as Word
        does when it lays the document out; the stored height is only a starting size. A shape
        with vertical text gets the width of its text instead, in DrawingML too (#1244)."""
        from atboffice.modules.writer.layout.shape_text import (
            fitted_height,
            fitted_width,
            invalidate_shape_text,
        )

        for shape in self._fit_text_shapes:
            try:
                width = fitted_width(shape, self.doc)
                shape.height = fitted_height(shape, self.doc)
                if width != shape.width:
                    shape.raw_data[FITTED_WIDTH_KEY] = (shape.width, width)
                    shape.width = width
                invalidate_shape_text(shape)
            except Exception:
                logger.exception("Could not fit shape %s to its text", shape.name)

    def _discover_main_part(self) -> None:
        """Locate main document part from root _rels/.rels and detect format."""
        root_rels = self.pkg.get_relationships("")
        for r in root_rels:
            if r.type.endswith("/officeDocument"):
                target = r.target.lstrip("/")
                self.main_path = target
                break

        self.doc.keep["main_part"] = self.main_path
        ct = self.pkg.get_content_type(self.main_path)
        if ct == CT_DOTM:
            self.doc_format = "dotm"
        elif ct == CT_DOCM or self.pkg.has_part("word/vbaProject.bin"):
            self.doc_format = "docm"
        elif ct == CT_DOTX:
            self.doc_format = "dotx"
        else:
            self.doc_format = "docx"

    def _use_transitional_view(self) -> None:
        """Read a Strict package through Transitional names; saving restores Strict (#1319).

        Earlier versions saved a Transitional body among Strict parts. The relationships of
        such a file are still Strict, so it is read this way too and mended when saved.
        """
        pkg = self.pkg
        if pkg is None or pkg.strict_original is not None or not pkg.has_part(self.main_path):
            return
        rels = pkg.get_relationships(self.main_path)
        if not any(r.type.startswith(STRICT_PREFIX) for r in rels) and (
            STRICT_PREFIX.encode() not in pkg.read_part(self.main_path)
            or not is_strict_part(pkg, self.main_path)
        ):
            return
        self.pkg = transitional_view(pkg, percentages=True)
        self.doc._source_pkg = self.pkg  # type: ignore[attr-defined]
        self.doc.keep["source_pkg"] = self.pkg

    def _read_story_root(self, part_path: str) -> ET.Element:
        """Parse a story part and remember what its root lists in ``mc:Ignorable`` (#867)."""
        root = _story_root(self.pkg.read_part(part_path))
        self.doc.keep.setdefault("mc_ignorable", {})[part_path] = read_ignorable(root)
        tuck_comment_marks(root)
        return root

    def _load_document_relationships(self) -> None:
        """Load relationship entries for main document part."""
        rels_list = self.pkg.get_relationships(self.main_path)
        self.rels = {r.id: r for r in rels_list}
        self.cur_rels = self.rels

    def _rel_target(self, rel_type_suffix: str) -> str | None:
        """Find relationship target matching type suffix."""
        for r in self.rels.values():
            if r.type.endswith("/" + rel_type_suffix) or r.type.endswith(rel_type_suffix):
                if not r.is_external:
                    return r.resolve_target(self.main_path)
        return None

    def _load_theme(self) -> None:
        """Load theme colors used to resolve DrawingML scheme colors in shapes."""
        theme_path = self._rel_target("theme") or "word/theme/theme1.xml"
        try:
            data = self.pkg.read_part(theme_path) if self.pkg.has_part(theme_path) else None
        except Exception:
            data = None
        self.theme_colors = load_theme_colors(data)
        self.doc.theme_colors = dict(self.theme_colors)
        self.theme_fmt = load_theme_fmt(data)
        ea_lang = bidi_lang = ""
        self._settings_root = None
        settings_path = self._rel_target("settings") or "word/settings.xml"
        try:
            if self.pkg.has_part(settings_path):
                self._settings_root = ET.fromstring(self.pkg.read_part(settings_path))
                lang_el = _find_desc(self._settings_root, "themeFontLang", W_NAMESPACES)
                if lang_el is not None:
                    lang_attrs = _local_attrs(lang_el)
                    ea_lang = lang_attrs.get("eastAsia") or ""
                    bidi_lang = lang_attrs.get("bidi") or ""
        except Exception:
            self._settings_root = None
        self.theme_fonts = parse_theme_fonts(data, ea_lang, bidi_lang)

    def _parse_styles(self) -> None:
        """Parse word/styles.xml into doc.styles and doc.defaults."""
        styles_path = self._rel_target("styles") or "word/styles.xml"
        # Word's own defaults under docDefaults: Times New Roman 10pt, not the editor's 12pt.
        self.doc.defaults["r_pr"] = RunProperties(sz=DOCX_DEFAULT_SZ)
        if not self.pkg.has_part(styles_path):
            self.doc.styles = builtin_styles()
            return

        try:
            root = ET.fromstring(self.pkg.read_part(styles_path))
        except Exception:
            self.doc.styles = builtin_styles()
            return

        styles = builtin_styles()
        w_cache = _W_TAG_LOCAL_CACHE

        # Parse docDefaults
        doc_defaults = _find_elem(root, "docDefaults", W_NAMESPACES)
        if doc_defaults is not None:
            r_pr_def = _find_desc(doc_defaults, "rPr", W_NAMESPACES)
            p_pr_def = _find_desc(doc_defaults, "pPr", W_NAMESPACES)
            if r_pr_def is not None:
                def_r_pr = self._parse_r_pr(r_pr_def)
                if _find_elem(r_pr_def, "sz", W_NAMESPACES) is None:
                    def_r_pr.sz = DOCX_DEFAULT_SZ
                self.doc.defaults["r_pr"] = def_r_pr
            if p_pr_def is not None:
                self.doc.defaults["p_pr"] = self._parse_p_pr(p_pr_def)

        # Parse style elements
        for style_elem in _findall_elems(root, "style", W_NAMESPACES):
            st_attrs = _local_attrs(style_elem)
            s_id = st_attrs.get("styleId")
            s_type = st_attrs.get("type", "paragraph")
            if not s_id:
                continue

            name_elem = None
            based_on_elem = None
            next_elem = None
            def_elem = None
            p_pr_elem = None
            r_pr_elem = None
            st_tbl_pr_elem = None
            st_tc_pr_elem = None
            tbl_style_pr_elems: list[ET.Element] = []
            for child in style_elem:
                ctag = child.tag
                local = w_cache.get(ctag)
                if local is None:
                    local = _w_local_tag(ctag)
                if local == "name" and name_elem is None:
                    name_elem = child
                elif local == "basedOn" and based_on_elem is None:
                    based_on_elem = child
                elif local == "next" and next_elem is None:
                    next_elem = child
                elif local == "default" and def_elem is None:
                    def_elem = child
                elif local == "pPr" and p_pr_elem is None:
                    p_pr_elem = child
                elif local == "rPr" and r_pr_elem is None:
                    r_pr_elem = child
                elif local == "tblPr" and st_tbl_pr_elem is None:
                    st_tbl_pr_elem = child
                elif local == "tcPr" and st_tc_pr_elem is None:
                    st_tc_pr_elem = child
                elif local == "tblStylePr":
                    tbl_style_pr_elems.append(child)

            s_name = _get_w_attr(name_elem, "val", _W_VAL, s_id) if name_elem is not None else s_id
            based_on = (
                _get_w_attr(based_on_elem, "val", _W_VAL) if based_on_elem is not None else None
            )
            next_s = _get_w_attr(next_elem, "val", _W_VAL) if next_elem is not None else None
            is_default = _bool_val(def_elem, False) or st_attrs.get("default") == "1"

            p_pr = self._parse_p_pr(p_pr_elem) if p_pr_elem is not None else None
            r_pr = self._parse_r_pr(r_pr_elem) if r_pr_elem is not None else None

            # Table style tblPr, tcPr, and conditional tblStylePr (resolved along basedOn)
            style_tbl_pr: dict[str, Any] = {}
            style_tc_pr: dict[str, Any] = {}
            style_cond: dict[str, dict[str, Any]] = {}
            if s_type == "table":
                if st_tbl_pr_elem is not None:
                    style_tbl_pr = _parse_style_tbl_pr(st_tbl_pr_elem, self.theme_colors)
                if st_tc_pr_elem is not None:
                    style_tc_pr = _parse_style_tc_pr(st_tc_pr_elem, self.theme_colors)
                for cond_elem in tbl_style_pr_elems:
                    cond_type = _local_attrs(cond_elem).get("type")
                    if not cond_type:
                        continue
                    cond_entry: dict[str, Any] = {}
                    for c_child in cond_elem:
                        ctag = c_child.tag
                        clocal = w_cache.get(ctag)
                        if clocal is None:
                            clocal = _w_local_tag(ctag)
                        if clocal == "pPr" and "p_pr" not in cond_entry:
                            cond_entry["p_pr"] = self._parse_p_pr(c_child)
                        elif clocal == "rPr" and "r_pr" not in cond_entry:
                            cond_entry["r_pr"] = self._parse_r_pr(c_child)
                        elif clocal == "tcPr" and "tc_pr" not in cond_entry:
                            cond_entry["tc_pr"] = _parse_style_tc_pr(c_child, self.theme_colors)
                        elif clocal == "tblPr" and "tbl_pr" not in cond_entry:
                            cond_entry["tbl_pr"] = _parse_style_tbl_pr(c_child, self.theme_colors)
                    if cond_entry:
                        style_cond[cond_type] = cond_entry

            styles[s_id] = Style(
                id=s_id,
                name=s_name,
                style_type=s_type,
                based_on=based_on,
                next_style=next_s,
                p_pr=p_pr or ParagraphProperties(),
                r_pr=r_pr or _new_r_pr(),
                tbl_pr=style_tbl_pr,
                tc_pr=style_tc_pr,
                cond=style_cond,
                builtin=False,
                is_default=is_default,
            )

        self.doc.styles = styles
        # Lets the writer tell edited styles from untouched ones and carry the rest.
        self.doc.keep["styles_part"] = styles_path
        self.doc.keep["styles_snapshot"] = _copy_styles(styles)

    def _parse_numbering(self) -> None:
        """Parse word/numbering.xml into doc.numbering."""
        num_path = self._rel_target("numbering") or "word/numbering.xml"
        if not self.pkg.has_part(num_path):
            self.doc.numbering = {"abs": {}, "nums": {}}
            return

        try:
            root = ET.fromstring(self.pkg.read_part(num_path))
        except Exception:
            self.doc.numbering = {"abs": {}, "nums": {}}
            return

        abs_map: dict[str, dict[str, Any]] = {}
        nums_map: dict[str, dict[str, Any]] = {}

        # 0. Parse numPicBullet elements
        num_rels = {r.id: r for r in self.pkg.get_relationships(num_path)}
        pic_bullets: dict[str, dict[str, Any]] = {}
        for pb in _findall_elems(root, "numPicBullet", W_NAMESPACES):
            pb_id = _get_attr(pb, "numPicBulletId")
            if not pb_id:
                continue
            target_image = ""
            shape_style = ""
            width_pt = 12.0
            height_pt = 12.0
            for elem in pb.iter():
                tag = _local_tag(elem)
                if tag == "shape":
                    shape_style = elem.attrib.get("style", "")
                    for part in shape_style.split(";"):
                        if ":" in part:
                            k, v = part.split(":", 1)
                            k = k.strip().lower()
                            v = v.strip().lower()
                            if k == "width" and v.endswith("pt"):
                                try:
                                    width_pt = float(v[:-2])
                                except ValueError:
                                    logger.debug(
                                        "Ignoring malformed VML shape width", exc_info=True
                                    )
                            elif k == "height" and v.endswith("pt"):
                                try:
                                    height_pt = float(v[:-2])
                                except ValueError:
                                    logger.debug(
                                        "Ignoring malformed VML shape height", exc_info=True
                                    )
                elif tag in ("imagedata", "blip"):
                    r_id = _get_attr(elem, "id") or _get_attr(elem, "embed")
                    if r_id and r_id in num_rels:
                        rel_target = num_rels[r_id].target.lstrip("/")
                        if not rel_target.startswith("word/"):
                            rel_target = f"word/{rel_target}"
                        target_image = rel_target

            pic_bullets[pb_id] = {
                "id": pb_id,
                "image_part": target_image,
                "style": shape_style,
                "width": width_pt,
                "height": height_pt,
            }

        # 1. Parse abstractNum elements
        w_cache = _W_TAG_LOCAL_CACHE
        for an in _findall_elems(root, "abstractNum", W_NAMESPACES):
            an_id = _get_w_attr(an, "abstractNumId", _W_ABSTRACT_NUM_ID)
            if not an_id:
                continue

            multi_elem = None
            style_link_elem = None
            name_elem = None
            lv_elems: list[ET.Element] = []
            for child in an:
                ctag = child.tag
                local = w_cache.get(ctag)
                if local is None:
                    local = _w_local_tag(ctag)
                if local == "lvl":
                    lv_elems.append(child)
                elif local == "multiLevelType" and multi_elem is None:
                    multi_elem = child
                elif local == "numStyleLink" and style_link_elem is None:
                    style_link_elem = child
                elif local == "name" and name_elem is None:
                    name_elem = child

            multi = (
                _get_w_attr(multi_elem, "val", _W_VAL, "multilevel")
                if multi_elem is not None
                else "multilevel"
            )
            style_link = (
                _get_w_attr(style_link_elem, "val", _W_VAL) if style_link_elem is not None else None
            )
            name = _get_w_attr(name_elem, "val", _W_VAL, "") if name_elem is not None else ""

            levels: list[dict[str, Any]] = [{} for _ in range(9)]
            for lv in lv_elems:
                ilvl_str = _get_w_attr(lv, "ilvl", _W_ILVL, "0")
                try:
                    ilvl = int(ilvl_str)  # type: ignore[arg-type]
                except ValueError:
                    continue
                if not (0 <= ilvl < 9):
                    continue

                lv_children: dict[str, ET.Element] = {}
                alternate = None
                for child in lv:
                    ctag = child.tag
                    if ctag == _MC_ALTERNATE and alternate is None:
                        alternate = child
                    local = w_cache.get(ctag)
                    if local is None:
                        local = _w_local_tag(ctag)
                    if local and local not in lv_children:
                        lv_children[local] = child
                if "numFmt" not in lv_children and alternate is not None:
                    alt_fmt = _alternate_num_fmt(alternate)
                    if alt_fmt is not None:
                        lv_children["numFmt"] = alt_fmt

                start_elem = lv_children.get("start")
                start_val = (
                    int(_get_w_attr(start_elem, "val", _W_VAL, "1") or "1")
                    if start_elem is not None
                    else 1
                )

                fmt_elem = lv_children.get("numFmt")
                fmt_val = (
                    _get_w_attr(fmt_elem, "val", _W_VAL, "decimal")
                    if fmt_elem is not None
                    else "decimal"
                )

                text_elem = lv_children.get("lvlText")
                text_val = (
                    _get_w_attr(text_elem, "val", _W_VAL, f"%{ilvl + 1}.")
                    if text_elem is not None
                    else f"%{ilvl + 1}."
                )

                jc_elem = lv_children.get("lvlJc")
                jc_val = (
                    _get_w_attr(jc_elem, "val", _W_VAL, "left") if jc_elem is not None else "left"
                )

                suff_elem = lv_children.get("suff")
                suff_val = (
                    _get_w_attr(suff_elem, "val", _W_VAL, "tab") if suff_elem is not None else "tab"
                )

                is_lgl = "isLgl" in lv_children

                restart_elem = lv_children.get("lvlRestart")
                restart = (
                    int(_get_w_attr(restart_elem, "val", _W_VAL, "0") or "0") - 1
                    if restart_elem is not None
                    else None
                )

                p_style_elem = lv_children.get("pStyle")
                p_style = (
                    _get_w_attr(p_style_elem, "val", _W_VAL) if p_style_elem is not None else None
                )

                # Indents & Spacing in pPr
                # Only the indents the level sets: the paragraph style keeps the others
                ind_dict: dict[str, float] = {}
                p_pr_elem = lv_children.get("pPr")
                tab_pos = None
                if p_pr_elem is not None:
                    ind_elem = None
                    tabs_elem = None
                    for child in p_pr_elem:
                        ctag = child.tag
                        local = w_cache.get(ctag)
                        if local is None:
                            local = _w_local_tag(ctag)
                        if local == "ind" and ind_elem is None:
                            ind_elem = child
                        elif local == "tabs" and tabs_elem is None:
                            tabs_elem = child
                    if ind_elem is not None:
                        ind_attrs = _local_attrs(ind_elem)
                        lvl_left = ind_attrs.get("left") or ind_attrs.get("start")
                        if lvl_left is not None:
                            ind_dict["l"] = _twips_to_pt(lvl_left)
                        hanging_val = ind_attrs.get("hanging")
                        if hanging_val is not None:
                            ind_dict["fl"] = -_twips_to_pt(hanging_val)
                        else:
                            first_line_val = ind_attrs.get("firstLine")
                            if first_line_val is not None:
                                ind_dict["fl"] = _twips_to_pt(first_line_val)

                    if tabs_elem is not None:
                        tab_elem = _find_elem(tabs_elem, "tab", W_NAMESPACES)
                        if tab_elem is not None:
                            tab_pos = _twips_to_pt(_get_w_attr(tab_elem, "pos", _W_POS))

                # Run properties
                r_pr_elem = lv_children.get("rPr")
                r_pr = self._parse_r_pr(r_pr_elem) if r_pr_elem is not None else _new_r_pr()

                pic_bullet_elem = lv_children.get("lvlPicBulletId")
                pic_bullet_id = (
                    _get_w_attr(pic_bullet_elem, "val", _W_VAL)
                    if pic_bullet_elem is not None
                    else None
                )

                levels[ilvl] = {
                    "ilvl": ilvl,
                    "start": start_val,
                    "fmt": fmt_val,
                    "format": _custom_format(fmt_elem),
                    "text": text_val,
                    "jc": jc_val,
                    "suff": suff_val,
                    "ind": ind_dict,
                    "tab_pos": tab_pos,
                    "is_lgl": is_lgl,
                    "restart": restart,
                    "p_style": p_style,
                    "r_pr": r_pr,
                    "pic_bullet_id": pic_bullet_id,
                    "pic_bullet": pic_bullets.get(pic_bullet_id) if pic_bullet_id else None,
                }

            # Fill missing levels up to 9
            for i in range(9):
                if not levels[i]:
                    levels[i] = {
                        "ilvl": i,
                        "start": 1,
                        "fmt": "decimal",
                        "text": f"%{i + 1}.",
                        "jc": "left",
                        "suff": "tab",
                        "ind": {"l": 0.0, "fl": 0.0},
                        "tab_pos": None,
                        "is_lgl": False,
                        "restart": None,
                        "p_style": None,
                        "r_pr": _new_r_pr(),
                        "pic_bullet_id": None,
                        "pic_bullet": None,
                    }

            abs_map[an_id] = {
                "id": an_id,
                "multi": multi,
                "name": name,
                "style_link": style_link,
                "levels": levels,
            }

        # 2. Parse num elements
        for n in _findall_elems(root, "num", W_NAMESPACES):
            num_id = _get_w_attr(n, "numId", _W_NUM_ID)
            if not num_id:
                continue

            abs_ref_elem = None
            ov_elems: list[ET.Element] = []
            for child in n:
                ctag = child.tag
                local = w_cache.get(ctag)
                if local is None:
                    local = _w_local_tag(ctag)
                if local == "abstractNumId" and abs_ref_elem is None:
                    abs_ref_elem = child
                elif local == "lvlOverride":
                    ov_elems.append(child)

            abs_ref = (
                _get_w_attr(abs_ref_elem, "val", _W_VAL, "") if abs_ref_elem is not None else ""
            )

            ov_map: dict[int, dict[str, Any]] = {}
            for ov in ov_elems:
                ov_ilvl_str = _get_w_attr(ov, "ilvl", _W_ILVL, "0")
                try:
                    ov_ilvl = int(ov_ilvl_str)  # type: ignore[arg-type]
                except ValueError:
                    continue

                ov_dict: dict[str, Any] = {}
                start_ov = None
                lvl_ov = None
                for child in ov:
                    ctag = child.tag
                    local = w_cache.get(ctag)
                    if local is None:
                        local = _w_local_tag(ctag)
                    if local == "startOverride" and start_ov is None:
                        start_ov = child
                    elif local == "lvl" and lvl_ov is None:
                        lvl_ov = child

                if start_ov is not None:
                    ov_dict["start"] = int(_get_w_attr(start_ov, "val", _W_VAL, "1") or "1")

                if lvl_ov is not None:
                    fmt_elem = None
                    text_elem = None
                    start_elem = None
                    for child in lvl_ov:
                        ctag = child.tag
                        local = w_cache.get(ctag)
                        if local is None:
                            local = _w_local_tag(ctag)
                        if local == "numFmt" and fmt_elem is None:
                            fmt_elem = child
                        elif ctag == _MC_ALTERNATE and fmt_elem is None:
                            fmt_elem = _alternate_num_fmt(child)
                        elif local == "lvlText" and text_elem is None:
                            text_elem = child
                        elif local == "start" and start_elem is None:
                            start_elem = child
                    if fmt_elem is not None:
                        ov_dict["fmt"] = _get_w_attr(fmt_elem, "val", _W_VAL, "decimal")
                        ov_dict["format"] = _custom_format(fmt_elem)
                    if text_elem is not None:
                        ov_dict["text"] = _get_w_attr(text_elem, "val", _W_VAL, f"%{ov_ilvl + 1}.")
                    if start_elem is not None:
                        ov_dict["start"] = int(_get_w_attr(start_elem, "val", _W_VAL, "1") or "1")

                ov_map[ov_ilvl] = ov_dict

            nums_map[num_id] = {
                "id": num_id,
                "abs": abs_ref,
                "ov": ov_map,
            }

        self.doc.numbering = {
            "abs": abs_map,
            "nums": nums_map,
            "pic_bullets": pic_bullets,
        }

    def _parse_settings(self) -> None:
        """Parse word/settings.xml into doc.settings."""
        root = self._settings_root
        if root is None:
            settings_path = self._rel_target("settings") or "word/settings.xml"
            if not self.pkg.has_part(settings_path):
                return
            try:
                root = ET.fromstring(self.pkg.read_part(settings_path))
            except Exception:
                return

        try:
            settings: dict[str, Any] = {}
            l_cache = _LOCAL_TAG_CACHE
            for child in root:
                ctag = child.tag
                tag = l_cache.get(ctag)
                if tag is None:
                    tag = _local_tag_str(ctag)
                val = _get_w_attr(child, "val", _W_VAL)
                if tag in _ON_OFF_SETTINGS:
                    # ST_OnOff: an omitted w:val means on; "0"/"false"/"off" mean off.
                    settings[tag] = val is None or val not in ("0", "false", "off")
                elif tag == "compat":
                    compat_ver: int | None = None
                    for cs in child:
                        cs_tag = l_cache.get(cs.tag)
                        if cs_tag is None:
                            cs_tag = _local_tag_str(cs.tag)
                        if cs_tag == "compatSetting":
                            cs_name = _get_w_attr(cs, "name", _W_NAME)
                            if cs_name == "compatibilityMode":
                                cs_val = _get_w_attr(cs, "val", _W_VAL)
                                if cs_val:
                                    try:
                                        compat_ver = int(cs_val)
                                    except ValueError:
                                        logger.debug(
                                            "Ignoring malformed compatibility mode", exc_info=True
                                        )
                    settings["compat"] = compat_ver if compat_ver is not None else True
                elif tag in ("footnotePr", "endnotePr"):
                    settings[tag] = True
                    kind = "fn" if tag == "footnotePr" else "en"
                    note_fmt = note_num_fmt(child)
                    if note_fmt:
                        self.doc.keep.setdefault("note_formats", {})[kind] = note_fmt
                    counting = note_counting(child)
                    if counting:
                        self.doc.keep.setdefault("note_counting", {})[kind] = counting
                elif tag == PROTECTION:
                    settings[tag] = dict(_local_attrs(child))
                    self.doc.keep["protection_src"] = dict(settings[tag])
                elif tag == "docVars":
                    for dv in child:
                        if _local_tag(dv) == "docVar":
                            d_name = _get_w_attr(dv, "name", _W_NAME)
                            d_val = _get_w_attr(dv, "val", _W_VAL)
                            if d_name == "atb_watermark" and d_val:
                                try:
                                    settings["watermark"] = json.loads(d_val)
                                except Exception:
                                    logger.debug(
                                        "Ignoring malformed watermark settings", exc_info=True
                                    )
                else:
                    settings[tag] = val if val is not None else True
            self.doc.settings = settings
        except Exception:
            logger.warning(
                "Could not read the document settings part; using defaults", exc_info=True
            )

    def _parse_fonts(self) -> None:
        """Parse word/fontTable.xml into doc.props['fonts'] and ['font_classes']."""
        fonts_path = self._rel_target("fontTable") or "word/fontTable.xml"
        if not self.pkg.has_part(fonts_path):
            return

        from atboffice.modules.writer.layout.portions import forget_measured_families
        from atboffice.utils.font_registry import declare_font_classes

        try:
            root = ET.fromstring(self.pkg.read_part(fonts_path))
            fonts: list[str] = []
            classes: dict[str, str] = {}
            for font_elem in _findall_elems(root, "font", W_NAMESPACES):
                name = _get_w_attr(font_elem, "name", _W_NAME)
                if name:
                    fonts.append(name)
                    family = _find_elem(font_elem, "family", W_NAMESPACES)
                    stated = _get_w_attr(family, "val", _W_VAL) if family is not None else None
                    if stated and stated != "auto":
                        classes[name] = stated
            self.doc.props["fonts"] = fonts
            self.doc.props["font_classes"] = classes
            forget_measured_families(declare_font_classes(classes))
        except Exception:
            logger.warning("Could not read the font table part", exc_info=True)

    def _parse_body(self) -> None:
        """Parse main story body blocks from word/document.xml."""
        if not self.pkg.has_part(self.main_path):
            raise ValueError(f"Package missing main document part: {self.main_path}")

        root = self._read_story_root(self.main_path)
        if conformance := root.get(f"{{{NS_W}}}conformance"):
            self.doc.keep["conformance"] = conformance
        bg_elem = _find_elem(root, "background", W_NAMESPACES)
        if bg_elem is not None:
            self.doc.keep["background"] = {
                "attrib": dict(bg_elem.attrib),
                "raw_xml": normalize_strict_namespaces(ET.tostring(bg_elem, encoding="unicode")),
            }
            bg_attrs = _local_attrs(bg_elem)
            solid_col: str | None = None
            raw_col = bg_attrs.get("color")
            if raw_col and raw_col.lower() != "auto":
                solid_col = f"#{raw_col.lstrip('#').upper()}"
            theme_slot = bg_attrs.get("themeColor")
            if theme_slot:
                base = self.theme_colors.get(_W_THEME_SLOTS.get(theme_slot, theme_slot))
                if base:
                    hex_col = _apply_theme_tint(
                        base, bg_attrs.get("themeTint"), bg_attrs.get("themeShade")
                    )
                    solid_col = f"#{hex_col.upper()}"
            self.doc.background = parse_document_background(
                bg_elem,
                solid_color=solid_col,
                media_resolver=self._resolve_rel_bytes,
            )
            self.doc.background_screen_size = _background_screen_size(bg_elem)
            self.doc.keep["background"]["fill"] = self.doc.background

        body = _find_elem(root, "body", W_NAMESPACES)
        if body is None:
            raise ValueError(
                f"Package main part '{self.main_path}' lacks WordprocessingML body element"
            )

        blocks: list[Paragraph | Table] = []
        self._collect_story_blocks(body, blocks)
        if not blocks or isinstance(blocks[-1], Table):
            blocks.append(Paragraph())  # Word always has a paragraph after the last table

        self.doc.main = Story(kind="main", blocks=blocks)

    def _in_field_instr(self) -> bool:
        """True when any open frame on the active complex-field stack is in instruction phase."""
        return any(f.get("phase") == "instr" for f in self._fstack)

    def _updates_fields(self) -> bool:
        """Whether the file asks for its fields to be updated when it is opened."""
        if self._update_fields is None:
            root = self._settings_root
            found = None if root is None else _find_desc(root, "updateFields", W_NAMESPACES)
            self._update_fields = found is not None and _bool_val(found, True)
        return self._update_fields

    def _active_field_link(self) -> dict[str, Any] | None:
        """Return innermost active complex HYPERLINK field's link dict during result phase."""
        for frame in reversed(self._fstack):
            if frame.get("phase") == "result" and frame.get("link"):
                return frame["link"]
        return None

    def _collect_story_blocks(self, parent: ET.Element, blocks: list[Paragraph | Table]) -> None:
        """Collect blocks for an independent story with an isolated field stack."""
        saved_fstack, saved_tables = self._fstack, self._lifted_tables
        self._fstack, self._lifted_tables = [], []
        try:
            self._collect_blocks(parent, blocks)
        finally:
            self._fstack, self._lifted_tables = saved_fstack, saved_tables

    def _collect_shape_blocks(self, parent: ET.Element, blocks: list[Paragraph | Table]) -> None:
        """Collect the text of a shape; tables lifted from the paragraph around it stay there."""
        saved_tables, self._lifted_tables = self._lifted_tables, []
        try:
            self._collect_blocks(parent, blocks)
        finally:
            self._lifted_tables = saved_tables

    def _collect_blocks(self, parent: ET.Element, blocks: list[Paragraph | Table]) -> None:
        """Recursively collect paragraph and table blocks from a container element."""
        l_cache = _LOCAL_TAG_CACHE
        for child in parent:
            ctag = child.tag
            tag = l_cache.get(ctag)
            if tag is None:
                tag = _local_tag_str(ctag)
            if tag == "p":
                host = self._parse_paragraph(child)
                blocks.append(host)
                if self._lifted_tables:
                    lifted, self._lifted_tables = self._lifted_tables, []
                    for table in lifted:
                        # A cell or story ends in a paragraph, also after a table.
                        end = Paragraph(r_pr=_new_r_pr())
                        blocks += [self._parse_table(table), end]
                        # A section that ends with the paragraph ends behind its table.
                        end.sect, host.sect = host.sect, None
                        host = end
            elif tag == "tbl":
                blocks.append(self._parse_table(child))
            elif tag == "sdt":
                control = self._parse_sdt_control(child)
                sdt_content = _find_elem(child, "sdtContent", W_NAMESPACES)
                n0 = len(blocks)
                if sdt_content is not None:
                    self._collect_blocks(sdt_content, blocks)
                if len(blocks) == n0:
                    blocks.append(Paragraph(r_pr=_new_r_pr()))
                owned = blocks[n0:]
                first = owned[0]
                last = owned[-1]
                first_pr = first.p_pr if isinstance(first, Paragraph) else first.tbl_pr
                last_pr = last.p_pr if isinstance(last, Paragraph) else last.tbl_pr
                first_pr.sdts.insert(0, control)
                last_pr.sdte.append(control["key"])
            elif tag in _BLOCK_CONTAINER_TAGS:
                self._collect_blocks(child, blocks)
            elif tag == "sectPr":
                self.doc.sect = self._parse_sect_pr(child)

    def _parse_paragraph(self, p_elem: ET.Element) -> Paragraph:
        """Parse <w:p> element into Paragraph."""
        p_pr_elem = None
        first_is_ppr = False
        n_children = len(p_elem)
        if n_children:
            first = p_elem[0]
            ftag = first.tag
            flocal = _W_TAG_LOCAL_CACHE.get(ftag)
            if flocal is None:
                flocal = _w_local_tag(ftag)
            if flocal == "pPr":
                p_pr_elem = first
                first_is_ppr = True
            elif n_children > 1:
                p_pr_elem = _find_elem(p_elem, "pPr", W_NAMESPACES)

        p_pr: ParagraphProperties | None = None
        r_pr: RunProperties | None = None
        mark_ins: RevisionStamp | None = None
        mark_del: RevisionStamp | None = None
        sect: SectionProperties | None = None

        if p_pr_elem is not None:
            p_pr, r_pr_elem, sect_elem = self._parse_p_pr_with_extras(p_pr_elem)
            if r_pr_elem is not None:
                r_pr, ins_elem, del_elem = self._parse_r_pr_with_revs(r_pr_elem)
                if ins_elem is not None:
                    ins_attrs = _local_attrs(ins_elem)
                    mark_ins = RevisionStamp(
                        id=int(ins_attrs.get("id", "0") or "0"),
                        author=ins_attrs.get("author", "Author") or "Author",
                        date=ins_attrs.get("date", "") or "",
                        move=_local_tag_str(ins_elem.tag) == "moveTo",
                    )
                if del_elem is not None:
                    del_attrs = _local_attrs(del_elem)
                    mark_del = RevisionStamp(
                        id=int(del_attrs.get("id", "0") or "0"),
                        author=del_attrs.get("author", "Author") or "Author",
                        date=del_attrs.get("date", "") or "",
                        move=_local_tag_str(del_elem.tag) == "moveFrom",
                    )
            if sect_elem is not None:
                sect = self._parse_sect_pr(sect_elem)

        runs: list[RunItem] = []
        p = Paragraph(
            runs=runs,
            p_pr=p_pr if p_pr is not None else ParagraphProperties(),
            r_pr=r_pr if r_pr is not None else _new_r_pr(),
            sect=sect,
            mark_ins=mark_ins,
            mark_del=mark_del,
        )

        # Parse inline runs and items
        if n_children:
            it = iter(p_elem)
            if first_is_ppr:
                next(it)
            l_cache = _LOCAL_TAG_CACHE
            for child in it:
                ctag = child.tag
                tag = l_cache.get(ctag)
                if tag is None:
                    tag = _local_tag_str(ctag)
                if tag == "pPr":
                    continue
                self._parse_inline_element(child, runs)

        if runs:
            normalize(p)
        return p

    def _parse_inline_element(
        self,
        elem: ET.Element,
        runs: list[RunItem],
        inherited_r_pr: RunProperties | None = None,
        link_info: dict[str, Any] | None = None,
    ) -> None:
        """Parse child inline element of <w:p> into runs."""
        l_cache = _LOCAL_TAG_CACHE
        etag = elem.tag
        tag = l_cache.get(etag)
        if tag is None:
            tag = _local_tag_str(etag)

        if tag == "r":
            n_children = len(elem)
            if not n_children:
                return
            r_pr_elem = None
            first_is_rpr = False
            first = elem[0]
            ftag = first.tag
            flocal = _W_TAG_LOCAL_CACHE.get(ftag)
            if flocal is None:
                flocal = _w_local_tag(ftag)
            if flocal == "rPr":
                r_pr_elem = first
                first_is_rpr = True
            elif n_children > 1:
                r_pr_elem = _find_elem(elem, "rPr", W_NAMESPACES)

            r_pr = self._parse_r_pr(r_pr_elem) if r_pr_elem is not None else _new_r_pr()
            if inherited_r_pr is not None:
                # A run inside w:ins / w:del keeps that revision (its own rPr replaced it).
                if inherited_r_pr.ins is not None and r_pr.ins is None:
                    r_pr.ins = inherited_r_pr.ins
                if inherited_r_pr.del_rev is not None and r_pr.del_rev is None:
                    r_pr.del_rev = inherited_r_pr.del_rev
            if link_info:
                r_pr.link = link_info  # type: ignore[attr-defined]
            else:
                fl = self._active_field_link()
                if fl is not None:
                    r_pr.link = dict(fl)  # type: ignore[attr-defined]

            if first_is_rpr and n_children == 1 and self._fstack:
                self._keep_instr_part("", r_pr)

            it = iter(elem)
            if first_is_rpr:
                next(it)
            for child in it:
                ctag = child.tag
                c_tag = l_cache.get(ctag)
                if c_tag is None:
                    c_tag = _local_tag_str(ctag)
                if c_tag == "t" or c_tag == "delText":
                    if not self._in_field_instr():
                        runs.append(TextItem(text=child.text or "", r_pr=r_pr))
                elif c_tag == "rPr":
                    continue
                elif c_tag == "tab":
                    if not self._in_field_instr():
                        runs.append(TabItem(r_pr=r_pr))
                elif c_tag == "ptab":
                    if not self._in_field_instr():
                        pt_attrs = _local_attrs(child)
                        runs.append(
                            TabItem(
                                r_pr=r_pr,
                                ptab={
                                    "alignment": pt_attrs.get("alignment", "left"),
                                    "relativeTo": pt_attrs.get("relativeTo", "margin"),
                                    "leader": pt_attrs.get("leader", "none"),
                                },
                            )
                        )
                elif c_tag == "br" or c_tag == "cr":
                    if not self._in_field_instr():
                        br_type = _get_w_attr(child, "type", _W_TYPE, "line")
                        runs.append(BreakItem(break_type=br_type, r_pr=r_pr))
                elif c_tag == "drawing":
                    if not self._in_field_instr():
                        self._parse_drawing(child, runs, r_pr)
                elif c_tag == "fldChar":
                    fc_attrs = _local_attrs(child)
                    fld_type = fc_attrs.get("fldCharType", "")
                    if fld_type == "begin":
                        if self._in_field_instr():
                            self._fstack.append({"nested": True, "phase": "instr", "code": ""})
                        else:
                            self._fid_seq += 1
                            fid = f"f{self._fid_seq}"
                            locked = str(fc_attrs.get("fldLock", "")).lower() in ("1", "true", "on")
                            dirty = str(fc_attrs.get("dirty", "")).lower() in ("1", "true", "on")
                            ffd_elem = _find_elem(child, "ffData", W_NAMESPACES)
                            ff_data = _parse_ff_data(ffd_elem) if ffd_elem is not None else None
                            fb_item = FieldBeginItem(
                                locked=locked,
                                r_pr=r_pr,
                                fid=fid,
                                dirty=dirty,
                                ff_data=ff_data,
                            )
                            fb_item.stored = not dirty and not self._updates_fields()
                            runs.append(fb_item)
                            self._fstack.append(
                                {
                                    "fid": fid,
                                    "item": fb_item,
                                    "phase": "instr",
                                    "nested": False,
                                    "link": None,
                                }
                            )
                    elif fld_type == "separate":
                        if self._fstack:
                            top = self._fstack[-1]
                            if top.get("nested"):
                                top["phase"] = "result"
                            else:
                                top["phase"] = "result"
                                fb_item = top["item"]
                                fty = _field_type_from_instr(fb_item.instr)
                                if fty:
                                    fb_item.field_type = fty
                                if fty == "HYPERLINK":
                                    top["link"] = _parse_hyper_instr(fb_item.instr)
                                runs.append(FieldSeparateItem(r_pr=r_pr))
                                # Update r_pr for any subsequent children in the same <w:r>
                                if not link_info and top.get("link"):
                                    r_pr = copy.copy(r_pr)
                                    r_pr.link = dict(top["link"])  # type: ignore[attr-defined]
                    elif fld_type == "end":
                        if self._fstack:
                            top = self._fstack.pop()
                            if top.get("nested"):
                                self._keep_nested_field(top["code"], r_pr)
                            else:
                                fb_item = top["item"]
                                if not fb_item.field_type and fb_item.instr:
                                    fb_item.field_type = _field_type_from_instr(fb_item.instr)
                                eq_item = _eq_item(top) if runs and runs[-1] is fb_item else None
                                if eq_item is not None:
                                    runs[-1] = eq_item
                                else:
                                    runs.append(FieldEndItem(r_pr=r_pr))
                elif c_tag == "instrText" or c_tag == "delInstrText":
                    text = child.text or ""
                    if self._fstack:
                        self._keep_instr_part(text, r_pr, deleted=c_tag == "delInstrText")
                    elif runs and isinstance(runs[-1], FieldBeginItem):
                        runs[-1].instr += text
                elif c_tag == "pgNum":
                    if not self._in_field_instr():
                        self._fid_seq += 1
                        fid = f"f{self._fid_seq}"
                        runs.append(
                            FieldBeginItem(field_type="PAGE", instr=" PAGE ", r_pr=r_pr, fid=fid)
                        )
                        runs.append(FieldSeparateItem(r_pr=r_pr))
                        runs.append(TextItem(text="1", r_pr=r_pr))
                        runs.append(FieldEndItem(r_pr=r_pr))
                elif c_tag == "sym":
                    if not self._in_field_instr():
                        s_attrs = _local_attrs(child)
                        font = s_attrs.get("font", "Symbol")
                        char_code = s_attrs.get("char", "")
                        try:
                            char = chr(int(char_code, 16)) if char_code else ""
                        except Exception:
                            char = ""
                        runs.append(SymbolItem(font=font, char=char, r_pr=r_pr))
                elif c_tag == "noBreakHyphen":
                    if not self._in_field_instr():
                        runs.append(TextItem(text="‑", r_pr=r_pr))
                elif c_tag == "softHyphen":
                    if not self._in_field_instr():
                        runs.append(TextItem(text="­", r_pr=r_pr))
                elif c_tag in ("pict", "object"):
                    if not self._in_field_instr():
                        self._parse_vml_pict(child, runs, r_pr)
                elif c_tag == "ruby":
                    if not self._in_field_instr():
                        runs.append(self._parse_ruby(child, r_pr))
                elif c_tag in ("footnoteReference", "endnoteReference"):
                    n_id = _get_w_attr(child, "id", _W_ID, "0") or "0"
                    mark = ""
                    if _local_attrs(child).get("customMarkFollows", "") in ("1", "true", "on"):
                        # The run's next element (w:t or w:sym) is the mark shown instead
                        # of the note number.
                        mark = _custom_note_mark(next(it, None)) or " "
                    runs.append(
                        NoteRefItem(
                            kind="fn" if c_tag == "footnoteReference" else "en",
                            note_id=n_id,
                            custom_mark=mark,
                            r_pr=r_pr,
                        )
                    )
                elif c_tag == "commentReference":
                    c_id = _get_w_attr(child, "id", _W_ID, "0") or "0"
                    runs.append(CommentRefItem(comment_id=str(c_id), r_pr=r_pr))
                elif c_tag == "bookmarkStart":
                    self._parse_bookmark_mark(child, True, runs)
                elif c_tag == "bookmarkEnd":
                    self._parse_bookmark_mark(child, False, runs)
                elif c_tag == "r":
                    self._parse_inline_element(child, runs, r_pr, link_info)
                elif c_tag in _ALT_CONTENT_TAGS:
                    choice = _find_elem(child, "Choice")
                    if choice is None:
                        choice = _find_elem(child, "Fallback")
                    target_container = choice if choice is not None else child
                    start_len = len(runs)
                    for mc_child in target_container:
                        self._parse_inline_element(mc_child, runs, r_pr, link_info)
                    raw_str = ET.tostring(child, encoding="unicode")
                    raw_alt_xml = normalize_strict_namespaces(raw_str)
                    for r_idx in range(start_len, len(runs)):
                        if isinstance(runs[r_idx], PictureItem):
                            runs[r_idx].raw_xml = raw_alt_xml

        elif tag in _INLINE_REV_TAGS:
            rev_attrs = _local_attrs(elem)
            stamp = RevisionStamp(
                id=int(rev_attrs.get("id", "0") or "0"),
                author=rev_attrs.get("author", "Author") or "Author",
                date=rev_attrs.get("date", "") or "",
                move=tag in ("moveTo", "moveFrom"),
            )
            rev_r_pr = copy.copy(inherited_r_pr) if inherited_r_pr is not None else _new_r_pr()
            if tag in ("ins", "moveTo"):
                rev_r_pr.ins = stamp
            else:
                rev_r_pr.del_rev = stamp

            for child in elem:
                ctag = child.tag
                c_tag = l_cache.get(ctag)
                if c_tag is None:
                    c_tag = _local_tag_str(ctag)
                if c_tag == "t" or c_tag == "delText":
                    runs.append(TextItem(text=child.text or "", r_pr=rev_r_pr))
                else:
                    self._parse_inline_element(child, runs, rev_r_pr, link_info)

        elif tag == "sdt":
            control = self._parse_sdt_control(elem)
            runs.append(SdtStartItem(control=control, r_pr=_new_r_pr()))
            sdt_content = _find_elem(elem, "sdtContent", W_NAMESPACES)
            target = sdt_content if sdt_content is not None else elem
            for child in target:
                self._parse_inline_element(child, runs, inherited_r_pr, link_info)
            runs.append(SdtEndItem(key=control["key"], r_pr=_new_r_pr()))

        elif tag in _INLINE_CONTAINER_TAGS:
            for child in elem:
                self._parse_inline_element(child, runs, inherited_r_pr, link_info)

        elif tag == "hyperlink":
            h_attrs = _local_attrs(elem)
            r_id = h_attrs.get("id") or h_attrs.get("rid")
            anchor = h_attrs.get("anchor") or ""
            url = ""
            rels = self.cur_rels if self.cur_rels else self.rels
            if r_id and r_id in rels:
                url = rels[r_id].target
            h_link = {"url": url, "anchor": anchor} if (url or anchor) else None
            if h_link and h_attrs.get("tooltip"):
                h_link["tooltip"] = h_attrs["tooltip"]
            for child in elem:
                self._parse_inline_element(child, runs, inherited_r_pr, h_link)

        elif tag == "drawing":
            self._parse_drawing(elem, runs, inherited_r_pr)

        elif tag in ("pict", "object"):
            self._parse_vml_pict(elem, runs, inherited_r_pr)

        elif tag == "ruby":
            if not self._in_field_instr():
                runs.append(self._parse_ruby(elem, inherited_r_pr))

        elif tag == "footnoteReference":
            n_id = _get_w_attr(elem, "id", _W_ID, "0") or "0"
            runs.append(NoteRefItem(kind="fn", note_id=n_id, r_pr=inherited_r_pr or _new_r_pr()))

        elif tag == "endnoteReference":
            n_id = _get_w_attr(elem, "id", _W_ID, "0") or "0"
            runs.append(NoteRefItem(kind="en", note_id=n_id, r_pr=inherited_r_pr or _new_r_pr()))

        elif tag == "bookmarkStart":
            self._parse_bookmark_mark(elem, True, runs)

        elif tag == "bookmarkEnd":
            self._parse_bookmark_mark(elem, False, runs)

        elif tag == "commentRangeStart":
            c_id = _get_w_attr(elem, "id", _W_ID, "0") or "0"
            lift = int(elem.get(LIFT, 0))
            runs.append(CommentRangeStart(comment_id=c_id, r_pr=_new_r_pr(), lift=lift))

        elif tag == "commentRangeEnd":
            c_id = _get_w_attr(elem, "id", _W_ID, "0") or "0"
            lift = int(elem.get(LIFT, 0))
            runs.append(CommentRangeEnd(comment_id=c_id, r_pr=_new_r_pr(), lift=lift))

        elif tag in _MOVE_RANGE_TAGS:
            side, _, end = tag.partition("Range")
            attrs = {k: v for k, v in _local_attrs(elem).items() if k != LIFT}
            lift = int(elem.get(LIFT, 0))
            runs.append(MoveRangeItem(side, end == "Start", attrs, lift=lift))

        elif tag in ("permStart", "permEnd"):
            attrs = {k: v for k, v in _local_attrs(elem).items() if k != LIFT}
            runs.append(PermissionMarkItem(tag == "permStart", attrs, int(elem.get(LIFT, 0))))

        elif tag == "tbl":  # not allowed in a paragraph; Word puts it behind (#1001)
            self._lifted_tables.append(elem)

        elif tag == "commentReference":
            c_id = _get_w_attr(elem, "id", _W_ID, "0") or "0"
            runs.append(CommentRefItem(comment_id=str(c_id), r_pr=_new_r_pr()))

        elif tag == "fldSimple":
            instr = _get_w_attr(elem, "instr", _W_INSTR, "")
            fty = _field_type_from_instr(instr)
            self._fid_seq += 1
            fid = f"f{self._fid_seq}"
            h_link = _parse_hyper_instr(instr) if fty == "HYPERLINK" else None
            eff_link = h_link or link_info
            fb_item = FieldBeginItem(field_type=fty, instr=instr, r_pr=_new_r_pr(), fid=fid)
            asked = str(_get_attr(elem, "dirty") or "").lower() in ("1", "true", "on")
            fb_item.stored = not asked and not self._updates_fields()
            runs.append(fb_item)
            runs.append(FieldSeparateItem(r_pr=_new_r_pr()))
            for child in elem:
                self._parse_inline_element(child, runs, inherited_r_pr, eff_link)
            runs.append(FieldEndItem(r_pr=_new_r_pr()))

        elif tag in ("oMath", "oMathPara"):
            runs.append(parse_omml(elem))

        elif tag in _ALT_CONTENT_TAGS:
            choice = _find_elem(elem, "Choice")
            if choice is None:
                choice = _find_elem(elem, "Fallback")
            target_container = choice if choice is not None else elem
            start_len = len(runs)
            for child in target_container:
                self._parse_inline_element(child, runs, inherited_r_pr, link_info)
            raw_alt_xml = normalize_strict_namespaces(ET.tostring(elem, encoding="unicode"))
            for r_idx in range(start_len, len(runs)):
                if isinstance(runs[r_idx], PictureItem):
                    runs[r_idx].raw_xml = raw_alt_xml

    def _parse_p_pr(self, p_pr_elem: ET.Element) -> ParagraphProperties:
        """Parse <w:pPr> element into ParagraphProperties."""
        return self._parse_p_pr_with_extras(p_pr_elem)[0]

    def _parse_p_pr_with_extras(
        self, p_pr_elem: ET.Element
    ) -> tuple[ParagraphProperties, ET.Element | None, ET.Element | None]:
        """Parse <w:pPr> and capture first <w:rPr> and <w:sectPr> in a single pass."""
        style = "Normal"
        jc = "left"
        jc_explicit = False
        adjust_right_ind: bool | None = None
        bidi: bool | None = None
        sp: SpacingProperties | None = None
        ind: IndentProperties | None = None
        keep_next = False
        contextual: bool | None = None
        snap_to_grid: bool | None = None
        asian: dict[str, bool] = {}
        flags: dict[str, bool] = {}
        kept: tuple[str, ...] = ()
        p_borders: dict[str, BorderProperties] = {}
        p_shd: ShadingProperties | None = None
        keep_lines = False
        page_break_before = False
        frame_pr: dict[str, str] | None = None
        cnf: dict[str, str] | None = None
        widow_control = True
        outline_level: int | None = None
        num: NumberingRef | None = None
        tabs: list[TabStop] | None = None
        raw_jc: str | None = None
        chg: RevisionStamp | None = None
        r_pr_elem: ET.Element | None = None
        sect_elem: ET.Element | None = None

        l_cache = _LOCAL_TAG_CACHE
        w_cache = _W_TAG_LOCAL_CACHE
        for child in p_pr_elem:
            ctag = child.tag
            tag = l_cache.get(ctag)
            if tag is None:
                tag = _local_tag_str(ctag)
            if tag == "pStyle":
                style_val = _get_w_attr(child, "val", _W_VAL)
                if style_val:
                    style = style_val
            elif tag == "spacing":
                s_attrs = _local_attrs(child)
                before_attr = s_attrs.get("before")
                after_attr = s_attrs.get("after")
                rule_attr = s_attrs.get("lineRule")
                line_val = s_attrs.get("line")
                b = _twips_to_pt(before_attr)
                a = _twips_to_pt(after_attr)
                rule = rule_attr if rule_attr is not None else "auto"
                if line_val is not None:
                    line_str = str(line_val).strip()
                    if line_str.endswith(("pt", "in")):
                        # Strict OOXML writes measures with units; with lineRule="auto"
                        # the value is still in 240ths of a line (12pt == 240 twips == 1 line).
                        try:
                            pts = float(line_str[:-2]) * (72.0 if line_str.endswith("in") else 1.0)
                            line = pts / 12.0 if rule == "auto" else pts
                        except ValueError:
                            line = 1.0
                    else:
                        try:
                            line_num = float(line_str)
                            line = line_num / 240.0 if rule == "auto" else line_num / 20.0
                        except ValueError:
                            line = 1.0
                else:
                    line = 1.0
                b_elem = None
                a_elem = None
                if len(child):
                    for sc in child:
                        sctag = sc.tag
                        slocal = w_cache.get(sctag)
                        if slocal is None:
                            slocal = _w_local_tag(sctag)
                        if slocal == "beforeAutospacing" and b_elem is None:
                            b_elem = sc
                        elif slocal == "afterAutospacing" and a_elem is None:
                            a_elem = sc
                b_auto_attr = s_attrs.get("beforeAutospacing")
                a_auto_attr = s_attrs.get("afterAutospacing")
                b_auto = _bool_val(b_elem, False) or b_auto_attr in ("1", "true", "on")
                a_auto = _bool_val(a_elem, False) or a_auto_attr in ("1", "true", "on")
                sp = SpacingProperties(
                    before=b,
                    after=a,
                    line=line,
                    line_rule=rule,
                    before_auto=b_auto,
                    after_auto=a_auto,
                    before_explicit=before_attr is not None,
                    after_explicit=after_attr is not None,
                    line_explicit=line_val is not None,
                    line_rule_explicit=rule_attr is not None or line_val is not None,
                    before_auto_explicit=b_elem is not None or b_auto_attr is not None,
                    after_auto_explicit=a_elem is not None or a_auto_attr is not None,
                )
            elif tag == "ind":
                i_attrs = _local_attrs(child)
                left_attr = i_attrs.get("left") or i_attrs.get("start")
                right_attr = i_attrs.get("right") or i_attrs.get("end")
                ind_obj = IndentProperties(
                    left=_twips_to_pt(left_attr),
                    right=_twips_to_pt(right_attr),
                    left_explicit=left_attr is not None,
                    right_explicit=right_attr is not None,
                )
                hanging_attr = i_attrs.get("hanging")
                if hanging_attr is not None:
                    ind_obj.first_line = -_twips_to_pt(hanging_attr)
                    ind_obj.first_line_explicit = True
                else:
                    first_line_attr = i_attrs.get("firstLine")
                    if first_line_attr is not None:
                        ind_obj.first_line = _twips_to_pt(first_line_attr)
                        ind_obj.first_line_explicit = True
                # Character-unit indents (East Asian docs), as the original reads them:
                # hundredths of a 10.5pt character, used when no twips value is given.
                chars_l = i_attrs.get("leftChars") or i_attrs.get("startChars")
                if chars_l is not None and left_attr is None:
                    ind_obj.left = _chars_to_pt(chars_l)
                    ind_obj.left_explicit = True
                chars_fl = i_attrs.get("firstLineChars")
                if chars_fl is not None and not ind_obj.first_line_explicit:
                    ind_obj.first_line = _chars_to_pt(chars_fl)
                    ind_obj.first_line_explicit = ind_obj.first_line != 0.0
                    ind_obj.first_line_chars_zero = ind_obj.first_line == 0.0
                ind = ind_obj
            elif tag == "jc":
                jc_val = _get_w_attr(child, "val", _W_VAL)
                if jc_val:
                    raw_jc = jc_val
                    jc = _JC_MAP.get(jc_val, "left")
                    jc_explicit = True
            elif tag == "rPr":
                if r_pr_elem is None:
                    wlocal = w_cache.get(ctag)
                    if wlocal is None:
                        wlocal = _w_local_tag(ctag)
                    if wlocal == "rPr":
                        r_pr_elem = child
            elif tag == "sectPr":
                if sect_elem is None:
                    wlocal = w_cache.get(ctag)
                    if wlocal is None:
                        wlocal = _w_local_tag(ctag)
                    if wlocal == "sectPr":
                        sect_elem = child
            elif tag == "numPr":
                num_id_elem = None
                ilvl_elem = None
                for nc in child:
                    nctag = nc.tag
                    nlocal = w_cache.get(nctag)
                    if nlocal is None:
                        nlocal = _w_local_tag(nctag)
                    if nlocal == "numId" and num_id_elem is None:
                        num_id_elem = nc
                    elif nlocal == "ilvl" and ilvl_elem is None:
                        ilvl_elem = nc
                num_id = _get_w_attr(
                    num_id_elem if num_id_elem is not None else child, "val", _W_VAL, "0"
                )
                ilvl_str = _get_w_attr(
                    ilvl_elem if ilvl_elem is not None else child, "val", _W_VAL, "0"
                )
                num = NumberingRef(id=str(num_id), lvl=int(ilvl_str or "0"))
            elif tag == "widowControl":
                widow_control = _bool_val(child, True)
                flags["widow_control_explicit"] = True
            elif tag == "keepNext":
                keep_next = _bool_val(child, True)
                flags["keep_next_off"] = not keep_next
            elif tag == "keepLines":
                keep_lines = _bool_val(child, True)
                flags["keep_lines_off"] = not keep_lines
            elif tag == "outlineLvl":
                lvl_val = _get_w_attr(child, "val", _W_VAL)
                if lvl_val is not None:
                    try:
                        outline_level = int(lvl_val)
                    except ValueError:
                        logger.debug("Ignoring malformed outline level", exc_info=True)
            elif tag == "tabs":
                tab_list: list[TabStop] = []
                for tab_elem in child:
                    ttag = tab_elem.tag
                    tlocal = w_cache.get(ttag)
                    if tlocal is None:
                        tlocal = _w_local_tag(ttag)
                    if tlocal == "tab":
                        t_attrs = _local_attrs(tab_elem)
                        tab_list.append(
                            TabStop(
                                pos=_twips_to_pt(t_attrs.get("pos")),
                                align=t_attrs.get("val", "left"),
                                leader=t_attrs.get("leader", "none"),
                            )
                        )
                tabs = tab_list
            elif tag == "bidi":
                bidi = _bool_val(child, True)
            elif tag == "adjustRightInd":
                adjust_right_ind = _bool_val(child, True)
            elif tag == "contextualSpacing":
                contextual = _bool_val(child, True)
            elif tag == "snapToGrid":
                snap_to_grid = _bool_val(child, True)
            elif tag in ASIAN_TYPOGRAPHY_TAGS:
                asian[ASIAN_TYPOGRAPHY_TAGS[tag]] = _bool_val(child, True)
            elif tag == "pBdr":
                p_borders = _parse_border_set(child, _PARA_BORDER_SIDES)
            elif tag == "shd":
                p_shd = _parse_shd(child, self.theme_colors)
            elif tag == "pageBreakBefore":
                page_break_before = _bool_val(child, True)
                flags["page_break_before_off"] = not page_break_before
            elif tag == "framePr":
                attrib = child.attrib
                fp: dict[str, str] = dict(attrib)
                for k, v in attrib.items():
                    local_k = l_cache.get(k)
                    if local_k is None:
                        local_k = _split_tag_str(k)[1]
                    fp[local_k] = v
                frame_pr = fp
            elif tag == "cnfStyle":
                cnf = dict(_local_attrs(child))
            elif tag == "pPrChange":
                # Tracked formatting change: the paragraph's previous formatting (#1001).
                c_attrs = _local_attrs(child)
                old_el = next((c for c in child if _local_tag_str(c.tag) == "pPr"), None)
                old = {} if old_el is None else dict(vars(self._parse_p_pr(old_el)))
                for name in ("chg", "sdts", "sdte"):
                    old.pop(name, None)
                chg = RevisionStamp(
                    author=c_attrs.get("author", ""), date=c_attrs.get("date", ""), old=old
                )
            elif tag in _KEPT_P_PR_TAGS:
                kept = (*kept, _own_xml(child))

        if bidi and raw_jc is not None:
            jc = jc_side(raw_jc, True) or jc

        p_pr = ParagraphProperties(
            style=style,
            jc=jc,
            ind=ind if ind is not None else IndentProperties(),
            sp=sp if sp is not None else SpacingProperties(),
            keep_next=keep_next,
            keep_lines=keep_lines,
            page_break_before=page_break_before,
            widow_control=widow_control,
            outline_level=outline_level,
            tabs=tabs if tabs is not None else [],
            num=num,
            frame_pr=frame_pr,
            bidi=bidi,
            contextual=contextual,
            snap_to_grid=snap_to_grid,
            **asian,
            **flags,
            kept_xml=kept,
            borders=p_borders,
            shd=p_shd,
            adjust_right_ind=adjust_right_ind,
            jc_explicit=jc_explicit,
            jc_src=(jc, raw_jc) if raw_jc is not None else None,
            cnf=cnf,
            chg=chg,
        )
        return p_pr, r_pr_elem, sect_elem

    def _read_underline_color(self, elem: ET.Element, d: dict[str, Any]) -> None:
        """The colour of ``w:u``: its ``w:color``, or else its theme colour (#1106)."""
        attrs = _local_attrs(elem)
        written = attrs.get("color")
        theme = attrs.get("themeColor")
        if not written and not theme:
            return
        color = written.lstrip("#").upper() if written else ""
        if not _HEX_RGB.fullmatch(color):
            color = ""
            base = self.theme_colors.get(_W_THEME_SLOTS.get(theme, theme)) if theme else None
            if base:
                color = _apply_theme_tint(base, attrs.get("themeTint"), attrs.get("themeShade"))
        d["u_color"] = f"#{color}" if color else "auto"
        source = tuple((k, v) for k, v in attrs.items() if k in _U_COLOR_ATTRS)
        d["u_color_src"] = (d["u_color"], source)

    @staticmethod
    def _parse_run_border(elem: ET.Element) -> BorderProperties | None:
        """``w:rPr/w:bdr`` as a border, ``None`` for ``nil``/``none`` (no box)."""
        attrs = _local_attrs(elem)
        val = attrs.get("val") or "none"
        if val in ("nil", "none"):
            return None
        try:
            space = float(attrs.get("space") or 0.0)
        except ValueError:
            space = 0.0
        return BorderProperties(
            val=val,
            sz=_eighths_to_pt(attrs.get("sz", "4")),
            color=attrs.get("color") or "auto",
            space=space,
            shadow=attrs.get("shadow") in _BOOL_TRUE_FAST,
            frame=attrs.get("frame") in _BOOL_TRUE_FAST,
        )

    def _keep_instr_part(self, text: str, r_pr: RunProperties, deleted: bool = False) -> None:
        """Add one run of field code to the field that is being read, if it is in its code."""
        top = self._fstack[-1]
        if top.get("phase") != "instr":
            return
        if top.get("nested"):
            top["code"] += text
            return
        if deleted or sum(1 for f in self._fstack if f.get("phase") == "instr") == 1:
            item = top["item"]
            item.instr += text
            if item.instr_parts is None:
                item.instr_parts = []
            item.instr_parts.append((text, r_pr))

    def _keep_nested_field(self, code: str, r_pr: RunProperties) -> None:
        """Write the merge field an IF rule compares into its code, in braces (#961)."""
        outer = self._fstack[-1] if self._fstack else None
        if outer is None or outer.get("nested") or outer.get("phase") != "instr":
            return
        nested = f"{{ {code.strip()} }}"
        if NESTED_RE.fullmatch(nested) and outer["item"].instr.lstrip()[:3].upper() == "IF ":
            self._keep_instr_part(nested, r_pr)

    def _parse_bookmark_mark(self, elem: ET.Element, start: bool, runs: list[RunItem]) -> None:
        """Append a bookmark start or end, inline or tucked in by ``tuck_comment_marks``."""
        attrs = dict(_local_attrs(elem))
        lift = int(attrs.pop(LIFT, 0))
        b_id = int(attrs.pop("id", "0") or "0")
        if not start:
            runs.append(BookmarkEndItem(b_id, _new_r_pr(), lift=lift, attrs=attrs or None))
            return
        name = attrs.pop("name", "")
        runs.append(BookmarkStartItem(name, b_id, _new_r_pr(), lift=lift, attrs=attrs or None))
        if name:
            self.doc.props.setdefault("bookmarks", {})[name] = b_id

    def _parse_r_pr(self, r_pr_elem: ET.Element) -> RunProperties:
        """Parse <w:rPr> element into RunProperties."""
        return self._parse_r_pr_inner(r_pr_elem, False)[0]

    def _parse_r_pr_with_revs(
        self, r_pr_elem: ET.Element
    ) -> tuple[RunProperties, ET.Element | None, ET.Element | None]:
        """Parse <w:rPr> and capture first <w:ins> and <w:del> in a single pass."""
        return self._parse_r_pr_inner(r_pr_elem, True)

    def _parse_r_pr_inner(
        self, r_pr_elem: ET.Element, capture_revs: bool
    ) -> tuple[RunProperties, ET.Element | None, ET.Element | None]:
        """Single-pass <w:rPr> parser constructing RunProperties directly from a dict template.

        A document has few different run formats and many runs. One that is only plain values
        is parsed once, and its values are copied for the next run with the same XML (#960).
        """
        key = tuple([(child.tag, *child.items()) for child in r_pr_elem])
        known = self._known_r_pr.get(key)
        if known is not None:
            r_pr = _OBJ_NEW(RunProperties)
            _OBJ_SETATTR(r_pr, "__dict__", known.copy())
            return r_pr, None, None
        d = _DEFAULT_R_PR_DICT.copy()
        ins_elem: ET.Element | None = None
        del_elem: ET.Element | None = None
        l_cache = _LOCAL_TAG_CACHE
        w_cache = _W_TAG_LOCAL_CACHE
        tf = self.theme_fonts

        for child in r_pr_elem:
            ctag = child.tag
            tag = l_cache.get(ctag)
            if tag is None:
                tag = _local_tag_str(ctag)
            if tag == "rFonts":
                # A theme slot wins over the face named beside it (Word precedence); an empty
                # theme slot falls back to that face.
                f_attrs = _local_attrs(child)
                ascii_f = (
                    tf.resolve(f_attrs.get("asciiTheme") or f_attrs.get("hAnsiTheme"))
                    or f_attrs.get("ascii")
                    or f_attrs.get("hAnsi")
                )
                if ascii_f:
                    d["font"] = ascii_f
                    d["font_explicit"] = True
                    # A slot that names no face, or a theme font without one, stays unset.
                    latin = (
                        tf.resolve(f_attrs.get("asciiTheme")) or f_attrs.get("ascii"),
                        tf.resolve(f_attrs.get("hAnsiTheme")) or f_attrs.get("hAnsi"),
                    )
                    if latin[0] != latin[1]:
                        d["font_src"] = (ascii_f, *latin)
                ea_f = tf.resolve(f_attrs.get("eastAsiaTheme")) or f_attrs.get("eastAsia")
                if ea_f:
                    d["font_ea"] = ea_f
                    d["font_ea_explicit"] = True
                cs_f = tf.resolve(f_attrs.get("cstheme")) or f_attrs.get("cs")
                if cs_f:
                    d["font_cs"] = cs_f
                    d["font_cs_explicit"] = True
                d["font_hint"] = f_attrs.get("hint") or None
                if any(f_attrs.get(name) for name in _THEME_FONT_ATTRS):
                    # None for a face the element does not mention: a choice of it is an edit.
                    faces = tuple(
                        d[face] if any(f_attrs.get(slot) for slot in slots) else None
                        for face, slots in THEME_FONT_SLOTS
                    )
                    d["font_theme"] = (faces, tuple(f_attrs.items()))
            elif tag == "sz":
                d["sz"] = _hp_to_pt(_get_w_attr(child, "val", _W_VAL), 12.0)
                d["sz_explicit"] = True
            elif tag == "szCs":
                d["sz_cs"] = _hp_to_pt(_get_w_attr(child, "val", _W_VAL))
            elif tag == "lang":
                l_attrs = _local_attrs(child)
                lang_val = l_attrs.get("val")
                if lang_val:
                    d["lang"] = lang_val
                    d["lang_explicit"] = True
                ea_lang = l_attrs.get("eastAsia")
                if ea_lang:
                    d["lang_ea"] = ea_lang
                    d["lang_ea_explicit"] = True
                d["lang_bidi"] = l_attrs.get("bidi") or None
            elif tag == "b":
                b_val = _bool_val(child, True)
                d["b"] = b_val
                d["b_off"] = not b_val
            elif tag == "color":
                c_val = _get_w_attr(child, "val", _W_VAL)
                if c_val:
                    d["color"] = c_val if c_val.lower() == "auto" else f"#{c_val.upper()}"
                c_attrs = _local_attrs(child)
                if c_attrs.get("themeColor") or (c_val or "").lower() == "auto":
                    d["color_src"] = (d["color"], tuple(c_attrs.items()))
            elif tag == "noProof":
                d["no_proof"] = _bool_val(child, True)
            elif tag == "bCs":
                d["b_cs"] = _bool_val(child, True)
            elif tag == "iCs":
                d["i_cs"] = _bool_val(child, True)
            elif tag == "rStyle":
                d["style"] = _get_w_attr(child, "val", _W_VAL)
            elif tag == "i":
                i_val = _bool_val(child, True)
                d["i"] = i_val
                d["i_off"] = not i_val
            elif tag == "u":
                u_val = _get_w_attr(child, "val", _W_VAL, "single")
                d["u"] = u_val if u_val != "none" else "none"
                d["u_explicit"] = True
                self._read_underline_color(child, d)
            elif tag == "kern":
                d["kern"] = _hp_to_pt(_get_w_attr(child, "val", _W_VAL))
            elif tag == "spacing":
                d["spacing"] = _twips_to_pt(_get_w_attr(child, "val", _W_VAL))
                d["spacing_explicit"] = True
            elif tag == "w":
                raw_w = _get_w_attr(child, "val", _W_VAL)
                if raw_w:
                    try:
                        d["w_scale"] = max(1, int(float(str(raw_w).rstrip("%"))))
                        d["w_scale_explicit"] = True
                    except ValueError:
                        logger.debug("Ignoring malformed character scale", exc_info=True)
            elif tag == "position":
                raw_pos = _get_w_attr(child, "val", _W_VAL)
                if raw_pos is not None:
                    try:
                        d["position"] = float(raw_pos) / 2.0
                        d["position_explicit"] = True
                    except ValueError:
                        logger.debug("Ignoring malformed text position", exc_info=True)
            elif tag == "vanish":
                v_val = _bool_val(child, True)
                d["vanish"] = v_val
                d["vanish_off"] = not v_val
            elif tag == "webHidden":
                d["web_hidden"] = _bool_val(child, True)
            elif tag == "highlight":
                d["highlight"] = _get_w_attr(child, "val", _W_VAL)
            elif tag == "shd":
                d["shd"] = _parse_shd(child, self.theme_colors)
            elif tag == "bdr":
                bdr = self._parse_run_border(child)
                if bdr is not None:
                    d["bdr"] = bdr
            elif tag == "strike":
                s_val = _bool_val(child, True)
                d["strike"] = s_val
                d["strike_off"] = not s_val
            elif tag == "dstrike":
                ds_val = _bool_val(child, True)
                d["dstrike"] = ds_val
                d["dstrike_off"] = not ds_val
            elif tag == "caps":
                caps_val = _bool_val(child, True)
                d["caps"] = caps_val
                d["caps_off"] = not caps_val
            elif tag == "smallCaps":
                sc_val = _bool_val(child, True)
                d["small_caps"] = sc_val
                d["small_caps_off"] = not sc_val
            elif tag == "vertAlign":
                d["vert"] = _get_w_attr(child, "val", _W_VAL, "baseline")
                d["vert_explicit"] = True
            elif tag == "rtl":
                d["rtl"] = _bool_val(child, True)
                d["rtl_off"] = not d["rtl"]
            elif tag == "rPrChange":
                # Tracked formatting change: the run's previous direct formatting (#518).
                c_attrs = _local_attrs(child)
                old_el = next((c for c in child if _local_tag_str(c.tag) == "rPr"), None)
                old = (
                    {
                        k: v
                        for k, v in vars(self._parse_r_pr(old_el)).items()
                        if k not in ("ins", "del_rev", "chg")
                    }
                    if old_el is not None
                    else {}
                )
                d["chg"] = RevisionStamp(
                    author=c_attrs.get("author", ""), date=c_attrs.get("date", ""), old=old
                )
            elif tag == "eastAsianLayout":
                d["ea_layout"] = dict(_local_attrs(child))
            elif tag == "fitText":
                d["fit_text"] = dict(_local_attrs(child))
            elif tag in W14_ORDER and str(ctag).startswith(f"{{{NS_W14}}}"):
                d["w14"] = {**(d["w14"] or {}), tag: _own_xml(child)}
            elif tag in _KEPT_R_PR_TAGS:
                d["kept_xml"] = (*d["kept_xml"], _own_xml(child))
            elif capture_revs:
                # A moved paragraph mark (moveTo / moveFrom) is shown and numbered like an
                # inserted / deleted one (#758).
                if tag in ("ins", "moveTo") and ins_elem is None:
                    wlocal = w_cache.get(ctag)
                    if wlocal is None:
                        wlocal = _w_local_tag(ctag)
                    if wlocal in ("ins", "moveTo"):
                        ins_elem = child
                elif tag in ("del", "moveFrom") and del_elem is None:
                    wlocal = w_cache.get(ctag)
                    if wlocal is None:
                        wlocal = _w_local_tag(ctag)
                    if wlocal in ("del", "moveFrom"):
                        del_elem = child

        if _NOT_PLAIN_R_PR.isdisjoint([_local_tag_str(k[0]) for k in key]):
            self._known_r_pr[key] = d.copy()
        r_pr = _OBJ_NEW(RunProperties)
        _OBJ_SETATTR(r_pr, "__dict__", d)
        return r_pr, ins_elem, del_elem

    def _collect_table_rows(self, elem: ET.Element) -> list[ET.Element]:
        rows: list[ET.Element] = []
        l_cache = _LOCAL_TAG_CACHE
        for child in elem:
            ctag = child.tag
            t = l_cache.get(ctag)
            if t is None:
                t = _local_tag_str(ctag)
            if t == "tr":
                rows.append(child)
            elif t == "sdt":
                control = self._parse_sdt_control(child)
                sc = _find_elem(child, "sdtContent", W_NAMESPACES)
                if sc is not None:
                    inner_rows = self._collect_table_rows(sc)
                    if inner_rows:
                        inner_rows[0].attrib["__sdt_start__"] = control["key"]
                        inner_rows[-1].attrib["__sdt_end__"] = control["key"]
                        rows.extend(inner_rows)
            elif t == "sdtContent" or t == "customXml":
                rows.extend(self._collect_table_rows(child))
        return rows

    def _collect_row_cells(self, elem: ET.Element) -> list[ET.Element]:
        cells: list[ET.Element] = []
        l_cache = _LOCAL_TAG_CACHE
        for child in elem:
            ctag = child.tag
            t = l_cache.get(ctag)
            if t is None:
                t = _local_tag_str(ctag)
            if t == "tc":
                cells.append(child)
            elif t == "sdt":
                control = self._parse_sdt_control(child)
                sc = _find_elem(child, "sdtContent", W_NAMESPACES)
                if sc is not None:
                    inner_cells = self._collect_row_cells(sc)
                    if inner_cells:
                        inner_cells[0].attrib["__sdt_start__"] = control["key"]
                        inner_cells[-1].attrib["__sdt_end__"] = control["key"]
                        cells.extend(inner_cells)
            elif t == "sdtContent" or t == "customXml":
                cells.extend(self._collect_row_cells(child))
        return cells

    def _parse_table(self, tbl_elem: ET.Element) -> Table:
        """Parse <w:tbl> element into Table."""
        l_cache = _LOCAL_TAG_CACHE
        w_cache = _W_TAG_LOCAL_CACHE

        # Single pass over <w:tbl> children for tblPr, tblGrid, and rows
        tbl_pr_elem = None
        tbl_grid_elem = None
        tr_elems: list[ET.Element] = []
        for child in tbl_elem:
            ctag = child.tag
            t = l_cache.get(ctag)
            if t is None:
                t = _local_tag_str(ctag)
            if t == "tr":
                tr_elems.append(child)
            elif t == "tblPr" and tbl_pr_elem is None:
                wlocal = w_cache.get(ctag)
                if wlocal is None:
                    wlocal = _w_local_tag(ctag)
                if wlocal == "tblPr":
                    tbl_pr_elem = child
            elif t == "tblGrid" and tbl_grid_elem is None:
                wlocal = w_cache.get(ctag)
                if wlocal is None:
                    wlocal = _w_local_tag(ctag)
                if wlocal == "tblGrid":
                    tbl_grid_elem = child
            elif t == "sdt":
                control = self._parse_sdt_control(child)
                sc = _find_elem(child, "sdtContent", W_NAMESPACES)
                if sc is not None:
                    inner_rows = self._collect_table_rows(sc)
                    if inner_rows:
                        inner_rows[0].attrib["__sdt_start__"] = control["key"]
                        inner_rows[-1].attrib["__sdt_end__"] = control["key"]
                        tr_elems.extend(inner_rows)
            elif t == "sdtContent" or t == "customXml":
                tr_elems.extend(self._collect_table_rows(child))

        tbl_pr = TableProperties()
        if tbl_pr_elem is not None:
            style_elem = None
            jc_elem = None
            w_elem = None
            tbl_cell_mar_elem = None
            tbl_bds_elem = None
            tbl_ind_elem = None
            tbl_shd_elem = None
            tbl_look_elem = None
            row_band_elem = None
            col_band_elem = None
            for child in tbl_pr_elem:
                ctag = child.tag
                local = w_cache.get(ctag)
                if local is None:
                    local = _w_local_tag(ctag)
                if local == "tblStyle" and style_elem is None:
                    style_elem = child
                elif local == "jc" and jc_elem is None:
                    jc_elem = child
                elif local == "tblW" and w_elem is None:
                    w_elem = child
                elif local == "tblCellMar" and tbl_cell_mar_elem is None:
                    tbl_cell_mar_elem = child
                elif local == "tblBorders" and tbl_bds_elem is None:
                    tbl_bds_elem = child
                elif local == "tblInd" and tbl_ind_elem is None:
                    tbl_ind_elem = child
                elif local == "tblCellSpacing":
                    spacing = _local_attrs(child)
                    if spacing.get("type", "dxa") == "dxa":
                        try:
                            tbl_pr.cell_spacing = float(spacing.get("w", "0") or 0) / 20.0
                        except ValueError:
                            tbl_pr.cell_spacing = 0.0
                elif local == "tblLayout":
                    tbl_pr.layout = (
                        "fixed" if _local_attrs(child).get("type") == "fixed" else "autofit"
                    )
                elif local == "shd" and tbl_shd_elem is None:
                    tbl_shd_elem = child
                elif local == "tblLook" and tbl_look_elem is None:
                    tbl_look_elem = child
                elif local == "tblStyleRowBandSize" and row_band_elem is None:
                    row_band_elem = child
                elif local == "tblStyleColBandSize" and col_band_elem is None:
                    col_band_elem = child
                elif local == "tblpPr" and tbl_pr.tblp is None:
                    tbl_pr.tblp = dict(_local_attrs(child))
                elif local == "tblOverlap":
                    tbl_pr.overlap = _get_w_attr(child, "val", _W_VAL, "") or ""
                elif local == "bidiVisual":
                    tbl_pr.bidi_visual = _bool_val(child)
                elif local in _KEPT_TBL_PR_TAGS:
                    tbl_pr.kept_xml = (*tbl_pr.kept_xml, _own_xml(child))

            if style_elem is not None:
                tbl_pr.style = _get_w_attr(style_elem, "val", _W_VAL, "TableNormal")
            if jc_elem is not None:
                tbl_pr.jc = _get_w_attr(jc_elem, "val", _W_VAL, "left")
                tbl_pr.jc_explicit = True
            if w_elem is not None:
                w_attrs = _local_attrs(w_elem)
                tbl_pr.w_type = w_attrs.get("type", "auto")
                tbl_pr.w = _parse_tbl_width(w_attrs.get("w", "0"), tbl_pr.w_type)
                tbl_pr.w_explicit = True
            if tbl_cell_mar_elem is not None:
                cell_mar = _parse_cell_mar(tbl_cell_mar_elem)
                if cell_mar:
                    tbl_pr.cell_mar = cell_mar
                    tbl_pr.cell_mar_explicit = True
            if tbl_bds_elem is not None:
                tbl_pr.borders = _parse_border_set(tbl_bds_elem, _TBL_BORDER_SIDES)
            if tbl_ind_elem is not None:
                tbl_pr.ind = _parse_tbl_ind_elem(tbl_ind_elem)
            if tbl_shd_elem is not None:
                tbl_pr.shd = _parse_shd(tbl_shd_elem, self.theme_colors)
            if tbl_look_elem is not None:
                tbl_pr.look_src = dict(_local_attrs(tbl_look_elem))
                tbl_pr.look = parse_look(tbl_pr.look_src)
            if row_band_elem is not None:
                try:
                    tbl_pr.row_band = max(
                        1, int(_get_w_attr(row_band_elem, "val", _W_VAL, "1") or "1")
                    )
                except ValueError:
                    logger.debug("Ignoring malformed table row band size", exc_info=True)
            if col_band_elem is not None:
                try:
                    tbl_pr.col_band = max(
                        1, int(_get_w_attr(col_band_elem, "val", _W_VAL, "1") or "1")
                    )
                except ValueError:
                    logger.debug("Ignoring malformed table column band size", exc_info=True)

        # Table Grid
        grid: list[float] = []
        if tbl_grid_elem is not None:
            for col_elem in tbl_grid_elem:
                ctag = col_elem.tag
                local = w_cache.get(ctag)
                if local is None:
                    local = _w_local_tag(ctag)
                if local == "gridCol":
                    grid.append(_twips_to_pt(_get_w_attr(col_elem, "w", _W_W, "0")))

        tbl = Table(tbl_pr=tbl_pr, grid=grid)

        # Table Rows
        rows: list[Row] = []
        for tr_elem in tr_elems:
            tr_pr = RowProperties()
            tr_attrib = tr_elem.attrib
            if "__sdt_start__" in tr_attrib:
                key = tr_attrib.pop("__sdt_start__")
                ctrl = self._sdt_controls_map.get(key)
                if ctrl:
                    tr_pr.sdts.insert(0, ctrl)
            if "__sdt_end__" in tr_attrib:
                key = tr_attrib.pop("__sdt_end__")
                tr_pr.sdte.append(key)

            # Single pass over <w:tr> for trPr and cells
            tr_pr_elem = None
            tc_elems: list[ET.Element] = []
            for child in tr_elem:
                ctag = child.tag
                t = l_cache.get(ctag)
                if t is None:
                    t = _local_tag_str(ctag)
                if t == "tc":
                    tc_elems.append(child)
                elif t == "trPr" and tr_pr_elem is None:
                    wlocal = w_cache.get(ctag)
                    if wlocal is None:
                        wlocal = _w_local_tag(ctag)
                    if wlocal == "trPr":
                        tr_pr_elem = child
                elif t == "sdt":
                    control = self._parse_sdt_control(child)
                    sc = _find_elem(child, "sdtContent", W_NAMESPACES)
                    if sc is not None:
                        inner_cells = self._collect_row_cells(sc)
                        if inner_cells:
                            inner_cells[0].attrib["__sdt_start__"] = control["key"]
                            inner_cells[-1].attrib["__sdt_end__"] = control["key"]
                            tc_elems.extend(inner_cells)
                elif t == "sdtContent" or t == "customXml":
                    tc_elems.extend(self._collect_row_cells(child))

            if tr_pr_elem is not None:
                h_elem = None
                for child in tr_pr_elem:
                    ctag = child.tag
                    local = w_cache.get(ctag)
                    if local is None:
                        local = _w_local_tag(ctag)
                    if local == "trHeight" and h_elem is None:
                        h_elem = child
                    elif local == "tblHeader":
                        tr_pr.tbl_header = _bool_val(child, True)
                    elif local == "cnfStyle":
                        tr_pr.cnf = dict(_local_attrs(child))
                    elif local == "cantSplit":
                        tr_pr.cant_split = _bool_val(child, True)
                    elif local == "gridBefore":
                        try:
                            tr_pr.grid_before = max(
                                0, int(_get_w_attr(child, "val", _W_VAL, "0") or "0")
                            )
                        except ValueError:
                            logger.debug("Ignoring malformed table row gridBefore", exc_info=True)
                    elif local == "gridAfter":
                        try:
                            tr_pr.grid_after = max(
                                0, int(_get_w_attr(child, "val", _W_VAL, "0") or "0")
                            )
                        except ValueError:
                            logger.debug("Ignoring malformed table row gridAfter", exc_info=True)
                    elif local == "wBefore":
                        w_attrs = _local_attrs(child)
                        tr_pr.w_before_type = w_attrs.get("type", "dxa")
                        tr_pr.w_before = _parse_tbl_width(w_attrs.get("w"), tr_pr.w_before_type)
                    elif local == "wAfter":
                        w_attrs = _local_attrs(child)
                        tr_pr.w_after_type = w_attrs.get("type", "dxa")
                        tr_pr.w_after = _parse_tbl_width(w_attrs.get("w"), tr_pr.w_after_type)
                    elif local == "ins":
                        tr_pr.ins = _row_revision(child)
                    elif local == "del":
                        tr_pr.del_rev = _row_revision(child)
                if h_elem is not None:
                    h_attrs = _local_attrs(h_elem)
                    h_val = h_attrs.get("val")
                    if h_val is not None:
                        tr_pr.h = _twips_to_pt(h_val)
                        # ECMA-376 §17.4.80: omitted w:hRule defaults to "atLeast".
                        tr_pr.h_rule = h_attrs.get("hRule") or "atLeast"
                    else:
                        tr_pr.h = None
                        tr_pr.h_rule = h_attrs.get("hRule") or "auto"

            row = Row(tr_pr=tr_pr)

            # Table Cells
            cells: list[Cell] = []
            for tc_elem in tc_elems:
                tc_pr = CellProperties()
                tc_attrib = tc_elem.attrib
                if "__sdt_start__" in tc_attrib:
                    key = tc_attrib.pop("__sdt_start__")
                    ctrl = self._sdt_controls_map.get(key)
                    if ctrl:
                        tc_pr.sdts.insert(0, ctrl)
                if "__sdt_end__" in tc_attrib:
                    key = tc_attrib.pop("__sdt_end__")
                    tc_pr.sdte.append(key)

                tc_pr_elem = None
                n_tc = len(tc_elem)
                if n_tc:
                    first_tc = tc_elem[0]
                    ftag = first_tc.tag
                    flocal = w_cache.get(ftag)
                    if flocal is None:
                        flocal = _w_local_tag(ftag)
                    if flocal == "tcPr":
                        tc_pr_elem = first_tc
                    elif n_tc > 1:
                        tc_pr_elem = _find_elem(tc_elem, "tcPr", W_NAMESPACES)

                if tc_pr_elem is not None:
                    w_elem = None
                    gs_elem = None
                    vm_elem = None
                    va_elem = None
                    shd_elem = None
                    tc_mar_elem = None
                    tc_bds_elem = None
                    for child in tc_pr_elem:
                        ctag = child.tag
                        local = w_cache.get(ctag)
                        if local is None:
                            local = _w_local_tag(ctag)
                        if local == "tcW" and w_elem is None:
                            w_elem = child
                        elif local == "tcBorders" and tc_bds_elem is None:
                            tc_bds_elem = child
                        elif local == "shd" and shd_elem is None:
                            shd_elem = child
                        elif local == "vAlign" and va_elem is None:
                            va_elem = child
                        elif local == "gridSpan" and gs_elem is None:
                            gs_elem = child
                        elif local == "vMerge" and vm_elem is None:
                            vm_elem = child
                        elif local == "tcMar" and tc_mar_elem is None:
                            tc_mar_elem = child
                        elif local == "cnfStyle":
                            tc_pr.cnf = dict(_local_attrs(child))
                        elif local == "noWrap":
                            tc_pr.no_wrap = _bool_val(child, True)
                        elif local == "hideMark":
                            tc_pr.hide_mark = _bool_val(child, True)
                        elif local == "textDirection":
                            tc_pr.text_direction = _get_w_attr(child, "val", _W_VAL) or None

                    if w_elem is not None:
                        w_attrs = _local_attrs(w_elem)
                        tc_pr.w_type = w_attrs.get("type", "dxa")
                        tc_pr.w = _parse_tbl_width(w_attrs.get("w", "0"), tc_pr.w_type)
                        tc_pr.w_explicit = True
                    if gs_elem is not None:
                        tc_pr.grid_span = int(_get_w_attr(gs_elem, "val", _W_VAL, "1") or "1")
                    if vm_elem is not None:
                        vm_val = _get_w_attr(vm_elem, "val", _W_VAL)
                        tc_pr.v_merge = vm_val if vm_val else "continue"
                    if va_elem is not None:
                        va_val = _get_w_attr(va_elem, "val", _W_VAL, "top")
                        tc_pr.v_align = "center" if va_val == "both" else va_val
                        tc_pr.v_align_explicit = True
                    if shd_elem is not None:
                        tc_pr.shd = _parse_shd(shd_elem, self.theme_colors)
                    if tc_mar_elem is not None:
                        tc_pr.tc_mar = _parse_cell_mar(tc_mar_elem)
                    if tc_bds_elem is not None:
                        tc_pr.borders = self._parse_tc_borders(tc_bds_elem)

                # Cell Blocks (pass blocks=[] to avoid allocating a throwaway default Paragraph)
                cell_blocks: list[Paragraph | Table] = []
                cell = Cell(tc_pr=tc_pr, blocks=cell_blocks)
                self._collect_blocks(tc_elem, cell_blocks)
                if not cell_blocks:
                    cell_blocks.append(Paragraph(r_pr=_new_r_pr()))
                cells.append(cell)

            row.cells = cells
            rows.append(row)

        tbl.rows = rows
        return tbl

    def _parse_tc_borders(self, bds_elem: ET.Element) -> dict[str, BorderProperties]:
        """``w:tcBorders`` of a cell; cells share few sets of borders (#960)."""
        key = tuple([(child.tag, *child.items()) for child in bds_elem])
        known = self._known_tc_borders.get(key)
        if known is None:
            known = _parse_border_set(bds_elem, _CELL_BORDER_SIDES)
            self._known_tc_borders[key] = known
        return {
            side: BorderProperties(b.val, b.sz, b.color, b.space, b.shadow, b.frame)
            for side, b in known.items()
        }

    def _parse_sect_pr(self, sect_elem: ET.Element) -> SectionProperties:
        """Parse <w:sectPr> element into SectionProperties."""
        sect = SectionProperties()
        w_cache = _W_TAG_LOCAL_CACHE

        pg_sz_elem = None
        pg_mar_elem = None
        cols_elem = None
        type_elem = None
        title_pg_seen = False
        doc_grid_elem = None
        pg_num_elem = None
        hdr_refs: list[ET.Element] = []
        ftr_refs: list[ET.Element] = []

        for child in sect_elem:
            ctag = child.tag
            local = w_cache.get(ctag)
            if local is None:
                local = _w_local_tag(ctag)
            if local == "pgSz" and pg_sz_elem is None:
                pg_sz_elem = child
            elif local == "pgMar" and pg_mar_elem is None:
                pg_mar_elem = child
            elif local == "cols" and cols_elem is None:
                cols_elem = child
            elif local == "type" and type_elem is None:
                type_elem = child
            elif local == "titlePg":
                title_pg_seen = True
            elif local == "headerReference":
                hdr_refs.append(child)
            elif local == "footerReference":
                ftr_refs.append(child)
            elif local == "docGrid" and doc_grid_elem is None:
                doc_grid_elem = child
            elif local == "pgNumType" and pg_num_elem is None:
                pg_num_elem = child
            elif local == "pgBorders":
                sect.pg_borders = _parse_border_set(child, ("top", "left", "bottom", "right"))
                pb_attrs = _local_attrs(child)
                offset_from = pb_attrs.get("offsetFrom")
                if offset_from in ("page", "text"):
                    sect.pg_borders_offset_from = offset_from
                sect.pg_borders_display = pb_attrs.get("display") or None
                sect.pg_borders_z_order = pb_attrs.get("zOrder") or None
            elif local == "lnNumType":
                ln_attrs = {
                    k: v
                    for k, v in _local_attrs(child).items()
                    if k in ("countBy", "start", "distance", "restart")
                }
                sect.ln_num = ln_attrs
            elif local == "formProt":
                sect.form_prot = _bool_val(child, True)
            elif local == "rtlGutter":
                sect.rtl_gutter = _bool_val(child, True)
            elif local == "textDirection":
                sect.text_direction = _get_w_attr(child, "val", _W_VAL) or None
            elif local == "vAlign":
                sect.v_align = _get_w_attr(child, "val", _W_VAL) or "top"
                sect.v_align_explicit = True
            elif local in _KEPT_SECT_TAGS:
                sect.kept_xml[local] = _own_xml(child)

        if pg_sz_elem is not None:
            sz_attrs = _local_attrs(pg_sz_elem)
            sect.pg_w = _twips_to_pt(sz_attrs.get("w"), 612.0)
            sect.pg_h = _twips_to_pt(sz_attrs.get("h"), 792.0)
            sect.orient = sz_attrs.get("orient", "portrait")
            sect.pg_sz_code = sz_attrs.get("code") or None
            sect.pg_sz_code_size = (sect.pg_w, sect.pg_h)

        if pg_mar_elem is not None:
            mar_attrs = _local_attrs(pg_mar_elem)
            sect.mt = _twips_to_pt(mar_attrs.get("top"), 72.0)
            sect.mb = _twips_to_pt(mar_attrs.get("bottom"), 72.0)
            sect.ml = _twips_to_pt(mar_attrs.get("left"), 90.0)
            sect.mr = _twips_to_pt(mar_attrs.get("right"), 90.0)
            sect.hdr = _twips_to_pt(mar_attrs.get("header"), 36.0)
            sect.ftr = _twips_to_pt(mar_attrs.get("footer"), 36.0)
            sect.gutter = _twips_to_pt(mar_attrs.get("gutter"), 0.0)

        if cols_elem is not None:
            children = _findall_elems(cols_elem, "col", W_NAMESPACES)
            c_attrs = _local_attrs(cols_elem)
            try:
                num = int(c_attrs.get("num", "1") or "1")
            except ValueError:
                num = 1
            space = _twips_to_pt(c_attrs.get("space", "720"))
            equal = c_attrs.get("equalWidth")
            widths: list[float] = []
            spaces: list[float] = []
            for c in children:
                ca = _local_attrs(c)
                widths.append(_twips_to_pt(ca.get("w")))
                spaces.append(max(0.0, _twips_to_pt(ca.get("space"))))
            sect.cols = ColumnsProperties(
                num=max(1, num, len(children)),
                space=max(0.0, space),
                sep=(c_attrs.get("sep", "0") or "0").lower() not in _BOOL_FALSE_LOWER,
                equal_width=(
                    not children if equal is None else equal.lower() not in _BOOL_FALSE_LOWER
                ),
                widths=widths,
                spaces=spaces,
            )

        if type_elem is not None:
            sect.sect_type = _get_w_attr(type_elem, "val", _W_VAL, "nextPage")
            sect.sect_type_explicit = True

        if title_pg_seen:
            sect.title_pg = True

        if pg_num_elem is not None:
            pn_attrs = _local_attrs(pg_num_elem)
            fmt = pn_attrs.get("fmt") or "decimal"
            start_raw = pn_attrs.get("start")
            start_val: int | None = None
            if start_raw is not None and start_raw != "":
                try:
                    start_val = int(start_raw)
                except ValueError:
                    start_val = None
            sect.pg_num = PageNumberProperties(
                fmt=fmt,
                start=start_val,
                chap_style=pn_attrs.get("chapStyle") or None,
                chap_sep=pn_attrs.get("chapSep") or None,
                fmt_explicit=bool(pn_attrs.get("fmt")),
            )
            sect.pg_num_explicit = True

        # Header and Footer References
        refs: dict[str, dict[str, str]] = {"hdr": {}, "ftr": {}}
        for hdr_ref in hdr_refs:
            ha = _local_attrs(hdr_ref)
            r_type = ha.get("type", "default")
            r_id = ha.get("id") or ha.get("rid")
            if r_id:
                refs["hdr"][r_type] = r_id
        for ftr_ref in ftr_refs:
            fa = _local_attrs(ftr_ref)
            r_type = fa.get("type", "default")
            r_id = fa.get("id") or fa.get("rid")
            if r_id:
                refs["ftr"][r_type] = r_id
        sect.refs = refs

        # Document grid
        if doc_grid_elem is not None:
            sect.doc_grid = parse_doc_grid(_local_attrs(doc_grid_elem))
        else:
            sect.doc_grid = DocGridProperties(type="none", line_pitch=15.6)

        return sect

    def _parse_headers_footers(self) -> None:
        """Parse referenced header and footer stories into doc.hf."""
        # Map r_id -> final kind (last-wins semantics while avoiding duplicate part parses)
        unique_refs: dict[str, str] = {}
        for kind in ("hdr", "ftr"):
            for r_id in self.doc.sect.refs.get(kind, {}).values():
                unique_refs[r_id] = kind

        # Check section references inside paragraphs
        for block in self.doc.main.blocks:
            if isinstance(block, Paragraph) and block.sect:
                for kind in ("hdr", "ftr"):
                    for r_id in block.sect.refs.get(kind, {}).values():
                        unique_refs[r_id] = kind

        for r_id, kind in unique_refs.items():
            if r_id in self.rels:
                rel = self.rels[r_id]
                part_path = rel.target.lstrip("/")
                if not part_path.startswith("word/"):
                    part_path = f"word/{part_path}"
                if self.pkg.has_part(part_path):
                    try:
                        hf_rels_list = self.pkg.get_relationships(part_path)
                        saved_rels = self.cur_rels
                        self.cur_rels = {r.id: r for r in hf_rels_list}
                        try:
                            root = self._read_story_root(part_path)
                            hf_blocks: list[Paragraph | Table] = []
                            self._collect_story_blocks(root, hf_blocks)
                            if not hf_blocks:
                                hf_blocks.append(Paragraph(r_pr=_new_r_pr()))
                            self.doc.hf[r_id] = Story(
                                kind="header" if kind == "hdr" else "footer",
                                blocks=hf_blocks,
                                source_part=part_path,
                            )
                        finally:
                            self.cur_rels = saved_rels
                    except Exception:
                        logger.warning(
                            "Could not read the header or footer part %s", part_path, exc_info=True
                        )

    def _parse_number_mark(self, note: ET.Element) -> RunProperties | bool:
        """The formatting of the note's own number in its text, or False without one (#962)."""
        mark = next(note.iter("{*}footnoteRef", "{*}endnoteRef"), None)
        if mark is None:
            return False
        r_pr_elem = _find_elem(mark.getparent(), "rPr", W_NAMESPACES)
        return self._parse_r_pr(r_pr_elem) if r_pr_elem is not None else _new_r_pr()

    def _parse_footnotes(self) -> None:
        """Parse word/footnotes.xml into doc.fn."""
        fn_path = self._rel_target("footnotes") or "word/footnotes.xml"
        if not self.pkg.has_part(fn_path):
            return

        try:
            root = self._read_story_root(fn_path)
            for fn in root:
                if _local_tag(fn) != "footnote":
                    continue
                fn_type = _get_attr(fn, "type", "normal")
                if fn_type in _NOTE_SPECIALS:
                    self.doc.keep.setdefault("fn_special", {})[_get_attr(fn, "id")] = _own_xml(fn)
                    separator = self._parse_note_separator(fn, fn_type)
                    if separator is not None:
                        self.doc.note_separators[fn_type] = separator
                    continue
                fn_id = _get_attr(fn, "id")
                if not fn_id:
                    continue
                blocks: list[Paragraph | Table] = []
                self._collect_story_blocks(fn, blocks)
                if not blocks:
                    blocks.append(Paragraph())
                self.doc.fn[fn_id] = Story(
                    kind="footnote", blocks=blocks, number_mark=self._parse_number_mark(fn)
                )
        except Exception:
            logger.warning("Could not read the footnotes part %s", fn_path, exc_info=True)

    def _parse_note_separator(self, note: ET.Element, kind: str) -> NoteSeparator | None:
        """A footnote separator that holds text; None for Word's own, which is only a rule."""
        if not any(_local_tag(el) == "t" and (el.text or "").strip() for el in note.iter()):
            return None
        separator = NoteSeparator()
        self._collect_story_blocks(note, separator.blocks)
        paras = [el for el in note if _local_tag(el) in ("p", "tbl")]
        with_rule = (
            i for i, el in enumerate(paras) if any(_local_tag(c) == kind for c in el.iter())
        )
        rule_at = next(with_rule, None)
        if rule_at is not None and separator.blocks:
            separator.rule_at = min(rule_at, len(separator.blocks) - 1)
        return separator

    def _parse_endnotes(self) -> None:
        """Parse word/endnotes.xml into doc.en."""
        en_path = self._rel_target("endnotes") or "word/endnotes.xml"
        if not self.pkg.has_part(en_path):
            return

        try:
            root = self._read_story_root(en_path)
            for en in root:
                if _local_tag(en) != "endnote":
                    continue
                en_type = _get_attr(en, "type", "normal")
                if en_type in _NOTE_SPECIALS:
                    self.doc.keep.setdefault("en_special", {})[_get_attr(en, "id")] = _own_xml(en)
                    continue
                en_id = _get_attr(en, "id")
                if not en_id:
                    continue
                blocks: list[Paragraph | Table] = []
                self._collect_story_blocks(en, blocks)
                if not blocks:
                    blocks.append(Paragraph())
                self.doc.en[en_id] = Story(
                    kind="endnote", blocks=blocks, number_mark=self._parse_number_mark(en)
                )
        except Exception:
            logger.warning("Could not read the endnotes part %s", en_path, exc_info=True)

    def _parse_sources(self) -> None:
        """Read the sources the document cites (#986)."""
        assert self.pkg is not None
        found = read_sources(self.pkg, self.main_path)
        if found is not None:
            part, self.doc.bibliography = found
            self.doc.keep["sources_part"] = (part, list(self.doc.bibliography.sources))

    def _parse_comments(self) -> None:
        """Parse word/comments.xml and word/commentsExtended.xml into doc.comments."""
        cm_path = self._rel_target("comments") or "word/comments.xml"
        if not self.pkg.has_part(cm_path):
            return

        ex_parent_by_para: dict[str, str] = {}
        ex_path = self._rel_target("commentsExtended") or "word/commentsExtended.xml"
        if self.pkg.has_part(ex_path):
            try:
                ex_root = ET.fromstring(self.pkg.read_part(ex_path))
                for ex in ex_root:
                    if _local_tag(ex) != "commentEx":
                        continue
                    pid = _get_attr(ex, "paraId")
                    ppid = _get_attr(ex, "paraIdParent")
                    if pid and ppid:
                        ex_parent_by_para[pid] = ppid
            except Exception:
                logger.debug("Could not read the extended comments part %s", ex_path, exc_info=True)

        para_owner: dict[str, str] = {}
        comment_para_ids: dict[str, list[str]] = {}
        try:
            root = self._read_story_root(cm_path)
            for cm in root:
                if _local_tag(cm) != "comment":
                    continue
                cm_id = _get_attr(cm, "id")
                if cm_id is None:
                    continue
                cid_str = str(cm_id)
                author = _get_attr(cm, "author", "Unknown") or "Unknown"
                initials = _get_attr(cm, "initials", "") or ""
                date = _get_attr(cm, "date", "") or ""
                pids: list[str] = []
                for elem in cm.iter():
                    if _local_tag(elem) == "p":
                        pid = _get_attr(elem, "paraId")
                        if pid:
                            para_owner[pid] = cid_str
                            pids.append(pid)
                comment_para_ids[cid_str] = pids

                blocks: list[Paragraph | Table] = []
                self._collect_story_blocks(cm, blocks)
                if not blocks:
                    blocks.append(Paragraph())
                story = Story(
                    kind="cmt",
                    blocks=blocks,
                    id=cid_str,
                    author=author,
                    initials=initials,
                    date=date,
                )
                self.doc.comments[cid_str] = story

            for cid_str, pids in comment_para_ids.items():
                for pid in pids:
                    parent_para = ex_parent_by_para.get(pid)
                    if parent_para and parent_para in para_owner:
                        self.doc.comments[cid_str].parent_id = para_owner[parent_para]
                        break
        except Exception:
            logger.warning("Could not read the comments part %s", cm_path, exc_info=True)

        self.doc.keep["comments_part"] = cm_path
        self.doc.keep["comments_snapshot"] = comments_signature(self.doc.comments)

    def _parse_drawing(
        self,
        elem: ET.Element,
        runs: list[RunItem],
        r_pr: RunProperties | None = None,
    ) -> None:
        """Parse <w:drawing> element containing <wp:inline> or <wp:anchor>."""
        l_cache = _LOCAL_TAG_CACHE
        container = None
        is_anchor = False
        for c in elem:
            ctag = c.tag
            c_tag = l_cache.get(ctag)
            if c_tag is None:
                c_tag = _local_tag_str(ctag)
            if c_tag == "inline":
                container = c
                is_anchor = False
                break
            elif c_tag == "anchor":
                container = c
                is_anchor = True
                break

        if container is None:
            return

        width_pt = 72.0
        height_pt = 72.0
        name = ""
        alt_text = ""
        doc_id = 0
        hidden = False
        found_extent = False
        found_doc_pr = False
        for c in container:
            ctag = c.tag
            c_tag = l_cache.get(ctag)
            if c_tag is None:
                c_tag = _local_tag_str(ctag)
            if c_tag == "extent" and not found_extent:
                e_attrs = _local_attrs(c)
                width_pt = _emu_to_pt(e_attrs.get("cx"), 72.0)
                height_pt = _emu_to_pt(e_attrs.get("cy"), 72.0)
                found_extent = True
                if found_doc_pr:
                    break
            elif c_tag == "docPr" and not found_doc_pr:
                d_attrs = _local_attrs(c)
                name = d_attrs.get("name", "")
                hidden = d_attrs.get("hidden") in ("1", "true")
                alt_text = d_attrs.get("descr", "") or d_attrs.get("title", "")
                try:
                    doc_id = int(d_attrs.get("id", "0") or "0")
                except ValueError:
                    doc_id = 0
                found_doc_pr = True
                if found_extent:
                    break

        float_pr = None
        if is_anchor:
            float_pr = self._parse_float_properties(container)

        raw_xml = normalize_strict_namespaces(ET.tostring(elem, encoding="unicode"))
        shape = self._parse_drawing_shape(container, width_pt, height_pt)
        if shape is not None:
            shape.id = doc_id
            shape.name = name or shape.name
            shape.alt_text = alt_text or name or "Shape"
            shape.float_pr = float_pr
            shape.r_pr = r_pr if r_pr is not None else _new_r_pr()
            shape.raw_xml = raw_xml
            shape.hidden = hidden
            if isinstance(shape, ShapeItem) and shape.autofit == "shape" and is_vertical(shape):
                self._fit_text_shapes.append(shape)
            shadow = _outer_shadow(container, self.theme_colors)
            if shadow is not None and isinstance(shape, ShapeItem):
                if not isinstance(shape.raw_data, dict):
                    shape.raw_data = {}
                shape.raw_data["shadow"] = shadow
            runs.append(shape)
            return

        rels = self.cur_rels if self.cur_rels else self.rels
        image_part = ""
        crop = Crop()
        rotation = 0.0
        flip_h = flip_v = False
        brightness = contrast = 0.0
        mode = "auto"

        for gd in container.iter():
            gtag = gd.tag
            tag = l_cache.get(gtag)
            if tag is None:
                tag = _local_tag_str(gtag)
            if tag == "blip":
                b_attrs = _local_attrs(gd)
                r_id = b_attrs.get("embed") or b_attrs.get("link")
                if r_id and r_id in rels:
                    rel = rels[r_id]
                    t = rel.target.lstrip("/")
                    if not t.startswith("word/") and not t.startswith("docProps/"):
                        t = f"word/{t}"
                    image_part = t
            elif tag == "srcRect":
                sr_attrs = _local_attrs(gd)
                crop_l = float(sr_attrs.get("l", "0") or "0") / 100000.0
                crop_t = float(sr_attrs.get("t", "0") or "0") / 100000.0
                crop_r = float(sr_attrs.get("r", "0") or "0") / 100000.0
                crop_b = float(sr_attrs.get("b", "0") or "0") / 100000.0
                crop = Crop(left=crop_l, top=crop_t, right=crop_r, bottom=crop_b)
            elif tag == "xfrm":
                rot_str = _get_attr(gd, "rot")
                if rot_str:
                    try:
                        rotation = float(rot_str) / 60000.0
                    except ValueError:
                        rotation = 0.0
                flip_h = _get_attr(gd, "flipH") in ("1", "true")
                flip_v = _get_attr(gd, "flipV") in ("1", "true")
            elif tag == "lum":
                lum = _local_attrs(gd)
                brightness = _pct_attr(lum.get("bright"))
                contrast = _pct_attr(lum.get("contrast"))
            elif tag == "grayscl":
                mode = "gray"
            elif tag == "biLevel":
                mode = "bw"
            elif tag == "txbxContent":
                pass

        if mode == "auto" and abs(brightness - 0.7) < 0.01 and abs(contrast + 0.7) < 0.01:
            mode, brightness, contrast = "washout", 0.0, 0.0
        pic = PictureItem(
            id=doc_id,
            name=name,
            width=width_pt,
            height=height_pt,
            rotation=rotation,
            flip_h=flip_h,
            flip_v=flip_v,
            float_pr=float_pr,
            r_pr=r_pr if r_pr is not None else _new_r_pr(),
            image_part=image_part,
            alt_text=alt_text or name or "Embedded Object",
            crop=crop,
            raw_xml=raw_xml,
            brightness=brightness,
            contrast=contrast,
            grayscale=mode == "gray",
            washout=mode == "washout",
        )
        extra: dict[str, Any] = {}
        if mode != "auto":
            extra["color_mode"] = mode
        shadow = _outer_shadow(container, self.theme_colors)
        if shadow is not None:
            extra["shadow"] = shadow
        if extra:
            pic.raw_data = {**(pic.raw_data or {}), **extra}
        pic.hidden = hidden
        glow = _glow(container, self.theme_colors)
        if glow is not None:
            pic.raw_data = {**(pic.raw_data or {}), "glow": glow}
        border = _picture_border(container, self.theme_colors)
        if border is not None:
            pic.line = border  # type: ignore[attr-defined]
        runs.append(pic)

    def _blip_part(self, pic: ET.Element) -> str:
        """Resolve the package part of the first ``a:blip`` below ``pic`` ("" if none)."""
        rels = self.cur_rels if self.cur_rels else self.rels
        l_cache = _LOCAL_TAG_CACHE
        for gd in pic.iter():
            gtag = gd.tag
            tag = l_cache.get(gtag)
            if tag is None:
                tag = _local_tag_str(gtag)
            if tag != "blip":
                continue
            b_attrs = _local_attrs(gd)
            r_id = b_attrs.get("embed") or b_attrs.get("link")
            if r_id and r_id in rels:
                t = rels[r_id].target.lstrip("/")
                if not t.startswith("word/") and not t.startswith("docProps/"):
                    t = f"word/{t}"
                return t
        return ""

    def _parse_drawing_shape(
        self, container: ET.Element, width_pt: float, height_pt: float
    ) -> ShapeItem | ChartItem | None:
        """Return the item for ``wps:wsp`` / ``wpg:wgp`` / ``wpc:wpc`` / chart / SmartArt data."""
        l_cache = _LOCAL_TAG_CACHE
        graphic_data = None
        for gd in container.iter():
            gtag = gd.tag
            tag = l_cache.get(gtag)
            if tag is None:
                tag = _local_tag_str(gtag)
            if tag == "graphicData":
                graphic_data = gd
                break
        if graphic_data is None:
            return None
        content = next(iter(graphic_data), None)
        if content is None:
            return None
        kind = _local_tag_str(content.tag)
        try:
            if kind == "chart":
                return self._parse_chart_frame(content, width_pt, height_pt)
            if kind == "relIds":
                return self._parse_smartart_frame(content, width_pt, height_pt)
            if kind == "wsp":
                return parse_wsp(
                    content,
                    width_pt,
                    height_pt,
                    self.theme_colors,
                    self._collect_shape_blocks,
                    media_resolver=self._resolve_rel_bytes,
                    theme_fmt=self.theme_fmt,
                )
            if kind in ("wgp", "wpc"):
                return parse_group(
                    content,
                    width_pt,
                    height_pt,
                    self.theme_colors,
                    self._collect_shape_blocks,
                    self._blip_part,
                    media_resolver=self._resolve_rel_bytes,
                    theme_fmt=self.theme_fmt,
                    resolve_frame=self._parse_drawing_shape,
                )
        except Exception:
            return None
        return None

    def _resolve_rel_bytes(self, r_id: str) -> bytes | None:
        if self.pkg is None or not r_id:
            return None
        part = self._rel_part(r_id)
        if not part or not self.pkg.has_part(part):
            return None
        try:
            return self.pkg.read_part(part)
        except Exception:
            return None

    def _rel_part(self, r_id: str | None) -> str:
        """Package path of an internal relationship target of the current part ("" if none)."""
        rels = self.cur_rels if self.cur_rels else self.rels
        rel = rels.get(r_id or "")
        if rel is None or getattr(rel, "target_mode", "Internal") != "Internal":
            return ""
        t = rel.target.lstrip("/")
        if not t.startswith("word/") and not t.startswith("docProps/"):
            t = f"word/{t}"
        return t

    def _read_xml_part(self, path: str) -> str | None:
        """Read a package part as text with Strict namespaces normalized (None if unreadable)."""
        if not path or not self.pkg.has_part(path):
            return None
        try:
            raw = self.pkg.read_part(path)
            text = raw.decode("utf-8", errors="ignore") if isinstance(raw, bytes) else str(raw)
            return normalize_strict_namespaces(text)
        except Exception:
            return None

    def _read_related(self, part: str, r_id: str) -> bytes | None:
        """What relationship ``r_id`` of ``part`` leads to in the package (None if nothing)."""
        rels = self.pkg.get_relationships(part)
        rel = next((r for r in rels if r.id == r_id and not r.is_external), None)
        path = rel.resolve_target(part) if rel is not None else ""
        return self.pkg.read_part(path) if path and self.pkg.has_part(path) else None

    def _parse_chart_frame(
        self, content: ET.Element, width_pt: float, height_pt: float
    ) -> ChartItem | None:
        """``c:chart r:id`` -> :class:`ChartItem` (None keeps the picture fallback)."""
        chart_part = self._rel_part(_get_attr(content, "id"))
        xml_text = self._read_xml_part(chart_part)
        part_of = partial(self._read_related, chart_part)
        chart = read_chart(xml_text, part_of, self.theme_colors) if xml_text else None
        if chart is None:
            return None
        return ChartItem(width=width_pt, height=height_pt, chart=chart)

    def _read_diagram_part(self, content: ET.Element, name: str) -> ET.Element | None:
        """The part of a diagram that attribute ``name`` of ``dgm:relIds`` leads to."""
        text = self._read_xml_part(self._rel_part(_get_attr(content, name)))
        try:
            return ET.fromstring(text) if text else None
        except ET.ParseError:
            logger.debug("Ignoring a malformed SmartArt part", exc_info=True)
            return None

    def _parse_smartart_frame(
        self, content: ET.Element, width_pt: float, height_pt: float
    ) -> ShapeItem | None:
        """``dgm:relIds`` -> group :class:`ShapeItem` from the stored diagram drawing.

        The data part names its drawing in ``dsp:dataModelExt/@relId``; otherwise the
        part's only ``diagramDrawing`` relationship is used. Without a drawing the data model
        is laid out directly.
        """
        rels = self.cur_rels if self.cur_rels else self.rels
        data_part = self._rel_part(_get_attr(content, "dm"))
        data_text = self._read_xml_part(data_part)
        data_root = None
        if data_text:
            try:
                data_root = ET.fromstring(data_text)
            except ET.ParseError:
                data_root = None
        drawing_rid = drawing_rel_id(
            data_root, [r.id for r in rels.values() if r.type.endswith("/diagramDrawing")]
        )
        drawing_part = self._rel_part(drawing_rid)
        drawing_text = self._read_xml_part(drawing_part)
        try:
            if drawing_text:
                colors_root = None
                colors_text = self._read_xml_part(self._rel_part(_get_attr(content, "cs")))
                if colors_text:
                    try:
                        colors_root = ET.fromstring(colors_text)
                    except ET.ParseError:
                        logger.debug("Ignoring malformed SmartArt colors part", exc_info=True)
                group = smartart_from_drawing(
                    ET.fromstring(drawing_text),
                    width_pt,
                    height_pt,
                    self.theme_colors,
                    smartart_text_colors(data_root, colors_root, self.theme_colors),
                    self.theme_fonts,
                    partial(self._read_related, drawing_part),
                )
                if group is not None:
                    return group
            if data_root is not None:
                layout_id = ""
                layout_text = self._read_xml_part(self._rel_part(_get_attr(content, "lo")))
                if layout_text:
                    layout_id = ET.fromstring(layout_text).get("uniqueId", "") or ""
                look = DiagramLook(
                    self._read_diagram_part(content, "cs"),
                    self._read_diagram_part(content, "qs"),
                    self.theme_fmt,
                )
                return smartart_from_data(
                    data_root,
                    layout_id,
                    width_pt,
                    height_pt,
                    self.theme_colors,
                    self.theme_fonts,
                    look,
                    partial(self._read_related, data_part),
                )
        except ET.ParseError:
            return None
        return None

    def _parse_float_properties(self, anchor: ET.Element) -> FloatProperties:
        """Parse floating layout parameters from <wp:anchor>."""
        pos_h = PositionH(rel="column", offset=0.0)
        pos_v = PositionV(rel="paragraph", offset=0.0)
        dist = WrapDist(top=0.0, bottom=0.0, left=9.0, right=9.0)
        wrap_mode = WrapMode.SQUARE
        wrap_side = WrapSide.BOTH
        wrap_polygon: list[tuple[float, float]] | None = None
        wrap_polygon_edited = False
        effect_extent = WrapDist(top=0.0, bottom=0.0, left=0.0, right=0.0)

        a_attrs = _local_attrs(anchor)
        behind = a_attrs.get("behindDoc") == "1"

        def _flag(name: str, default: bool) -> bool:
            raw = a_attrs.get(name)
            return default if raw is None else raw.strip().lower() in ("1", "true", "on")

        layout_in_cell = _flag("layoutInCell", True)
        allow_overlap = _flag("allowOverlap", True)
        locked = _flag("locked", False)
        use_simple_pos = _flag("simplePos", False)
        simple_pos = (0.0, 0.0)
        size_rel: dict[str, tuple[str, float]] = {}

        dist_t = a_attrs.get("distT")
        if dist_t is not None:
            dist.top = _emu_to_pt(dist_t)
        dist_b = a_attrs.get("distB")
        if dist_b is not None:
            dist.bottom = _emu_to_pt(dist_b)
        dist_l = a_attrs.get("distL")
        if dist_l is not None:
            dist.left = _emu_to_pt(dist_l)
        dist_r = a_attrs.get("distR")
        if dist_r is not None:
            dist.right = _emu_to_pt(dist_r)

        z_index = 0
        rel_h = a_attrs.get("relativeHeight")
        if rel_h is not None:
            try:
                z_index = int(rel_h)
            except ValueError:
                logger.debug("Ignoring malformed drawing relativeHeight", exc_info=True)

        l_cache = _LOCAL_TAG_CACHE
        anchor_children: list[ET.Element] = []
        behind_elem = None
        for c in anchor:
            ctag = c.tag
            c_tag = l_cache.get(ctag)
            if c_tag is None:
                c_tag = _local_tag_str(ctag)
            if c_tag == "behindDoc" and behind_elem is None:
                ns = _NS_CACHE.get(ctag, "")
                if not ns or ns in WP_NAMESPACES:
                    behind_elem = c
            if c_tag == "AlternateContent":
                choice = _find_elem(c, "Choice")
                if choice is None:
                    choice = _find_elem(c, "Fallback")
                if choice is not None:
                    anchor_children.extend(choice)
            else:
                anchor_children.append(c)

        if behind_elem is not None and not behind:
            behind = _bool_val(behind_elem, False)

        for c in anchor_children:
            ctag = c.tag
            c_tag = l_cache.get(ctag)
            if c_tag is None:
                c_tag = _local_tag_str(ctag)
            if c_tag == "positionH":
                pos_h.rel = _get_attr(c, "relativeFrom", "column") or "column"
                for sub in c:
                    stag = sub.tag
                    sub_tag = l_cache.get(stag)
                    if sub_tag is None:
                        sub_tag = _local_tag_str(stag)
                    if sub_tag == "align" and sub.text:
                        pos_h.align = sub.text.strip()
                    elif sub_tag == "posOffset" and sub.text:
                        pos_h.offset = _emu_to_pt(sub.text.strip())
                    elif sub_tag == "pctPosHOffset" and sub.text:
                        try:
                            pos_h.percent = float(sub.text.strip()) / 1000.0
                        except ValueError:
                            logger.debug(
                                "Ignoring malformed horizontal position percentage", exc_info=True
                            )
            elif c_tag == "positionV":
                pos_v.rel = _get_attr(c, "relativeFrom", "paragraph") or "paragraph"
                for sub in c:
                    stag = sub.tag
                    sub_tag = l_cache.get(stag)
                    if sub_tag is None:
                        sub_tag = _local_tag_str(stag)
                    if sub_tag == "align" and sub.text:
                        pos_v.align = sub.text.strip()
                    elif sub_tag == "posOffset" and sub.text:
                        pos_v.offset = _emu_to_pt(sub.text.strip())
                    elif sub_tag == "pctPosVOffset" and sub.text:
                        try:
                            pos_v.percent = float(sub.text.strip()) / 1000.0
                        except ValueError:
                            logger.debug(
                                "Ignoring malformed vertical position percentage", exc_info=True
                            )
            elif c_tag == "wrapSquare":
                wrap_mode = WrapMode.SQUARE
                ws_val = _get_attr(c, "wrapText", "bothSides")
                if ws_val == "left":
                    wrap_side = WrapSide.LEFT
                elif ws_val == "right":
                    wrap_side = WrapSide.RIGHT
                elif ws_val == "largest":
                    wrap_side = WrapSide.LARGEST
                else:
                    wrap_side = WrapSide.BOTH
            elif c_tag == "wrapTight" or c_tag == "wrapThrough":
                wrap_mode = WrapMode.TIGHT if c_tag == "wrapTight" else WrapMode.THROUGH
                ws_val = _get_attr(c, "wrapText", "bothSides")
                wrap_side = {
                    "left": WrapSide.LEFT,
                    "right": WrapSide.RIGHT,
                    "largest": WrapSide.LARGEST,
                }.get(ws_val or "", WrapSide.BOTH)
                wrap_polygon = _parse_wrap_polygon(c)
                wrap_polygon_edited = any(
                    _local_tag_str(el.tag) == "wrapPolygon"
                    and str(el.get("edited", "0")).lower() in ("1", "true", "on")
                    for el in c.iter()
                )
            elif c_tag == "wrapTopAndBottom":
                wrap_mode = WrapMode.TOP_BOTTOM
            elif c_tag == "effectExtent":
                e_attrs = _local_attrs(c)
                effect_extent = WrapDist(
                    top=_emu_to_pt(e_attrs.get("t"), 0.0),
                    bottom=_emu_to_pt(e_attrs.get("b"), 0.0),
                    left=_emu_to_pt(e_attrs.get("l"), 0.0),
                    right=_emu_to_pt(e_attrs.get("r"), 0.0),
                )
            elif c_tag == "wrapNone":
                wrap_mode = WrapMode.BEHIND if behind else WrapMode.IN_FRONT
            elif c_tag == "simplePos":
                sp_attrs = _local_attrs(c)
                simple_pos = (
                    _emu_to_pt(sp_attrs.get("x"), 0.0),
                    _emu_to_pt(sp_attrs.get("y"), 0.0),
                )
            elif c_tag in ("sizeRelH", "sizeRelV"):
                pct_tag = "pctWidth" if c_tag == "sizeRelH" else "pctHeight"
                pct_el = next((g for g in c if _local_tag_str(g.tag) == pct_tag), None)
                pct_text = (pct_el.text or "0").strip() if pct_el is not None else "0"
                try:
                    pct = float(pct_text) / 100000.0
                except ValueError:
                    logger.debug("Ignoring malformed %s percentage", c_tag, exc_info=True)
                else:
                    rel_from = _get_attr(c, "relativeFrom", "page") or "page"
                    size_rel[c_tag] = (rel_from, pct)

        return FloatProperties(
            wrap=wrap_mode,
            side=wrap_side,
            dist=dist,
            pos_h=pos_h,
            pos_v=pos_v,
            z_index=z_index,
            behind=behind,
            wrap_polygon=wrap_polygon,
            wrap_polygon_edited=wrap_polygon_edited,
            effect_extent=effect_extent,
            layout_in_cell=layout_in_cell,
            allow_overlap=allow_overlap,
            locked=locked,
            use_simple_pos=use_simple_pos,
            simple_pos=simple_pos,
            size_rel_h=size_rel.get("sizeRelH"),
            size_rel_v=size_rel.get("sizeRelV"),
        )

    def _parse_ruby(
        self,
        ruby_elem: ET.Element,
        r_pr: RunProperties | None = None,
    ) -> RubyItem:
        """Parse ``<w:ruby>`` phonetic guide into a :class:`RubyItem`."""
        pr_dict: dict[str, str] = {}
        ruby_pr = _find_elem(ruby_elem, "rubyPr", W_NAMESPACES)
        if ruby_pr is not None:
            for c in ruby_pr:
                lname = _local_tag_str(c.tag)
                val = _get_w_attr(c, "val", _W_VAL)
                if val is not None:
                    pr_dict[lname] = str(val)

        def _extract_part(part_tag: str) -> tuple[str, RunProperties]:
            part = _find_elem(ruby_elem, part_tag, W_NAMESPACES)
            if part is None:
                return "", _new_r_pr()
            texts: list[str] = []
            part_r_pr: RunProperties | None = None
            for node in part.iter():
                ntag = _local_tag_str(node.tag)
                if ntag == "r" and part_r_pr is None:
                    rp = _find_elem(node, "rPr", W_NAMESPACES)
                    if rp is not None:
                        part_r_pr = self._parse_r_pr(rp)
                elif ntag == "t" and node.text:
                    texts.append(node.text)
            return "".join(texts), part_r_pr or _new_r_pr()

        rt_text, rt_r_pr = _extract_part("rt")
        base_text, base_r_pr = _extract_part("rubyBase")
        return RubyItem(
            base=base_text,
            rt=rt_text,
            base_r_pr=base_r_pr,
            rt_r_pr=rt_r_pr,
            pr=pr_dict,
            r_pr=r_pr if r_pr is not None else _new_r_pr(),
        )

    @staticmethod
    def _share_out_pict(elem: ET.Element, owners: list[ET.Element], objects: list[Any]) -> None:
        """Give each object of a ``w:pict`` with several of them markup of its own.

        With the whole of it, every one of them would save all the others again (#1133).
        """
        places = [list(elem).index(o) if o.getparent() is elem else -1 for o in owners]
        if -1 in places:
            return
        for k, (place, item) in enumerate(zip(places, objects, strict=True)):
            own = copy.deepcopy(elem)
            for i, child in enumerate(list(own)):
                tag = _local_tag_str(child.tag)
                if i != place and (i in places or (k and tag != "shapetype")):
                    own.remove(child)
            item.raw_xml = normalize_strict_namespaces(ET.tostring(own, encoding="unicode"))

    def _vml_image(self, shape: ET.Element) -> tuple[str, str]:
        """The part and the alternative text of the picture a VML shape shows."""
        rels = self.cur_rels if self.cur_rels else self.rels
        l_cache = _LOCAL_TAG_CACHE
        image_part = ""
        alt_text = ""
        for child in shape.iter():
            ctag = child.tag
            c_tag = l_cache.get(ctag)
            if c_tag is None:
                c_tag = _local_tag_str(ctag)
            if c_tag == "imagedata" or (child is shape and c_tag == "image"):
                im_attrs = _local_attrs(child)
                # r:id is usual; files converted from older Word formats carry
                # the relationship in o:relid (or r:pict) instead.
                r_id = next(
                    (
                        im_attrs[k]
                        for k in ("id", "relid", "pict", "href")
                        if im_attrs.get(k) in rels
                    ),
                    None,
                )
                if r_id and r_id in rels:
                    rel = rels[r_id]
                    t = rel.target.lstrip("/")
                    if not t.startswith("word/") and not t.startswith("docProps/"):
                        t = f"word/{t}"
                    image_part = t
                alt_text = im_attrs.get("title", "") or _get_attr(shape, "alt", "")
        return image_part, alt_text

    def _parse_vml_pict(
        self,
        elem: ET.Element,
        runs: list[RunItem],
        r_pr: RunProperties | None = None,
    ) -> None:
        """Parse legacy VML <w:pict> or <w:object> image and shape elements."""
        raw_xml = normalize_strict_namespaces(ET.tostring(elem, encoding="unicode"))
        start_len = len(runs)
        dxa_orig = _get_attr(elem, "dxaOrig")
        dya_orig = _get_attr(elem, "dyaOrig")
        fallback_w = float(dxa_orig) / 20.0 if dxa_orig and str(dxa_orig).isdigit() else 72.0
        fallback_h = float(dya_orig) / 20.0 if dya_orig and str(dya_orig).isdigit() else 72.0
        l_cache = _LOCAL_TAG_CACHE
        # A group may define the types of its shapes, which are read together with it.
        for shapetype in elem.iter(f"{{{NS_V}}}shapetype"):
            self._vml_shapetypes[_get_attr(shapetype, "id") or ""] = shapetype
        # What a parsed shape already owns: the shapes of a group, the content of a text box.
        # The elements themselves, as lxml makes new objects for them on every walk (#1133).
        nested: set[ET.Element] = set()
        owners: list[ET.Element] = []  # the element of each object read, in order
        for shape in elem.iter():
            if shape in nested:
                continue
            stag = shape.tag
            tag = l_cache.get(stag)
            if tag is None:
                tag = _local_tag_str(stag)
            if tag in _VML_SHAPE_TAGS:
                style_str = _get_attr(shape, "style", "")
                props = self._parse_vml_style(style_str)

                image_part, alt_text = self._vml_image(shape)
                float_pr = None
                if (
                    props.get("position") == "absolute"
                    or "margin-left" in props
                    or "margin-top" in props
                ):
                    float_pr = vml_float_properties(props, shape)

                if is_vml_shape(shape):
                    vml_shape = parse_vml_shape(
                        shape,
                        props.get("width", fallback_w),
                        props.get("height", fallback_h),
                        self._collect_story_blocks,
                        _get_attr,
                        self._vml_shapetypes,
                        lambda el: self._vml_image(el)[0],
                        self._resolve_rel_bytes,
                    )
                    vml_shape.float_pr = float_pr
                    if float_pr is not None and vml_shape.raw_data.pop("vml_hr", None):
                        # Beside the text there is no line to fill (#1300).
                        vml_shape.width = props.get("width", fallback_w)
                    vml_shape.r_pr = r_pr if r_pr is not None else _new_r_pr()
                    vml_shape.raw_xml = raw_xml
                    vml_shape.hidden = props.get("visibility") == "hidden"
                    if vml_shape.autofit == "shape":
                        self._fit_text_shapes.append(vml_shape)
                    runs.append(vml_shape)
                    owners.append(shape)
                    nested.update(d for d in shape.iter() if d is not shape)
                    continue

                pic = PictureItem(
                    width=props.get("width", fallback_w),
                    height=props.get("height", fallback_h),
                    rotation=vml_rotation_deg(str(props.get("rotation", ""))),
                    float_pr=float_pr,
                    r_pr=r_pr if r_pr is not None else _new_r_pr(),
                    image_part=image_part,
                    alt_text=alt_text,
                    raw_xml=raw_xml,
                )
                pic.hidden = props.get("visibility") == "hidden"
                runs.append(pic)
                owners.append(shape)

        if len(runs) - start_len > 1:
            self._share_out_pict(elem, owners, runs[start_len:])

        # If no specific shape matched inside <w:pict>, retain the entire pict raw XML
        # in a fallback PictureItem
        if len(runs) == start_len:
            pic = PictureItem(
                width=0.0,
                height=0.0,
                r_pr=r_pr if r_pr is not None else _new_r_pr(),
                raw_xml=raw_xml,
            )
            # A v:shapetype only declares a type for later shapes and draws nothing (#1224).
            if all(
                _local_tag_str(child.tag) == "shapetype"
                for child in elem
                if isinstance(child.tag, str)
            ):
                pic.empty_container = True
            runs.append(pic)

    def _parse_vml_style(self, style_str: str) -> dict[str, Any]:
        """Parse a VML CSS style string; length properties become numbers in points.

        Units pt, in, px, cm, mm, pc and emu are converted. A unitless length is a
        CSS pixel. Lengths that cannot be parsed are dropped, so only numbers reach
        layout arithmetic. Other unitless values (z-index, rotation) stay numbers and
        keywords (position, mso-position-*) stay strings.
        """
        res: dict[str, Any] = {}
        for part in style_str.split(";"):
            if ":" not in part:
                continue
            k, v = part.split(":", 1)
            k = k.strip().lower()
            v = v.strip()
            if k in VML_LENGTH_KEYS:
                length = vml_css_length_pt(v)
                if length is None:
                    logger.debug("Ignoring malformed VML length %s:%s", k, v)
                else:
                    res[k] = length
                continue
            try:
                res[k] = float(v)
            except ValueError:
                res[k] = v
        return res


def _copy_styles(styles: dict[str, Style]) -> dict[str, Style]:
    """An independent copy of the style definitions, which are plain data.

    Pickling does what ``copy.deepcopy`` does several times faster, which counts in a file
    with megabytes of table styles (#960).
    """
    try:
        return pickle.loads(pickle.dumps(styles, pickle.HIGHEST_PROTOCOL))
    except (pickle.PicklingError, TypeError, AttributeError):
        logger.debug("A style holds more than plain data; copying it field by field", exc_info=True)
        return copy.deepcopy(styles)


def _story_root(data: bytes) -> ET.Element:
    """Parse a story part (body, header, notes, comments), flattening absurdly deep tables.

    Tables nested deeper than Quire keeps (see ``deep_tables``) are unwrapped first, so
    a part libxml2 would refuse as too deep, or that would exhaust the reader's
    recursion, still opens with its text (#756).
    """
    from atboffice.modules.writer.io.deep_tables import flatten_deep_tables, might_be_too_deep

    if might_be_too_deep(data):
        flat = flatten_deep_tables(data)
        if flat != data:
            logger.warning("Tables nested too deeply to lay out were opened as plain cells")
            data = flat
    return ET.fromstring(data)


def _custom_note_mark(el: ET.Element | None) -> str:
    """Text of the custom footnote mark element that follows a note reference."""
    if el is None:
        return ""
    tag = _local_tag_str(el.tag)
    if tag == "t":
        return el.text or ""
    if tag == "sym":
        attrs = _local_attrs(el)
        try:
            code = int(attrs.get("char", ""), 16)
        except ValueError:
            return ""
        from atboffice.modules.writer.layout.portions import map_symbol_char

        return map_symbol_char(chr(code), attrs.get("font", "Symbol"))
    return ""


@paused_gc()
def read_docx(source: str | Path | bytes | io.BytesIO) -> Document:
    """Convenience function to read a DOCX/DOCM file or buffer into Document."""
    if isinstance(source, (str, Path)):
        pkg = SourcePackage.open(source)
    elif isinstance(source, bytes):
        pkg = SourcePackage.from_bytes(source)
    elif isinstance(source, io.BytesIO):
        pkg = SourcePackage.from_bytes(source.getvalue())
    else:
        raise TypeError(f"Unsupported source type: {type(source)}")

    reader = DocxReader(pkg)
    return reader.read()


def _background_screen_size(bg_elem: Any) -> tuple[float, float] | None:
    """``o:targetscreensize`` of the ``v:background`` inside ``w:background``, if any."""
    for child in bg_elem:
        if _local_tag_str(child.tag) != "background":
            continue
        for key, value in child.attrib.items():
            if _local_tag_str(key) != "targetscreensize":
                continue
            try:
                w_str, h_str = value.split(",", 1)
                w, h = float(w_str), float(h_str)
            except ValueError:
                return None
            return (w, h) if w > 0 and h > 0 else None
    return None
