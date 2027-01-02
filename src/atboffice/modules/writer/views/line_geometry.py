# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared visual geometry of one laid-out line (#472).

Painting, the caret, selection highlights and mouse hit-testing all place glyphs with
:class:`LineVisualGeometry`, so they cannot disagree about where a character is drawn.
Positions are in the measuring device's units (canvas pixels on screen, points in the
headless fallback), relative to the line's start x (``indent_left`` already applied).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from atboffice.modules.writer.layout.portions import PortionType, is_cjk_char
from atboffice.modules.writer.models.document import NoteRefItem
from atboffice.modules.writer.models.omml import OfficeMathItem

# Advance of ``text`` drawn with ``portion``'s font, in device units.
MeasureFn = Callable[[Any, str], float]


class RtlLine(Protocol):
    """The two QTextLine calls RTL geometry needs."""

    def cursorToX(self, cursor_pos: int) -> Any: ...  # noqa: N802 - Qt API name

    def xToCursor(self, x: float) -> int: ...  # noqa: N802 - Qt API name


# Build the RTL text line of some portions for (portions, box_width, fill, by_letter). Each
# portion keeps its own font and height above the baseline; ``fill`` is the width to spread
# the spaces to, or with ``by_letter`` the letters of a distributed line.
RtlLayoutFn = Callable[[Sequence[Any], float, "float | None", bool], "RtlLine | None"]

_TEXTUAL = (PortionType.TEXT, PortionType.BLANK)


@dataclass
class PortionSlot:
    """Where one portion is drawn: ``x`` and ``advance`` in device units."""

    portion: Any
    x: float
    advance: float
    # Extra space after this portion (justified CJK gap), not part of its glyphs.
    gap_after: float = 0.0
    # Spread blank advance evenly over its characters instead of measuring them.
    stretched: bool = False


def rtl_base_portion(portions: Sequence[Any]) -> Any:
    """The portion whose font an RTL line has where no other is set: not a raised mark."""
    texts = [po for po in portions if po.type == PortionType.TEXT] or portions
    return next((po for po in texts if not po.baseline_shift), texts[0])


def _split_list_label(portions: list[Any]) -> tuple[Any, list[Any]]:
    """The number or bullet at the start of a line that a tab follows, and what is after it."""
    if (
        len(portions) > 1
        and portions[0].type == PortionType.TEXT
        and portions[0].text
        and portions[0].length == 0
        and portions[1].type == PortionType.TAB
        and portions[1].length == 0
    ):
        return portions[0], portions[2:]
    return None, portions


def trim_trailing_blanks(portions: list[Any]) -> list[Any]:
    trimmed = list(portions)
    while trimmed and trimmed[-1].type == PortionType.BLANK:
        trimmed.pop()
    return trimmed


class LineVisualGeometry:
    """Per-portion positions of a line and offset <-> x mapping, exactly as painted."""

    def __init__(
        self,
        line: Any,
        measure: MeasureFn,
        units_per_pt: float,
        rtl_layout: RtlLayoutFn | None = None,
    ) -> None:
        self.line = line
        self._measure = measure
        self._k = units_per_pt
        self.slots: list[PortionSlot] = []
        # Painting mode: "rtl", "justify_cjk", "justify_latin" or "normal".
        self.mode = "normal"
        self.rtl_line: RtlLine | None = None
        self.rtl_left = 0.0
        self.rtl_box_width = 0.0
        self._rtl_tail = 0.0
        self.rtl_portions: list[Any] = []
        # The number of a list item, right of its text: its slot, line and the line's x.
        self.rtl_label: tuple[PortionSlot, RtlLine, float] | None = None
        self._last_ink: Any = None
        self._build(rtl_layout)

    # ------------------------------------------------------------------ build
    def _advance(self, po: Any) -> float:
        if po.pieces:
            return float(self._k * po.width)
        advance = self._measure(po, po.text) if po.text else 0.0
        advance -= self._k * getattr(po, "tail_spacing", 0.0)
        if po.ruby_text:  # a phonetic guide may be wider than the text under it
            return max(advance, self._k * po.width)
        if po is self._last_ink:
            return advance  # nothing follows on this line that the gap could keep apart
        # The gap between ideographs and Latin text or digits follows the glyphs (#1022).
        return advance + self._k * getattr(po, "autospace", 0.0)

    def _build(self, rtl_layout: RtlLayoutFn | None) -> None:
        line = self.line
        portions = list(line.portions)
        if not portions:
            return
        ink = trim_trailing_blanks(portions)
        self._last_ink = ink[-1] if ink else None
        if (
            getattr(line, "is_rtl", False)
            and rtl_layout is not None
            and self._build_rtl(portions, rtl_layout)
        ):
            return
        extra_blank = getattr(line, "extra_space_per_blank", 0.0)
        extra_cjk = getattr(line, "extra_space_per_cjk_gap", 0.0)
        can_coalesce = math.isclose(extra_blank, 0.0, abs_tol=1e-6)
        if ((not can_coalesce) or extra_cjk > 1e-6) and self._build_justified(portions):
            return
        self._build_normal(portions, can_coalesce)

    def _build_rtl(self, portions: list[Any], rtl_layout: RtlLayoutFn) -> bool:
        label, body = _split_list_label(portions)
        text_pts = trim_trailing_blanks(body)
        if label is not None and not text_pts:
            text_pts = body  # an item without text still has its number on the right
        if any(po.type not in _TEXTUAL or po.pieces for po in text_pts):
            return False
        full_text = "".join(po.text for po in text_pts)
        if not full_text and label is None:
            return False
        right = self._k * self.line.width
        if label is not None:
            label_w = self._advance(label)
            label_box = label_w + 8.0
            label_line = rtl_layout([label], label_box, None, False)
            if label_line is None:
                return False
            slot = PortionSlot(label, right - label_w, label_w)
            label_left = right - label_box
            right -= self._k * (label.width + portions[1].width)
        # Qt leaves the letter spacing after the last letter as well (#1159).
        tail = self._k * sum(getattr(po, "tail_spacing", 0.0) for po in text_pts)
        box_w = max(20.0, self._k * max(self.line.width, 10.0) + 8.0) + tail
        if full_text:
            # A justified line meets both margins whatever the paint font measures: layout
            # measures right-to-left text letter by letter in the stand-in face, so the
            # shaped line can be narrower, with nothing left to spread (Windows, #1202).
            # A distributed line likewise has its letter spacing evened out (#1159).
            by_letter = getattr(self.line, "jc", "") == "distribute" and tail > 0.0
            spread = by_letter or (
                abs(getattr(self.line, "extra_space_per_blank", 0.0)) > 1e-6
                or getattr(self.line, "jc", "") == "both"
            )
            fill = right if spread and right > 0.0 else None
            tline = rtl_layout(text_pts, box_w, fill, by_letter)
            if tline is None:
                return False
            self.rtl_line = tline
            # Qt keeps a letter's spacing on its right, so evening it out also moves the
            # line's right end.
            tail += getattr(tline, "extra_tail", 0.0)
        self.mode = "rtl"
        self.rtl_box_width = box_w
        self._rtl_tail = tail
        self.rtl_left = right - box_w + tail
        self.rtl_portions = text_pts
        if label is not None:
            self.rtl_label = (slot, label_line, label_left)
            self.slots.append(slot)
        char_pos = 0
        for po in text_pts:
            end = char_pos + len(po.text)
            a = self.rtl_left + self._rtl_x(char_pos)
            b = self.rtl_left + self._rtl_x(end)
            self.slots.append(PortionSlot(po, min(a, b), abs(b - a)))
            char_pos = end
        return True

    def _rtl_x(self, index: int) -> float:
        if self.rtl_line is None:  # a list item without text: where its text would start
            return self.rtl_box_width - self._rtl_tail
        res = self.rtl_line.cursorToX(index)
        x = float(res[0] if isinstance(res, tuple) else res)
        return min(x, self.rtl_box_width - self._rtl_tail) if self._rtl_tail else x

    def _build_justified(self, portions: list[Any]) -> bool:
        trimmed = trim_trailing_blanks(portions)
        if not trimmed or not all(p.type in _TEXTUAL for p in trimmed):
            return False
        target_w = self._k * self.line.width
        adv = [self._advance(p) for p in trimmed]
        blank_idx = [i for i, p in enumerate(trimmed) if p.type == PortionType.BLANK]
        has_cjk = any(
            p.type == PortionType.TEXT and p.text and is_cjk_char(p.text[0]) for p in trimmed
        )
        if has_cjk:
            gaps: set[int] = set()
            for i in range(len(trimmed) - 1):
                cur, nxt = trimmed[i], trimmed[i + 1]
                if (
                    cur.type == PortionType.TEXT
                    and nxt.type == PortionType.TEXT
                    and (
                        (cur.text and is_cjk_char(cur.text[0]))
                        or (nxt.text and is_cjk_char(nxt.text[0]))
                    )
                ):
                    gaps.add(i)
            n_slots = len(blank_idx) + len(gaps)
            if n_slots > 0:
                per_slot = max(-0.5, min((target_w - sum(adv)) / n_slots, self._k * 12.0))
                self.mode = "justify_cjk"
                x = 0.0
                for i, p in enumerate(trimmed):
                    if p.type == PortionType.BLANK:
                        step = max(2.0, adv[i] + per_slot)
                        self.slots.append(PortionSlot(p, x, step, stretched=True))
                        x += step
                    else:
                        gap = per_slot if i in gaps else 0.0
                        self.slots.append(PortionSlot(p, x, adv[i], gap_after=gap))
                        x += adv[i] + gap
                self._append_trailing(portions[len(trimmed) :], x)
                return True
        if blank_idx:
            blank_set = set(blank_idx)
            words = sum(w for i, w in enumerate(adv) if i not in blank_set)
            per_blank = max(2.5, (target_w - words) / len(blank_idx))
            self.mode = "justify_latin"
            x = 0.0
            for i, p in enumerate(trimmed):
                if p.type == PortionType.BLANK:
                    self.slots.append(PortionSlot(p, x, per_blank, stretched=True))
                    x += per_blank
                else:
                    self.slots.append(PortionSlot(p, x, adv[i]))
                    x += adv[i]
            self._append_trailing(portions[len(trimmed) :], x)
            return True
        return False

    def _append_trailing(self, blanks: list[Any], x: float) -> None:
        """Trailing blanks are not drawn on justified lines but still hold caret offsets."""
        for p in blanks:
            w = self._advance(p)
            self.slots.append(PortionSlot(p, x, w))
            x += w

    def _build_normal(self, portions: list[Any], can_coalesce: bool) -> None:
        line = self.line
        k = self._k
        x = 0.0
        jc = getattr(line, "jc", "left")
        if can_coalesce and jc in ("center", "right"):
            trimmed = trim_trailing_blanks(portions)
            if trimmed and all(p.type in _TEXTUAL for p in trimmed):
                qt_w = sum(self._advance(p) for p in trimmed)
                slack = k * line.width - qt_w
                x += slack / 2.0 if jc == "center" else slack
        indent_left = getattr(line, "indent_left", 0.0)
        for idx, po in enumerate(portions):
            po_w = k * po.width
            if po.type == PortionType.TEXT and po.text:
                adv = self._advance(po)
            elif po.type == PortionType.BLANK and po.text:
                adv = self._advance(po) if can_coalesce else po_w
            elif po.type == PortionType.TAB:
                adv = self._tab_advance(portions, idx, x, indent_left)
            else:
                adv = po_w
            self.slots.append(PortionSlot(po, x, adv, stretched=po.type == PortionType.BLANK))
            x += adv

    def _tab_advance(self, portions: list[Any], idx: int, x: float, indent_left: float) -> float:
        po = portions[idx]
        tab_data = getattr(po, "data", None)
        tab_pos = getattr(tab_data, "pos", None) if tab_data else None
        if tab_pos is None:
            return self._k * po.width
        target = self._k * (tab_pos - indent_left)
        align = getattr(tab_data, "align", "left") or "left"
        if align not in ("right", "center"):
            return max(0.0, target - x)
        seg = 0.0
        for sp in portions[idx + 1 :]:
            if sp.type in (PortionType.TAB, PortionType.BREAK):
                break
            if sp.type in _TEXTUAL and sp.text:
                seg += self._advance(sp)
            else:
                seg += self._k * sp.width
        if align == "right":
            return max(0.0, target - x - seg)
        return max(0.0, target - x - seg / 2.0)

    @property
    def units_per_pt(self) -> float:
        """Device units per layout point (canvas pixels per point on screen)."""
        return self._k

    def offset_to_pt(self, offset: int) -> float:
        """:meth:`offset_to_x` converted to points from the line's start x."""
        return self.offset_to_x(offset) / self._k

    def pt_to_offset(self, x_pt: float) -> int:
        """:meth:`x_to_offset` for ``x_pt`` points from the line's start x."""
        return self.x_to_offset(x_pt * self._k)

    # ------------------------------------------------------------- mapping
    def _partial(self, slot: PortionSlot, sub: int) -> float:
        """Advance of the first ``sub`` characters of ``slot``'s portion."""
        po = slot.portion
        n = max(1, po.length)
        if sub <= 0:
            return 0.0
        if sub >= n:
            return slot.advance
        if po.type == PortionType.TEXT and po.text and not slot.stretched and not po.pieces:
            return min(slot.advance, self._measure(po, po.text[:sub]))
        if po.type in _TEXTUAL:
            return slot.advance * sub / n
        return slot.advance

    def _rtl_index(self, offset: int) -> int:
        idx = 0
        for po in self.rtl_portions:
            n = len(po.text)
            if isinstance(po.data, NoteRefItem):  # one character, or none before a note
                if offset <= po.char_offset + po.length and po.length:
                    return idx + (n if offset > po.char_offset else 0)
            elif offset <= po.char_offset + n:
                return idx + max(0, offset - po.char_offset)
            idx += n
        return idx

    def offset_to_x(self, offset: int) -> float:
        """X of the caret before character ``offset`` (after the glyph that ends there)."""
        if not self.slots:
            return 0.0
        if self.mode == "rtl":
            return self.rtl_left + self._rtl_x(self._rtl_index(offset))
        for slot in self.slots:
            po = slot.portion
            if isinstance(po.data, OfficeMathItem) and offset <= po.char_offset:
                return slot.x  # also before the first part of a broken one (#1387)
            # Zero-length portions (list markers, their tab) cannot hold the caret.
            if po.length > 0 and offset <= po.char_offset + po.length:
                return slot.x + self._partial(slot, offset - po.char_offset)
        last = self.slots[-1]
        return last.x + last.advance

    def x_to_offset(self, x: float) -> int:
        """Character offset whose caret x is nearest to ``x``."""
        if not self.slots:
            return 0
        if self.mode == "rtl":
            if self.rtl_line is None:
                return int(self.slots[0].portion.char_offset)
            idx = int(self.rtl_line.xToCursor(x - self.rtl_left))
            for po in self.rtl_portions:
                n = len(po.text)
                if idx <= n:
                    if isinstance(po.data, NoteRefItem):
                        return po.char_offset + (po.length if 2 * idx > n else 0)
                    return po.char_offset + idx
                idx -= n
            last = self.rtl_portions[-1]
            if isinstance(last.data, NoteRefItem):
                return last.char_offset + last.length
            return last.char_offset + len(last.text)
        first = self.slots[0]
        if x <= first.x:
            return first.portion.char_offset
        for i, slot in enumerate(self.slots):
            right = slot.x + slot.advance + slot.gap_after / 2.0
            if x <= right or i == len(self.slots) - 1:
                return self._nearest_in_slot(slot, x)
        last = self.slots[-1].portion
        return last.char_offset + last.length

    def _nearest_in_slot(self, slot: PortionSlot, x: float) -> int:
        po = slot.portion
        n = po.length
        if n <= 0:
            return po.char_offset
        rel = x - slot.x
        low, high = 0, n
        while low < high:
            mid = (low + high) // 2
            if self._partial(slot, mid) < rel:
                low = mid + 1
            else:
                high = mid
        i1, i2 = max(0, low - 1), min(n, low)
        w1, w2 = self._partial(slot, i1), self._partial(slot, i2)
        return po.char_offset + (i2 if abs(rel - w2) < abs(rel - w1) else i1)


def layout_metrics_geometry(line: Any) -> LineVisualGeometry:
    """Headless geometry in points from the layout's own text metrics."""
    from atboffice.modules.writer.layout.portions import measure_text_width

    def measure(po: Any, text: str) -> float:
        spacing = getattr(po, "letter_spacing", 0.0) * len(text)
        return spacing + measure_text_width(
            text,
            po.font_size,
            po.font_family,
            bold=bool(getattr(po, "bold", False)),
            italic=bool(getattr(po, "italic", False)),
        )

    return LineVisualGeometry(line, measure, 1.0)
