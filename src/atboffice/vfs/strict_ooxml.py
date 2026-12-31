# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Strict OOXML (ISO/IEC 29500 Strict) packages, edited through a Transitional view.

The editors' readers and writers use Transitional names. A Strict package
(``purl.oclc.org`` namespaces) is translated to a Transitional *view* when it is read,
and each part a save produced is translated back before it goes into the package. Parts
the save did not change keep their original bytes, so a Strict file stays Strict
throughout: Office refuses a file that mixes the two sets of names.
"""

from __future__ import annotations

import re

from atboffice.vfs import etree as ET
from atboffice.vfs.opc import PackageWriter, Relationship, SourcePackage

_T = "http://schemas.openxmlformats.org/"
STRICT_PREFIX = _S = "http://purl.oclc.org/ooxml/"

# (Transitional, Strict). Specific names come before the prefixes that contain them.
_PAIRS: tuple[tuple[str, str], ...] = (
    (
        _T + "officeDocument/2006/relationships/extended-properties",
        _S + "officeDocument/relationships/extendedProperties",
    ),
    (
        _T + "officeDocument/2006/relationships/custom-properties",
        _S + "officeDocument/relationships/customProperties",
    ),
    (_T + "officeDocument/2006/relationships", _S + "officeDocument/relationships"),
    (_T + "officeDocument/2006/extended-properties", _S + "officeDocument/extendedProperties"),
    (_T + "officeDocument/2006/custom-properties", _S + "officeDocument/customProperties"),
    (_T + "officeDocument/2006/docPropsVTypes", _S + "officeDocument/docPropsVTypes"),
    (_T + "officeDocument/2006/sharedTypes", _S + "officeDocument/sharedTypes"),
    (_T + "officeDocument/2006/math", _S + "officeDocument/math"),
    (_T + "officeDocument/2006/bibliography", _S + "officeDocument/bibliography"),
    (_T + "officeDocument/2006/customXml", _S + "officeDocument/customXml"),
    (_T + "wordprocessingml/2006/main", _S + "wordprocessingml/main"),
    (_T + "drawingml/2006/wordprocessingDrawing", _S + "drawingml/wordprocessingDrawing"),
    (_T + "presentationml/2006/main", _S + "presentationml/main"),
    (_T + "presentationml/2006/ole", _S + "presentationml/ole"),
    (_T + "spreadsheetml/2006/main", _S + "spreadsheetml/main"),
    (_T + "drawingml/2006/spreadsheetDrawing", _S + "drawingml/spreadsheetDrawing"),
    (_T + "drawingml/2006/chartDrawing", _S + "drawingml/chartDrawing"),
    (_T + "drawingml/2006/chart", _S + "drawingml/chart"),
    (_T + "drawingml/2006/picture", _S + "drawingml/picture"),
    (_T + "drawingml/2006/diagram", _S + "drawingml/diagram"),
    (_T + "drawingml/2006/table", _S + "drawingml/table"),
    (_T + "drawingml/2006/lockedCanvas", _S + "drawingml/lockedCanvas"),
    (_T + "drawingml/2006/main", _S + "drawingml/main"),
)
_TO_TRANSITIONAL = tuple((s.encode(), t.encode()) for t, s in _PAIRS)
_TO_STRICT = tuple((t.encode(), s.encode()) for t, s in _PAIRS)

# Relationship types that ISO/IEC 29500 Strict does not define. VML is a legacy
# (Transitional-only) format, so Office keeps the Transitional relationship type for
# VML drawings even inside a Strict package and refuses to open one that names a
# ``purl.oclc.org`` vmlDrawing relationship. These stay Transitional on save.
_KEEP_TRANSITIONAL = (
    (
        (_S + "officeDocument/relationships/vmlDrawing").encode(),
        (_T + "officeDocument/2006/relationships/vmlDrawing").encode(),
    ),
)

# Parts whose text is XML and may carry the namespaces above.
_XML_SUFFIXES = (".xml", ".rels", ".vml")


def _translate(data: bytes, table: tuple[tuple[bytes, bytes], ...]) -> bytes:
    for old, new in table:
        if old in data:
            data = data.replace(old, new)
    return data


def to_transitional(data: bytes) -> bytes:
    """Rename Strict namespaces and relationship types to their Transitional names."""
    return _translate(data, _TO_TRANSITIONAL)


def to_strict(data: bytes) -> bytes:
    """Rename Transitional namespaces and relationship types to their Strict names.

    Relationship types with no Strict name (VML drawings) keep their Transitional name.
    """
    return _translate(_translate(data, _TO_STRICT), _KEEP_TRANSITIONAL)


# -- percentages -------------------------------------------------------------------------
# Strict writes "62.5%"; Transitional writes 1/1000ths of a percent ("62500"), except in
# charts, where it writes whole percent ("150").

_PERCENT = re.compile(r"-?\d+(?:\.\d+)?%")
_INTEGER = re.compile(r"-?\d+")
_NS_CHART = _T + "drawingml/2006/chart"
_PERCENT_NAMESPACES = (
    _T + "drawingml/2006/main",
    _T + "presentationml/2006/main",
    _T + "drawingml/2006/diagram",
)
#: Attributes that hold a person's own text or a number format ("0%"), and elements
#: whose ``val`` does.
_TEXT_ATTRS = frozenset({"name", "descr", "title", "tooltip", "text", "typeface", "formatCode"})
_TEXT_ELEMENTS = frozenset({"strVal", "tag"})

_CHART_PERCENT = frozenset(
    "gapWidth gapDepth overlap holeSize bubbleScale hPercent depthPercent lblOffset "
    "secondPieSize thickness".split()
)
_RECT = frozenset("ltrb")
_VAL = frozenset({"val"})
_SCALE = frozenset({"sx", "sy"})
_XY = frozenset({"x", "y"})
_BASELINE = frozenset({"baseline"})
#: DrawingML and PresentationML element -> its percentage attributes.
_PERCENT_ATTRS: dict[str, frozenset[str]] = {
    **dict.fromkeys(
        "shade alphaOff alphaMod hueMod sat satOff satMod lumOff lumMod red redOff redMod "
        "green greenOff greenMod blue blueOff blueMod spcPct buSzPct tmPct".split(),
        _VAL,
    ),
    **dict.fromkeys("srcRect fillRect fillToRect tileRect".split(), _RECT),
    **dict.fromkeys("rPr defRPr endParaRPr".split(), _BASELINE),
    **dict.fromkeys("by from to rCtr".split(), _XY),
    **dict.fromkeys("tile outerShdw xfrm".split(), _SCALE),
    **dict.fromkeys("restoredLeft restoredTop".split(), frozenset({"sz"})),
    **dict.fromkeys("biLevel alphaBiLevel".split(), frozenset({"thresh"})),
    "alpha": _VAL,
    "tint": frozenset({"val", "amt"}),
    "lum": frozenset({"val", "bright", "contrast"}),
    "gs": frozenset({"pos"}),
    "miter": frozenset({"lim"}),
    "scrgbClr": frozenset("rgb"),
    "rgb": frozenset("rgb"),
    "hslClr": frozenset({"sat", "lum"}),
    "hsl": frozenset({"sat", "lum", "s", "l"}),
    "ds": frozenset({"d", "sp"}),
    "reflection": frozenset({"stA", "stPos", "endA", "endPos", "sx", "sy"}),
    "alphaModFix": frozenset({"amt"}),
    "alphaRepl": frozenset({"a"}),
    "normAutofit": frozenset({"fontScale", "lnSpcReduction"}),
    "cTn": frozenset({"spd", "accel", "decel"}),
    "tav": frozenset({"tm"}),
    "cMediaNode": frozenset({"vol"}),
}


def _split(tag: str) -> tuple[str, str]:
    ns, _, local = tag.rpartition("}")
    return ns[1:], local


def _parse_part(data: bytes) -> ET.ElementType | None:
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None  # A damaged part is carried as it is; the reader reports it.


def _serialize(root: ET.ElementType) -> bytes:
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def percentages_to_transitional(data: bytes) -> bytes:
    """Turn ``"62.5%"`` attributes of a part (in Transitional names) into numbers."""
    root = _parse_part(data) if b"%" in data else None
    if root is None:
        return data
    changed = False
    for el in root.iter(ET.Element):
        ns, local = _split(el.tag)
        if ns not in _PERCENT_NAMESPACES and ns != _NS_CHART:
            continue
        for key, value in el.attrib.items():
            if key in _TEXT_ATTRS or local in _TEXT_ELEMENTS or not _PERCENT.fullmatch(value):
                continue
            number = float(value[:-1])
            el.set(key, str(round(number if ns == _NS_CHART else number * 1000)))
            changed = True
    return _serialize(root) if changed else data


def percentages_to_strict(data: bytes) -> bytes:
    """Write the percentages of a part (in Transitional names) as ``"62.5%"``."""
    root = _parse_part(data)
    if root is None:
        return data
    changed = False
    for el in root.iter(ET.Element):
        ns, local = _split(el.tag)
        chart = ns == _NS_CHART
        if chart:
            attrs = _VAL if local in _CHART_PERCENT else frozenset()
        elif ns in _PERCENT_NAMESPACES:
            attrs = _PERCENT_ATTRS.get(local, frozenset())
        else:
            continue
        for key, value in el.attrib.items():
            scaled = key in attrs or (local == "prSet" and key.startswith("cust"))
            if scaled and _INTEGER.fullmatch(value):
                el.set(key, f"{int(value) if chart else int(value) / 1000:.10g}%")
                changed = True
    return _serialize(root) if changed else data


def part_to_transitional(data: bytes) -> bytes:
    """A single XML part in Transitional names and numbers; Transitional ones unchanged."""
    if _S.encode() not in data:
        return data
    return percentages_to_transitional(to_transitional(data))


# -- packages ----------------------------------------------------------------------------


def is_xml_part(name: str) -> bool:
    """True for parts whose text may carry OOXML namespaces."""
    return name.lower().endswith(_XML_SUFFIXES) or name == "[Content_Types].xml"


def is_strict_part(pkg: SourcePackage, part: str) -> bool:
    """True when the root element of ``part`` is in a Strict namespace."""
    if not pkg.has_part(part):
        return False
    root = _parse_part(pkg.read_part(part))
    return root is not None and _split(root.tag)[0].startswith(_S)


def transitional_view(pkg: SourcePackage, percentages: bool = False) -> SourcePackage:
    """A copy of ``pkg`` whose XML parts and relationships use Transitional names.

    ``percentages`` also turns Strict percentages into Transitional numbers.
    """
    parts: dict[str, bytes] = {}
    for name, data in pkg._parts_data.items():
        if is_xml_part(name):
            data = to_transitional(data)
            if percentages:
                data = percentages_to_transitional(data)
        parts[name] = data
    rels: dict[str, list[Relationship]] = {}
    for owner, items in pkg._relationships.items():
        rels[owner] = [
            Relationship(
                id=r.id,
                type=to_transitional(r.type.encode()).decode(),
                target=r.target,
                target_mode=r.target_mode,
                fragment=r.fragment,
            )
            for r in items
        ]
    view = SourcePackage(
        parts_data=parts,
        content_types=dict(pkg._content_types),
        default_content_types=dict(pkg._default_content_types),
        relationships=rels,
        corrupt_parts=set(pkg._corrupt_parts),
    )
    view._zip_names = dict(pkg._zip_names)
    view.strict_original = pkg
    return view


def restore_strict(
    writer: PackageWriter,
    original: SourcePackage,
    view: SourcePackage,
    percentages: bool = False,
) -> None:
    """Translate the parts the writer produced back to Strict.

    A part whose Transitional bytes equal the view's copy of the original is put back
    with the original bytes, and the parts the writer carries come from ``original``.
    """
    writer._source = original
    for store in (writer._modified_parts, writer._added_parts):
        for name, data in list(store.items()):
            if not is_xml_part(name):
                continue
            if view.has_part(name) and view.read_part(name) == data:
                store[name] = original.read_part(name)
            else:
                store[name] = to_strict(percentages_to_strict(data) if percentages else data)
