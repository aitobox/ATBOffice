# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Conditional formatting data models and evaluation engine for ATBOffice Ledger."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from atboffice.modules.spreadsheet.calc.errors import ExcelError
from atboffice.modules.spreadsheet.models.cf_formula import can_parse, eval_at, truthy

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.sheet_model import BorderStyle, SheetDataModel


class CFRuleType(StrEnum):
    """Conditional formatting rule types matching OpenXML / Excel standards."""

    CELL_IS = "cellIs"
    EXPRESSION = "expression"
    COLOR_SCALE = "colorScale"
    DATA_BAR = "dataBar"
    CONTAINS_TEXT = "containsText"
    NOT_CONTAINS_TEXT = "notContainsText"
    BEGINS_WITH = "beginsWith"
    ENDS_WITH = "endsWith"
    DUPLICATE_VALUES = "duplicateValues"
    UNIQUE_VALUES = "uniqueValues"
    TOP10 = "top10"
    ABOVE_AVERAGE = "aboveAverage"
    ICON_SET = "iconSet"
    TIME_PERIOD = "timePeriod"
    CONTAINS_BLANKS = "containsBlanks"
    NOT_CONTAINS_BLANKS = "notContainsBlanks"
    CONTAINS_ERRORS = "containsErrors"
    NOT_CONTAINS_ERRORS = "notContainsErrors"


class CFOp(StrEnum):
    """Comparison operators for cellIs conditional formatting rules."""

    BETWEEN = "between"
    NOT_BETWEEN = "notBetween"
    EQUAL = "equal"
    NOT_EQUAL = "notEqual"
    GREATER_THAN = "greaterThan"
    LESS_THAN = "lessThan"
    GREATER_THAN_OR_EQUAL = "greaterThanOrEqual"
    LESS_THAN_OR_EQUAL = "lessThanOrEqual"


class CFVOType(StrEnum):
    """Conditional formatting value object (CFVO) types."""

    MIN = "min"
    MAX = "max"
    NUM = "num"
    PERCENT = "percent"
    PERCENTILE = "percentile"
    FORMULA = "formula"
    # Excel 2010 data bars: the lowest or highest value, but no further in than zero.
    AUTO_MIN = "autoMin"
    AUTO_MAX = "autoMax"


@dataclass
class CFVO:
    """Conditional formatting threshold value specification."""

    type: str = "min"
    val: Any = None
    gte: bool = True


@dataclass
class ColorScaleRule:
    """Color scale rule configuration (2-color or 3-color gradient)."""

    cfvos: list[CFVO] = field(default_factory=list)
    colors: list[str] = field(default_factory=list)
    color_specs: list[dict[str, Any] | None] = field(default_factory=list)


@dataclass
class DataBarRule:
    """In-cell data bar configuration."""

    cfvos: list[CFVO] = field(default_factory=list)
    color: str = "#638EC6"
    color_spec: dict[str, Any] | None = None
    neg_color: str = "#FF0000"
    min_len: float = 0.1
    max_len: float = 0.9
    show_value: bool = True
    gradient: bool = True
    border: bool = True
    border_color: str | None = None
    # Where negative bars start: "automatic" (at zero, when the range has both signs),
    # "middle" (of the cell), or "none" (as in Excel 2007, all bars start at the left)
    axis_position: str = "automatic"
    axis_color: str | None = None
    neg_border_color: str | None = None
    neg_same_as_pos: bool = False
    neg_border_same_as_pos: bool = True

    def fill_for(self, negative: bool) -> str:
        """Fill colour of the bar of a negative or another number."""
        return self.neg_color if negative and not self.neg_same_as_pos else self.color

    def border_for(self, negative: bool) -> str | None:
        """Border colour of the bar; None is the colour of its fill."""
        if negative and not self.neg_border_same_as_pos:
            return self.neg_border_color
        return self.border_color

    def axis_and_length(self, value: float, lo: float, hi: float) -> tuple[float, float] | None:
        """Where zero is in the cell and how far the bar of ``value`` reaches from there.

        Both are shares of the cell's width; the length is below zero for a bar to the left.
        None when the bars of the range ``lo`` to ``hi`` have no axis.
        """
        if self.axis_position == "middle":
            reach = max(abs(lo), abs(hi))
            if reach == 0:
                return None
            axis, share = 0.5, max(-1.0, min(1.0, value / reach)) / 2.0
        elif self.axis_position == "automatic" and lo < 0 < hi:
            axis, share = -lo / (hi - lo), max(lo, min(hi, value)) / (hi - lo)
        else:
            return None
        return axis, share * self.max_len


# Icon sets introduced by the 2009 (x14) schema; they cannot be written in the
# main SpreadsheetML namespace.
X14_ONLY_ICON_SETS = frozenset({"3Stars", "3Triangles", "5Boxes", "NoIcons"})


#: The borders a rule can give a cell, as ``CFRule`` and ``CFResult`` call them.
CF_BORDERS = ("border_left", "border_right", "border_top", "border_bottom")


@dataclass
class IconSetRule:
    """Icon set configuration (``<iconSet>`` / ``<x14:iconSet>``)."""

    set_name: str = "3TrafficLights1"
    cfvos: list[CFVO] = field(default_factory=list)
    reverse: bool = False
    show_value: bool = True
    percent: bool = True
    # x14 custom icons: one (icon set name, icon id) per threshold
    custom: list[tuple[str, int]] = field(default_factory=list)
    # True when the rule was read from (and must be written to) the x14 extension
    x14: bool = False

    def needs_x14(self) -> bool:
        """Whether this rule can only be represented in the x14 extension."""
        return self.x14 or bool(self.custom) or self.set_name in X14_ONLY_ICON_SETS


@dataclass
class CFRule:
    """Individual conditional formatting rule."""

    type: str = CFRuleType.CELL_IS.value
    operator: str | None = None
    formula: list[str] = field(default_factory=list)
    text: str | None = None
    priority: int = 1
    stop_if_true: bool = False
    # True when the rule was read from (and must be written to) the x14 extension, where
    # Excel 2010 keeps the rules that refer to other sheets (#1191)
    x14: bool = False
    # The markup of an x14 rule in its file, which says more than the fields here (an
    # underline, a gradient). It is written back as it is; whoever changes the rule clears it.
    x14_source: str | None = field(default=None, compare=False, repr=False)

    # Formatting payload
    bg_color: str | None = None
    fg_color: str | None = None
    bg_color_spec: dict[str, Any] | None = None
    fg_color_spec: dict[str, Any] | None = None
    bold: bool | None = None
    italic: bool | None = None
    border_top: BorderStyle | None = None
    border_bottom: BorderStyle | None = None
    border_left: BorderStyle | None = None
    border_right: BorderStyle | None = None
    number_format: str | None = None

    # Graphical rules
    color_scale: ColorScaleRule | None = None
    data_bar: DataBarRule | None = None
    icon_set: IconSetRule | None = None

    # Statistical & Ranking rules
    above_average: bool = True
    equal_average: bool = False
    std_dev: int | None = None
    rank: int = 10
    bottom: bool = False
    percent: bool = False

    def needs_x14(self) -> bool:
        """Whether this rule belongs in the x14 extension."""
        return self.x14 or (self.icon_set is not None and self.icon_set.needs_x14())


@dataclass
class ConditionalFormat:
    """Container mapping ranges to a collection of rules."""

    sqref: str = ""
    ranges: list[tuple[int, int, int, int]] = field(default_factory=list)
    rules: list[CFRule] = field(default_factory=list)


@dataclass
class CFResult:
    """Evaluation result for a cell."""

    bg_color: str | None = None
    fg_color: str | None = None
    bold: bool | None = None
    italic: bool | None = None
    border_top: BorderStyle | None = None
    border_bottom: BorderStyle | None = None
    border_left: BorderStyle | None = None
    border_right: BorderStyle | None = None
    number_format: str | None = None
    data_bar: dict[str, Any] | None = None
    # {"set": name, "i": icon index, "n": icon count, "show_value": bool}
    icon: dict[str, Any] | None = None


def lerp(a: float, b: float, t: float) -> int:
    """Linearly interpolate between integer color channels a and b."""
    return round(a + (b - a) * t)


def mix_colors(c1: str, c2: str, t: float) -> str:
    """Linearly interpolate between two hex colors by factor t in [0.0, 1.0]."""
    t = max(0.0, min(1.0, t))
    h1 = c1.lstrip("#")
    h2 = c2.lstrip("#")
    r1, g1, b1 = int(h1[0:2], 16), int(h1[2:4], 16), int(h1[4:6], 16)
    r2, g2, b2 = int(h2[0:2], 16), int(h2[2:4], 16), int(h2[4:6], 16)
    r = lerp(r1, r2, t)
    g = lerp(g1, g2, t)
    b = lerp(b1, b2, t)
    return f"#{r:02X}{g:02X}{b:02X}"


def _in_ranges(ranges: list[tuple[int, int, int, int]], r: int, c: int) -> bool:
    """Check if (r, c) falls inside any bounding range."""
    return any(r1 <= r <= r2 and c1 <= c <= c2 for r1, c1, r2, c2 in ranges)


def _get_range_values(
    sheet: SheetDataModel,
    ranges: list[tuple[int, int, int, int]],
    nums_only: bool = False,
) -> list[Any]:
    """Extract cell values across the specified ranges."""
    out: list[Any] = []
    for r1, c1, r2, c2 in ranges:
        if (r2 - r1 + 1) * (c2 - c1 + 1) > len(sheet.cells):
            # A rule for whole columns: only the cells there are (#1008).
            used = sorted(p for p in sheet.cells if r1 <= p[0] <= r2 and c1 <= p[1] <= c2)
            rows: Iterable[tuple[int, Iterable[int]]] = ((r, (c,)) for r, c in used)
        else:
            rows = ((r, range(c1, c2 + 1)) for r in range(r1, r2 + 1))
        for r, columns in rows:
            for c in columns:
                cell = sheet.get_cell(r, c)
                if cell is not None:
                    v = cell.value
                    if (
                        v is None or v == "" or (isinstance(v, str) and v.startswith("#"))
                    ) and getattr(cell, "cached_value", None) is not None:
                        v = cell.cached_value
                    if v is not None and v != "":
                        if nums_only:
                            try:
                                val = float(v)
                                out.append(val)
                            except (ValueError, TypeError):
                                pass  # Non-numeric cells are skipped.
                        else:
                            out.append(v)
    return out


class RangeStats:
    """What rules need to know about all of their cells, worked out once (#1008).

    Made for one pass over a sheet that does not change meanwhile, such as painting it. The
    results belong to the ranges and rules of the sheet, which outlive the pass. Rules and
    limits given by a formula can use the defined names, tables and other sheets of ``workbook``.
    """

    def __init__(self, sheet: SheetDataModel, workbook: Any = None) -> None:
        self.sheet = sheet
        self.workbook = workbook
        self._kept: dict[tuple[Any, ...], Any] = {}

    def _once(self, key: tuple[Any, ...], work: Callable[[], Any]) -> Any:
        if key not in self._kept:
            self._kept[key] = work()
        return self._kept[key]

    def numbers(self, ranges: list[tuple[int, int, int, int]]) -> list[float]:
        """The numbers in ``ranges``, cell by cell."""
        return self._once(
            ("numbers", *ranges), lambda: _get_range_values(self.sheet, ranges, nums_only=True)
        )

    def sorted_numbers(self, ranges: list[tuple[int, int, int, int]]) -> list[float]:
        return self._once(("sorted", *ranges), lambda: sorted(self.numbers(ranges)))

    def mean(self, ranges: list[tuple[int, int, int, int]]) -> tuple[float, float]:
        """Average and standard deviation; there must be numbers."""

        def work() -> tuple[float, float]:
            nums = self.numbers(ranges)
            avg = sum(nums) / len(nums)
            return avg, math.sqrt(sum((x - avg) ** 2 for x in nums) / len(nums))

        return self._once(("mean", *ranges), work)

    def counts(self, ranges: list[tuple[int, int, int, int]]) -> Counter[str]:
        """How often each value occurs, without regard to case."""
        return self._once(
            ("counts", *ranges),
            lambda: Counter(str(v).strip().lower() for v in _get_range_values(self.sheet, ranges)),
        )

    def threshold(self, cfvo: CFVO, ranges: list[tuple[int, int, int, int]]) -> float:
        return self._once(
            ("threshold", cfvo.type, str(cfvo.val), *ranges),
            lambda: _cfvo_value(self._resolved(cfvo, ranges), self.sorted_numbers(ranges)),
        )

    def _resolved(self, cfvo: CFVO, ranges: list[tuple[int, int, int, int]]) -> CFVO:
        """``cfvo`` with a formula (``$A$1``, a defined name) evaluated at the anchor cell."""
        if cfvo.val is None or cfvo.type in ("min", "max"):
            return cfvo
        try:
            float(cfvo.val)
            return cfvo
        except (ValueError, TypeError):
            pass  # Not a constant: evaluate it as a formula below.
        text = str(cfvo.val)
        if not can_parse(text):
            return cfvo
        anchor = _anchor(ranges)
        v = eval_at(self.sheet, text, anchor, anchor[0], anchor[1], workbook=self.workbook)
        num = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
        return CFVO(type=cfvo.type, val=num, gte=cfvo.gte)


def _cfvo_value(cfvo: CFVO, sorted_nums: list[float]) -> float:
    """Calculate the threshold value for a CFVO given the sorted numbers in range."""
    if not sorted_nums:
        return 0.0
    min_v = sorted_nums[0]
    max_v = sorted_nums[-1]

    if cfvo.type == "min":
        return min_v
    elif cfvo.type == "max":
        return max_v
    elif cfvo.type == "autoMin":
        return min(0.0, min_v)
    elif cfvo.type == "autoMax":
        return max(0.0, max_v)
    elif cfvo.type in ("num", "formula"):
        try:
            return float(cfvo.val) if cfvo.val is not None else 0.0
        except (ValueError, TypeError):
            return 0.0
    elif cfvo.type == "percent":
        try:
            p = float(cfvo.val) if cfvo.val is not None else 0.0
        except (ValueError, TypeError):
            p = 0.0
        return min_v + (max_v - min_v) * (p / 100.0)
    elif cfvo.type == "percentile":
        try:
            p = (float(cfvo.val) if cfvo.val is not None else 0.0) / 100.0
        except (ValueError, TypeError):
            p = 0.0
        n = len(sorted_nums)
        if n == 1:
            return sorted_nums[0]
        idx = p * (n - 1)
        i = int(math.floor(idx))
        if i + 1 < n:
            return sorted_nums[i] + (idx - i) * (sorted_nums[i + 1] - sorted_nums[i])
        return sorted_nums[-1]
    return 0.0


#: Rules of the x14 extension that Ledger reads besides icon sets: a formula and a look.
X14_FORMULA_RULE_TYPES = frozenset(
    {
        CFRuleType.CELL_IS.value,
        CFRuleType.EXPRESSION.value,
        CFRuleType.CONTAINS_TEXT.value,
        CFRuleType.NOT_CONTAINS_TEXT.value,
        CFRuleType.BEGINS_WITH.value,
        CFRuleType.ENDS_WITH.value,
    }
)

_TEXT_RULE_TYPES = frozenset(
    {
        CFRuleType.CONTAINS_TEXT.value,
        CFRuleType.NOT_CONTAINS_TEXT.value,
        CFRuleType.BEGINS_WITH.value,
        CFRuleType.ENDS_WITH.value,
    }
)


def _anchor(ranges: list[tuple[int, int, int, int]]) -> tuple[int, int]:
    """Anchor cell of a conditional format: top-left of the first sqref range."""
    if not ranges:
        return (0, 0)
    return (ranges[0][0], ranges[0][1])


def _is_blank(val: Any) -> bool:
    return val is None or (isinstance(val, str) and val.strip() == "")


def _is_error_value(val: Any) -> bool:
    if isinstance(val, ExcelError):
        return True
    return isinstance(val, str) and val in (
        "#NULL!",
        "#DIV/0!",
        "#VALUE!",
        "#REF!",
        "#NAME?",
        "#NUM!",
        "#N/A",
        "#SPILL!",
        "#CALC!",
    )


def _text_match(rule_type: str, target: str, val: Any) -> bool:
    """Plain text comparison used when a text rule carries no usable formula."""
    s = str(val).lower() if val is not None else ""
    t = target.lower()
    if rule_type == CFRuleType.CONTAINS_TEXT.value:
        return t in s
    if rule_type == CFRuleType.NOT_CONTAINS_TEXT.value:
        return t not in s
    if rule_type == CFRuleType.BEGINS_WITH.value:
        return s.startswith(t)
    return s.endswith(t)


def _cell_is_operand(
    sheet: SheetDataModel,
    ranges: list[tuple[int, int, int, int]],
    text: str,
    r: int,
    c: int,
    workbook: Any = None,
) -> Any:
    """Resolve a cellIs operand: plain numbers directly, anything else as a shifted formula."""
    try:
        return float(text)
    except (ValueError, TypeError):
        pass  # Non-numeric text has no numeric value.
    if not can_parse(text):
        return text  # legacy behaviour: compare against the raw text
    v = eval_at(sheet, text, _anchor(ranges), r, c, workbook=workbook)
    if isinstance(v, ExcelError) and v.code == "#NAME?":
        # Unquoted text typed into the dialog (e.g. ``abc``): compare literally.
        return text
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    return v


def _rule_matches(
    rule: CFRule,
    sheet: SheetDataModel,
    ranges: list[tuple[int, int, int, int]],
    r: int,
    c: int,
    val: Any,
    stats: RangeStats,
) -> bool:
    """Evaluate whether rule applies to cell value."""
    rule_type = rule.type

    if rule_type == CFRuleType.CELL_IS.value:
        if val is None or _is_error_value(val):
            return False
        book = stats.workbook
        f0 = _cell_is_operand(sheet, ranges, rule.formula[0] if rule.formula else "0", r, c, book)
        op = rule.operator or CFOp.EQUAL.value
        if op in (CFOp.BETWEEN.value, CFOp.NOT_BETWEEN.value):
            f1 = _cell_is_operand(
                sheet, ranges, rule.formula[1] if len(rule.formula) > 1 else "0", r, c, book
            )
            if isinstance(f0, ExcelError) or isinstance(f1, ExcelError):
                return False
            try:
                num_val = float(val)
                lo, hi = sorted((float(f0), float(f1)))
            except (ValueError, TypeError):
                return False
            inside = lo <= num_val <= hi
            return inside if op == CFOp.BETWEEN.value else not inside
        if isinstance(f0, ExcelError):
            return False
        try:
            num_val = float(val)
            num_f0 = float(f0)
        except (ValueError, TypeError):
            # Fall back to case-insensitive string comparison
            s_val = str(val).lower()
            s_f0 = str(f0).lower()
            if op == CFOp.EQUAL.value:
                return s_val == s_f0
            if op == CFOp.NOT_EQUAL.value:
                return s_val != s_f0
            return False
        if op == CFOp.EQUAL.value:
            return num_val == num_f0
        if op == CFOp.NOT_EQUAL.value:
            return num_val != num_f0
        if op == CFOp.GREATER_THAN.value:
            return num_val > num_f0
        if op == CFOp.LESS_THAN.value:
            return num_val < num_f0
        if op == CFOp.GREATER_THAN_OR_EQUAL.value:
            return num_val >= num_f0
        if op == CFOp.LESS_THAN_OR_EQUAL.value:
            return num_val <= num_f0
        return False

    elif rule_type == CFRuleType.CONTAINS_BLANKS.value:
        return _is_blank(val)

    elif rule_type == CFRuleType.NOT_CONTAINS_BLANKS.value:
        return not _is_blank(val)

    elif rule_type == CFRuleType.CONTAINS_ERRORS.value:
        return _is_error_value(val)

    elif rule_type == CFRuleType.NOT_CONTAINS_ERRORS.value:
        return not _is_error_value(val)

    elif rule_type == CFRuleType.EXPRESSION.value or rule_type in _TEXT_RULE_TYPES:
        # Formula-based rules: the formula is written for the anchor cell and
        # its relative references move with the evaluated cell.
        formula = rule.formula[0] if rule.formula else None
        if rule_type in _TEXT_RULE_TYPES and rule.text is not None:
            # Excel matches a text rule on its own text against the cell, whatever
            # cell the saved formula happens to point at.
            return _text_match(rule_type, rule.text, val)
        if rule_type in _TEXT_RULE_TYPES and (formula is None or not can_parse(formula)):
            return False
        if formula is None:
            return False
        return truthy(eval_at(sheet, formula, _anchor(ranges), r, c, workbook=stats.workbook))

    elif rule_type in (CFRuleType.DUPLICATE_VALUES.value, CFRuleType.UNIQUE_VALUES.value):
        if val is None or val == "":
            return False
        count = stats.counts(ranges)[str(val).strip().lower()]
        return count > 1 if rule_type == CFRuleType.DUPLICATE_VALUES.value else count == 1

    elif rule_type == CFRuleType.TOP10.value:
        try:
            num_v = float(val) if val is not None else None
        except (ValueError, TypeError):
            return False
        if num_v is None:
            return False
        s = stats.sorted_numbers(ranges)
        if not s:
            return False
        n = getattr(rule, "rank", 10) or 10
        if getattr(rule, "percent", False):
            n = max(1, int(len(s) * n / 100))
        n = max(1, min(n, len(s)))
        cut = s[n - 1] if getattr(rule, "bottom", False) else s[-n]
        return num_v <= cut if getattr(rule, "bottom", False) else num_v >= cut

    elif rule_type == CFRuleType.ABOVE_AVERAGE.value:
        try:
            num_v = float(val) if val is not None else None
        except (ValueError, TypeError):
            return False
        if num_v is None:
            return False
        if not stats.numbers(ranges):
            return False
        avg, sd = stats.mean(ranges)
        is_above = getattr(rule, "above_average", True)
        std_dev = getattr(rule, "std_dev", None)
        lim = avg + ((-1 if not is_above else 1) * std_dev * sd if std_dev else 0.0)
        equal = getattr(rule, "equal_average", False)
        if not is_above:
            return num_v <= lim if equal else num_v < lim
        return num_v >= lim if equal else num_v > lim

    return False


def _icon_for_value(
    ic: IconSetRule,
    ranges: list[tuple[int, int, int, int]],
    val: Any,
    stats: RangeStats,
) -> dict[str, Any] | None:
    """Pick the icon for ``val`` (ported from ``ledger/js/cf.js`` icon branch)."""
    if val is None or isinstance(val, bool) or not ic.cfvos:
        return None
    try:
        num_val = float(val)
    except (ValueError, TypeError):
        return None
    if not stats.numbers(ranges):
        return None
    th = [stats.threshold(cfvo, ranges) for cfvo in ic.cfvos]
    idx = 0
    for k in range(len(th) - 1, 0, -1):
        gte = getattr(ic.cfvos[k], "gte", True)
        if (num_val >= th[k]) if gte else (num_val > th[k]):
            idx = k
            break
    n = len(th)
    if ic.custom and idx < len(ic.custom):
        c_set, c_id = ic.custom[idx]
        if c_set == "NoIcons":
            # No icon for this band; only hiding the value still applies.
            if not ic.show_value:
                return {"set": "NoIcons", "i": 0, "n": n, "show_value": False}
            return None
        if c_set:
            return {"set": c_set, "i": c_id, "n": n, "show_value": ic.show_value}
    return {
        "set": ic.set_name,
        "i": n - 1 - idx if ic.reverse else idx,
        "n": n,
        "show_value": ic.show_value,
    }


def evaluate_cf_for_cell(
    sheet: SheetDataModel, r: int, c: int, stats: RangeStats | None = None
) -> CFResult | None:
    """Evaluate all conditional formatting rules matching cell (r, c).

    A caller that asks for many cells in one go passes the same ``stats`` for all of them.
    """
    cfs: list[ConditionalFormat] = getattr(sheet, "conditional_formats", [])
    if not cfs:
        return None
    if stats is None:
        stats = RangeStats(sheet)

    cell = sheet.get_cell(r, c)
    val = cell.value if cell is not None else None
    if (
        cell is not None
        and (val is None or val == "" or (isinstance(val, str) and val.startswith("#")))
        and getattr(cell, "cached_value", None) is not None
    ):
        val = cell.cached_value

    # Collect matching rules sorted by priority
    candidates: list[tuple[ConditionalFormat, CFRule]] = []
    for cf in cfs:
        if _in_ranges(cf.ranges, r, c):
            for rule in cf.rules:
                candidates.append((cf, rule))

    candidates.sort(key=lambda pair: pair[1].priority)

    result = CFResult()
    has_format = False

    for cf, rule in candidates:
        # 1. Color Scale Rule
        is_cs = (
            rule.type == CFRuleType.COLOR_SCALE.value or rule.color_scale is not None
        ) and rule.color_scale
        if is_cs:
            if val is not None:
                try:
                    num_val = float(val)
                    if stats.numbers(cf.ranges):
                        cs = rule.color_scale
                        th = [stats.threshold(cfvo, cf.ranges) for cfvo in cs.cfvos]
                        cols = cs.colors
                        if len(th) == 2 and len(cols) >= 2:
                            span = th[1] - th[0]
                            t = 0.5 if span == 0 else (num_val - th[0]) / span
                            hex_col = mix_colors(cols[0], cols[1], t)
                            if result.bg_color is None:
                                result.bg_color = hex_col
                                has_format = True
                        elif len(th) >= 3 and len(cols) >= 3:
                            # Where thresholds coincide, Excel gives the ends their own
                            # colours, the highest first (#1313).
                            in_order = th[0] <= th[1] <= th[2]
                            if in_order and num_val >= th[2]:
                                hex_col = mix_colors(cols[1], cols[2], 1.0)
                            elif in_order and num_val <= th[0]:
                                hex_col = mix_colors(cols[0], cols[1], 0.0)
                            elif num_val <= th[1]:
                                span = th[1] - th[0]
                                t = 1.0 if span == 0 else (num_val - th[0]) / span
                                hex_col = mix_colors(cols[0], cols[1], t)
                            else:
                                span = th[2] - th[1]
                                t = 1.0 if span == 0 else (num_val - th[1]) / span
                                hex_col = mix_colors(cols[1], cols[2], t)
                            if result.bg_color is None:
                                result.bg_color = hex_col
                                has_format = True
                except (ValueError, TypeError):
                    pass  # A non-numeric cell never matches an above/below-average rule.
            if rule.stop_if_true:
                break
            continue

        # 2. Data Bar Rule
        if (rule.type == CFRuleType.DATA_BAR.value or rule.data_bar is not None) and rule.data_bar:
            if val is not None:
                try:
                    num_val = float(val)
                    if stats.numbers(cf.ranges):
                        db = rule.data_bar
                        cfvo_lo = db.cfvos[0] if len(db.cfvos) > 0 else CFVO(type="min")
                        cfvo_hi = db.cfvos[1] if len(db.cfvos) > 1 else CFVO(type="max")
                        lo = stats.threshold(cfvo_lo, cf.ranges)
                        hi = stats.threshold(cfvo_hi, cf.ranges)
                        if lo > hi:
                            lo, hi = hi, lo
                        span = hi - lo
                        t = 1.0 if span == 0 else (num_val - lo) / span
                        frac = db.min_len + (db.max_len - db.min_len) * max(0.0, min(1.0, t))
                        is_neg = num_val < 0
                        bar_color = db.fill_for(is_neg)
                        if result.data_bar is None:
                            result.data_bar = {
                                "frac": frac,
                                "color": bar_color,
                                "base_color": db.color,
                                "neg_color": db.neg_color,
                                "is_negative": is_neg,
                                "show_value": db.show_value,
                                "gradient": getattr(db, "gradient", True),
                                "border": getattr(db, "border", True),
                                "border_color": db.border_for(is_neg),
                            }
                            zero = db.axis_and_length(num_val, lo, hi)
                            if zero is not None:
                                result.data_bar["axis_frac"], result.data_bar["bar_frac"] = zero
                                result.data_bar["axis_color"] = db.axis_color
                            has_format = True
                except (ValueError, TypeError):
                    pass  # A non-numeric cell never matches a top/bottom rule.
            if rule.stop_if_true:
                break
            continue

        # 3. Icon Set Rule
        if rule.type == CFRuleType.ICON_SET.value or rule.icon_set is not None:
            if rule.icon_set is not None and result.icon is None:
                icon = _icon_for_value(rule.icon_set, cf.ranges, val, stats)
                if icon is not None:
                    result.icon = icon
                    has_format = True
            if rule.stop_if_true:
                break
            continue

        # 4. Standard CellIs / Text / Duplicate Rules
        if _rule_matches(rule, sheet, cf.ranges, r, c, val, stats):
            if rule.bg_color is not None and result.bg_color is None:
                result.bg_color = rule.bg_color
                has_format = True
            if rule.fg_color is not None and result.fg_color is None:
                result.fg_color = rule.fg_color
                has_format = True
            if rule.bold is not None and result.bold is None:
                result.bold = rule.bold
                has_format = True
            if rule.italic is not None and result.italic is None:
                result.italic = rule.italic
                has_format = True
            if rule.number_format is not None and result.number_format is None:
                result.number_format = rule.number_format
                has_format = True
            for side in CF_BORDERS:
                if getattr(rule, side) is not None and getattr(result, side) is None:
                    setattr(result, side, getattr(rule, side))
                    has_format = True

            if rule.stop_if_true:
                break

    return result if has_format else None
