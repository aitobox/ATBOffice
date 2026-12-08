# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Workbook defined names (Insert > Name).

The names live in ``workbook.extra["defined_names"]`` as the workbook part's
``<definedNames>`` markup, which the XLSX reader loads and the writer saves
verbatim. This module reads that markup into :class:`DefinedName` records,
writes them back, and resolves a name the way Excel does: a name scoped to the
current sheet wins over a workbook-wide one.
"""

from __future__ import annotations

import functools
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from atboffice.vfs.xml_tree import local_name, parse_fragment

logger = logging.getLogger(__name__)

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_KEY = "defined_names"
# Excel keeps its own bookkeeping names (print areas, filter databases, solver) here too.
BUILTIN_PREFIX = "_xlnm."


@dataclass
class DefinedName:
    name: str
    ref: str
    local_sheet_id: int | None = None
    attrs: dict[str, str] = field(default_factory=dict)

    @property
    def hidden(self) -> bool:
        return self.attrs.get("hidden") in ("1", "true") or self.name.startswith(BUILTIN_PREFIX)


def read(workbook: Any) -> list[DefinedName]:
    """The workbook's defined names, in file order."""
    xml = (getattr(workbook, "extra", None) or {}).get(_KEY)
    if not xml:
        return []
    return [DefinedName(n, r, ls, dict(a)) for n, r, ls, a in _parse(xml)]


@functools.lru_cache(maxsize=32)
def _parse(xml: str) -> tuple[tuple[str, str, int | None, tuple[tuple[str, str], ...]], ...]:
    try:
        roots = parse_fragment(xml, _NS)
    except Exception:
        logger.exception("Unreadable definedNames markup")
        return ()
    out = []
    for root in roots:
        for el in root:
            if local_name(el) != "definedName":
                continue
            attrs = {k: v for k, v in el.attrib.items() if not k.startswith("{")}
            name = attrs.pop("name", "")
            if not name:
                continue
            ls = attrs.pop("localSheetId", None)
            try:
                ls_id = int(ls) if ls not in (None, "") else None
            except ValueError:
                ls_id = None
            out.append((name, el.text or "", ls_id, tuple(attrs.items())))
    return tuple(out)


def write(workbook: Any, names: list[DefinedName]) -> None:
    """Replace the workbook's defined names with ``names``."""
    if not names:
        workbook.extra.pop(_KEY, None)
        return
    parts = ["<definedNames>"]
    for dn in names:
        attrs = f"name={quoteattr(dn.name)}"
        if dn.local_sheet_id is not None:
            attrs += f' localSheetId="{dn.local_sheet_id}"'
        for k, v in dn.attrs.items():
            attrs += f" {k}={quoteattr(v)}"
        parts.append(f"<definedName {attrs}>{escape(dn.ref)}</definedName>")
    parts.append("</definedNames>")
    workbook.extra[_KEY] = "".join(parts)


def visible(workbook: Any) -> list[DefinedName]:
    """Names a person defined (not Excel's hidden or built-in ones)."""
    return [dn for dn in read(workbook) if not dn.hidden]


def _sheet_index(workbook: Any, sheet_name: str | None) -> int | None:
    if not sheet_name:
        return None
    for i, sh in enumerate(getattr(workbook, "sheets", None) or []):
        if sh.name.lower() == sheet_name.lower():
            return i
    return None


def lookup(workbook: Any, name: str, sheet_name: str | None = None) -> DefinedName | None:
    """The name visible from ``sheet_name``: sheet scope first, then workbook scope."""
    key = name.lower()
    idx = _sheet_index(workbook, sheet_name)
    glob = None
    for dn in read(workbook):
        if dn.name.lower() != key:
            continue
        if dn.local_sheet_id is None:
            glob = glob or dn
        elif dn.local_sheet_id == idx:
            return dn
    return glob


def set_name(workbook: Any, name: str, ref: str, local_sheet_id: int | None = None) -> None:
    """Add or replace the name ``name`` in the given scope."""
    names = read(workbook)
    key = name.lower()
    for dn in names:
        if dn.name.lower() == key and dn.local_sheet_id == local_sheet_id:
            dn.ref = ref
            break
    else:
        names.append(DefinedName(name, ref, local_sheet_id))
    write(workbook, names)


def delete_name(workbook: Any, name: str, local_sheet_id: int | None = None) -> bool:
    names = read(workbook)
    key = name.lower()
    kept = [dn for dn in names if dn.name.lower() != key or dn.local_sheet_id != local_sheet_id]
    if len(kept) == len(names):
        return False
    write(workbook, kept)
    return True


_NAME_RE = re.compile(r"^[A-Za-z_一-鿿\\][A-Za-z0-9_.一-鿿]*$")


def is_valid_name(name: str) -> bool:
    """Excel's rule: starts with a letter, _ or \\, and does not look like a cell (A1, R1C1)."""
    from atboffice.modules.spreadsheet.calc.references import parse_cell

    if not _NAME_RE.match(name) or parse_cell(name) is not None:
        return False
    return not re.fullmatch(r"[RrCc]\d*|[Rr]\d+[Cc]\d+", name)


def target_range(dn: DefinedName) -> tuple[str | None, int, int, int, int] | None:
    """(sheet, r1, c1, r2, c2) when the name refers to one range, else None (a constant)."""
    from atboffice.modules.spreadsheet.calc.parser import parse
    from atboffice.modules.spreadsheet.calc.tokens import AreaRefNode, CellRefNode

    try:
        ast = parse(dn.ref)
    except Exception:
        return None
    if isinstance(ast, CellRefNode):
        return (ast.sheet, ast.r, ast.c, ast.r, ast.c)
    if isinstance(ast, AreaRefNode):
        return (ast.sheet, ast.r1, ast.c1, ast.r2, ast.c2)
    return None
