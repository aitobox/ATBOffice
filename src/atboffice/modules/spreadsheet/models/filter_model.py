# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Data models, comparators, and algorithms for AutoFilter and multi-column Sort."""

from __future__ import annotations

import fnmatch
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from atboffice.modules.spreadsheet.models.row_heights import remap_rows

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel


def is_blank(val: Any) -> bool:
    """Check if value is considered empty/blank in Excel."""
    return val is None or val == ""


def is_error(val: Any) -> bool:
    """Check if value is an Excel formula error."""
    if isinstance(val, str) and val.startswith("#") and val.endswith("!"):
        return True
    return False


def type_rank(val: Any) -> int:
    """Return Excel data type sort priority:
    0: Number
    1: String
    2: Boolean
    3: Error
    4: Blank (always last)
    """
    if is_blank(val):
        return 4
    if is_error(val):
        return 3
    if isinstance(val, bool):
        return 2
    if isinstance(val, (int, float)):
        return 0
    return 1


def excel_sort_cmp(a: Any, b: Any, desc: bool = False, case_sensitive: bool = False) -> int:
    """Three-way comparator for Excel cell values.
    Returns:
      < 0 if a < b
      0   if a == b
      > 0 if a > b
    Blanks are ALWAYS sorted to the bottom in both ascending and descending.
    """
    ta, tb = type_rank(a), type_rank(b)

    # Blanks are always placed at the bottom regardless of sort order
    if ta == 4 and tb == 4:
        return 0
    if ta == 4:
        return 1
    if tb == 4:
        return -1

    if ta != tb:
        return (tb - ta) if desc else (ta - tb)

    diff = 0
    if ta == 0:
        # Numbers
        fa, fb = float(a), float(b)
        if math.isclose(fa, fb, abs_tol=1e-12):
            diff = 0
        else:
            diff = -1 if fa < fb else 1
    elif ta == 1:
        # Strings
        sa, sb = str(a), str(b)
        if not case_sensitive:
            sa, sb = sa.lower(), sb.lower()
        if sa < sb:
            diff = -1
        elif sa > sb:
            diff = 1
        else:
            diff = 0
    elif ta == 2:
        # Booleans (False < True)
        ba, bb = int(bool(a)), int(bool(b))
        diff = -1 if ba < bb else (1 if ba > bb else 0)
    elif ta == 3:
        # Errors
        sa, sb = str(a), str(b)
        diff = -1 if sa < sb else (1 if sa > sb else 0)

    return -diff if desc else diff


@dataclass
class ExcelSortItem:
    """Comparable wrapper object for Excel values in multi-key tuples."""

    val: Any
    desc: bool = False
    case_sensitive: bool = False

    def __lt__(self, other: ExcelSortItem) -> bool:
        return excel_sort_cmp(self.val, other.val, self.desc, self.case_sensitive) < 0

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ExcelSortItem):
            return False
        return excel_sort_cmp(self.val, other.val, self.desc, self.case_sensitive) == 0

    def __gt__(self, other: ExcelSortItem) -> bool:
        return excel_sort_cmp(self.val, other.val, self.desc, self.case_sensitive) > 0

    def __le__(self, other: ExcelSortItem) -> bool:
        return not (self > other)

    def __ge__(self, other: ExcelSortItem) -> bool:
        return not (self < other)


def excel_sort_key(val: Any, desc: bool = False, case_sensitive: bool = False) -> ExcelSortItem:
    """Generate a comparable key wrapper for sorting Excel cells."""
    return ExcelSortItem(val, desc=desc, case_sensitive=case_sensitive)


def custom_order_key(
    val: Any, desc: bool, case_sensitive: bool, order: list[str] | None
) -> tuple[Any, ...]:
    """Sort key with an optional custom list order (Sort Options > First key sort order).

    Values in the list sort by their place in it; other values follow, sorted normally.
    """
    if not order:
        return (excel_sort_key(val, desc=desc, case_sensitive=case_sensitive),)
    lowered = [str(item).strip().lower() for item in order]
    text = "" if val is None else str(val).strip().lower()
    if text in lowered:
        idx = lowered.index(text)
        return (0, -idx if desc else idx, excel_sort_key(None))
    return (1, 0, excel_sort_key(val, desc=desc, case_sensitive=case_sensitive))


class SortMergeError(ValueError):
    """The rows to sort contain merged cells (Excel refuses this too)."""


def sort_sheet_range(
    model: SheetDataModel,
    r1: int,
    c1: int,
    r2: int,
    c2: int,
    keys: list[tuple[int, bool]],  # list of (col_index, desc_bool)
    has_header: bool = True,
    case_sensitive: bool = False,
    custom_order: list[str] | None = None,
) -> None:
    """Sort rows within the range (r1, c1, r2, c2) by up to 3 keys.

    Whole rows of the range move together: values, formats, formulas (relative
    row references follow the row, as when copied), comments, hyperlinks and
    custom row heights. Raises :class:`SortMergeError` when merged cells lie in
    the rows to sort.
    """
    from atboffice.modules.spreadsheet.calc.references import translate

    start_r = r1 + 1 if has_header else r1
    if start_r >= r2:
        return
    for m in model.merges:
        if not (m[2] < start_r or m[0] > r2 or m[3] < c1 or m[1] > c2):
            raise SortMergeError(m)

    num_rows = r2 - start_r + 1
    row_records: list[dict[str, Any]] = []
    for idx in range(num_rows):
        orig_r = start_r + idx
        cells = {c: cell for c in range(c1, c2 + 1) if (cell := model.get_cell(orig_r, c))}
        key_items = tuple(
            custom_order_key(
                model.get_cell_value(orig_r, col),
                desc,
                case_sensitive,
                custom_order if i == 0 else None,
            )
            for i, (col, desc) in enumerate(keys)
        )
        row_records.append(
            {
                "orig_r": orig_r,
                "cells": cells,
                "comments": {
                    c: cm
                    for (rr, c), cm in model.comments.items()
                    if rr == orig_r and c1 <= c <= c2
                },
                "height": model.geometry.custom_row_heights.get(orig_r),
                "sort_key": key_items,
            }
        )

    # Stable sort
    row_records.sort(key=lambda item: item["sort_key"])
    new_row = {rec["orig_r"]: start_r + i for i, rec in enumerate(row_records)}

    for r in range(start_r, r2 + 1):
        for c in range(c1, c2 + 1):
            model.cells.pop((r, c), None)
            model.comments.pop((r, c), None)

    for idx, rec in enumerate(row_records):
        dest_r = start_r + idx
        dr = dest_r - rec["orig_r"]
        for c, cell_data in rec["cells"].items():
            if cell_data.formula and dr:
                cell_data.formula = translate(cell_data.formula, dr, 0)
            model.set_cell(dest_r, c, cell_data)
        for c, cm in rec["comments"].items():
            model.comments[(dest_r, c)] = cm
        if rec["height"] is not None:
            model.geometry.set_row_height(dest_r, rec["height"])
        elif dest_r in model.geometry.custom_row_heights:
            del model.geometry.custom_row_heights[dest_r]

    remap_rows(model, lambda r: new_row.get(r, r))

    # Hyperlinks on sorted rows follow them.
    for lk in model.links:
        if isinstance(lk, dict) and "r" in lk and c1 <= int(lk.get("c", -1)) <= c2:
            lk["r"] = new_row.get(int(lk["r"]), int(lk["r"]))


def sort_sheet_columns(
    model: SheetDataModel,
    r1: int,
    c1: int,
    r2: int,
    c2: int,
    keys: list[tuple[int, bool]],  # list of (row_index, desc_bool)
    has_header: bool = True,
    case_sensitive: bool = False,
    custom_order: list[str] | None = None,
) -> None:
    """Sort left to right: the columns of the range move by the values in key rows.

    ``has_header`` means the first column holds labels and stays in place. Cells,
    comments and relative column references move with their column.
    """
    from atboffice.modules.spreadsheet.calc.references import translate

    start_c = c1 + 1 if has_header else c1
    if start_c >= c2:
        return
    for m in model.merges:
        if not (m[2] < r1 or m[0] > r2 or m[3] < start_c or m[1] > c2):
            raise SortMergeError(m)
    records = []
    for orig_c in range(start_c, c2 + 1):
        records.append(
            {
                "orig_c": orig_c,
                "cells": {
                    r: cell for r in range(r1, r2 + 1) if (cell := model.get_cell(r, orig_c))
                },
                "comments": {
                    r: cm
                    for (r, cc), cm in model.comments.items()
                    if cc == orig_c and r1 <= r <= r2
                },
                "key": tuple(
                    custom_order_key(
                        model.get_cell_value(row, orig_c),
                        desc,
                        case_sensitive,
                        custom_order if i == 0 else None,
                    )
                    for i, (row, desc) in enumerate(keys)
                ),
            }
        )
    records.sort(key=lambda rec: rec["key"])
    for r in range(r1, r2 + 1):
        for c in range(start_c, c2 + 1):
            model.cells.pop((r, c), None)
            model.comments.pop((r, c), None)
    for idx, rec in enumerate(records):
        dest_c = start_c + idx
        dc = dest_c - rec["orig_c"]
        for r, cell in rec["cells"].items():
            if cell.formula and dc:
                cell.formula = translate(cell.formula, 0, dc)
            model.set_cell(r, dest_c, cell)
        for r, cm in rec["comments"].items():
            model.comments[(r, dest_c)] = cm


# -----------------------------------------------------------------------------
# AutoFilter Data Structures & Filtering Algorithm
# -----------------------------------------------------------------------------


@dataclass
class ColumnFilter:
    """Filter criteria applied to a single column."""

    values: set[str] | None = None
    blank: bool = False
    custom_list: list[tuple[str, str]] | None = None  # [(op, val), ...]
    custom_and: bool = True
    top10_top: bool | None = None  # True = Top, False = Bottom
    top10_percent: bool = False
    top10_val: int = 10

    def has_criteria(self) -> bool:
        return bool(
            self.values is not None or self.blank or self.custom_list or self.top10_top is not None
        )


@dataclass
class AutoFilter:
    """Worksheet AutoFilter range and active column criteria."""

    r1: int
    c1: int
    r2: int
    c2: int
    cols: dict[int, ColumnFilter] = field(default_factory=dict)
    filtered_rows: set[int] = field(default_factory=set)
    # Column offset -> descending, from <sortState>: the button shows a sort arrow.
    sort_cols: dict[int, bool] = field(default_factory=dict)


def filtering_ranges(sheet: SheetDataModel) -> list[tuple[int, int]]:
    """First and last data row of every AutoFilter of ``sheet`` that is filtering.

    The sheet's own filter and those of its tables; one with only its arrows shown, or
    with rows hidden by hand, does not count.
    """
    filters = [getattr(sheet, "auto_filter", None)]
    filters += [getattr(tbl, "auto_filter", None) for tbl in getattr(sheet, "tables", None) or ()]
    return [
        (af.r1 + 1, af.r2)
        for af in filters
        if isinstance(af, AutoFilter)
        and (af.filtered_rows or any(crit.has_criteria() for crit in af.cols.values()))
    ]


def test_custom_condition(op: str, val_pattern: str, cell_val: Any, cell_text: str) -> bool:
    """Evaluate an Excel custom condition against cell value and formatted text."""
    pattern = str(val_pattern)
    num_pattern: float | None = None
    try:
        if pattern.strip() != "":
            num_pattern = float(pattern)
    except ValueError:
        num_pattern = None

    if op in ("equal", "notEqual"):
        matched = False
        if pattern == "" or pattern == " ":
            matched = is_blank(cell_val)
        elif "*" in pattern or "?" in pattern:
            matched = fnmatch.fnmatchcase(cell_text.lower(), pattern.lower())
        elif num_pattern is not None and isinstance(cell_val, (int, float)):
            matched = math.isclose(cell_val, num_pattern, abs_tol=1e-9)
        else:
            matched = cell_text.lower() == pattern.lower()

        return matched if op == "equal" else not matched

    if op in ("greaterThan", "greaterThanOrEqual", "lessThan", "lessThanOrEqual"):
        if num_pattern is not None and isinstance(cell_val, (int, float)):
            diff = cell_val - num_pattern
        elif isinstance(cell_val, (int, float)) or num_pattern is not None:
            return False
        else:
            sa = cell_text.lower()
            sb = pattern.lower()
            diff = -1 if sa < sb else (1 if sa > sb else 0)

        if op == "greaterThan":
            return diff > 0
        if op == "greaterThanOrEqual":
            return diff >= 0
        if op == "lessThan":
            return diff < 0
        if op == "lessThanOrEqual":
            return diff <= 0

    if op == "begins":
        return cell_text.lower().startswith(pattern.lower())
    if op == "notBegins":
        return not cell_text.lower().startswith(pattern.lower())
    if op == "ends":
        return cell_text.lower().endswith(pattern.lower())
    if op == "notEnds":
        return not cell_text.lower().endswith(pattern.lower())
    if op == "contains":
        return pattern.lower() in cell_text.lower()
    if op == "notContains":
        return pattern.lower() not in cell_text.lower()

    return True


def make_row_tester(
    model: SheetDataModel,
    af: AutoFilter,
    col_idx: int,
    crit: ColumnFilter,
):
    """Create a predicate function row -> bool testing column criteria."""
    c = af.c1 + col_idx
    data_r1 = af.r1 + 1
    data_r2 = af.r2

    top_cutoff: float | None = None
    if crit.top10_top is not None:
        nums: list[float] = []
        for r in range(data_r1, data_r2 + 1):
            val = model.get_cell_value(r, c)
            if isinstance(val, (int, float)):
                nums.append(float(val))

        if nums:
            nums.sort(reverse=bool(crit.top10_top))
            if crit.top10_percent:
                count = max(1, math.floor(len(nums) * crit.top10_val / 100))
            else:
                count = max(1, crit.top10_val)
            cutoff_idx = min(count, len(nums)) - 1
            top_cutoff = nums[cutoff_idx]

    val_set: set[str] | None = None
    if crit.values is not None:
        val_set = {str(x).lower() for x in crit.values}

    def tester(r: int) -> bool:
        val = model.get_cell_value(r, c)
        text = model.get_formatted_text(r, c)

        if is_blank(val):
            return crit.blank

        # If user explicitly requested only blanks
        if crit.blank and crit.values is None and not crit.custom_list and crit.top10_top is None:
            return False

        if val_set is not None:
            if text.lower() in val_set:
                return True
            if str(val).lower() in val_set:
                return True
            return False

        if crit.custom_list:
            cond_results = [
                test_custom_condition(op, pat, val, text) for op, pat in crit.custom_list
            ]
            return all(cond_results) if crit.custom_and else any(cond_results)

        if crit.top10_top is not None:
            if not isinstance(val, (int, float)) or top_cutoff is None:
                return False
            return val >= top_cutoff if crit.top10_top else val <= top_cutoff

        return True

    return tester


def apply_auto_filter(model: SheetDataModel, af: AutoFilter) -> None:
    """Apply column filter criteria across rows and update geometry hidden_rows."""
    # Build testers for columns with active criteria
    testers = [
        make_row_tester(model, af, col_idx, crit)
        for col_idx, crit in af.cols.items()
        if crit.has_criteria()
    ]

    # Clear previously filtered rows from this filter
    for r in list(af.filtered_rows):
        model.geometry.hidden_rows.discard(r)
    af.filtered_rows.clear()

    if not testers:
        return

    for r in range(af.r1 + 1, af.r2 + 1):
        if not all(t(r) for t in testers):
            if r not in model.geometry.hidden_rows:
                af.filtered_rows.add(r)
                model.geometry.hidden_rows.add(r)


def clear_auto_filter(model: SheetDataModel, af: AutoFilter, col_idx: int | None = None) -> None:
    """Clear filter criteria for a column or the entire AutoFilter."""
    if col_idx is not None:
        if col_idx in af.cols:
            del af.cols[col_idx]
        apply_auto_filter(model, af)
    else:
        af.cols.clear()
        for r in af.filtered_rows:
            model.geometry.hidden_rows.discard(r)
        af.filtered_rows.clear()
