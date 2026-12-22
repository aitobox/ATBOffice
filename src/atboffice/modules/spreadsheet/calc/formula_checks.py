# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Checks for formulas that Excel refuses to store.

Excel rejects a call that leaves out a required argument (``=SUM()`` shows "You've
entered too few arguments for this function"), and a workbook that holds one in
``<c><f>`` will not open (``-2146827284``, issue #778). These helpers find such a
call so the editor can keep the person editing and the writer can refuse it.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterator

from atboffice.modules.spreadsheet.calc.fn_info import get_function_info
from atboffice.modules.spreadsheet.calc.parser import parse
from atboffice.modules.spreadsheet.calc.tokens import ASTNode, FunctionCallNode, ParseError

# A call with nothing between its parentheses, outside string literals.
_EMPTY_CALL = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*\(\s*\)")
_STRING = re.compile(r'"(?:[^"]|"")*"')
_FUTURE_PREFIXES = ("_xlfn._xlws.", "_xlfn.", "_xlws.")


def _iter_nodes(node: ASTNode) -> Iterator[ASTNode]:
    stack: list[ASTNode] = [node]
    seen: set[int] = set()
    while stack:
        cur = stack.pop()
        if id(cur) in seen:
            continue
        seen.add(id(cur))
        yield cur
        if not dataclasses.is_dataclass(cur):
            continue
        for f in dataclasses.fields(cur):
            value = getattr(cur, f.name, None)
            if isinstance(value, ASTNode):
                stack.append(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, ASTNode):
                        stack.append(item)
                    elif isinstance(item, list):
                        stack.extend(x for x in item if isinstance(x, ASTNode))


def _bare_name(name: str) -> str:
    upper = name.upper()
    for prefix in _FUTURE_PREFIXES:
        if upper.startswith(prefix.upper()):
            return upper[len(prefix) :]
    return upper


def requires_argument(name: str) -> bool:
    """True when the catalogued function ``name`` has a required first argument."""
    info = get_function_info(_bare_name(name))
    if info is None or not info.args:
        return False
    first = info.args[0].strip()
    return not (first.startswith("[") or first == "...")


def missing_argument_call(ast: ASTNode) -> str | None:
    """Name of the first call in ``ast`` written with no arguments though it needs one."""
    for node in _iter_nodes(ast):
        if isinstance(node, FunctionCallNode) and not node.udf and not node.args:
            if requires_argument(node.name):
                return _bare_name(node.name)
    return None


def formula_missing_argument(formula: str) -> str | None:
    """Like :func:`missing_argument_call` for formula text (with or without ``=``).

    A quick text scan skips the parse for the usual formula that has no ``()`` at all,
    so the writer can call this for every formula cell.
    """
    body = formula[1:] if formula.startswith("=") else formula
    if not _EMPTY_CALL.search(_STRING.sub('""', body)):
        return None
    try:
        ast = parse(body)
    except (ParseError, RecursionError, ValueError):
        return None
    return missing_argument_call(ast)
