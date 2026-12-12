# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cross-module search and replace architecture for ATBOffice.

Provides unified SearchOptions, SearchMatch data structures, abstract
SearchAdapter interface, and SearchController coordination logic with concrete
implementations for Quire (Writer) and Ledger (Spreadsheet).
"""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, Signal

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.models.selection_model import SelectionModel
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    all_paragraphs,
    ptext,
    reindex,
)
from atboffice.modules.writer.views.caret_controller import (
    CaretController,
    DocPos,
    delete_range_in_paragraph,
    insert_text_in_paragraph,
)

logger = logging.getLogger(__name__)


@dataclass
class SearchOptions:
    """Configuration options for search and replace operations."""

    text: str = ""
    replace_text: str = ""
    match_case: bool = False
    whole_word: bool = False
    use_regex: bool = False
    direction: str = "down"  # "down" (forward) or "up" (backward)
    # Spreadsheet-only (Excel's Find options); other adapters ignore them.
    look_in: str = "formulas"  # "formulas", "values" or "comments"
    whole_cell: bool = False  # Match entire cell contents
    within: str = "sheet"  # "sheet" or "workbook"

    def compile_regex(self) -> re.Pattern:
        """Compile options into a compiled regular expression pattern."""
        if not self.text:
            raise ValueError("Search text cannot be empty")

        flags = re.MULTILINE
        if not self.match_case:
            flags |= re.IGNORECASE

        if self.use_regex:
            return re.compile(self.text, flags)

        # Non-regex standard search: support Office specials
        src = self.text
        # Replace caret escape patterns
        specials = {
            "^p": "\n",
            "^t": "\t",
            "^^": "^",
        }
        for code, char in specials.items():
            src = src.replace(code, char)

        pattern = re.escape(src)
        if self.whole_word:
            pattern = rf"(?<!\w){pattern}(?!\w)"

        return re.compile(pattern, flags)

    def expand(self, m: re.Match[str]) -> str:
        """Replacement text for match ``m``: regex templates expand, plain text is literal."""
        if self.use_regex:
            return m.expand(self.replace_text)
        return self.replace_text

    def replace_in(self, text: str, start: int | None = None) -> tuple[str, int]:
        """Replace every match in ``text`` (or only the match at ``start``); returns (new, n)."""
        pattern = self.compile_regex()
        if start is not None:
            m = pattern.match(text, start)
            if m is None:
                return text, 0
            return text[: m.start()] + self.expand(m) + text[m.end() :], 1
        return pattern.subn(self.expand, text)


@dataclass
class SearchMatch:
    """Represents a single match within a document or sheet."""

    target_id: Any  # Paragraph ID or (row, col) tuple
    start: int  # Starting character offset in text
    end: int  # Ending character offset in text
    matched_text: str  # The matched text
    extra: dict[str, Any] = field(default_factory=dict)


class SearchAdapter(ABC):
    """Abstract interface for module-specific search and replace operations."""

    @abstractmethod
    def find_all(self, options: SearchOptions) -> list[SearchMatch]:
        """Find all occurrences matching the search options."""
        raise NotImplementedError

    @abstractmethod
    def find_next(
        self, options: SearchOptions, start_from: SearchMatch | None = None
    ) -> SearchMatch | None:
        """Find the next occurrence after or before start_from."""
        raise NotImplementedError

    @abstractmethod
    def replace_one(self, options: SearchOptions, match: SearchMatch) -> SearchMatch | None:
        """Replace the specified match and return the next match if any."""
        raise NotImplementedError

    @abstractmethod
    def replace_all(self, options: SearchOptions) -> int:
        """Replace all occurrences matching options and return the count."""
        raise NotImplementedError

    @abstractmethod
    def focus_match(self, match: SearchMatch) -> None:
        """Position viewport and cursor/selection on the given match."""
        raise NotImplementedError


class WriterSearchAdapter(SearchAdapter):
    """Search and replace adapter for Quire word-processing documents."""

    def __init__(
        self,
        doc: Document,
        caret_controller: CaretController | None = None,
        writer_view: Any = None,
    ) -> None:
        self.doc = doc
        self.caret_controller = caret_controller
        self.writer_view = writer_view

    def _active_doc(self) -> Document:
        if self.writer_view is not None and hasattr(self.writer_view, "canvas_view"):
            cv_doc = getattr(self.writer_view.canvas_view, "doc", None)
            if cv_doc is not None:
                self.doc = cv_doc
        return self.doc

    def _get_paragraphs(self) -> list[Paragraph]:
        doc = self._active_doc()
        reindex(doc)
        return all_paragraphs(doc)

    def find_all(self, options: SearchOptions) -> list[SearchMatch]:
        if not options.text:
            return []
        pattern = options.compile_regex()
        matches: list[SearchMatch] = []
        for p in self._get_paragraphs():
            txt = ptext(p)
            for m in pattern.finditer(txt):
                matches.append(
                    SearchMatch(
                        target_id=p.id,
                        start=m.start(),
                        end=m.end(),
                        matched_text=m.group(0),
                    )
                )
        return matches

    def find_next(
        self, options: SearchOptions, start_from: SearchMatch | None = None
    ) -> SearchMatch | None:
        matches = self.find_all(options)
        if not matches:
            return None

        if start_from is None:
            return matches[0] if options.direction == "down" else matches[-1]

        # Order matches based on paragraph reading order
        paras = self._get_paragraphs()
        para_order = {p.id: i for i, p in enumerate(paras)}

        def key(m: SearchMatch) -> tuple[int, int]:
            return (para_order.get(m.target_id, 0), m.start)

        sorted_matches = sorted(matches, key=key)
        start_key = (para_order.get(start_from.target_id, 0), start_from.start)

        if options.direction == "down":
            for m in sorted_matches:
                if key(m) > start_key:
                    return m
            # Wrap around to start
            return sorted_matches[0]
        else:
            for m in reversed(sorted_matches):
                if key(m) < start_key:
                    return m
            # Wrap around to end
            return sorted_matches[-1]

    def focus_match(self, match: SearchMatch) -> None:
        if self.caret_controller is not None:
            pos_start = DocPos(match.target_id, match.start)
            pos_end = DocPos(match.target_id, match.end)
            self.caret_controller.set_pos(pos_start, extend_selection=False)
            self.caret_controller.set_pos(pos_end, extend_selection=True)

        if self.writer_view is not None:
            cv = getattr(self.writer_view, "canvas_view", None)
            if cv is not None:
                if hasattr(cv, "select_float") and getattr(cv, "_float_sel", None) is not None:
                    cv.select_float(None, None)
                if hasattr(cv, "scroll_to_caret"):
                    cv.scroll_to_caret()
                cv.viewport().update()
            elif hasattr(self.writer_view, "update"):
                self.writer_view.update()

    def replace_one(self, options: SearchOptions, match: SearchMatch) -> SearchMatch | None:
        paras = {p.id: p for p in self._get_paragraphs()}
        p = paras.get(match.target_id)
        if p is None:
            return None

        doc = self._active_doc()
        m = options.compile_regex().match(ptext(p), match.start)
        if m is None or m.end() != match.end:
            return self.find_next(options, start_from=match)  # stale match: just move on
        rep = options.expand(m)

        def _apply() -> None:
            delete_range_in_paragraph(p, match.start, match.end)
            insert_text_in_paragraph(p, match.start, rep)
            reindex(doc)

        if self.caret_controller is not None:
            with self.caret_controller.edit_scope("替换"):
                _apply()
                if hasattr(self.caret_controller, "repaginate_and_refresh"):
                    self.caret_controller.repaginate_and_refresh()
        else:
            _apply()

        # Continue after the replacement (down) or before it (up).
        anchor = match.start + len(rep) - 1 if options.direction == "down" else match.start
        new_match = SearchMatch(
            target_id=match.target_id,
            start=anchor,
            end=match.start + len(rep),
            matched_text=rep,
        )
        nxt = self.find_next(options, start_from=new_match)
        if nxt:
            self.focus_match(nxt)
        return nxt

    def replace_all(self, options: SearchOptions) -> int:
        pattern = options.compile_regex()
        total_count = 0
        paras = self._get_paragraphs()
        doc = self._active_doc()

        def _apply_all() -> int:
            count = 0
            for p in paras:
                txt = ptext(p)
                matches = list(pattern.finditer(txt))
                if not matches:
                    continue
                count += len(matches)
                # Replace backwards so earlier character indices remain valid
                for m in reversed(matches):
                    delete_range_in_paragraph(p, m.start(), m.end())
                    insert_text_in_paragraph(p, m.start(), options.expand(m))
            return count

        if self.caret_controller is not None:
            with self.caret_controller.edit_scope("全部替换"):
                total_count = _apply_all()
                reindex(doc)
                if hasattr(self.caret_controller, "repaginate_and_refresh"):
                    self.caret_controller.repaginate_and_refresh()
        else:
            total_count = _apply_all()
            reindex(doc)

        if self.writer_view is not None:
            cv = getattr(self.writer_view, "canvas_view", None)
            if cv is not None:
                cv.viewport().update()
            elif hasattr(self.writer_view, "update"):
                self.writer_view.update()

        return total_count


class SpreadsheetSearchAdapter(SearchAdapter):
    """Search and replace adapter for Ledger spreadsheet worksheets.

    ``edit_runner(mutate, action)`` runs a change as one undoable edit that marks the
    workbook modified and recalculates (the Ledger window's ``run_cell_edit``).
    The searched sheet always follows ``spreadsheet_view.model`` (the active sheet).
    """

    def __init__(
        self,
        model: SheetDataModel,
        selection: SelectionModel | None = None,
        spreadsheet_view: Any = None,
        edit_runner: Callable[[Callable[[], Any], str], Any] | None = None,
    ) -> None:
        self._model = model
        self._selection = selection
        self.spreadsheet_view = spreadsheet_view
        self.edit_runner = edit_runner

    @property
    def model(self) -> SheetDataModel:
        view_model = getattr(self.spreadsheet_view, "model", None)
        return view_model if view_model is not None else self._model

    @model.setter
    def model(self, value: SheetDataModel) -> None:
        self._model = value

    @property
    def selection(self) -> SelectionModel | None:
        view_sel = getattr(self.spreadsheet_view, "selection", None)
        return view_sel if view_sel is not None else self._selection

    @selection.setter
    def selection(self, value: SelectionModel | None) -> None:
        self._selection = value

    def _run_edit(self, mutate: Callable[[], Any], action: str) -> Any:
        if self.edit_runner is not None:
            return self.edit_runner(mutate, action)
        return mutate()

    def _sheets(self, options: SearchOptions) -> list[tuple[int | None, SheetDataModel]]:
        """Sheets searched: the active one, or every sheet of the workbook."""
        workbook = getattr(self.spreadsheet_view, "workbook", None)
        if options.within == "workbook" and workbook is not None:
            return list(enumerate(workbook.sheets))
        return [(None, self.model)]

    @staticmethod
    def _cell_text(sheet: SheetDataModel, r: int, c: int, look_in: str) -> str | None:
        """The text Find looks at in a cell: formula, displayed value or comment."""
        if look_in == "comments":
            comment = sheet.get_comment(r, c)
            return comment.text if comment is not None else None
        cell = sheet.get_cell(r, c)
        if cell is None:
            return None
        if look_in == "values":
            return sheet.get_formatted_text(r, c) or None
        if cell.formula:
            return "=" + cell.formula
        val = cell.value
        if val is None or val == "":
            return None
        if isinstance(val, bool):
            return "TRUE" if val else "FALSE"
        if isinstance(val, float) and val.is_integer():
            return str(int(val))
        return str(val)

    @staticmethod
    def _text_matches(pattern: re.Pattern, text: str, whole_cell: bool) -> list[re.Match[str]]:
        if whole_cell:
            m = pattern.fullmatch(text)
            return [m] if m is not None else []
        return list(pattern.finditer(text))

    @staticmethod
    def _is_protected(sheet: SheetDataModel, r: int, c: int) -> bool:
        """True when worksheet protection forbids editing cell (r, c)."""
        if getattr(sheet, "protected", False):
            return True
        protection = getattr(sheet, "protection", None)
        if not protection or not protection.get("enabled", False):
            return False
        cell = sheet.get_cell(r, c)
        return cell is None or bool(getattr(cell, "locked", True))

    @staticmethod
    def _store_text(sheet: SheetDataModel, r: int, c: int, text: str, look_in: str) -> None:
        """Write replaced text back: comment, formula, or a typed constant."""
        if look_in == "comments":
            comment = sheet.get_comment(r, c)
            if comment is not None:
                comment.text = text
            return
        cell = sheet.ensure_cell(r, c)
        cell.spill_origin = None
        if text.startswith("=") and len(text) > 1:
            cell.formula = text[1:]
            return
        cell.formula = None
        cell.cached_value = None
        cell.value = _typed_value(text)
        sheet.dirty = True

    def find_all(self, options: SearchOptions) -> list[SearchMatch]:
        if not options.text:
            return []
        pattern = options.compile_regex()
        matches: list[SearchMatch] = []
        for index, sheet in self._sheets(options):
            keys = sheet.comments if options.look_in == "comments" else sheet.cells
            for r, c in sorted(keys):  # row-major order
                text_val = self._cell_text(sheet, r, c, options.look_in)
                if not text_val:
                    continue
                target = (r, c) if index is None else (index, r, c)
                for m in self._text_matches(pattern, text_val, options.whole_cell):
                    matches.append(
                        SearchMatch(
                            target_id=target,
                            start=m.start(),
                            end=m.end(),
                            matched_text=m.group(0),
                        )
                    )
        return matches

    def find_next(
        self, options: SearchOptions, start_from: SearchMatch | None = None
    ) -> SearchMatch | None:
        matches = self.find_all(options)
        if not matches:
            return None

        if start_from is None:
            return matches[0] if options.direction == "down" else matches[-1]

        start_coord = start_from.target_id
        if options.direction == "down":
            for m in matches:
                if (m.target_id, m.start) > (start_coord, start_from.start):
                    return m
            return matches[0]
        else:
            for m in reversed(matches):
                if (m.target_id, m.start) < (start_coord, start_from.start):
                    return m
            return matches[-1]

    def _activate_sheet(self, index: int) -> None:
        view = self.spreadsheet_view
        workbook = getattr(view, "workbook", None)
        if workbook is not None and workbook.active_sheet_index != index:
            view.set_active_sheet_index(index)

    def _split_target(self, target: tuple[int, ...]) -> tuple[int, int]:
        """(r, c) of a match target, activating its sheet for workbook matches."""
        if len(target) == 3:
            self._activate_sheet(target[0])
            return target[1], target[2]
        return target[0], target[1]

    def focus_match(self, match: SearchMatch) -> None:
        r, c = self._split_target(match.target_id)
        if self.selection is not None:
            self.selection.select_cell(r, c)

        if self.spreadsheet_view is not None:
            if hasattr(self.spreadsheet_view, "grid"):
                self.spreadsheet_view.grid.reveal(r, c)
                self.spreadsheet_view.grid.viewport().update()

    def replace_one(self, options: SearchOptions, match: SearchMatch) -> SearchMatch | None:
        r, c = self._split_target(match.target_id)
        model = self.model
        look_in = "comments" if options.look_in == "comments" else "formulas"
        old = self._cell_text(model, r, c, look_in)
        if old is None:
            return None
        new_val, count = old, 0
        if not self._is_protected(model, r, c):
            pattern = options.compile_regex()
            if options.whole_cell:
                m = pattern.fullmatch(old)
                if m is not None:
                    new_val, count = options.expand(m), 1
            else:
                new_val, count = options.replace_in(old, start=match.start)
        if count > 0:
            self._run_edit(lambda: self._store_text(model, r, c, new_val, look_in), "replace")

        rep_len = len(new_val) - len(old) + (match.end - match.start)
        anchor = match.start + rep_len - 1 if options.direction == "down" else match.start
        moved = SearchMatch(match.target_id, anchor, match.start + rep_len, match.matched_text)
        nxt = self.find_next(options, start_from=moved if count else match)
        if nxt:
            self.focus_match(nxt)
        return nxt

    def replace_all(self, options: SearchOptions) -> int:
        """Replace every match; returns the number of replacements actually made.

        Formula cells have their formula edited; protected cells are skipped.
        Across a workbook each changed sheet is its own undo step.
        """
        look_in = "comments" if options.look_in == "comments" else "formulas"
        pattern = options.compile_regex()
        workbook = getattr(self.spreadsheet_view, "workbook", None)
        start_index = workbook.active_sheet_index if workbook is not None else None
        total_count = 0
        for index, sheet in self._sheets(options):
            keys = sheet.comments if look_in == "comments" else sheet.cells
            updates: dict[tuple[int, int], str] = {}
            for r, c in sorted(keys):
                old = self._cell_text(sheet, r, c, look_in)
                if not old or self._is_protected(sheet, r, c):
                    continue
                if options.whole_cell:
                    m = pattern.fullmatch(old)
                    new_val, n = (options.expand(m), 1) if m is not None else (old, 0)
                else:
                    new_val, n = pattern.subn(options.expand, old)
                if n > 0:
                    updates[(r, c)] = new_val
                    total_count += n
            if not updates:
                continue
            if index is not None:
                self._activate_sheet(index)

            def mutate(sheet: SheetDataModel = sheet, updates: dict = updates) -> None:
                for (r, c), new_val in updates.items():
                    self._store_text(sheet, r, c, new_val, look_in)

            self._run_edit(mutate, "replace_all")
        if start_index is not None and options.within == "workbook":
            self._activate_sheet(start_index)

        if self.spreadsheet_view is not None:
            if hasattr(self.spreadsheet_view, "grid"):
                self.spreadsheet_view.grid.viewport().update()

        return total_count


def _typed_value(text: str) -> Any:
    """Value of replacement text as if typed: numbers and TRUE/FALSE keep their type."""
    stripped = text.strip()
    if stripped.upper() in ("TRUE", "FALSE"):
        return stripped.upper() == "TRUE"
    try:
        return int(stripped)
    except ValueError:
        pass
    try:
        number = float(stripped)
    except ValueError:
        return text
    return number if stripped.lower() not in ("nan", "inf", "-inf", "infinity") else text


class SearchController(QObject):
    """Central search and replace coordinator connecting UI dialogs with view adapters."""

    match_found = Signal(object)
    no_match_found = Signal()
    replace_completed = Signal(int)
    status_message = Signal(str)
    wrapped_around = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._adapter: SearchAdapter | None = None
        self._current_match: SearchMatch | None = None

    def set_adapter(self, adapter: SearchAdapter | None) -> None:
        """Bind or switch the active search adapter."""
        self._adapter = adapter
        self._current_match = None

    @property
    def current_match(self) -> SearchMatch | None:
        return self._current_match

    def find_next(self, options: SearchOptions) -> SearchMatch | None:
        """Find the next occurrence and emit signals."""
        if self._adapter is None or not options.text:
            self.no_match_found.emit()
            return None

        try:
            match = self._adapter.find_next(options, start_from=self._current_match)
        except Exception as e:
            logger.warning("Search failed: %s", e)
            self.status_message.emit(safe_tr("查找发生错误: ") + str(e))
            self.no_match_found.emit()
            return None

        if match is not None:
            self._current_match = match
            self._adapter.focus_match(match)
            self.match_found.emit(match)
            return match
        else:
            self._current_match = None
            self.no_match_found.emit()
            return None

    def replace_one(self, options: SearchOptions) -> SearchMatch | None:
        """Replace the current match and advance to the next."""
        if self._adapter is None:
            self.no_match_found.emit()
            return None

        if self._current_match is None:
            # If nothing currently selected, find first
            return self.find_next(options)

        try:
            nxt = self._adapter.replace_one(options, self._current_match)
            self._current_match = nxt
            if nxt is not None:
                self.match_found.emit(nxt)
            else:
                self.no_match_found.emit()
            return nxt
        except Exception as e:
            logger.warning("Replace failed: %s", e)
            self.status_message.emit(safe_tr("替换发生错误: ") + str(e))
            return None

    def replace_all(self, options: SearchOptions) -> int:
        """Replace all occurrences across the active document or sheet."""
        if self._adapter is None or not options.text:
            self.replace_completed.emit(0)
            return 0

        try:
            count = self._adapter.replace_all(options)
            self._current_match = None
            self.replace_completed.emit(count)
            return count
        except Exception as e:
            logger.warning("Replace all failed: %s", e)
            self.status_message.emit(safe_tr("全部替换发生错误: ") + str(e))
            self.replace_completed.emit(0)
            return 0
