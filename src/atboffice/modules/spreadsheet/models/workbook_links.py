# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The other workbooks and data sources a workbook refers to (#905).

External links are positional: ``[2]Sheet1!A1`` means the second ``externalReference`` of
the workbook, so breaking one renumbers those after it.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import unquote

from atboffice.vfs.opc import SourcePackage
from atboffice.vfs.xml_tree import (
    LET,
    find_all_local,
    find_local,
    local_name,
    parse_lxml,
    serialize_lxml,
)

logger = logging.getLogger(__name__)

#: ``workbook.extra`` key: the links after an edit; absent: those of the file.
KEY = "external_links"

# "[3]" before a sheet or name: not a structured reference (Table1[1]) or a path's folder
_INDEX = re.compile(r"(?<![\w\]\)\[@])\[(\d+)\](?=[^\[\]\"]*!)")

#: ``connection/@type`` -> what it is
CONNECTION_TYPES = {
    1: "ODBC",
    2: "DAO",
    3: "Web",
    4: "Web",
    5: "OLE DB",
    6: "Text",
    7: "ADO",
    8: "DSP",
}


@dataclass(frozen=True)
class ExternalLink:
    """One linked workbook.

    Attributes:
        rel_id: Its relationship of the workbook part.
        part: Its ``externalLink`` part.
        target: Where the workbook is.
        sheets: The names of its sheets, as the file knows them.
        kind: ``workbook``, or ``dde`` / ``ole`` for links to other programs.
    """

    rel_id: str
    part: str
    target: str
    sheets: tuple[str, ...] = ()
    kind: str = "workbook"


def _package(workbook: Any) -> SourcePackage | None:
    package = getattr(workbook, "_source_package", None) or workbook.extra.get("source_package")
    return package if isinstance(package, SourcePackage) else None


def _workbook_part(package: SourcePackage) -> str | None:
    for rel in package.get_relationships(""):
        if rel.type.endswith("/officeDocument"):
            return rel.resolve_target("")
    return None


def _read_link(package: SourcePackage, rel_id: str, part: str) -> ExternalLink:
    target = next((r.target for r in package.get_relationships(part) if r.is_external), "")
    kind, sheets = "workbook", ()
    if package.has_part(part):
        root = parse_lxml(package.read_part(part))
        book = find_local(root, "externalBook")
        if book is None:
            kind = "dde" if find_local(root, "ddeLink") is not None else "ole"
        names = find_all_local(find_local(book, "sheetNames"), "sheetName")
        sheets = tuple(n.get("val") or "" for n in names)
    return ExternalLink(rel_id, part, unquote(target), sheets, kind)


def file_links(workbook: Any) -> list[ExternalLink]:
    """The links the file had, in the order formulas number them."""
    package = _package(workbook)
    part = _workbook_part(package) if package is not None else None
    if package is None or part is None or not package.has_part(part):
        return []
    try:
        listed = find_local(parse_lxml(package.read_part(part)), "externalReferences")
        rels = {r.id: r for r in package.get_relationships(part)}
        out = []
        for el in find_all_local(listed, "externalReference"):
            rel_id = next((v for k, v in el.attrib.items() if k.endswith("}id")), "")
            if rel_id in rels:
                out.append(_read_link(package, rel_id, rels[rel_id].resolve_target(part)))
            else:
                out.append(ExternalLink(rel_id, "", ""))  # keeps the numbering
        return out
    except LET.XMLSyntaxError:
        logger.warning("Could not read the external links", exc_info=True)
        return []


def links(workbook: Any) -> list[ExternalLink]:
    """The links of the workbook as it is now."""
    edited = workbook.extra.get(KEY)
    return list(edited) if edited is not None else file_links(workbook)


def connections(workbook: Any) -> list[dict[str, Any]]:
    """The data connections of ``xl/connections.xml``: name, description, type and source."""
    package = _package(workbook)
    part = _workbook_part(package) if package is not None else None
    if package is None or part is None:
        return []
    out = []
    for rel in package.get_relationships(part):
        target = rel.resolve_target(part) if not rel.is_external else ""
        if not rel.type.endswith("/connections") or not package.has_part(target):
            continue
        try:
            root = parse_lxml(package.read_part(target))
        except LET.XMLSyntaxError:
            logger.warning("Could not read %s", target, exc_info=True)
            continue
        for el in find_all_local(root, "connection"):
            kind = el.get("type") or ""
            source = ""
            for child in el:
                name = local_name(child)
                if name == "dbPr":
                    source = child.get("command") or child.get("connection") or ""
                elif name == "webPr":
                    source = child.get("url") or ""
                elif name == "textPr":
                    source = child.get("sourceFile") or ""
            out.append(
                {
                    "name": el.get("name") or "",
                    "description": el.get("description") or "",
                    "type": CONNECTION_TYPES.get(int(kind) if kind.isdigit() else 0, kind),
                    "source": source,
                }
            )
    return out


def map_indexes(formula: str, fn: Callable[[int], int]) -> str:
    """``formula`` with the number of every external link replaced by ``fn(number)``."""
    parts = formula.split('"')  # every other part is text in quotes
    for i in range(0, len(parts), 2):
        parts[i] = _INDEX.sub(lambda m: f"[{fn(int(m.group(1)))}]", parts[i])
    return '"'.join(parts)


def indexes(formula: str) -> set[int]:
    """The numbers of the external links a formula refers to."""
    found: set[int] = set()

    def see(n: int) -> int:
        found.add(n)
        return n

    if "[" in formula:
        map_indexes(formula, see)
    return found


def with_target(link: ExternalLink, target: str) -> ExternalLink:
    return replace(link, target=target)


def renumber_part(xml: bytes, numbers: Mapping[int, int | None]) -> bytes | None:
    """A chart or worksheet part with the links in its formulas renumbered.

    ``numbers`` gives each old number its new one, or None for a broken link: a chart then
    keeps the values it last had, and a rule refers to ``#REF!``. Cell formulas are left
    alone. Returns None when nothing changes.
    """
    if b"[" not in xml:
        return None
    root = parse_lxml(xml)
    changed = False
    for el in list(root.iter("{*}f", "{*}formula", "{*}formula1", "{*}formula2")):
        text = el.text or ""
        parent = el.getparent()
        if not indexes(text) or local_name(parent) == "c":
            continue
        changed = True
        if any(numbers.get(n, n) is None for n in indexes(text)):
            if not _keep_values(el):
                el.text = "#REF!"
            continue
        el.text = map_indexes(text, lambda n: numbers.get(n, n) or n)
    return serialize_lxml(root) if changed else None


def _keep_values(f: Any) -> bool:
    """Turn a chart's reference into the values it caches; False when it is not one."""
    ref = f.getparent()
    literal = {"numRef": ("numCache", "numLit"), "strRef": ("strCache", "strLit")}.get(
        local_name(ref)
    )
    if literal is None:
        return False
    cache = find_local(ref, literal[0])
    owner = ref.getparent()
    ns = ref.tag.rsplit("}", 1)[0] + "}"
    if local_name(owner) == "tx":  # a series name is text, not a list
        value = LET.Element(f"{ns}v")
        value.text = next((v.text for v in ref.iter(f"{ns}v")), None) or ""
        owner.replace(ref, value)
        return True
    if cache is None:
        return False
    cache.tag = f"{ns}{literal[1]}"
    owner.replace(ref, cache)
    return True
