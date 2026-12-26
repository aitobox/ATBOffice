# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""East Asian layout: enclosed and combined characters, phonetic guides (#929).

Word stores an enclosed character as the field ``EQ \\o\\ac(○,字)`` and combined
characters as ``EQ \\o(\\s\\up 5(上),\\s\\do 2(下))``. A phonetic guide may be a field as
well: ``EQ \\* jc0 \\* hps16 \\o(\\s\\up 19(にがつ),二月)`` (#1049). Such a field is one character
of the text here (:class:`EqItem`), so the caret, selection and Delete treat it as Word does.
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
# Switches such as ``\* jc0 \* "Font:MS Mincho" \* hps16``, before or after the overstrike.
_SWITCHES = r"(?:\s*\\\*\s*(?:\"[^\"]*\"|[^\s\"\\]+))*"
_PHONETIC = re.compile(
    rf"\s*EQ(?P<switches>{_SWITCHES})\s*\\o\s*(?:\\a[lcrd]\s*)?"
    r"\(\s*\\s\s*\\up\s*(?P<up>\d+(?:\.\d+)?)\s*\((?P<reading>[^()\\]*)\)\s*[,;]"
    rf"(?P<base>[^()\\,;]+)\)(?:{_SWITCHES})\s*",
    re.I,
)
_READING_SIZE = re.compile(r"\\\*\s*hps\s*(\d+)", re.I)
_READING_ALIGN = re.compile(r"\\\*\s*jc\s*(\d)", re.I)
#: ``\* jcN`` -> w:rubyAlign.
_ALIGNS = ("center", "distributeLetter", "distributeSpace", "left", "right")

# The numbers in a field code that grow with the font size.
_OFFSET = re.compile(r"(\\(?:up|do)\s*|\\\*\s*hps\s*)(\d+)", re.I)


@dataclass(frozen=True)
class EqPart:
    """Text of an EQ field: where its first character is in the code, and its offset (pt)."""

    text: str
    at: int
    rise: float = 0.0


@dataclass(frozen=True)
class EqLayout:
    """What an EQ field shows: ``kind`` "enclose" (symbol, text), "combine" (top, bottom) or
    "phonetic" (reading, text), whose reading has a size and an alignment of its own."""

    kind: str
    first: EqPart
    second: EqPart
    size: float | None = None
    align: str = "center"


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
    if (match := _PHONETIC.fullmatch(code)) and match["base"].strip():
        reading = EqPart(match["reading"], match.start("reading"), float(match["up"]))
        size = _READING_SIZE.search(match["switches"])
        jc = _READING_ALIGN.search(match["switches"])
        index = int(jc[1]) if jc else 0
        return EqLayout(
            "phonetic",
            reading,
            EqPart(match["base"], match.start("base")),
            float(size[1]) / 2.0 if size and int(size[1]) else None,
            _ALIGNS[index] if index < len(_ALIGNS) else "center",
        )
    return None


@dataclass
class EqItem(RunItem):
    """An EQ field for an enclosed character, combined characters or a phonetic guide.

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
        """The characters without the enclosure or the reading."""
        eq = self.layout()
        if eq is None:
            return ""
        return eq.first.text + eq.second.text if eq.kind == "combine" else eq.second.text

    def as_ruby(self, r_pr: RunProperties, size: float) -> RubyItem | None:
        """The phonetic guide the field shows, to lay it out like a ``w:ruby``; else None.

        ``r_pr`` and ``size`` are the resolved formatting of the field.
        """
        eq = self.layout()
        if eq is None or eq.kind != "phonetic":
            return None
        parts = []
        for part in (eq.second, eq.first):
            own = copy.copy(self.props_at(part.at))
            if not own.font_ea_explicit:
                own.font_ea = r_pr.font_ea
            if not (own.sz_explicit or own.sz != 12.0):
                own.sz = size
            own.sz_explicit = True
            parts.append(own)
        reading_size = eq.size or (parts[1].sz if parts[1].sz != parts[0].sz else size / 2.0)
        return RubyItem(
            base=eq.second.text,
            rt=eq.first.text,
            base_r_pr=parts[0],
            rt_r_pr=parts[1],
            pr={
                "rubyAlign": eq.align,
                "hps": str(reading_size * 2.0),
                "hpsRaise": str(eq.first.rise * 2.0),
            },
            r_pr=self.r_pr,
        )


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
