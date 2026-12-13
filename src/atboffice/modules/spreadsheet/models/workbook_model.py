# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Workbook container model managing multiple SheetDataModel worksheets."""

from __future__ import annotations

import copy
from collections.abc import Iterable, Sequence
from typing import Any

from PySide6.QtCore import QObject, Signal, SignalInstance

from atboffice.modules.spreadsheet.models.color_utils import DEFAULT_THEME_COLORS
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel

INVALID_SHEET_CHARS = set(r":\/?*[]")
MAX_SHEET_NAME_LEN = 31


def is_valid_sheet_name(name: str) -> bool:
    """Validate sheet name against Excel naming constraints."""
    if not name or not name.strip():
        return False
    if len(name) > MAX_SHEET_NAME_LEN:
        return False
    if any(c in INVALID_SHEET_CHARS for c in name):
        return False
    if name.startswith("'") or name.endswith("'"):
        return False
    return True


class WorkbookModel(QObject):
    """Multi-sheet workbook data model container for Ledger spreadsheet.

    Emits Qt signals when worksheets are added, removed, renamed, reordered,
    or when the active worksheet changes.
    """

    sheet_added = Signal(int, str)  # (index, sheet_name)
    sheet_removed = Signal(int, str)  # (index, sheet_name)
    sheet_renamed = Signal(int, str, str)  # (index, old_name, new_name)
    sheet_moved = Signal(int, int)  # (from_index, to_index)
    active_sheet_changed = Signal(int)  # (new_active_index)

    def __init__(
        self,
        sheets: Sequence[SheetDataModel] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._sheets: list[SheetDataModel] = []
        self._active_sheet_index: int = 0
        self.dirty: bool = False
        self.extra: dict[str, Any] = {}
        self._source_package: Any = None
        self.code_name: str | None = None
        self.theme_colors: list[str] = list(DEFAULT_THEME_COLORS)
        self.theme_name: str = "Office"
        self.theme_major_font: str = "Cambria"
        self.theme_minor_font: str = "Calibri"
        self.indexed_palette: list[str] | None = None
        # Dependency graph of the last full recalculation and the sheets it saw,
        # reused by recalculate_cells while the sheet list and names are unchanged.
        self._graph: Any = None
        self._graph_sheets: list[tuple[int, str]] = []

        if sheets:
            for s in sheets:
                self.add_sheet(name=s.name, sheet=s)
        else:
            # Default single worksheet
            self._sheets.append(SheetDataModel(name="Sheet1"))
            self._active_sheet_index = 0

    def __deepcopy__(self, memo: dict[int, Any]) -> WorkbookModel:
        """Copy the workbook's data into a new, parentless model with no connections.

        Autosave serializes this copy on a worker thread while the person keeps editing.
        """
        clone = WorkbookModel.__new__(WorkbookModel)
        QObject.__init__(clone)
        memo[id(self)] = clone
        for key, value in self.__dict__.items():
            if isinstance(value, SignalInstance):
                continue  # PySide caches bound signals here; the clone has its own.
            if key == "_graph":
                clone._graph = None
                continue
            clone.__dict__[key] = copy.deepcopy(value, memo)
        return clone

    @property
    def sheets(self) -> list[SheetDataModel]:
        """Return shallow copy of worksheets in workbook."""
        return list(self._sheets)

    @property
    def source_package(self) -> Any:
        """Return attached SourcePackage if loaded from an OPC container."""
        return self._source_package or self.extra.get("source_package")

    @source_package.setter
    def source_package(self, val: Any) -> None:
        self._source_package = val
        self.extra["source_package"] = val

    def __len__(self) -> int:
        return len(self._sheets)

    def __getitem__(self, index: int) -> SheetDataModel:
        return self._sheets[index]

    @property
    def active_sheet_index(self) -> int:
        """Return index of current active worksheet."""
        return self._active_sheet_index

    @property
    def active_sheet(self) -> SheetDataModel:
        """Return currently active SheetDataModel."""
        if not self._sheets:
            raise IndexError("Workbook contains no worksheets.")
        return self._sheets[self._active_sheet_index]

    def set_active_sheet_index(self, index: int) -> None:
        """Set the active worksheet by its 0-based index."""
        if index < 0 or index >= len(self._sheets):
            raise IndexError(f"Worksheet index {index} out of range [0, {len(self._sheets) - 1}].")
        if index != self._active_sheet_index:
            self._active_sheet_index = index
            self.active_sheet_changed.emit(self._active_sheet_index)

    def set_active_sheet(self, sheet: SheetDataModel) -> None:
        """Set the active worksheet by SheetDataModel reference."""
        idx = self.sheet_index(sheet)
        if idx == -1:
            raise ValueError(f"Worksheet '{sheet.name}' not found in workbook.")
        self.set_active_sheet_index(idx)

    def sheet_index(self, sheet: SheetDataModel) -> int:
        """Return 0-based index of worksheet or -1 if not found."""
        try:
            return self._sheets.index(sheet)
        except ValueError:
            return -1

    def get_sheet_by_name(self, name: str) -> SheetDataModel | None:
        """Case-insensitive search for a worksheet by name."""
        if not name:
            return None
        target = name.strip().lower()
        for s in self._sheets:
            if s.name.lower() == target:
                return s
        return None

    def next_sheet_name(self, prefix: str = "Sheet") -> str:
        """Generate next available non-conflicting default worksheet name."""
        i = 1
        while self.get_sheet_by_name(f"{prefix}{i}") is not None:
            i += 1
        return f"{prefix}{i}"

    def validate_new_name(self, name: str, current_index: int | None = None) -> None:
        """Validate a proposed worksheet name against Excel constraints and duplicates."""
        if not is_valid_sheet_name(name):
            raise ValueError(
                f"Invalid sheet name '{name}'. Names must be 1-31 characters, "
                "cannot start or end with single quotes, and cannot contain :\\/?*[]"
            )
        target = name.strip().lower()
        for idx, s in enumerate(self._sheets):
            if current_index is not None and idx == current_index:
                continue
            if s.name.lower() == target:
                raise ValueError(f"A worksheet named '{s.name}' already exists in the workbook.")

    def add_sheet(
        self,
        name: str | None = None,
        index: int | None = None,
        sheet: SheetDataModel | None = None,
    ) -> SheetDataModel:
        """Add a new or existing SheetDataModel into the workbook."""
        final_name = name or (sheet.name if sheet and sheet.name else self.next_sheet_name())
        self.validate_new_name(final_name)

        new_sheet = sheet if sheet is not None else SheetDataModel(name=final_name)
        new_sheet.name = final_name

        if index is None or index >= len(self._sheets):
            insert_idx = len(self._sheets)
            self._sheets.append(new_sheet)
        else:
            insert_idx = max(0, index)
            self._sheets.insert(insert_idx, new_sheet)
            # If inserted before or at active sheet, bump active index
            if insert_idx <= self._active_sheet_index and len(self._sheets) > 1:
                self._active_sheet_index += 1

        self.sheet_added.emit(insert_idx, final_name)
        return new_sheet

    def remove_sheet(self, index: int) -> SheetDataModel:
        """Remove worksheet at index. Prevents deleting the only remaining worksheet."""
        if len(self._sheets) <= 1:
            raise ValueError("Cannot remove the only remaining worksheet in the workbook.")
        if index < 0 or index >= len(self._sheets):
            raise IndexError(f"Worksheet index {index} out of range [0, {len(self._sheets) - 1}].")

        removed = self._sheets.pop(index)
        old_active = self._active_sheet_index

        if index < old_active:
            self._active_sheet_index -= 1
        elif index == old_active:
            # Active sheet was removed; clamp to valid range
            self._active_sheet_index = min(index, len(self._sheets) - 1)
            self.active_sheet_changed.emit(self._active_sheet_index)

        self.sheet_removed.emit(index, removed.name)
        return removed

    def rename_sheet(self, index: int, new_name: str) -> None:
        """Rename worksheet at index."""
        if index < 0 or index >= len(self._sheets):
            raise IndexError(f"Worksheet index {index} out of range [0, {len(self._sheets) - 1}].")

        sheet = self._sheets[index]
        if sheet.name == new_name:
            return  # No-op

        self.validate_new_name(new_name, current_index=index)
        old_name = sheet.name
        sheet.name = new_name
        self.sheet_renamed.emit(index, old_name, new_name)

    def move_sheet(self, from_index: int, to_index: int) -> None:
        """Move worksheet from from_index to to_index."""
        count = len(self._sheets)
        if from_index < 0 or from_index >= count:
            raise IndexError(f"from_index {from_index} out of range [0, {count - 1}].")
        if to_index < 0 or to_index >= count:
            raise IndexError(f"to_index {to_index} out of range [0, {count - 1}].")
        if from_index == to_index:
            return

        active_sheet_ref = self.active_sheet
        sheet = self._sheets.pop(from_index)
        self._sheets.insert(to_index, sheet)

        # Recalculate active index so the active sheet pointer remains unchanged
        self._active_sheet_index = self._sheets.index(active_sheet_ref)

        self.sheet_moved.emit(from_index, to_index)

    @property
    def manual_calc(self) -> bool:
        """Tools > Options > Calculation: Manual (formulas wait for F9)."""
        return bool(getattr(self, "_manual_calc", False))

    @manual_calc.setter
    def manual_calc(self, value: bool) -> None:
        self._manual_calc = bool(value)

    @property
    def circular_cells(self) -> list[tuple[str, int, int]]:
        """Cells in a circular reference found by the last recalculation (not iterated)."""
        return list(getattr(self, "_circular_cells", []))

    def _note_cycles(self, report: Any, *, iterating: bool) -> None:
        cells = getattr(report, "circular_cells", None) or set()
        self._circular_cells = [] if iterating else sorted((a.sheet, a.r, a.c) for a in cells)

    def iteration_settings(self) -> tuple[bool, int, float]:
        """(enabled, max iterations, max change) from the workbook's ``<calcPr>``."""
        calc = self.extra.get("calc_pr") or {}
        enabled = str(calc.get("iterate", "0")).lower() in ("1", "true")
        try:
            count = max(1, int(calc.get("iterateCount", 100)))
        except (TypeError, ValueError):
            count = 100
        try:
            delta = float(calc.get("iterateDelta", 0.001))
        except (TypeError, ValueError):
            delta = 0.001
        return enabled, count, delta

    def recalculate(self, force: bool = False) -> Any:
        """Recalculate all formulas across all worksheets using dependency DAG.

        In manual calculation mode nothing is recalculated unless ``force`` (F9).
        """
        from atboffice.modules.spreadsheet.calc.dag import DependencyGraph

        if self.manual_calc and not force:
            return None
        enabled, count, delta = self.iteration_settings()
        graph = DependencyGraph(iterative_enabled=enabled, max_iterations=count, tolerance=delta)
        result = graph.recalculate(self)
        self._note_cycles(result, iterating=enabled)
        self._graph = graph
        self._graph_sheets = self._sheet_signature()
        # Charts drawn from cell ranges follow the new values.
        from atboffice.modules.spreadsheet.tools.chart_builder import sync_range_charts

        sync_range_charts(self)
        return result

    def recalculate_cells(self, sheet_name: str, cells: Iterable[tuple[int, int]]) -> Any:
        """Recalculate after editing ``cells`` of one sheet: only their dependents.

        Falls back to a full recalculation when no graph has been built yet.
        Structural changes (rows, columns, sheets) must call :meth:`recalculate`.
        """
        if self.manual_calc:
            return None
        if self._graph is None or self._graph_sheets != self._sheet_signature():
            return self.recalculate()
        changes = [(sheet_name, r, c) for r, c in cells]
        plan = self._graph.recalculate_cells(changes, self)
        self._note_cycles(
            getattr(plan, "cycle_report", None), iterating=self._graph.iterative_enabled
        )
        from atboffice.modules.spreadsheet.tools.chart_builder import sync_range_charts

        sync_range_charts(self)
        return plan

    def _sheet_signature(self) -> list[tuple[int, str]]:
        """Identity and name of every sheet: a change means the graph is stale."""
        return [(id(sh), sh.name) for sh in self._sheets]
