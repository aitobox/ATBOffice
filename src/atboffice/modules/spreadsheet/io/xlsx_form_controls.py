# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Worksheet form controls (#637): Form Control buttons, check boxes and option
buttons from the sheet's legacy VML drawing, and ActiveX check boxes, option buttons
and command buttons whose VML shape is only a picture placeholder.

Excel draws these from the VML ``x:ClientData`` (``ObjectType`` Button / Checkbox /
Radio / Label / GBox) or from the ActiveX part's properties; the DrawingML copy in
``xl/drawings`` is hidden. The controls are read for display only: the original VML,
``ctrlProps`` and ``activeX`` parts stay in the package and are written back as read.

Embedded and linked OLE objects are shown the same way, by the preview picture of their
VML shape (#1192).
"""

from __future__ import annotations

import html
import logging
import mimetypes
import posixpath
import re
import zipfile
from typing import Any

from atboffice.modules.spreadsheet.io.oforms import MorphData, ole_color, parse_morph_data
from atboffice.modules.spreadsheet.io.xlsx_comments import notes_rel_id, vml_text
from atboffice.modules.spreadsheet.models.floating_object import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

# VML ClientData ObjectType -> FloatingObject kind
_VML_KINDS = {
    "Button": "formButton",
    "Checkbox": "formCheckbox",
    "Radio": "formRadio",
    "Label": "formLabel",
    "GBox": "formGroup",
}
# ActiveX (Microsoft Forms 2.0 and common controls) class ids -> FloatingObject kind
_ACTIVEX_KINDS = {
    "{8BD21D40-EC42-11CE-9E0D-00AA006002F3}": "formCheckbox",
    "{8BD21D50-EC42-11CE-9E0D-00AA006002F3}": "formRadio",
    "{D7053240-CE69-11CD-A777-00DD01143C57}": "formButton",
    "{978C9E23-D4B0-11CE-BF2D-00AA003F40D0}": "formLabel",
    "{8BD21D60-EC42-11CE-9E0D-00AA006002F3}": "formToggle",
    "{8BD21D20-EC42-11CE-9E0D-00AA006002F3}": "formListBox",
    "{8BD21D30-EC42-11CE-9E0D-00AA006002F3}": "formComboBox",
    "{8BD21D10-EC42-11CE-9E0D-00AA006002F3}": "formTextBox",
    "{DFD181E0-5E2F-11CE-A449-00AA004A803D}": "formScrollBar",
    "{79176FB0-B7F2-11CE-97EF-00AA006D2776}": "formSpin",
    "{6E182020-F460-11CE-9BCD-00AA00608E01}": "formGroup",  # Frame
    "{4C599241-6926-101B-9992-00000B65C6F9}": "formImage",
    "{F08DF954-8592-11D1-B16A-00C0F0283628}": "formSlider",  # MSComctlLib.Slider.2
    "{373FF7F0-EB8B-11CD-8820-08002B2F4F5A}": "formSlider",  # MSComctlLib.Slider.1
}
# Controls whose caption is their text (others show no caption).
_CAPTIONED = {"formCheckbox", "formRadio", "formButton", "formLabel", "formToggle", "formGroup"}
# Controls that are on or off, and those whose background is painted (#1220).
_SWITCHES = {"formCheckbox", "formRadio", "formToggle"}
_FILLED = {"formCheckbox", "formRadio"}
_ASCII_RUN = re.compile(rb"[A-Za-z][\x20-\x7e]{1,}")

_SHAPE_RE = re.compile(r"<v:shape\b([^>]*)>([\s\S]*?)</v:shape>", re.IGNORECASE)
_LINE_RE = re.compile(r"<v:line\b([^>]*?)(?:/>|>([\s\S]*?)</v:line>)", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")
_TEXTBOX_RE = re.compile(r"<v:textbox\b[^>]*>([\s\S]*?)</v:textbox>", re.IGNORECASE)
_TEXT_ALIGN_RE = re.compile(r"\btext-align\s*:\s*(\w+)", re.IGNORECASE)
_CAPTION_TAG_RE = re.compile(r"<(/?)(font|strike|b|i|u|s)\b(?![^>]*/>)", re.IGNORECASE)
_FONT_ATTR_RE = re.compile(
    r"""\b(face|size|color)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.IGNORECASE
)
_CAPTION_MARKS = {
    "text_bold": ("b",),
    "text_italic": ("i",),
    "text_underline": ("u",),
    "text_strike": ("s", "strike"),
}


def _rels(zip_file: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """``rId -> (type suffix, resolved target)`` for a part."""
    folder, name = posixpath.split(part)
    rels_path = posixpath.join(folder, "_rels", name + ".rels")
    if rels_path not in zip_file.namelist():
        return {}
    try:
        root = ET.fromstring(zip_file.read(rels_path))
    except ET.ParseError:
        return {}
    out: dict[str, tuple[str, str]] = {}
    for rel in root:
        target = rel.get("Target") or ""
        if rel.get("TargetMode") == "External" or not target:
            continue
        resolved = (
            target.lstrip("/")
            if target.startswith("/")
            else posixpath.normpath(posixpath.join(folder, target))
        )
        out[rel.get("Id") or ""] = ((rel.get("Type") or "").rsplit("/", 1)[-1], resolved)
    return out


def _tag(body: str, name: str) -> str | None:
    m = re.search(rf"<x:{name}\s*>([\s\S]*?)</x:{name}>", body, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    if re.search(rf"<x:{name}\s*/>", body, re.IGNORECASE):
        return ""
    return None


def _anchor(raw: str | None) -> tuple[CellAnchorPoint, CellAnchorPoint] | None:
    """``x:Anchor``: left column, offset, top row, offset, right column, offset, bottom
    row, offset, with the offsets in pixels."""
    if not raw:
        return None
    try:
        nums = [int(v.strip()) for v in raw.split(",")]
    except ValueError:
        return None
    if len(nums) != 8:
        return None
    lc, lo, tr, to, rc, ro, br, bo = nums
    return (
        CellAnchorPoint(col=lc, col_off=lo, row=tr, row_off=to),
        CellAnchorPoint(col=rc, col_off=ro, row=br, row_off=bo),
    )


def _px(raw: str | None) -> float | None:
    """A VML style length in pixels; unitless lengths are pixels."""
    if not raw:
        return None
    raw = raw.strip()
    scale = {"pt": 4 / 3, "in": 96.0, "px": 1.0, "cm": 96 / 2.54, "mm": 96 / 25.4}
    for unit, factor in scale.items():
        if raw.endswith(unit):
            raw, mult = raw[: -len(unit)], factor
            break
    else:
        mult = 1.0
    try:
        return float(raw) * mult
    except ValueError:
        return None


def _style_rect(attrs: str) -> tuple[int, int, int, int] | None:
    """Sheet pixel frame from a shape's CSS style, for shapes without ``x:Anchor``."""
    m = re.search(r"style='([^']*)'|style=\"([^\"]*)\"", attrs)
    if not m:
        return None
    css: dict[str, str] = {}
    for decl in (m.group(1) or m.group(2) or "").split(";"):
        key, _, value = decl.partition(":")
        css[key.strip().lower()] = value.strip()
    x = _px(css.get("left")) or 0.0
    y = _px(css.get("top")) or 0.0
    x += _px(css.get("margin-left")) or 0.0
    y += _px(css.get("margin-top")) or 0.0
    w, h = _px(css.get("width")), _px(css.get("height"))
    if not w or not h:
        return None
    return (round(x), round(y), max(4, round(w)), max(4, round(h)))


def _caption_style(body: str) -> dict[str, Any]:
    """How a control's caption is written, as :class:`FloatingObject` attributes (#1085).

    The caption is ``<font face size color>`` with ``b``, ``i``, ``u`` and ``s`` or
    ``strike`` inside, the size in twentieths of a point. A caption in several fonts takes
    that of its first text; what the file leaves out is left out here too.
    """
    m = _TEXTBOX_RE.search(body)
    if not m:
        return {}
    fonts: list[str] = []
    marks: list[str] = []
    for part in _TAG_SPLIT_RE.split(m.group(1)):
        tag = _CAPTION_TAG_RE.match(part)
        if tag is None:
            if not part.startswith("<") and html.unescape(part).strip():
                break  # the first text
            continue
        name = tag.group(2).lower()
        stack = fonts if name == "font" else marks
        if not tag.group(1):
            stack.append(part if name == "font" else name)
        elif name == "font" and fonts:
            fonts.pop()
        elif name in marks:
            marks.remove(name)
    else:
        return {}  # no text at all
    style: dict[str, Any] = {
        attr: True for attr, names in _CAPTION_MARKS.items() if any(n in marks for n in names)
    }
    attrs = {k.lower(): a or b or c for f in fonts for k, a, b, c in _FONT_ATTR_RE.findall(f)}
    if face := html.unescape(attrs.get("face", "")).strip():
        style["font_family"] = face
    if (size := attrs.get("size", "")).isdigit() and int(size) >= 20:
        style["font_size"] = min(409, round(int(size) / 20))
    if re.fullmatch(r"#[0-9a-fA-F]{6}", color := attrs.get("color", "")):
        style["text_color"] = color.upper()
    return style


def _caption_place(body: str) -> tuple[str, str]:
    """Where the caption of a check box or option button is, across and down (#1235).

    ``x:TextHAlign`` comes before the ``text-align`` of the text. What the file leaves out is
    at the left and in the middle, as is what Ledger does not draw, such as justified text.
    """
    across = (_tag(body, "TextHAlign") or "").lower()
    if not across:
        box = _TEXTBOX_RE.search(body)
        style = _TEXT_ALIGN_RE.search(box.group(1)) if box else None
        across = style.group(1).lower() if style else ""
    down = (_tag(body, "TextVAlign") or "").lower()
    return (
        across if across in ("center", "right") else "left",
        down if down in ("top", "bottom") else "center",
    )


def _textbox_text(body: str) -> str:
    m = _TEXTBOX_RE.search(body)
    if not m:
        return ""
    # As in HTML, a line break of the markup itself is only a space: Excel folds long lines.
    raw = re.sub(r"[ \t\r\n]+", " ", m.group(1))
    raw = re.sub(r" ?(?:<br\s*/?>|</div>|</p>) ?", "\n", raw, flags=re.IGNORECASE)
    return html.unescape(_TAG_RE.sub("", raw)).strip()


def _binary_caption(data: bytes, name: str) -> str:
    """The caption in an ActiveX control's persisted binary stream (MS-OFORMS).

    The stream is the class id, a property mask and data block, then the caption and
    group name as 4-byte-padded ANSI strings, then the font. The first text run after
    the class id is the caption; the control's own name, when the run starts with it,
    settles where padding begins. The last run is the font name and is skipped.
    """
    runs = [m.group(0).decode("ascii") for m in _ASCII_RUN.finditer(data[16:])]
    if len(runs) < 2:
        return ""
    caption = runs[0]
    if name and caption.startswith(name) and len(caption) - len(name) <= 3:
        return name
    return caption


def _activex_binary(zip_file: zipfile.ZipFile, part: str, ax_root: Any) -> bytes | None:
    rid = next((v for k, v in ax_root.attrib.items() if k.endswith("}id")), None)
    if not rid:
        return None
    rel = _rels(zip_file, part).get(rid)
    if rel is None or rel[1] not in zip_file.namelist():
        return None
    return zip_file.read(rel[1])


def _switch_value(raw: str, kind: str) -> int:
    """0 off, 1 on, 2 neither: a check box with three states has no value then."""
    text = raw.strip().lower()
    if text in ("", "2") and kind == "formCheckbox":
        return 2
    return int(text in ("1", "-1", "true"))


def _property_color(raw: str) -> int | None:
    """A colour property of ``ax:ocxPr``: a decimal number, or hexadecimal as ``&H8000000D&``."""
    text = raw.strip().rstrip("&")
    try:
        return int(text[2:], 16) if text[:2].upper() == "&H" else int(text)
    except ValueError:
        return None


def _switch_look(props: dict[str, str], stored: MorphData) -> dict[str, Any]:
    """Colours of a check box or option button, as :class:`FloatingObject` attributes.

    What the XML part states comes before the binary part.
    """
    back = _property_color(props["BackColor"]) if "BackColor" in props else stored.back_color
    fore = _property_color(props["ForeColor"]) if "ForeColor" in props else stored.fore_color
    opaque = props["BackStyle"].strip() != "0" if "BackStyle" in props else stored.opaque
    look: dict[str, Any] = {}
    if opaque and back is not None and (color := ole_color(back)):
        look = {"fill_type": "solid", "fill_color": color}
    if fore is not None and (color := ole_color(fore)):
        look["text_color"] = color
    return look


def _activex_controls(
    zip_file: zipfile.ZipFile, sheet_root: Any, sheet_rels: dict[str, tuple[str, str]]
) -> dict[int, tuple[str, int, str, dict[str, Any]]]:
    """``shapeId -> (kind, value, caption, look)`` for the sheet's supported ActiveX controls."""
    out: dict[int, tuple[str, int, str, dict[str, Any]]] = {}
    for el in sheet_root.iter():
        if not isinstance(el.tag, str) or not el.tag.endswith("}control"):
            continue
        rid = next((v for k, v in el.attrib.items() if k.endswith("}id")), None)
        shape_id = el.get("shapeId")
        control_name = el.get("name") or ""
        rel = sheet_rels.get(rid or "")
        if rel is None or not shape_id or not shape_id.isdigit():
            continue
        if rel[1] not in zip_file.namelist():
            continue
        try:
            ax = ET.fromstring(zip_file.read(rel[1]))
        except ET.ParseError:
            continue
        class_id = next((v for k, v in ax.attrib.items() if k.endswith("classid")), "")
        kind = _ACTIVEX_KINDS.get(class_id.upper())
        if kind is None:
            continue
        props: dict[str, str] = {}
        for pr in ax:
            name = next((v for k, v in pr.attrib.items() if k.endswith("}name")), None)
            value = next((v for k, v in pr.attrib.items() if k.endswith("}value")), "")
            if name:
                props[name] = value
        try:
            value = int(props.get("Value", "0") or "0")
        except ValueError:
            value = 1 if props.get("Value", "").lower() == "true" else 0
        caption = props.get("Caption", "")
        look: dict[str, Any] = {}
        if kind in _CAPTIONED:
            binary = _activex_binary(zip_file, rel[1], ax)
            if binary and not caption and "Caption" not in props:
                caption = _binary_caption(binary, control_name)
            if kind in _SWITCHES:
                stored = (parse_morph_data(binary) if binary else None) or MorphData()
                if "Value" not in props and stored.value is not None:
                    value = _switch_value(stored.value, kind)
                elif value == -1:  # True
                    value = 1
                look = _switch_look(props, stored) if kind in _FILLED else {}
        out[int(shape_id)] = (kind, value, caption, look)
    return out


def _ole_shape_ids(sheet_root: Any) -> set[int]:
    """The ids of the VML shapes that show the sheet's OLE objects."""
    return {
        int(shape_id)
        for el in sheet_root.iter()
        if isinstance(el.tag, str)
        and el.tag.rsplit("}", 1)[-1] == "oleObject"
        and (shape_id := el.get("shapeId") or "").isdigit()
    }


def _vml_color(raw: str, default: str) -> str:
    """A VML colour: ``#rrggbb`` or a system name, either with a palette index behind it."""
    m = re.match(r"#[0-9a-fA-F]{6}\b", raw)
    if m:
        return m.group(0).upper()
    return {"window": "#FFFFFF", "windowtext": "#000000"}.get(raw.split(" ")[0].lower(), default)


def _ole_preview(
    zip_file: zipfile.ZipFile, attrs: str, body: str, vml_rels: dict[str, tuple[str, str]]
) -> dict[str, Any] | None:
    """The picture, fill and frame of an OLE object's shape, or None without a picture.

    The picture frame shape type has neither fill nor outline, so both are stated.
    """
    image = re.search(r"<v:imagedata\b[^>]*>", body, re.IGNORECASE)
    rel = vml_rels.get(_xml_attr(image.group(0), "o:relid")) if image else None
    if rel is None or rel[1] not in zip_file.namelist():
        return None
    if re.search(r"visibility\s*:\s*hidden", _xml_attr(attrs, "style"), re.IGNORECASE):
        return None
    filled = _xml_attr(attrs, "filled").lower() in ("t", "true")
    return {
        "image_data": zip_file.read(rel[1]),
        "image_mime": mimetypes.guess_type(rel[1])[0] or "image/x-emf",
        "fill_type": "solid" if filled else "none",
        "fill_color": _vml_color(_xml_attr(attrs, "fillcolor"), "#FFFFFF"),
        "line_visible": _xml_attr(attrs, "stroked").lower() in ("t", "true"),
        "line_color": _vml_color(_xml_attr(attrs, "strokecolor"), "#000000"),
        "line_width": _px(_xml_attr(attrs, "strokeweight")) or 1.0,
    }


def parse_form_controls(
    zip_file: zipfile.ZipFile, sheet_path: str, sheet_root: Any
) -> list[FloatingObject]:
    """The form controls and OLE previews on the worksheet at ``sheet_path``, in z order."""
    sheet_rels = _rels(zip_file, sheet_path)
    vml_ids = [rid for rid, (kind, _t) in sheet_rels.items() if kind == "vmlDrawing"]
    notes_id = notes_rel_id(zip_file.read(sheet_path), vml_ids) if vml_ids else None
    vml_path = sheet_rels[notes_id][1] if notes_id else None
    if not vml_path or vml_path not in zip_file.namelist():
        return []
    try:
        raw = vml_text(zip_file.read(vml_path)).encode("utf-8", errors="surrogateescape")
        vml = raw.decode("utf-8", errors="replace")
    except KeyError:
        return []
    activex = _activex_controls(zip_file, sheet_root, sheet_rels)
    ole_ids = _ole_shape_ids(sheet_root)
    vml_rels = _rels(zip_file, vml_path) if ole_ids else {}

    controls: list[FloatingObject] = []
    for m in _SHAPE_RE.finditer(vml):
        attrs, body = m.group(1), m.group(2)
        type_m = re.search(r'ObjectType="(\w+)"', body)
        object_type = type_m.group(1) if type_m else ""
        kind = _VML_KINDS.get(object_type)
        text = _textbox_text(body)
        style: dict[str, Any] = {}
        value = 0
        if kind is not None:
            style = _caption_style(body)
            checked = _tag(body, "Checked")
            value = int(checked) if checked and checked.isdigit() else 0
        elif object_type == "Pict":
            spid = re.search(r'o:spid="_x0000_s(\d+)"', attrs) or re.search(
                r'\bid="_x0000_s(\d+)"', attrs
            )
            shape_id = int(spid.group(1)) if spid else None
            if shape_id in activex:
                kind, value, text, style = activex[shape_id]
            elif shape_id in ole_ids:
                preview = _ole_preview(zip_file, attrs, body, vml_rels)
                if preview is None:
                    continue
                kind, text, style = "image", "", preview
            else:
                continue
        else:
            continue
        anchor = _anchor(_tag(body, "Anchor"))
        abs_rect = _style_rect(attrs) if anchor is None else None
        if anchor is None and abs_rect is None:
            continue
        name_m = re.search(r'\bid="([^"]+)"', attrs)
        across, down = ("center" if kind in ("formButton", "formToggle") else "left"), "top"
        if kind in _FILLED:
            style = {"fill_type": "none", **style}
            across, down = _caption_place(body) if object_type != "Pict" else ("left", "center")
        controls.append(
            FloatingObject(
                id=len(controls) + 1,
                name=name_m.group(1) if name_m else object_type,
                kind=kind,
                anchor_type=AnchorType.TWO_CELL if anchor else AnchorType.ABSOLUTE,
                from_point=anchor[0] if anchor else CellAnchorPoint(),
                to_point=anchor[1] if anchor else CellAnchorPoint(),
                abs_rect=abs_rect or (0, 0, 120, 80),
                text=text,
                z_index=len(controls),
                checked=value,
                text_align=across,
                text_valign=down,
                **style,
            )
        )
    controls += _vml_lines(vml, len(controls))
    return controls


def _xml_attr(text: str, name: str) -> str:
    m = re.search(rf"\b{name}\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", text, re.IGNORECASE)
    return (m.group(1) or m.group(2) or "") if m else ""


def _vml_lines(vml: str, first_index: int) -> list[FloatingObject]:
    """Lines drawn with the old Drawing toolbar, e.g. across a split header cell (#880).

    They are shown only; like the controls they stay in the file's own VML part.
    """
    lines: list[FloatingObject] = []
    for m in _LINE_RE.finditer(vml):
        attrs, body = m.group(1), m.group(2) or ""
        if _xml_attr(attrs, "stroked").lower() in ("f", "false"):
            continue
        anchor = _anchor(_tag(body, "Anchor"))
        abs_rect = _style_rect(attrs) if anchor is None else None
        if anchor is None and abs_rect is None:
            continue
        stroke = re.search(r"<v:stroke\b[^>]*>", body, re.IGNORECASE)
        color = _xml_attr(attrs, "strokecolor") or (
            _xml_attr(stroke.group(0), "color") if stroke else ""
        )
        hex_color = re.match(r"#[0-9a-fA-F]{6}\b", color)
        flip = re.search(r"\bflip\s*:\s*([xy ]+)", _xml_attr(attrs, "style"))
        flips = flip.group(1) if flip else ""
        index = first_index + len(lines)
        lines.append(
            FloatingObject(
                id=index + 1,
                name=_xml_attr(attrs, "id") or "Line",
                kind="line",
                anchor_type=AnchorType.TWO_CELL if anchor else AnchorType.ABSOLUTE,
                from_point=anchor[0] if anchor else CellAnchorPoint(),
                to_point=anchor[1] if anchor else CellAnchorPoint(),
                abs_rect=abs_rect or (0, 0, 120, 80),
                fill_type="none",
                line_color=hex_color.group(0) if hex_color else "#000000",
                line_width=_px(_xml_attr(attrs, "strokeweight")) or 1.0,
                flip_h="x" in flips,
                flip_v="y" in flips,
                z_index=index,
            )
        )
    return lines
