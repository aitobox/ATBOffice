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


def signature(workbook: Any) -> str:
    """The names as stored: equal for as long as no name is added, removed or edited."""
    return (getattr(workbook, "extra", None) or {}).get(_KEY) or ""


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


def target_range(
    dn: DefinedName, r: int = 0, c: int = 0
) -> tuple[str | None, int, int, int, int] | None:
    """(sheet, r1, c1, r2, c2) when the name refers to one range, else None (a constant).

    ``(r, c)`` is the cell the name is used from, which matters to relative references.
    """
    from atboffice.modules.spreadsheet.calc.name_offsets import name_ast
    from atboffice.modules.spreadsheet.calc.tokens import AreaRefNode, CellRefNode

    try:
        ast = name_ast(dn.ref, r, c)
    except Exception:
        return None
    if isinstance(ast, CellRefNode):
        return (ast.sheet, ast.r, ast.c, ast.r, ast.c)
    if isinstance(ast, AreaRefNode):
        return (ast.sheet, ast.r1, ast.c1, ast.r2, ast.c2)
    return None


# Excel keeps a sheet's print area and print titles as sheet-scoped built-in names.
PRINT_AREA = "_xlnm.Print_Area"
PRINT_TITLES = "_xlnm.Print_Titles"


def sync_print_names(workbook: Any) -> None:
    """Write each sheet's Page Setup print area / titles as ``_xlnm.*`` names."""
    from atboffice.modules.spreadsheet.calc.references import (
        abs_range_name,
        col_name,
        parse_range,
        quote_sheet,
    )
    from atboffice.modules.spreadsheet.printing.setup import get_print_setup
    from atboffice.modules.spreadsheet.tools.chart_builder import split_sheet_ref

    names = read(workbook)
    old = [(d.name, d.ref, d.local_sheet_id) for d in names]
    sheets = list(getattr(workbook, "sheets", None) or [])
    # Only sheets with a Page Setup in the model own their _xlnm names; names of
    # other sheets (not modelled there) are kept as they are.
    managed = {i for i, sh in enumerate(sheets) if "print_setup" in (sh.extra or {})}
    names = [
        d
        for d in names
        if d.name not in (PRINT_AREA, PRINT_TITLES) or d.local_sheet_id not in managed
    ]
    for idx, sheet in enumerate(sheets):
        if idx not in managed:
            continue
        setup = get_print_setup(sheet)
        q = quote_sheet(sheet.name)
        if setup.print_area:
            r1, c1, r2, c2 = setup.print_area
            ref = f"{q}!" + abs_range_name({"r1": r1, "c1": c1, "r2": r2, "c2": c2})
            # Page Setup holds the first of several areas; unedited, all of them stay (#1002).
            for name, areas, scope in old:
                if name == PRINT_AREA and scope == idx and "," in areas:
                    first = parse_range(split_sheet_ref(areas.split(",")[0])[1])
                    if first and [first[k] for k in ("r1", "c1", "r2", "c2")] == [r1, c1, r2, c2]:
                        ref = areas
            names.append(DefinedName(PRINT_AREA, ref, idx))
        parts = []
        if setup.title_rows:
            parts.append(f"{q}!${setup.title_rows[0] + 1}:${setup.title_rows[1] + 1}")
        if setup.title_cols:
            parts.append(f"{q}!${col_name(setup.title_cols[0])}:${col_name(setup.title_cols[1])}")
        if parts:
            names.append(DefinedName(PRINT_TITLES, ",".join(parts), idx))
    if [(d.name, d.ref, d.local_sheet_id) for d in names] != old:
        write(workbook, names)


def apply_print_names(workbook: Any) -> None:
    """Load ``_xlnm.Print_Area`` / ``Print_Titles`` into each sheet's Page Setup."""
    from atboffice.modules.spreadsheet.calc.references import MAXC, MAXR, parse_range
    from atboffice.modules.spreadsheet.printing.setup import get_print_setup, set_print_setup
    from atboffice.modules.spreadsheet.tools.chart_builder import split_sheet_ref

    sheets = list(getattr(workbook, "sheets", None) or [])
    for dn in read(workbook):
        if dn.name not in (PRINT_AREA, PRINT_TITLES) or dn.local_sheet_id is None:
            continue
        if not 0 <= dn.local_sheet_id < len(sheets):
            continue
        sheet = sheets[dn.local_sheet_id]
        setup = get_print_setup(sheet)
        for part in dn.ref.split(","):
            rg = parse_range(split_sheet_ref(part)[1])
            if rg is None:
                continue
            if dn.name == PRINT_AREA:
                setup.print_area = (rg["r1"], rg["c1"], rg["r2"], rg["c2"])
                break
            if rg["c1"] == 0 and rg["c2"] == MAXC - 1:
                setup.title_rows = (rg["r1"], rg["r2"])
            elif rg["r1"] == 0 and rg["r2"] == MAXR - 1:
                setup.title_cols = (rg["c1"], rg["c2"])
        was_dirty = getattr(sheet, "dirty", False)
        set_print_setup(sheet, setup)
        if "print_setup_loaded" in sheet.extra:
            sheet.extra["print_setup_loaded"] = setup.to_dict()
        sheet.dirty = was_dirty  # loading is not an edit
