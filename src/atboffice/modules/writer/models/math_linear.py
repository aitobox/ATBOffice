# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Linear equation format <-> OMML math nodes, for the Quire equation editor (#522).

A subset of Word's linear (UnicodeMath) format:

* ``a/b`` fraction, ``x^2`` superscript, ``x_i`` subscript, ``x_i^2`` both
* ``√(x)`` or ``sqrt(x)`` square root, ``√(3&x)`` cube root (degree & radicand)
* ``∫_a^b f``, ``∑_(i=1)^n i``, ``∏``, ``∮`` n-ary operators (limits optional)
* ``(…)``, ``[…]``, ``{…}`` growing delimiters; ``〖…〗`` invisible grouping
* ``■(a&b@c&d)`` matrix: ``&`` separates columns, ``@`` rows
* other characters (letters, digits, operators, Greek, ``±×÷≤≥≠∞``) are text
"""

from __future__ import annotations

from atboffice.modules.writer.models.omml import (
    MathDelimiter,
    MathFraction,
    MathMatrix,
    MathNary,
    MathNode,
    MathRadical,
    MathRun,
    MathSub,
    MathSubSup,
    MathSup,
)

NARY_OPS = "∫∬∭∮∑∏∐⋃⋂"
_OPEN = {"(": ")", "[": "]", "{": "}", "〖": "〗"}
_GROUP_OPEN, _GROUP_CLOSE = "〖", "〗"
_MATRIX = "■"


class _Parser:
    def __init__(self, text: str) -> None:
        self.s = text.replace("sqrt(", "√(")
        self.i = 0

    def peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def take(self) -> str:
        ch = self.peek()
        self.i += 1
        return ch

    def parse_seq(self, stop: str = "") -> list[MathNode]:
        nodes: list[MathNode] = []
        while self.i < len(self.s) and self.peek() not in stop:
            term = self.parse_term(stop)
            if self.peek() == "/" and "/" not in stop:
                self.take()
                den = self.parse_term(stop)
                nodes.append(MathFraction(num=_unwrap(term), den=_unwrap(den)))
            else:
                nodes.extend(term)
        return _merge_runs(nodes)

    def parse_term(self, stop: str) -> list[MathNode]:
        ch = self.peek()
        if ch in NARY_OPS:
            self.take()
            sub, sup = self.parse_scripts(stop)
            while self.peek() == " ":
                self.take()
            base = self.parse_term(stop) if self.peek() and self.peek() not in stop else []
            return [
                MathNary(
                    op=ch,
                    sub=sub,
                    sup=sup,
                    base=_unwrap(base),
                    sub_hide=not sub,
                    sup_hide=not sup,
                    lim_loc="subSup" if ch in "∫∬∭∮" else "undOvr",
                )
            ]
        base = self.parse_atom(stop)
        sub, sup = self.parse_scripts(stop)
        if sub and sup:
            return [MathSubSup(base=_unwrap(base), sub=sub, sup=sup)]
        if sup:
            return [MathSup(base=_unwrap(base), sup=sup)]
        if sub:
            return [MathSub(base=_unwrap(base), sub=sub)]
        return base

    def parse_scripts(self, stop: str) -> tuple[list[MathNode], list[MathNode]]:
        sub: list[MathNode] = []
        sup: list[MathNode] = []
        while self.peek() in ("_", "^") and self.peek():
            mark = self.take()
            arg = _unwrap(self.parse_atom(stop + "_^/"))
            if mark == "_":
                sub = arg
            else:
                sup = arg
        return sub, sup

    def parse_atom(self, stop: str) -> list[MathNode]:
        ch = self.peek()
        if not ch or ch in stop:
            return []
        if ch == "√":
            self.take()
            if self.peek() == "(":
                self.take()
                inner = self.parse_seq(")&")
                deg: list[MathNode] = []
                if self.peek() == "&":
                    self.take()
                    deg, inner = inner, self.parse_seq(")")
                if self.peek() == ")":
                    self.take()
                return [MathRadical(base=inner, deg=deg, deg_hide=not deg)]
            return [MathRadical(base=_unwrap(self.parse_atom(stop)), deg_hide=True)]
        if ch == _MATRIX and self.s[self.i + 1 : self.i + 2] == "(":
            self.i += 2
            rows: list[list[list[MathNode]]] = [[]]
            while self.peek() and self.peek() != ")":
                rows[-1].append(self.parse_seq("&@)"))
                sep = self.take() if self.peek() in ("&", "@") else ""
                if sep == "@":
                    rows.append([])
            if self.peek() == ")":
                self.take()
            return [MathMatrix(rows=[r for r in rows if r])]
        if ch in _OPEN:
            close = _OPEN[self.take()]
            inner = self.parse_seq(close)
            if self.peek() == close:
                self.take()
            if ch == _GROUP_OPEN:
                return inner
            return [MathDelimiter(items=[inner], beg_chr=ch, end_chr=close)]
        if ch.isdigit() or ch == ".":  # a number is one atom: 12.5^2
            start = self.i
            while self.peek() and (self.peek().isdigit() or self.peek() == "."):
                self.i += 1
            return [MathRun(text=self.s[start : self.i])]
        self.take()
        return [] if ch == " " else [MathRun(text=ch)]


def _unwrap(nodes: list[MathNode]) -> list[MathNode]:
    """``(a+b)/c`` uses the parentheses as grouping: drop a lone delimiter's brackets."""
    if len(nodes) == 1 and isinstance(nodes[0], MathDelimiter) and nodes[0].beg_chr == "(":
        return list(nodes[0].items[0]) if nodes[0].items else []
    return nodes


def _merge_runs(nodes: list[MathNode]) -> list[MathNode]:
    out: list[MathNode] = []
    for node in nodes:
        if isinstance(node, MathRun) and out and isinstance(out[-1], MathRun):
            out[-1] = MathRun(text=out[-1].text + node.text)
        else:
            out.append(node)
    return out


def linear_to_nodes(text: str) -> list[MathNode]:
    """Parse the linear equation format into OMML math nodes."""
    return _Parser(text.strip()).parse_seq()


def _group(nodes: list[MathNode]) -> str:
    text = nodes_to_linear(nodes)
    simple = len(nodes) == 1 and isinstance(nodes[0], MathRun) and len(text) == 1
    return (
        text if simple or (len(nodes) == 1 and not isinstance(nodes[0], MathRun)) else f"({text})"
    )


def nodes_to_linear(nodes: list[MathNode]) -> str:
    """Write OMML math nodes in the linear equation format (for editing)."""
    parts: list[str] = []
    for n in nodes:
        if isinstance(n, MathRun):
            parts.append(n.text)
        elif isinstance(n, MathFraction):
            parts.append(f"{_group(n.num)}/{_group(n.den)}")
        elif isinstance(n, MathSubSup):
            parts.append(f"{_group(n.base)}_{_group(n.sub)}^{_group(n.sup)}")
        elif isinstance(n, MathSup):
            parts.append(f"{_group(n.base)}^{_group(n.sup)}")
        elif isinstance(n, MathSub):
            parts.append(f"{_group(n.base)}_{_group(n.sub)}")
        elif isinstance(n, MathRadical):
            deg = "" if n.deg_hide or not n.deg else f"{nodes_to_linear(n.deg)}&"
            parts.append(f"√({deg}{nodes_to_linear(n.base)})")
        elif isinstance(n, MathNary):
            sub = "" if n.sub_hide or not n.sub else f"_{_group(n.sub)}"
            sup = "" if n.sup_hide or not n.sup else f"^{_group(n.sup)}"
            parts.append(f"{n.op}{sub}{sup} {_group(n.base)}" if n.base else f"{n.op}{sub}{sup}")
        elif isinstance(n, MathDelimiter):
            inner = n.sep_chr.join(nodes_to_linear(item) for item in n.items)
            parts.append(f"{n.beg_chr}{inner}{n.end_chr}")
        elif isinstance(n, MathMatrix):
            rows = "@".join("&".join(nodes_to_linear(c) for c in row) for row in n.rows)
            parts.append(f"■({rows})")
        else:
            base = getattr(n, "base", None)
            parts.append(nodes_to_linear(base) if isinstance(base, list) else "")
    return "".join(parts)
