# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Conditional formats, data validation and AutoFilter of an ``.xls`` sheet (#1003)."""

from __future__ import annotations

import logging
import struct
from collections.abc import Callable

from atboffice.modules.spreadsheet.calc.references import cell_name, parse_range
from atboffice.modules.spreadsheet.io.xls_formulas import Base, FormulaTokenError, decode_formula
from atboffice.modules.spreadsheet.io.xls_records import Record, XlsRecords
from atboffice.modules.spreadsheet.models.conditional_format import (
    CFOp,
    CFRule,
    CFRuleType,
    ConditionalFormat,
)
from atboffice.modules.spreadsheet.models.filter_model import AutoFilter, ColumnFilter
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.validation import (
    AlertStyle,
    DataValidation,
    ValidationOp,
    ValidationType,
)

logger = logging.getLogger(__name__)

Colour = Callable[[int], str | None]
Area = tuple[int, int, int, int]

_CONDFMT, _CF, _DV, _AUTOFILTERINFO, _AUTOFILTER = 0x01B0, 0x01B1, 0x01BE, 0x9D, 0x9E

_CF_OPS = dict(
    enumerate(
        (
            CFOp.BETWEEN,
            CFOp.NOT_BETWEEN,
            CFOp.EQUAL,
            CFOp.NOT_EQUAL,
            CFOp.GREATER_THAN,
            CFOp.LESS_THAN,
            CFOp.GREATER_THAN_OR_EQUAL,
            CFOp.LESS_THAN_OR_EQUAL,
        ),
        1,
    )
)
_DV_TYPES = (
    ValidationType.ANY,
    ValidationType.WHOLE,
    ValidationType.DECIMAL,
    ValidationType.LIST,
    ValidationType.DATE,
    ValidationType.TIME,
    ValidationType.TEXT_LENGTH,
    ValidationType.CUSTOM,
)
_DV_OPS = tuple(ValidationOp)
_DV_ALERTS = (AlertStyle.STOP, AlertStyle.WARNING, AlertStyle.INFORMATION)
_FILTER_OPS = {
    1: "lessThan",
    2: "equal",
    3: "lessThanOrEqual",
    4: "greaterThan",
    5: "notEqual",
    6: "greaterThanOrEqual",
}


def _areas(data: bytes, pos: int) -> list[Area]:
    """The ranges behind their count at ``pos`` as (r1, c1, r2, c2)."""
    (count,) = struct.unpack_from("<H", data, pos)
    areas = []
    for i in range(min(count, (len(data) - pos - 2) // 8)):
        r1, r2, c1, c2 = struct.unpack_from("<HHHH", data, pos + 2 + 8 * i)
        areas.append((r1, c1, r2, c2))
    return areas


def _sqref(areas: list[Area]) -> str:
    return " ".join(
        cell_name(r1, c1) + ("" if (r1, c1) == (r2, c2) else ":" + cell_name(r2, c2))
        for r1, c1, r2, c2 in areas
    )


# -- conditional formats ------------------------------------------------------


def _apply_dxf(rule: CFRule, data: bytes, colour: Colour) -> None:
    """Font and fill of the differential format at the start of ``data``."""
    (flags,) = struct.unpack_from("<I", data)
    pos = 6
    if flags & 0x02000000:  # a number format: one by its text says how long it is
        user = struct.unpack_from("<H", data, 4)[0] & 1
        pos += struct.unpack_from("<H", data, pos)[0] if user else 2
    if flags & 0x04000000:
        style, weight = struct.unpack_from("<IH", data, pos + 68)
        (index,) = struct.unpack_from("<i", data, pos + 80)
        (unchanged,) = struct.unpack_from("<I", data, pos + 88)
        if not unchanged & 0x02:
            rule.bold = weight >= 600
            rule.italic = bool(style & 0x02)
        if index >= 0:
            rule.fg_color = colour(index)
        pos += 118
    pos += 8 * bool(flags & 0x08000000) + 8 * bool(flags & 0x10000000)
    if flags & 0x20000000:
        pattern, colours = struct.unpack_from("<HH", data, pos)
        style = 1 if flags & 0x00010000 else pattern >> 10
        # In a differential format a solid fill shows its background colour.
        if style and not flags & 0x00040000:
            rule.bg_color = colour(colours >> 7 & 0x7F)


def _cf_rule(book: XlsRecords, data: bytes, base: Base, colour: Colour) -> CFRule:
    kind, operator, size1, size2 = struct.unpack_from("<BBHH", data)
    end1 = len(data) - size2
    formulas = [decode_formula(book, data[end1 - size1 : end1], base=base)]
    if size2:
        formulas.append(decode_formula(book, data[end1:], base=base))
    if kind == 1:
        rule = CFRule(type=CFRuleType.CELL_IS.value, operator=_CF_OPS[operator].value)
    else:
        rule = CFRule(type=CFRuleType.EXPRESSION.value)
    rule.formula = formulas
    _apply_dxf(rule, data[6 : end1 - size1], colour)
    return rule


def import_conditional_formats(
    book: XlsRecords, records: list[Record], sheet: SheetDataModel, colour: Colour
) -> None:
    current: ConditionalFormat | None = None
    priority = 0
    for rec in records:
        if rec.type == _CONDFMT:
            areas = _areas(rec.data, 12)
            current = ConditionalFormat(sqref=_sqref(areas), ranges=areas) if areas else None
        elif rec.type == _CF and current is not None:
            priority += 1
            base = Base(current.ranges[0][0], current.ranges[0][1])
            try:
                rule = _cf_rule(book, rec.data, base, colour)
            except (FormulaTokenError, struct.error, KeyError) as err:
                logger.warning("%s: a conditional format is left out: %s", sheet.name, err)
                continue
            rule.priority = priority
            # Excel 2003 stops at the first condition that is met.
            rule.stop_if_true = True
            if not current.rules:
                sheet.add_conditional_format(current)
            current.rules.append(rule)


# -- data validation ----------------------------------------------------------


def _later(formula: str | None, days: int) -> str | None:
    """A limit typed as a date, ``days`` later; other formulas stay as they are."""
    try:
        return _number_text(float(formula) + days) if formula and days else formula
    except ValueError:
        return formula


def _validation(book: XlsRecords, data: bytes, days: int = 0) -> DataValidation | None:
    (flags,) = struct.unpack_from("<I", data)
    pos = 4
    texts = []
    for _ in range(4):
        (count,) = struct.unpack_from("<H", data, pos)
        text, pos = book.string(data, pos + 2, count)
        texts.append("" if text == "\0" else text)
    spans = []
    for _ in range(2):
        (size,) = struct.unpack_from("<H", data, pos)
        spans.append(data[pos + 4 : pos + 4 + size])
        pos += 4 + size
    areas = _areas(data, pos)
    if not areas:
        return None
    base = Base(areas[0][0], areas[0][1])
    formulas = [decode_formula(book, span, base=base) if span else None for span in spans]
    if formulas[0] and flags & 0x80:  # choices typed into the dialog
        formulas[0] = formulas[0].replace("\0", ",")
    if _DV_TYPES[flags & 0x0F] == ValidationType.DATE:
        formulas = [_later(formula, days) for formula in formulas]
    return DataValidation(
        type=_DV_TYPES[flags & 0x0F].value,
        operator=_DV_OPS[flags >> 20 & 0x0F].value,
        allow_blank=bool(flags & 0x100),
        show_dropdown=not flags & 0x200,
        show_input_message=bool(flags & 0x40000),
        input_title=texts[0],
        input_message=texts[2],
        show_error_alert=bool(flags & 0x80000),
        error_style=_DV_ALERTS[flags >> 4 & 0x07].value,
        error_title=texts[1],
        error_message=texts[3],
        formula1=formulas[0],
        formula2=formulas[1],
        sqref=_sqref(areas),
        ranges=areas,
    )


def import_validations(
    book: XlsRecords, records: list[Record], sheet: SheetDataModel, days: int = 0
) -> None:
    """Add the rules; ``days`` moves typed dates of a workbook that counts from 1904."""
    for rec in records:
        if rec.type != _DV:
            continue
        try:
            rule = _validation(book, rec.data, days)
        except (FormulaTokenError, struct.error, IndexError) as err:
            logger.warning("%s: a validation rule is left out: %s", sheet.name, err)
            continue
        if rule is not None:
            sheet.add_data_validation(rule)


# -- AutoFilter ---------------------------------------------------------------


def _number_text(value: float) -> str:
    return f"{value:.15g}"


def _rk(raw: int) -> float:
    if raw & 2:
        value = float((raw - (1 << 32) if raw & 0x80000000 else raw) >> 2)
    else:
        (value,) = struct.unpack("<d", struct.pack("<II", 0, raw & 0xFFFFFFFC))
    return value / 100 if raw & 1 else value


def _condition(data: bytes, pos: int) -> tuple[str, str | None, int] | None:
    """Operator, value and text length of a filter operand; the text itself comes later."""
    kind, operator = data[pos], data[pos + 1]
    if kind == 0x0C:
        return "equal", "", 0
    if kind == 0x0E:
        return "notEqual", "", 0
    name = _FILTER_OPS.get(operator)
    if name is None:
        return None
    if kind == 0x02:
        return name, _number_text(_rk(struct.unpack_from("<I", data, pos + 2)[0])), 0
    if kind == 0x04:
        return name, _number_text(struct.unpack_from("<d", data, pos + 2)[0]), 0
    if kind == 0x06:
        return name, None, data[pos + 6]
    if kind == 0x08 and not data[pos + 2]:
        return name, "TRUE" if data[pos + 3] else "FALSE", 0
    return None


def _column_filter(book: XlsRecords, data: bytes) -> ColumnFilter:
    (flags,) = struct.unpack_from("<H", data, 2)
    if flags & 0x10:
        return ColumnFilter(
            top10_top=bool(flags & 0x20), top10_percent=bool(flags & 0x40), top10_val=flags >> 7
        )
    conditions = []
    pos = 24
    for start in (4, 14):
        found = _condition(data, start)
        if found is None:
            continue
        operator, value, count = found
        if value is None:
            value, pos = book.string(data, pos, count)
        conditions.append((operator, value))
    return ColumnFilter(custom_list=conditions or None, custom_and=not flags & 0x03)


def import_auto_filter(
    book: XlsRecords, records: list[Record], index: int, sheet: SheetDataModel
) -> None:
    """The filter arrows and criteria; the rows they hide are hidden already."""
    if not any(rec.type == _AUTOFILTERINFO for rec in records):
        return
    name = next((n for n in book.names if n.name == "_FilterDatabase" and n.sheet == index), None)
    if name is None:
        return
    try:
        area = parse_range(decode_formula(book, name.tokens).rsplit("!", 1)[-1])
    except FormulaTokenError:
        area = None
    if area is None:
        logger.warning("%s: the AutoFilter has no readable range", sheet.name)
        return
    result = AutoFilter(r1=area["r1"], c1=area["c1"], r2=area["r2"], c2=area["c2"])
    for rec in records:
        if rec.type == _AUTOFILTER:
            try:
                criteria = _column_filter(book, rec.data)
            except (struct.error, IndexError) as err:
                logger.warning("%s: a filter criterion is left out: %s", sheet.name, err)
                continue
            if criteria.has_criteria():
                result.cols[struct.unpack_from("<H", rec.data)[0]] = criteria
    if result.cols:
        # Clearing the filter has to show these rows again.
        hidden = sheet.geometry.hidden_rows
        result.filtered_rows = {r for r in hidden if result.r1 < r <= result.r2}
    sheet.auto_filter = result
