# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""East Asian layout: enclosed and combined characters, phonetic guides (#929).

Word stores an enclosed character as the field ``EQ \\o\\ac(○,字)`` and combined
characters as ``EQ \\o(\\s\\up 5(上),\\s\\do 2(下))``. Such a field is one character of the
text here (:class:`EqItem`), so the caret, selection and Delete treat it as Word does.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.models.document import RubyItem, RunItem, TextItem
from atboffice.modules.writer.models.properties import RunProperties

#: Enclosure -> the character Word draws around the text.
ENCLOSURES = {"circle": "○", "square": "□", "triangle": "△", "diamond": "◇"}
#: Most characters Word combines into one.
MAX_COMBINED = 6
#: Longest text laid out as two lines in one, or fitted into a width.
MAX_TWO_LINES = 100
#: Middle of an East Asian glyph above the baseline, in em.
_MIDDLE = 0.38

_ENCLOSE = re.compile(r"\s*EQ\s+\\o\s*\\ac\s*\(\s*([○□△◇])\s*[,;](.*)\)\s*", re.I | re.S)
_COMBINE = re.compile(
    r"\s*EQ\s+\\o\s*\(\s*\\s\s*\\up\s*(\d+)\s*\(([^()]*)\)\s*[,;]"
    r"\s*\\s\s*\\do\s*(\d+)\s*\(([^()]*)\)\s*\)\s*",
    re.I,
)


_OFFSET = re.compile(r"(\\(?:up|do)\s+)(\d+)")


@dataclass(frozen=True)
class EqPart:
    """Text of an EQ field: where its first character is in the code, and its offset (pt)."""

    text: str
    at: int
    rise: float = 0.0


@dataclass(frozen=True)
class EqLayout:
    """What an EQ field shows: ``kind`` "enclose" (symbol, text) or "combine" (top, bottom)."""

    kind: str
    first: EqPart
    second: EqPart


def parse_eq(code: str) -> EqLayout | None:
    """The layout of an EQ field code Quire can draw, else None."""
    if match := _ENCLOSE.fullmatch(code):
        text = match[2]
        lead = len(text) - len(text.lstrip())
        text = text.strip()
        if not text or any(c in text for c in "()\\,;"):
            return None
        symbol = EqPart(match[1], match.start(1))
        return EqLayout("enclose", symbol, EqPart(text, match.start(2) + lead))
    if match := _COMBINE.fullmatch(code):
        top = EqPart(match[2], match.start(2), float(match[1]))
        return EqLayout("combine", top, EqPart(match[4], match.start(4), -float(match[3])))
    return None


@dataclass
class EqItem(RunItem):
    """An EQ field for an enclosed character or combined characters.

    ``parts`` is the field code in pieces, each with its own formatting: Word sizes and
    raises the enclosure and the character separately.
    """

    parts: list[tuple[str, RunProperties]] = field(default_factory=list)

    def __init__(
        self, parts: list[tuple[str, RunProperties]], r_pr: RunProperties | None = None
    ) -> None:
        super().__init__(t="eq", r_pr=r_pr or RunProperties())
        self.parts = parts

    @property
    def code(self) -> str:
        return "".join(text for text, _r_pr in self.parts)

    def layout(self) -> EqLayout | None:
        return parse_eq(self.code)

    def props_at(self, index: int) -> RunProperties:
        """The formatting of character ``index`` of the field code."""
        for text, r_pr in self.parts:
            if index < len(text):
                return r_pr
            index -= len(text)
        return self.r_pr

    def shown(self) -> str:
        """The characters without the enclosure."""
        eq = self.layout()
        if eq is None:
            return ""
        return eq.second.text if eq.kind == "enclose" else eq.first.text + eq.second.text


def _sized(r_pr: RunProperties, size: float, position: float = 0.0) -> RunProperties:
    out = copy.deepcopy(r_pr)
    out.ins = out.del_rev = out.chg = None
    out.sz = round(size * 2.0) / 2.0  # files count half points
    out.position = round(position * 2.0) / 2.0
    return out


def enclosed(
    text: str, enclosure: str, r_pr: RunProperties, size: float, *, enlarge: bool
) -> EqItem:
    """``text`` in an ``enclosure``, which grows round it or which it shrinks into.

    Here and below ``size`` is that of the text with its styles applied.
    """
    symbol, inner = (size * 1.5, size) if enlarge else (size, size * 0.62)
    rise = _MIDDLE * (symbol - inner)
    plain = _sized(r_pr, size)
    return EqItem(
        [
            ("eq \\o\\ac(", plain),
            (ENCLOSURES[enclosure], _sized(r_pr, symbol, -rise if enlarge else 0.0)),
            (",", plain),
            (text, _sized(r_pr, inner, 0.0 if enlarge else rise)),
            (")", plain),
        ],
        copy.deepcopy(r_pr),
    )


def combined(text: str, r_pr: RunProperties, size: float) -> EqItem:
    """``text`` as one character: its first half above the second, both at half size."""
    cut = (len(text) + 1) // 2
    small = _sized(r_pr, max(1.0, size / 2.0))
    up, down = max(1, round(size * 0.42)), max(1, round(size * 0.1))
    plain = _sized(r_pr, size)
    return EqItem(
        [
            (f"eq \\o(\\s\\up {up}(", plain),
            (text[:cut], small),
            (f"),\\s\\do {down}(", plain),
            (text[cut:], small),
            ("))", plain),
        ],
        copy.deepcopy(r_pr),
    )


def phonetic(
    base: str, reading: str, r_pr: RunProperties, size: float, reading_size: float, align: str
) -> RubyItem:
    """``base`` with ``reading`` above it, at ``reading_size`` points."""
    small = _sized(r_pr, reading_size)
    small.position = r_pr.position
    return RubyItem(
        base=base,
        rt=reading,
        base_r_pr=_sized(r_pr, size, r_pr.position),
        rt_r_pr=small,
        pr={
            "rubyAlign": align,
            "hps": str(round(reading_size * 2.0)),
            "hpsRaise": str(max(1, round(size * 2.0 * 0.9))),
            "hpsBaseText": str(round(size * 2.0)),
            "lid": r_pr.lang_ea or "zh-CN",
        },
        r_pr=copy.deepcopy(r_pr),
    )


def format_item(item: Any, apply: Callable[[RunProperties], None]) -> bool:
    """Format a phonetic guide or an EQ character as a whole; False for other items.

    Its parts keep their relative sizes and offsets. With Track Changes on the change is
    not recorded, as the parts of the field have no place for it.
    """

    def change(r_pr: RunProperties, ratio: float | None = None) -> None:
        size, explicit, position = r_pr.sz, r_pr.sz_explicit, r_pr.position
        tracked = r_pr.chg
        apply(r_pr)
        r_pr.chg = tracked
        if ratio is not None:
            r_pr.sz, r_pr.position = round(size * ratio * 2) / 2, round(position * ratio * 2) / 2
            r_pr.sz_explicit = explicit or ratio != 1.0

    if isinstance(item, RubyItem):
        before = item.base_r_pr.sz
        change(item.r_pr)
        change(item.base_r_pr)
        ratio = item.base_r_pr.sz / before
        change(item.rt_r_pr, ratio)
        sizes = {k: item.pr[k] for k in ("hps", "hpsRaise", "hpsBaseText") if k in item.pr}
        item.pr = {**item.pr, **{k: _scaled(v, ratio) for k, v in sizes.items()}}
        return True
    if not isinstance(item, EqItem) or not item.parts:
        return False
    probe = copy.deepcopy(item.parts[0][1])
    before = probe.sz
    apply(probe)
    ratio = probe.sz / before
    change(item.r_pr)
    parts = []
    for text, r_pr in item.parts:
        own = copy.deepcopy(r_pr)
        change(own, ratio)
        if ratio != 1.0:  # the offsets in the code of combined characters
            text = _OFFSET.sub(lambda m: m[1] + _scaled(m[2], ratio), text)
        parts.append((text, own))
    item.parts = parts
    return True


def _scaled(number: str, ratio: float) -> str:
    try:
        return str(max(1, round(float(number) * ratio)))
    except ValueError:
        return number


def base_text(item: Any) -> str | None:
    """The text under a phonetic guide, or of an enclosed or combined character."""
    if isinstance(item, RubyItem):
        return item.base
    return item.shown() if isinstance(item, EqItem) else None


def flat_runs(runs: list[Any]) -> list[Any]:
    """``runs`` with guides and EQ characters as plain text, for formats without them."""
    out = []
    for item in runs:
        text = base_text(item)
        out.append(item if text is None else TextItem(text=text, r_pr=copy.deepcopy(item.r_pr)))
    return out


def in_two_lines(r_pr: Any) -> bool:
    """Whether w:eastAsianLayout sets the run as two lines in one."""
    attrs = getattr(r_pr, "ea_layout", None) or {}
    return str(attrs.get("combine", "0")).lower() in ("1", "true", "on")


__all__ = [
    "ENCLOSURES",
    "MAX_COMBINED",
    "MAX_TWO_LINES",
    "EqItem",
    "base_text",
    "combined",
    "enclosed",
    "flat_runs",
    "format_item",
    "in_two_lines",
    "parse_eq",
    "phonetic",
]
