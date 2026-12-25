# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Mail merge rules: the IF, NEXT and ASK fields (#961).

A rule compares a merge field, so its code holds another field:
``IF { MERGEFIELD City } = "Paris" "yes" "no"``. Quire keeps the code of a field as text;
the inner field stands in it in braces, as Word shows it with Alt+F9. The DOCX reader and
writer turn the braces into a nested field and back.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

#: Comparisons as Word writes them; the last two test for an empty field.
OPERATORS = ("=", "<>", "<", ">", "<=", ">=")

NESTED_RE = re.compile(r"\{\s*(MERGEFIELD\s[^{}]*?)\s*\}", re.IGNORECASE)
_RULE_RE = re.compile(r"^\s*(IF|NEXT|ASK)\b", re.IGNORECASE)
_QUOTED = r'"((?:[^"\\]|\\.)*)"'
_IF_RE = re.compile(
    rf"^\s*IF\s+\{{\s*(MERGEFIELD\s[^{{}}]*?)\s*\}}\s*(<>|<=|>=|=|<|>)\s*{_QUOTED}"
    rf"\s*{_QUOTED}\s*(?:{_QUOTED})?",
    re.IGNORECASE,
)
_ASK_RE = re.compile(rf"^\s*ASK\s+(\w+)\s+{_QUOTED}(.*)$", re.IGNORECASE | re.DOTALL)
_DEFAULT_RE = re.compile(rf"\\d\s+{_QUOTED}", re.IGNORECASE)

NEXT_CODE = "NEXT"


@dataclass(frozen=True)
class Question:
    """What an ASK field asks for: the answer goes into ``bookmark``."""

    bookmark: str
    prompt: str
    default: str = ""


def quoted(text: str) -> str:
    """``text`` as a quoted argument of a field code."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _unquoted(text: str | None) -> str:
    return re.sub(r"\\(.)", r"\1", text or "")


def if_code(field: str, operator: str, value: str, then: str, otherwise: str) -> str:
    name = quoted(field) if re.search(r"\s", field) else field
    return (
        f"IF {{ MERGEFIELD {name} }} {operator} {quoted(value)} {quoted(then)} {quoted(otherwise)}"
    )


def ask_code(question: Question) -> str:
    """The code of an ASK field that asks once for the whole merge (``\\o``)."""
    return f"ASK {question.bookmark} {quoted(question.prompt)} \\d {quoted(question.default)} \\o"


def rule_kind(instr: str) -> str:
    """``IF``, ``NEXT`` or ``ASK`` for a rule of a mail merge, and "" for any other code.

    An IF field that compares no merge field is left to Word: its result is kept as it is.
    """
    match = _RULE_RE.match(instr or "")
    if match is None:
        return ""
    kind = match.group(1).upper()
    return kind if kind != "IF" or _IF_RE.match(instr) else ""


def has_nested_field(instr: str) -> bool:
    """Whether ``instr`` is the code of an IF field with a merge field in braces in it."""
    match = _RULE_RE.match(instr or "")
    return bool(match and match.group(1).upper() == "IF" and NESTED_RE.search(instr))


def parse_question(instr: str) -> Question | None:
    match = _ASK_RE.match(instr or "")
    if match is None:
        return None
    default = _DEFAULT_RE.search(match.group(3))
    return Question(
        match.group(1), _unquoted(match.group(2)), _unquoted(default.group(1)) if default else ""
    )


def _compare(left: str, operator: str, right: str) -> bool:
    a: Any = left.strip()
    b: Any = right.strip()
    try:
        a, b = float(a.replace(",", "")), float(b.replace(",", ""))
    except ValueError:
        if operator in ("=", "<>") and any(c in b for c in "*?"):
            pattern = "".join({"*": ".*", "?": "."}.get(c, re.escape(c)) for c in b)
            same = re.fullmatch(pattern, a, re.DOTALL) is not None
            return same == (operator == "=")
    return {
        "=": a == b,
        "<>": a != b,
        "<": a < b,
        ">": a > b,
        "<=": a <= b,
        ">=": a >= b,
    }[operator]


def evaluate_if(instr: str, value_of: Callable[[str], str]) -> str:
    """The text an IF rule shows; ``value_of`` gives the value of a MERGEFIELD code."""
    match = _IF_RE.match(instr)
    if match is None:
        return ""
    field, operator, value, then, otherwise = match.groups()
    chosen = _compare(value_of(field), operator, _unquoted(value))
    text = _unquoted(then if chosen else otherwise)
    return NESTED_RE.sub(lambda m: value_of(m.group(1)), text)


def questions(doc: Any) -> Iterator[Question]:
    """The questions of the ASK fields in the body, each bookmark once."""
    seen: set[str] = set()
    for p in doc.main.paras:
        for item in p.runs:
            question = parse_question(getattr(item, "instr", "")) if item.t == "fb" else None
            if question is not None and question.bookmark not in seen:
                seen.add(question.bookmark)
                yield question
