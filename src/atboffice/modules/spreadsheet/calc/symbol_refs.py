# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cells behind the symbols of a formula: defined names and structured table references.

A formula's text says which cells ``A1:A9`` covers; what ``Prices`` or ``Table1[Amount]``
covers is up to the workbook. :class:`SymbolResolver` looks them up, so the dependency
graph can tell that such a formula reads a cell. It answers for the workbook as it was
when the resolver was made: :func:`symbol_signature` tells whether that still holds.
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.spreadsheet.calc.context import EvalContext
from atboffice.modules.spreadsheet.calc.tokens import ASTNode, NameNode, StructuredRefNode

Box = tuple[str, int, int, int, int]  # sheet, r1, c1, r2, c2


def symbol_signature(workbook: Any) -> tuple[Any, ...]:
    """What names and table references resolve against; a change makes old answers stale."""
    from atboffice.modules.spreadsheet.models import defined_names

    tables = tuple(
        (
            sheet.name,
            table.name,
            table.display_name,
            table.ref,
            tuple(getattr(table, key, None) for key in ("r1", "c1", "r2", "c2")),
            getattr(table, "header_row_count", None),
            getattr(table, "totals_row_count", None),
            tuple(str(col.name) for col in getattr(table, "columns", None) or ()),
        )
        for sheet in getattr(workbook, "sheets", None) or ()
        for table in getattr(sheet, "tables", None) or ()
    )
    return defined_names.signature(workbook), tables


class SymbolResolver:
    """Resolves names and table references of ``workbook`` to the cells they cover."""

    def __init__(self, workbook: Any) -> None:
        self.workbook = workbook
        # Answers by (name, sheet), for names that say other cells in each cell by that too.
        self._names: dict[tuple[Any, ...], tuple[list[Box], bool]] = {}
        self._moving: set[tuple[str, str]] = set()
        self._visiting: set[tuple[str, str]] = set()

    def resolve(self, node: ASTNode, sheet: str, r: int, c: int) -> tuple[list[Box], bool]:
        """(cells ``node`` covers for a formula at ``sheet!(r, c)``, whether that is all).

        The flag is False when the cells are only known by evaluating, as for a
        name defined with OFFSET: the formula must then be treated as volatile.
        """
        if isinstance(node, NameNode):
            return self._resolve_name(node, sheet, r, c)
        if isinstance(node, StructuredRefNode):
            from atboffice.modules.spreadsheet.calc.structured_refs import resolve_box

            ctx = EvalContext(
                workbook=self.workbook, current_sheet=sheet, current_row=r, current_col=c
            )
            box = resolve_box(node, ctx)
            return ([box], True) if isinstance(box, tuple) else ([], True)
        return [], True

    @staticmethod
    def _key(node: NameNode, sheet: str) -> tuple[str, str]:
        return node.name.lower(), f"{sheet}\0{node.sheet or ''}"

    def _resolve_name(self, node: NameNode, sheet: str, r: int, c: int) -> tuple[list[Box], bool]:
        from atboffice.modules.spreadsheet.calc.dag import CellAddress, extract_precedents
        from atboffice.modules.spreadsheet.calc.name_offsets import has_offsets, name_ast
        from atboffice.modules.spreadsheet.calc.parser import ParseError
        from atboffice.modules.spreadsheet.models import defined_names

        # The name's text is evaluated on the formula's sheet, so its answer depends on it.
        key = self._key(node, sheet)
        place = (*key, r, c)
        known = self._names.get(place if key in self._moving else key)
        if known is not None:
            return known
        if key in self._visiting:
            return [], True  # defined through itself: evaluates to an error
        dn = defined_names.lookup(self.workbook, node.name, node.sheet or sheet)
        boxes: list[Box] = []
        complete = True
        if dn is not None and dn.ref.strip():
            try:
                if has_offsets(dn.ref):
                    self._moving.add(key)
                found = extract_precedents(name_ast(dn.ref, r, c), default_sheet=sheet)
            except ParseError:
                found = None  # evaluates to #NAME?
            if found is not None:
                complete = not (found.volatile or found.opaque)
                for ref in (*found.refs, *found.soft_refs):
                    if isinstance(ref, CellAddress):
                        boxes.append((ref.sheet, ref.r, ref.c, ref.r, ref.c))
                    else:
                        boxes.append((ref.sheet, ref.r1, ref.c1, ref.r2, ref.c2))
                self._visiting.add(key)
                try:
                    for symbol in found.symbols:
                        # "This row" in a name means the formula's own row.
                        if isinstance(symbol, StructuredRefNode):
                            complete = False
                            continue
                        more, whole = self.resolve(symbol, sheet, r, c)
                        if (
                            isinstance(symbol, NameNode)
                            and self._key(symbol, sheet) in self._moving
                        ):
                            self._moving.add(key)  # through the other name
                        boxes.extend(more)
                        complete = complete and whole
                finally:
                    self._visiting.discard(key)
        self._names[place if key in self._moving else key] = (boxes, complete)
        return boxes, complete
