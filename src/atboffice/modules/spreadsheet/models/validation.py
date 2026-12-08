# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Data validation models and verification engine for ATBOffice Ledger."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel


class ValidationType(StrEnum):
    """Permitted data validation criteria types."""

    ANY = "any"
    WHOLE = "whole"
    DECIMAL = "decimal"
    LIST = "list"
    DATE = "date"
    TIME = "time"
    TEXT_LENGTH = "textLength"
    CUSTOM = "custom"


class ValidationOp(StrEnum):
    """Comparison operators for data validation."""

    BETWEEN = "between"
    NOT_BETWEEN = "notBetween"
    EQUAL = "equal"
    NOT_EQUAL = "notEqual"
    GREATER_THAN = "greaterThan"
    LESS_THAN = "lessThan"
    GREATER_THAN_OR_EQUAL = "greaterThanOrEqual"
    LESS_THAN_OR_EQUAL = "lessThanOrEqual"


class AlertStyle(StrEnum):
    """Visual style and severity of the validation error dialog."""

    STOP = "stop"
    WARNING = "warning"
    INFORMATION = "information"


@dataclass
class DataValidation:
    """Specification of data entry constraints for one or more cell ranges."""

    type: str = ValidationType.ANY.value
    operator: str = ValidationOp.BETWEEN.value
    allow_blank: bool = True
    show_dropdown: bool = True

    # Prompt message displayed when cell is activated
    show_input_message: bool = False
    input_title: str = ""
    input_message: str = ""

    # Alert displayed when invalid data is entered
    show_error_alert: bool = True
    error_style: str = AlertStyle.STOP.value
    error_title: str = ""
    error_message: str = ""

    # Formulas / operands (e.g. min, max, list source, custom formula)
    formula1: str | None = None
    formula2: str | None = None

    # Target ranges
    sqref: str = ""
    ranges: list[tuple[int, int, int, int]] = field(default_factory=list)


def get_validation_for_cell(sheet: SheetDataModel, r: int, c: int) -> DataValidation | None:
    """Return the applicable DataValidation rule for cell (r, c) or None."""
    dvs: list[DataValidation] = getattr(sheet, "data_validations", [])
    for dv in reversed(dvs):
        for r1, c1, r2, c2 in dv.ranges:
            if r1 <= r <= r2 and c1 <= c <= c2:
                return dv
    return None


def _anchor(dv: DataValidation, r: int, c: int) -> tuple[int, int]:
    """Top-left cell of the rule: its relative references are written for it."""
    return (dv.ranges[0][0], dv.ranges[0][1]) if dv.ranges else (r, c)


def get_list_items(
    sheet: SheetDataModel, dv: DataValidation, r: int = 0, c: int = 0, workbook: Any = None
) -> list[str]:
    """List choices: a literal list, a range (any sheet) or a defined name."""
    f = (dv.formula1 or "").strip()
    if not f:
        return []

    # 1. Comma-separated literal: e.g. "Item1, Item2, Item3" or '"Item1, Item2"'
    if f.startswith('"') and f.endswith('"'):
        content = f[1:-1]
        return [item.strip() for item in content.split(",") if item.strip()]

    if "," in f and not f.startswith("="):
        return [item.strip() for item in f.split(",") if item.strip()]

    # 2. A range or name: =$A$1:$A$5, =Lists!$A$1:$A$9, =Fruits, =OFFSET(...)
    from atboffice.modules.spreadsheet.calc.context import Ref
    from atboffice.modules.spreadsheet.models.cf_formula import eval_at

    res = eval_at(sheet, f.lstrip("="), _anchor(dv, r, c), r, c, workbook=workbook, raw=True)
    if isinstance(res, Ref):
        items: list[str] = []
        for row in range(res.r1, res.r2 + 1):
            for col in range(res.c1, res.c2 + 1):
                val = res.cell_value(row, col)
                if val is not None and val != "":
                    items.append(str(val))
        return items
    if res is None or getattr(res, "code", None) or str(res).startswith("#"):
        return [item.strip() for item in f.split(",") if item.strip()] if "," in f else []
    return [str(res)]


def _eval_operand(
    sheet: SheetDataModel,
    formula: str | None,
    r: int,
    c: int,
    dv: DataValidation | None = None,
    workbook: Any = None,
) -> float | None:
    """A rule bound as a number: a constant, a date/time, a reference or any formula."""
    if formula is None or not str(formula).strip():
        return None
    f = str(formula).strip().lstrip("=")
    num = _as_number(f)
    if num is not None:
        return num
    from atboffice.modules.spreadsheet.models.cf_formula import eval_at

    anchor = _anchor(dv, r, c) if dv is not None else (r, c)
    return _as_number(eval_at(sheet, f, anchor, r, c, workbook=workbook))


def _as_number(val: Any) -> float | None:
    """Number, or the serial of a date/time typed as text (2026-03-01, 14:30)."""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    from atboffice.modules.spreadsheet.calc.coercion import to_num
    from atboffice.modules.spreadsheet.calc.core_fns.datetime_fns import (
        fn_timevalue,
        parse_date_str,
    )

    text = str(val).strip().strip('"')
    if not text:
        return None
    res = to_num(text)
    if isinstance(res, (int, float)) and not isinstance(res, bool):
        return float(res)
    # Dates and times typed as text ("2026-06-15", "12:30", "2026/6/15 9:00").
    day = parse_date_str(text.split(" ")[0], False) if any(ch in text for ch in "-/.") else 0.0
    tod = fn_timevalue(text) if ":" in text else 0.0
    if isinstance(day, (int, float)) and isinstance(tod, (int, float)) and (day or tod):
        return float(day) + float(tod)
    return None


def validate_cell_value(
    sheet: SheetDataModel, r: int, c: int, val: Any, workbook: Any = None
) -> tuple[bool, DataValidation | None]:
    """Validate candidate cell value against any active data validation rule.

    Returns:
        (is_valid, matched_rule_or_none)
    """
    dv = get_validation_for_cell(sheet, r, c)
    if dv is None or dv.type in (ValidationType.ANY.value, "none"):
        return True, None

    # Handle blank values
    if val is None or val == "":
        return (True, None) if dv.allow_blank else (False, dv)

    v_type = dv.type
    op = dv.operator or ValidationOp.BETWEEN.value

    def bounds() -> tuple[float | None, float | None]:
        return (
            _eval_operand(sheet, dv.formula1, r, c, dv, workbook),
            _eval_operand(sheet, dv.formula2, r, c, dv, workbook),
        )

    # 1. List validation
    if v_type == ValidationType.LIST.value:
        items = get_list_items(sheet, dv, r, c, workbook)
        s_val = str(val).strip().lower()
        ok = any(item.strip().lower() == s_val for item in items)
        return (True, None) if ok else (False, dv)

    # 2. Whole number (integer) validation
    if v_type == ValidationType.WHOLE.value:
        try:
            f_val = float(val)
            if not f_val.is_integer():
                return False, dv
        except (ValueError, TypeError):
            return False, dv
        a, b = bounds()
        return (True, None) if _check_numeric_op(int(f_val), a, b, op) else (False, dv)

    # 3. Decimal validation
    if v_type == ValidationType.DECIMAL.value:
        try:
            f_val = float(val)
        except (ValueError, TypeError):
            return False, dv
        a, b = bounds()
        return (True, None) if _check_numeric_op(f_val, a, b, op) else (False, dv)

    # 4. Dates and times compare as serial numbers (a date typed as text counts).
    if v_type in (ValidationType.DATE.value, ValidationType.TIME.value):
        num = _as_number(val)
        if num is None:
            return False, dv
        if v_type == ValidationType.TIME.value:
            num = num % 1.0  # the time of day
        a, b = bounds()
        if v_type == ValidationType.TIME.value:
            a = a % 1.0 if a is not None else None
            b = b % 1.0 if b is not None else None
        return (True, None) if _check_numeric_op(num, a, b, op) else (False, dv)

    # 5. Text Length validation
    if v_type == ValidationType.TEXT_LENGTH.value:
        a, b = bounds()
        ok = _check_numeric_op(len(str(val)), a, b, op)
        return (True, None) if ok else (False, dv)

    # 6. Custom formula: evaluated at the cell with the new value in place.
    if v_type == ValidationType.CUSTOM.value:
        f = (dv.formula1 or "").strip().lstrip("=")
        if not f:
            return True, None
        from atboffice.modules.spreadsheet.models.cf_formula import eval_at, truthy

        res = eval_at(sheet, f, _anchor(dv, r, c), r, c, workbook=workbook, overrides={(r, c): val})
        return (True, None) if truthy(res) else (False, dv)

    return True, None


def _check_numeric_op(x: float, a: float | None, b: float | None, op: str) -> bool:
    """Check number x against operand a and optional operand b using operator op."""
    if a is None:
        return True

    if op in (ValidationOp.BETWEEN.value, ValidationOp.NOT_BETWEEN.value):
        if b is None:
            return True
        lo, hi = min(a, b), max(a, b)
        inside = lo <= x <= hi
        return inside if op == ValidationOp.BETWEEN.value else not inside

    if op == ValidationOp.EQUAL.value:
        return x == a
    elif op == ValidationOp.NOT_EQUAL.value:
        return x != a
    elif op == ValidationOp.GREATER_THAN.value:
        return x > a
    elif op == ValidationOp.LESS_THAN.value:
        return x < a
    elif op == ValidationOp.GREATER_THAN_OR_EQUAL.value:
        return x >= a
    elif op == ValidationOp.LESS_THAN_OR_EQUAL.value:
        return x <= a

    return True


Rect = tuple[int, int, int, int]


def _subtract(a: Rect, b: Rect) -> list[Rect]:
    """``a`` minus ``b`` as up to four rectangles."""
    if b[2] < a[0] or b[0] > a[2] or b[3] < a[1] or b[1] > a[3]:
        return [a]
    out: list[Rect] = []
    if a[0] < b[0]:
        out.append((a[0], a[1], b[0] - 1, a[3]))
    if b[2] < a[2]:
        out.append((b[2] + 1, a[1], a[2], a[3]))
    top, bottom = max(a[0], b[0]), min(a[2], b[2])
    if a[1] < b[1]:
        out.append((top, a[1], bottom, b[1] - 1))
    if b[3] < a[3]:
        out.append((top, b[3] + 1, bottom, a[3]))
    return out


def set_rule(sheet: SheetDataModel, ranges: list[Rect], dv: DataValidation | None) -> None:
    """Give ``ranges`` the rule ``dv`` (None clears them); other rules give those cells up."""
    from atboffice.modules.spreadsheet.calc.references import range_name

    kept: list[DataValidation] = []
    for old in sheet.data_validations:
        rest = list(old.ranges)
        for rg in ranges:
            rest = [piece for part in rest for piece in _subtract(part, rg)]
        if not rest:
            continue
        if rest != list(old.ranges):
            old.ranges = rest
            old.sqref = " ".join(
                range_name({"r1": a, "c1": b, "r2": c, "c2": d}) for a, b, c, d in rest
            )
        kept.append(old)
    if dv is not None and dv.type not in (ValidationType.ANY.value, "none"):
        dv.ranges = list(ranges)
        dv.sqref = " ".join(
            range_name({"r1": a, "c1": b, "r2": c, "c2": d}) for a, b, c, d in ranges
        )
        kept.append(dv)
    sheet.data_validations = kept
    sheet.dirty = True
