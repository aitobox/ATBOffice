# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text laid out inside one portion: enclosed and combined characters, two lines in one.

Such a portion is painted piece by piece (#929); lines, the caret and hit testing see a
single portion of a fixed width.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from atboffice.modules.writer.models.asian_layout import MAX_TWO_LINES, EqItem

#: ``measure(text, size, family) -> width`` and ``metrics(size, family) -> (ascent, descent)``.
Measure = Callable[[str, float, str], float]
Metrics = Callable[[float, str], tuple[float, float]]

#: w:combineBrackets -> the pair drawn round two lines in one.
BRACKETS = {"round": "()", "square": "[]", "angle": "〈〉", "curly": "{}"}
#: Baselines of the two lines above the baseline of the text, in em of the text.
_UPPER, _LOWER = 0.42, -0.08


@dataclass(frozen=True)
class TextPiece:
    """Text at ``x`` from the start of its portion and ``rise`` above the baseline, in points."""

    text: str
    family: str
    size: float
    x: float
    rise: float


@dataclass(frozen=True)
class Composed:
    pieces: tuple[TextPiece, ...]
    width: float
    ascent: float
    descent: float


def _family(r_pr: Any, text: str, fallback: Any) -> str:
    east = any(ord(c) >= 0x2E80 or c in "○□△◇" for c in text)
    name, explicit = ("font_ea", "font_ea_explicit") if east else ("font", "font_explicit")
    return str(getattr(r_pr if getattr(r_pr, explicit) else fallback, name))


def _finish(pieces: Sequence[TextPiece], width: float, metrics: Metrics) -> Composed:
    ascent = descent = 0.0
    for piece in pieces:
        up, down = metrics(piece.size, piece.family)
        ascent, descent = max(ascent, up + piece.rise), max(descent, down - piece.rise)
    return Composed(tuple(pieces), width, ascent, descent)


def compose_eq(
    item: EqItem, r_pr: Any, size: float, measure: Measure, metrics: Metrics
) -> Composed | None:
    """The pieces of an EQ field; ``r_pr`` and ``size`` are its resolved formatting."""
    eq = item.layout()
    if eq is None:
        return None
    rows = []
    for part in (eq.first, eq.second):
        own = item.props_at(part.at)
        own_size = own.sz if own.sz_explicit or own.sz != 12.0 else size
        family = _family(own, part.text, r_pr)
        rows.append((part, family, own_size, own.position, measure(part.text, own_size, family)))
    width = max(row[4] for row in rows)
    pieces = [
        TextPiece(part.text, family, own_size, (width - own_width) / 2.0, part.rise + position)
        for part, family, own_size, position, own_width in rows
    ]
    return _finish(pieces, width, metrics)


def compose_two_lines(
    text: str, r_pr: Any, size: float, measure: Measure, metrics: Metrics
) -> Composed | None:
    """``text`` as two half-size lines, in the brackets w:eastAsianLayout asks for."""
    if not 0 < len(text) <= MAX_TWO_LINES or any(c in text for c in "\n\t"):
        return None
    family, half = _family(r_pr, text, r_pr), size / 2.0
    widths = [measure(c, half, family) for c in text]
    total, best, cut = sum(widths), float("inf"), len(text)
    done = 0.0
    for i, width in enumerate(widths, 1):
        done += width
        longer = max(done, total - done)
        if longer < best:
            best, cut = longer, i
    pair = BRACKETS.get(str((r_pr.ea_layout or {}).get("combineBrackets", "none")), "")
    opening = measure(pair[0], size, family) if pair else 0.0
    upper, lower = measure(text[:cut], half, family), measure(text[cut:], half, family)
    inner = max(upper, lower)
    pieces = [
        TextPiece(text[:cut], family, half, opening + (inner - upper) / 2.0, size * _UPPER),
        TextPiece(text[cut:], family, half, opening + (inner - lower) / 2.0, size * _LOWER),
    ]
    width = opening + inner
    if pair:
        pieces.insert(0, TextPiece(pair[0], family, size, 0.0, 0.0))
        pieces.append(TextPiece(pair[1], family, size, width, 0.0))
        width += measure(pair[1], size, family)
    return _finish([p for p in pieces if p.text], width, metrics)


def fit_text(portions: Sequence[Any], spans: Sequence[tuple[int, int, dict[str, str]]]) -> None:
    """Space the characters of w:fitText runs so that they fill the given width.

    ``spans`` are ``(first portion, end, attributes)``; neighbours with one w:id are fitted
    together.
    """
    groups: list[tuple[int, int, dict[str, str]]] = []
    for start, end, attrs in spans:
        if groups and groups[-1][1] == start and groups[-1][2] == attrs and attrs.get("id"):
            start = groups.pop()[0]
        groups.append((start, end, attrs))
    for start, end, attrs in groups:
        try:
            target = float(attrs.get("val") or 0) / 20.0
        except ValueError:
            continue
        fitted = [po for po in portions[start:end] if po.text and po.length == len(po.text)]
        count = sum(len(po.text) for po in fitted)
        if target <= 0 or not count:
            continue
        extra = (target - sum(po.width for po in fitted)) / count
        for po in fitted:
            po.letter_spacing += extra
            po.width += extra * len(po.text)


__all__ = ["Composed", "TextPiece", "compose_eq", "compose_two_lines", "fit_text"]
