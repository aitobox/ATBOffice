# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Relative references in defined names (#1410).

A workbook keeps the formula of a name as it reads in cell A1. ``$L2`` in it therefore
means "column L, one row below the cell that uses the name", and ``$L1048576`` one row
above it: positions count on from the other edge of the sheet.
"""

from __future__ import annotations

from functools import lru_cache

from atboffice.modules.spreadsheet.calc.parser import ParseError, parse_cached, to_text
from atboffice.modules.spreadsheet.calc.references import map_ast, shift, walk
from atboffice.modules.spreadsheet.calc.tokens import AreaRefNode, ASTNode, CellRefNode


def moves_rows(node: ASTNode) -> bool:
    """Whether the rows of a reference depend on the cell it is used from."""
    if isinstance(node, CellRefNode):
        return not node.ra
    return isinstance(node, AreaRefNode) and node.kind != "cols" and not (node.ra1 and node.ra2)


def moves_cols(node: ASTNode) -> bool:
    """Whether the columns of a reference depend on the cell it is used from."""
    if isinstance(node, CellRefNode):
        return not node.ca
    return isinstance(node, AreaRefNode) and node.kind != "rows" and not (node.ca1 and node.ca2)


@lru_cache(maxsize=4096)
def has_offsets(ref: str) -> bool:
    """Whether the formula of a name holds a relative reference; raises ParseError."""
    found = False

    def visit(node: ASTNode) -> None:
        nonlocal found
        found = found or moves_rows(node) or moves_cols(node)

    walk(parse_cached(ref), visit)
    return found


def _in_order(node: ASTNode) -> ASTNode | None:
    """An area of which one corner went round the edge of the sheet, first corner first."""
    if not isinstance(node, AreaRefNode):
        return None
    if node.r1 > node.r2:
        node.r1, node.r2, node.ra1, node.ra2 = node.r2, node.r1, node.ra2, node.ra1
    if node.c1 > node.c2:
        node.c1, node.c2, node.ca1, node.ca2 = node.c2, node.c1, node.ca2, node.ca1
    return node


def _moved(ref: str, dr: int, dc: int) -> ASTNode:
    ast = parse_cached(ref)
    if not (dr or dc) or not has_offsets(ref):
        return ast  # shared with the parser's cache: not to be changed
    moved = shift(ast, dr, dc, wrap=True)  # a copy
    return map_ast(moved, _in_order) or moved


def name_ast(ref: str, r: int, c: int) -> ASTNode:
    """The formula of a name as the cell ``(r, c)`` uses it; raises ParseError."""
    return _moved(ref, r, c)


def _text_moved(ref: str, dr: int, dc: int) -> str:
    try:
        return to_text(_moved(ref, dr, dc)) if (dr or dc) and has_offsets(ref) else ref
    except ParseError:
        return ref  # kept as it was written


def shown_at(ref: str, r: int, c: int) -> str:
    """The text of a name's formula for a person whose active cell is ``(r, c)``."""
    return _text_moved(ref, r, c)


def typed_at(ref: str, r: int, c: int) -> str:
    """What to store for a formula typed with ``(r, c)`` active: as it reads in A1."""
    return _text_moved(ref, -r, -c)
