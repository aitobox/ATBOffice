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
        # Values as the file stored them: the sheets and symbols they were calculated
        # for (None once anything else calculated), and a graph being built for them.
        self._stored_values: tuple[Any, Any] | None = None
        self._graph_build: tuple[Any, Any] | None = None
        self._cycle_scan: Any = None  # looking for circular references in stored values
        # What calculation last saw: contents of the cells it was told about, and hidden
        # rows. Recorded edits it was not told about wait in ``_uncalculated``.
        self._seen: dict[tuple[str, int, int], tuple[Any, Any]] = {}
        self._uncalculated: set[tuple[str, int, int]] = set()
        self._hidden_seen: dict[int, frozenset[int]] = {}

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
            if key in ("_graph", "_graph_build", "_stored_values", "_cycle_scan"):
                clone.__dict__[key] = None  # they belong to this workbook's sheets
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
            self._forget_graph()  # something changed uncalculated
            return None
        enabled, count, delta = self.iteration_settings()
        graph = DependencyGraph(iterative_enabled=enabled, max_iterations=count, tolerance=delta)
        self._forget_graph()
        result = graph.recalculate(self)
        self._note_cycles(result, iterating=enabled)
        self._graph = graph
        self._graph_sheets = self._sheet_signature()
        self._seen.clear()
        self._uncalculated.clear()
        self._hidden_seen = self._hidden_rows()
        # Charts drawn from cell ranges follow the new values.
        from atboffice.modules.spreadsheet.tools.chart_builder import sync_range_charts

        sync_range_charts(self)
        return result

    def adopt_stored_values(self) -> None:
        """Trust the formula results just read from a file, as Excel does on open.

        The first edit then recalculates only what depends on it, instead of the
        whole workbook. A file that asks for a full calculation gets one.
        """
        from atboffice.modules.spreadsheet.calc.symbol_refs import symbol_signature

        calc = self.extra.get("calc_pr") or {}
        self._forget_graph()
        self._hidden_seen = self._hidden_rows()

        def flag(name: str, default: str) -> bool:
            return str(calc.get(name, default)).lower() in ("1", "true")

        due = flag("fullCalcOnLoad", "0") or flag("forceFullCalc", "0")
        if flag("calcCompleted", "1") and not due:
            self._stored_values = (self._sheet_signature(), symbol_signature(self))

    def lacks_calc_engine(self) -> bool:
        """Whether the ``.xlsx`` file just read does not say which engine calculated it.

        Without ``<calcPr calcId>`` its results may be placeholders some other program
        wrote, so Excel calculates such a file when it opens it (#1126).
        """
        calc = self.extra.get("calc_pr") or {}
        if str(calc.get("calcId") or "").strip() or calc.get("calcMode") == "manual":
            return False
        return any(cell.formula for sh in self._sheets for cell in sh.cells.values())

    def _forget_graph(self) -> None:
        self._graph = self._graph_build = self._stored_values = self._cycle_scan = None

    def _hidden_rows(self) -> dict[int, frozenset[int]]:
        return {id(sh): frozenset(sh.geometry.hidden_rows) for sh in self._sheets}

    def _content(self, sheet_name: str, r: int, c: int) -> tuple[Any, Any]:
        sheet = self.get_sheet_by_name(sheet_name)
        cell = sheet.cells.get((r, c)) if sheet is not None else None
        if cell is None:
            return None, None
        return (cell.formula, None) if cell.formula else (None, cell.value)

    def note_changes(self, sheet_name: str, cells: Iterable[tuple[int, int]]) -> None:
        """Remember edited ``cells`` for the next calculation, unless it has seen them.

        Every recorded edit comes through here, so an edit whose own code does not
        recalculate is made up for by the next one that does.
        """
        for r, c in cells:
            key = (sheet_name, r, c)
            if self._seen.get(key) != self._content(*key):
                self._uncalculated.add(key)

    def prepare_recalculation(self, budget: float | None = None) -> bool:
        """Build the dependency graph behind stored values; True when nothing is left to do.

        ``budget`` limits the work to about that many seconds, so a window can
        prepare a large workbook while it is idle. The next call carries on.
        """
        import time

        from atboffice.modules.spreadsheet.calc.dag import DependencyGraph

        deadline = None if budget is None else time.perf_counter() + budget
        if self._cycle_scan is not None and deadline is not None:
            return self._scan_cycles(deadline)
        if self._stored_values is None or self._graph is not None:
            return True
        if self._stored_values[0] != self._sheet_signature():
            self._stored_values = self._graph_build = None
            return True
        if self._graph_build is None:
            enabled, count, delta = self.iteration_settings()
            graph = DependencyGraph(
                iterative_enabled=enabled, max_iterations=count, tolerance=delta
            )
            self._graph_build = (graph, graph.register_workbook(self))
        graph, steps = self._graph_build
        for done in steps:
            if deadline is not None and done % 16 == 0 and time.perf_counter() >= deadline:
                return False
        self._graph, self._graph_sheets = graph, self._stored_values[0]
        self._graph_build = None
        if not graph.iterative_enabled:
            self._cycle_scan = graph.cycle_steps()
        return self._cycle_scan is None

    def _scan_cycles(self, deadline: float) -> bool:
        """Go on looking for circular references the file came with; True when done."""
        import time

        while True:
            try:
                next(self._cycle_scan)
            except StopIteration as done:
                self._cycle_scan = None
                self._note_cycles(done.value, iterating=False)
                return True
            if time.perf_counter() >= deadline:
                return False

    def recalculate_cells(self, sheet_name: str, cells: Iterable[tuple[int, int]]) -> Any:
        """Recalculate after editing ``cells`` of one sheet: only their dependents.

        Falls back to a full recalculation when no graph has been built yet and the
        values are not those stored in the file. Structural changes (rows, columns,
        sheets) must call :meth:`recalculate`.
        """
        if self.manual_calc:
            self._forget_graph()  # this edit stays uncalculated
            return None
        self.prepare_recalculation()
        if self._graph is None or self._graph_sheets != self._sheet_signature():
            return self.recalculate()
        edited = {(sheet_name, r, c) for r, c in cells} | self._uncalculated
        changes = sorted(edited)
        hidden = self._hidden_rows()
        if hidden != self._hidden_seen:
            self._hidden_seen = hidden
            changes += [(a.sheet, a.r, a.c) for a in self._graph.hidden_row_readers()]
        stored, self._stored_values = self._stored_values, None
        if stored is not None:
            # First calculation since the file was read: results it did not store are due.
            changes += [
                (sh.name, r, c)
                for sh in self._sheets
                for (r, c), cell in sh.cells.items()
                if cell.formula and cell.value is None
            ]
        if self._graph.symbols_changed(self) or (
            stored is not None and self._graph.symbols_changed_since(stored[1])
        ):
            for _ in self._graph.register_workbook(self):
                pass
            changes += [(a.sheet, a.r, a.c) for a in self._graph.symbolic_cells()]
        known = set(self.circular_cells)
        plan = self._graph.recalculate_cells(changes, self)
        self._note_cycles(plan.cycle_report, iterating=self._graph.iterative_enabled)
        if known and not self._graph.iterative_enabled:
            # Circular references the edit did not reach are still there.
            known -= {(a.sheet, a.r, a.c) for a in plan.dirty_nodes}
            known -= edited
            self._circular_cells = sorted(known | set(self._circular_cells))
        if self._cycle_scan is not None:
            self._cycle_scan = self._graph.cycle_steps()  # formulas changed under it
        self._uncalculated.clear()
        self._seen.update((key, self._content(*key)) for key in edited)
        from atboffice.modules.spreadsheet.tools.chart_builder import sync_range_charts

        sync_range_charts(self)
        return plan

    def _sheet_signature(self) -> list[tuple[int, str]]:
        """Identity and name of every sheet: a change means the graph is stale."""
        return [(id(sh), sh.name) for sh in self._sheets]
