# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Strict OOXML (ISO/IEC 29500 Strict) support for the xlsx writer.

The writer builds Transitional SpreadsheetML. A Strict package (``purl.oclc.org``
namespaces) is therefore edited through a Transitional *view*: every XML part and
relationship type is translated to its Transitional name while the workbook is
written, and each part the writer produced is translated back to Strict before it
goes into the saved package. Parts the save did not change keep their original
bytes, so a Strict workbook stays Strict and untouched parts stay byte-identical.
"""

from __future__ import annotations

from atboffice.vfs.opc import PackageWriter, Relationship, SourcePackage

_T = "http://schemas.openxmlformats.org/"
_S = "http://purl.oclc.org/ooxml/"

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
    (_T + "spreadsheetml/2006/main", _S + "spreadsheetml/main"),
    (_T + "drawingml/2006/spreadsheetDrawing", _S + "drawingml/spreadsheetDrawing"),
    (_T + "drawingml/2006/chartDrawing", _S + "drawingml/chartDrawing"),
    (_T + "drawingml/2006/chart", _S + "drawingml/chart"),
    (_T + "drawingml/2006/picture", _S + "drawingml/picture"),
    (_T + "drawingml/2006/diagram", _S + "drawingml/diagram"),
    (_T + "drawingml/2006/main", _S + "drawingml/main"),
)
_TO_TRANSITIONAL = tuple((s.encode(), t.encode()) for t, s in _PAIRS)
_TO_STRICT = tuple((t.encode(), s.encode()) for t, s in _PAIRS)
_STRICT_MAIN = (_S + "spreadsheetml/main").encode()

# Relationship types that ISO/IEC 29500 Strict does not define. VML is a legacy
# (Transitional-only) format, so Excel keeps the Transitional relationship type for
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


def _is_xml_part(name: str) -> bool:
    return name.lower().endswith(_XML_SUFFIXES) or name == "[Content_Types].xml"


def is_strict_workbook(pkg: SourcePackage, wb_part: str) -> bool:
    """True when the workbook part's root element is in the Strict SpreadsheetML namespace."""
    if not pkg.has_part(wb_part):
        return False
    head = pkg.read_part(wb_part)[:2048]
    return _STRICT_MAIN in head and b"schemas.openxmlformats.org/spreadsheetml/2006/main" not in (
        head
    )


def transitional_view(pkg: SourcePackage) -> SourcePackage:
    """A copy of ``pkg`` whose XML parts and relationships use Transitional names."""
    parts = {
        name: (to_transitional(data) if _is_xml_part(name) else data)
        for name, data in pkg._parts_data.items()
    }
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
    return view


def restore_strict(writer: PackageWriter, original: SourcePackage, view: SourcePackage) -> None:
    """Translate the parts the writer produced back to Strict.

    A part whose Transitional bytes equal the view's copy of the original is put back
    with the original bytes, so an unchanged part is not rewritten.
    """
    for store in (writer._modified_parts, writer._added_parts):
        for name, data in list(store.items()):
            if not _is_xml_part(name):
                continue
            if view.has_part(name) and view.read_part(name) == data:
                store[name] = original.read_part(name)
            else:
                store[name] = to_strict(data)
