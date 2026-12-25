# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The custom XML part that holds the sources a document cites (``b:Sources``, #986).

The part is left alone until the sources change. Then each changed source is patched in
the XML it was read from, so what Quire does not show (editors, volume, ...) stays.
"""

from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING, Any

from atboffice.modules.writer.models.sources import (
    SOURCE_KINDS,
    STYLE_FILE,
    STYLE_NAME,
    Bibliography,
    Source,
    people,
)
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import Relationship, resolve_part_uri

if TYPE_CHECKING:
    from atboffice.modules.writer.io.docx_writer import DocxWriter
    from atboffice.vfs.opc import PackageWriter, SourcePackage

logger = logging.getLogger(__name__)

NS_B = "http://schemas.openxmlformats.org/officeDocument/2006/bibliography"
NS_B_STRICT = "http://purl.oclc.org/ooxml/officeDocument/bibliography"
_NS_DS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_CUSTOM_XML = f"{_REL}/customXml"
_REL_PROPS = f"{_REL}/customXmlProps"
_CT_PROPS = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
_CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
_B = f"{{{NS_B}}}"


def _text(el: Any, name: str) -> str:
    return (el.findtext(_B + name) or "").strip()


def _names(el: Any) -> str:
    author = el.find(f"{_B}Author/{_B}Author")
    if author is None:
        return ""
    corporate = _text(author, "Corporate")
    if corporate:
        return corporate
    names = []
    for person in author.iter(f"{_B}Person"):
        first = " ".join(filter(None, (_text(person, "First"), _text(person, "Middle"))))
        names.append(", ".join(filter(None, (_text(person, "Last"), first))))
    return "; ".join(names)


def _read_source(el: Any) -> Source:
    kind = _text(el, "SourceType") or "Misc"
    return Source(
        tag=_text(el, "Tag"),
        kind=kind,
        author=_names(el),
        title=_text(el, "Title"),
        year=_text(el, "Year"),
        city=_text(el, "City"),
        container=_text(el, SOURCE_KINDS.get(kind, "Publisher")),
        xml=str(ET.tostring(el, encoding="unicode", with_tail=False)),
    )


def read_sources(pkg: SourcePackage, main_part: str) -> tuple[str, Bibliography] | None:
    """``(part, sources)`` of the package, or None when it has no sources part."""
    for rel in pkg.get_relationships(main_part):
        if not rel.type.endswith("/customXml") or rel.is_external:
            continue
        part = rel.resolve_target(main_part)
        if not pkg.has_part(part):
            continue
        data = _transitional(pkg.read_part(part))
        if NS_B.encode() not in data:
            continue
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            logger.warning("Could not read the sources part %s", part, exc_info=True)
            continue
        if root.tag != f"{_B}Sources":
            continue
        sources = [_read_source(el) for el in root.iter(f"{_B}Source")]
        style = root.get("StyleName") or root.get("SelectedStyle") or ""
        return part, Bibliography(sources, style)
    return None


def _transitional(data: bytes) -> bytes:
    """``data`` with the namespace of a Strict document put as Word 2010 writes it."""
    return data.replace(NS_B_STRICT.encode(), NS_B.encode())


def _set(el: Any, name: str, value: str) -> None:
    found = el.find(_B + name)
    if value:
        if found is None:
            found = ET.SubElement(el, _B + name)
        found.text = value
    elif found is not None:
        el.remove(found)


def _source_element(source: Source) -> Any:
    el = ET.fromstring(source.xml) if source.xml else ET.Element(f"{_B}Source")
    was = _read_source(el) if source.xml else Source(tag="", kind="")
    if was.kind != source.kind and was.kind:
        _set(el, SOURCE_KINDS.get(was.kind, "Publisher"), "")
    for name, value, old in (
        ("Tag", source.tag, was.tag),
        ("SourceType", source.kind, was.kind),
        ("Title", source.title, was.title),
        ("Year", source.year, was.year),
        ("City", source.city, was.city),
        (
            SOURCE_KINDS.get(source.kind, "Publisher"),
            source.container,
            was.container if was.kind == source.kind else "",
        ),
    ):
        if value != old:
            _set(el, name, value)
    if not source.xml:
        ET.SubElement(el, f"{_B}Guid").text = f"{{{str(uuid.uuid4()).upper()}}}"
    if source.author != was.author:
        _set_authors(el, source)
    return el


def _set_authors(el: Any, source: Source) -> None:
    outer = el.find(f"{_B}Author")
    if outer is None:
        outer = ET.SubElement(el, f"{_B}Author")
    inner = outer.find(f"{_B}Author")
    if inner is not None:
        outer.remove(inner)
    names = people(source)
    if not names:
        if not len(outer):
            el.remove(outer)
        return
    inner = ET.SubElement(outer, f"{_B}Author")
    listed = ET.SubElement(inner, f"{_B}NameList")
    for last, first in names:
        person = ET.SubElement(listed, f"{_B}Person")
        ET.SubElement(person, f"{_B}Last").text = last
        if first:
            ET.SubElement(person, f"{_B}First").text = first


def _build(bibliography: Bibliography, original: bytes | None) -> bytes:
    if original is not None:
        root = ET.fromstring(_transitional(original))
        for el in root.findall(f"{_B}Source"):
            root.remove(el)
    else:
        root = ET.fromstring(
            f'<b:Sources xmlns:b="{NS_B}" xmlns="{NS_B}" SelectedStyle="{STYLE_FILE}" '
            f'StyleName="{STYLE_NAME}"/>'
        )
    for source in bibliography.sources:
        root.append(_source_element(source))
    return bytes(ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True))


def _is_changed(writer: DocxWriter) -> bool:
    doc = writer.doc
    found = doc.keep.get("sources_part")
    before = found[1] if found is not None else []
    return bool(doc.bibliography.sources != before)


def _has_source_part(writer: DocxWriter, part: str) -> bool:
    return writer.source_pkg is not None and writer.source_pkg.has_part(part)


def _own_part(writer: DocxWriter) -> str | None:
    """The part of the package being saved that holds its sources."""
    found = writer.doc.keep.get("sources_part")
    return found[0] if found is not None and _has_source_part(writer, found[0]) else None


def sync_sources_rel(writer: DocxWriter) -> None:
    """Add the relationship of a sources part the package does not have yet."""
    writer.sources_part = None
    if not _is_changed(writer):
        return
    writer.sources_part = _own_part(writer)
    if writer.sources_part is not None:
        return
    n = 1
    while _has_source_part(writer, f"customXml/item{n}.xml"):
        n += 1
    # Seen from the main part, which need not be in a folder called word.
    up = "../" * writer._main_path.count("/")
    rel = Relationship(
        id=writer._gen_r_id(), type=REL_CUSTOM_XML, target=f"{up}customXml/item{n}.xml"
    )
    writer.rels.append(rel)
    writer.sources_part = resolve_part_uri(writer._main_path, rel.target)


def write_sources(writer: DocxWriter, package: PackageWriter) -> None:
    """Write the sources part when the sources changed."""
    part = writer.sources_part
    if part is None:
        return
    if part == _own_part(writer):
        assert writer.source_pkg is not None
        original = writer.source_pkg.read_part(part)
        package.replace_part(part, _build(writer.doc.bibliography, original))
        return
    package.add_part(part, _build(writer.doc.bibliography, None), "application/xml")
    props = part.replace("/item", "/itemProps")
    package.add_part(
        props,
        (
            '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
            f'<ds:datastoreItem ds:itemID="{{{str(uuid.uuid4()).upper()}}}" xmlns:ds="{_NS_DS}">'
            f'<ds:schemaRefs><ds:schemaRef ds:uri="{NS_B}"/></ds:schemaRefs></ds:datastoreItem>'
        ).encode(),
        _CT_PROPS,
    )
    package.add_part(
        part.replace("customXml/", "customXml/_rels/") + ".rels",
        (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_REL_PROPS}" Target="{props.rsplit("/", 1)[1]}"/>'
            "</Relationships>"
        ).encode(),
        _CT_RELS,
    )
