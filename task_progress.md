# Epic #687 — MVC Refactor: Ledger (Spreadsheet Pilot Editor)

**Branch:** `agent/epic-687-mvc-ledger`  ·  **Base:** `main@b223640`
**Mode:** Serial + Full-Epic Batch (single branch, single consolidated PR)
**Spec:** `docs/superpowers/specs/2026-12-17-mvc-refactor-epic-ledger.md`

## Execution Queue (topological)

| # | Task | Issue | Depends On | Status |
|---|------|-------|-----------|--------|
| 1 | L1 refactor(spreadsheet/io): FormatAdapter plugins + LedgerWindow open/save via registry | #688 | #677 | done (2cb9a8b) |
| 2 | L2 feat(spreadsheet/control): LedgerSession + SpreadsheetDiffRecorder | #689 | #678,#681 | done (f8533d0) |
| 3 | L3 refactor(spreadsheet/commands): Control command groups + protection guard | #690 | #679,#680,#689 | done |
| 4 | L4 feat(spreadsheet/commands): read/query commands + headless recalculation | #691 | #689,#690 | done |
| 5 | L5 refactor(ledger/dialogs): dialogs emit command payloads | #692 | #690 | done |
| 6 | L6 test(spreadsheet): headless e2e round-trip suite | #693 | #682,#688,#691,#692 | done |
| 7 | L7 chore(spreadsheet): layer boundary gate + slim LedgerWindow | #694 | #690,#692,#693 | done |

## Baseline
- `ruff check .` -> All checks passed
- `ruff format --check .` -> 1581 files already formatted
- `mypy src/atboffice/core src/atboffice/model src/atboffice/control` -> no issues (25 files)
- `pytest -n 4` -> (recording)

## Notes
- `ui/shell/ledger_window.py` saved `.xml/.xmlss` by calling `write_xmlss(workbook, path)`,
  but `write_xmlss` returns the XML text and takes a sheet name, not a path, so the file was
  never written. The XMLSS adapter writes the text to the target (fixed in L1).
- `modules/spreadsheet/io` imports `FloatingObject` & co. from `views/object_layer.py`
  (a QtWidgets module); the io boundary gate in L7 needs those data classes in `models/`.
- L3 adds 36 `ledger.*` commands (cells, format, row/col/sheet, data/names, comments/links,
  protection) loaded by `control.commands.COMMAND_PROVIDERS`. The window runs bold/italic/
  underline, alignment, number format, insert/delete rows/columns and delete comment through
  them; the other ~140 window handlers still edit the grid directly (follow-up).
- `UndoService.macro` now drops the step of a block that raised, after undoing it, so a
  command that fails half way leaves no edits and no empty step.
- L5 converts Format Cells (new `ledger.format.cells`), Protect/Unprotect Sheet and
  Workbook, Comment and Hyperlink dialogs: they return command parameters and the window runs
  the command. Conditional formatting, data validation, sort, goal seek, names, text import,
  function wizard and the other dialogs still edit the model directly (follow-up).
- L7: `AnchorType`, `CellAnchorPoint` and `FloatingObject` moved to `models/floating_object.py`
  (re-exported from `views/object_layer.py`); the architecture gate now enforces Ledger's
  `commands` and `io` packages. Removing the remaining LedgerWindow delegate wrappers is left
  for a follow-up because many dialogs and tests still call them.
