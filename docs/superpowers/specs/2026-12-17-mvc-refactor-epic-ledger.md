# [Epic] MVC Refactor — Ledger (Spreadsheet Pilot Editor)

> **Suggested GitHub Labels:** `epic`, `epic:mvc-ledger`, `priority:high`
> **Parent / Foundation Epic:** [Shared Core MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-common.md)
> **Sibling Epics:** [Quire MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-quire.md) | [Lectern MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-lectern.md)

## Overview

**Ledger is the pilot editor** for ATBOffice's MVC refactoring. Spreadsheet operations naturally address explicit cell coordinates and ranges (e.g., `Sheet1!A1:B3`), making Ledger the lowest-risk, fastest path to prove the full `FormatAdapter -> DocumentSession -> CommandBus -> ActionRegistry / MCP` loop end to end before migrating Quire and Lectern.

This epic delivers:
1. Pluggable spreadsheet `FormatAdapter` implementations replacing hardcoded extension branching in `LedgerWindow`.
2. `LedgerSession` wrapping `WorkbookModel`, plain-data selection, and changed-cell diff undo.
3. Extraction of spreadsheet commands out of `ui/shell/ledger_*.py` mixins and `GridViewport` into QtWidget-free `modules/spreadsheet/commands/` handlers callable from both the GUI and MCP.
4. Headless formula recalculation (`WorkbookModel.recalculate`) and read/query commands (`ledger.read.range`, `list_sheets`, `used_range`, `find`) to power Common epic's MCP server (`C7`).
5. Zero behavioural or visual regression across all spreadsheet tests and corpus round-trips.

---

## Current State

Verified against `modules/spreadsheet/` (`~75.9k` lines) and `ui/shell/ledger_*.py` (`~7.3k` lines):

| Layer / Concern | Current Implementation | Coupling / Gap |
|---|---|---|
| **Model** | `WorkbookModel(QObject)` (`modules/spreadsheet/models/workbook_model.py:34`) emits `sheet_added`, `sheet_removed`, `sheet_renamed`, `sheet_moved`, `active_sheet_changed` (`L41-45`) and owns `recalculate()` (`L291`) / `recalculate_cells()` (`L312`) via `calc/dag.py:547`. `SelectionModel` (`selection_model.py:59-60`) emits `active_cell_changed`, `selection_changed`. | Both inherit `QObject` (`QtCore` only, no `QtWidgets`). Only these two model files import `PySide6`. |
| **IO / Formats** | `read_xlsx` (`xlsx_reader.py:2599`), `write_xlsx` (`xlsx_writer.py:3028`), `read_xls` (`xls_reader.py:279`, read-only), `read_csv`/`write_csv` (`csv_io.py:405`, `L381`), `read_html_file`/`write_html` (`html_io.py:187`, `L96`), `read_xmlss_workbook`/`write_xmlss` (`xmlss_io.py:646`, `L654`). | Dispatch `if/elif` lives in `ui/shell/ledger_window.py` (open `L914-975`, save `L827-868`), mixed with CSV delimiter prompts, XLS password prompts, and XML sniffing. |
| **Shell & Commands** | `144` `set_handler()` bindings in `ui/shell/ledger_window.py` (`+1` each in `ledger_commands.py`, `ledger_menus.py`). Command logic is already partially grouped into shell mixins: `ledger_commands.py` (728 lines), `ledger_data.py` (691), `ledger_formatting.py` (676), `ledger_objects.py` (608), `ledger_auditing.py` (886), `ledger_menus.py` (517), `ledger_options.py` (211). | Mixins live under `ui/shell/`, inherit onto `LedgerWindow`, reach directly into `self.spreadsheet_view.grid`, and interleave `QMessageBox` / `QInputDialog` prompts with model mutation. |
| **Undo** | `GridViewport.undoable_edit()` (`modules/spreadsheet/views/grid_viewport.py:1692`) and `_commit_undo()` (`L1755`) snapshot touched ranges, merges, comments, links, validations, conditional formats, geometry, and styles, recording changed-cell diffs into `UndoService`. | Undo diff logic lives inside `GridViewport` (a `QWidget` view), so headless commands cannot reuse it directly. |
| **In-cell Editing** | `EditorController.commit()` (`modules/spreadsheet/views/editor_controller.py:608`) commits active cell editor text/formula into `SheetDataModel`. | An external MCP command arriving while the user is typing in a cell would race unless `commit()` is flushed first. |
| **Tests** | `tests/spreadsheet/` (`10` test files) plus spreadsheet tests in `tests/modules/`, `tests/gui/`, `tests/test_ledger_*.py`, and `tests/test_issue418_xls_expectations.py`. | Strong coverage of OOXML/XLS round-trip, formulas, conditional formatting, tables, comments, drawings, and overflow. |

---

## Goals, Non-Goals & Anti-Goals

### Goals
- Register all Ledger formats (`.xlsx/.xlsm/.xltx`, `.xls/.xlt`, `.csv/.tsv`, `.html/.htm`, `.xml/.xmlss`) as `FormatAdapter` plugins.
- Move Ledger's changed-cell undo diff engine out of `GridViewport` into `LedgerSession` so both GUI edits and MCP commands share sparse undo steps.
- Extract command handlers from `ui/shell/ledger_*.py` into `modules/spreadsheet/commands/` parameterized by explicit sheet/range arguments (e.g., `sheet: str`, `range: str` such as `"A1:B3"`).
- Keep `GridViewport` and `SpreadsheetView` reactive to `ChangeEvent` and `WorkbookModel` signals for seamless live co-editing.
- Deliver read/inspection commands (`L4`) needed to validate Common epic's MCP server (`C7`).

### Non-Goals
- **Office visual fidelity / UI parity:** Covered by UI parity epics (e.g., `#659`); this epic only enforces zero visual regression via `imgdiff.py`.
- **Removing `QObject` / `QtCore` signals from `WorkbookModel` and `SelectionModel`:** Keeping `QtCore` signals avoids rewriting existing `GridViewport` bindings; `LedgerSession` bridges them to `ChangeEvent`.
- **Physical directory relocation:** `modules/spreadsheet/models/`, `io/`, and `views/` stay in place; Control commands live in `modules/spreadsheet/commands/`.
- **Implementing new formats (e.g. `.ods`, `.numbers`, `.pdf`):** Only existing formats are wrapped as adapters here.

### Anti-Goals
- Having MCP commands mutate `SheetDataModel` cells directly without updating `WorkbookModel.recalculate_cells` or recording undo diffs.
- Letting `modules/spreadsheet/commands/` import `PySide6.QtWidgets` or `GridViewport`.
- Leaving sheet/cell protection checks only in UI menu guards instead of enforcing them inside Control commands.

---

## Design

### 1. Format Adapters (`modules/spreadsheet/io/adapters.py`)
Register adapters with `FormatRegistry` (`C1`):
- `XlsxFormatAdapter` (`.xlsx`, `.xlsm`, `.xltx`, encrypted packages via `open_source` pre-stage; read/write/lossless)
- `XlsFormatAdapter` (`.xls`, `.xlt` binary via `xlrd`; read-only, handles Excel default + user password via `ReadOptions.password` / `password_provider`)
- `XmlssFormatAdapter` (`.xml`, `.xmlss`, XML-disguised `.xls`/`.xlt` via header sniffing)
- `CsvFormatAdapter` (`.csv`, `.tsv`; accepts `delimiter`, `encoding`, `bom` in `ReadOptions` / `WriteOptions`, populated by CSV Import Wizard in GUI or explicit params in MCP)
- `HtmlTableFormatAdapter` (`.html`, `.htm`; read tables / write active or all sheets)

### 2. `LedgerSession` & Changed-Cell Undo (`modules/spreadsheet/commands/session.py`)
- Subclass/configure `DocumentSession` (`C2`) for `kind="spreadsheet"`:
  - `model: WorkbookModel`
  - `selection: SpreadsheetSelection` (active sheet name, active `(row, col)`, selected ranges) mirrored bidirectionally with `SelectionModel` when a window is attached.
  - **Diff Undo Service:** Extract `_snapshot_state` / `_commit_undo` (`grid_viewport.py:1730-1755`) into a QtWidget-free `SpreadsheetDiffRecorder` owned by `LedgerSession`. `GridViewport.undoable_edit` delegates to `session.undoable_edit(...)` so both mouse/keyboard drags and Control commands produce identical sparse changed-cell undo steps.
  - **Observer Bridge:** `LedgerSession` subscribes to `WorkbookModel` signals (`sheet_added`, etc.) and emits `ChangeEvent(scope="cells" | "sheets" | "format" | "objects", detail=...)` after each command so `GridViewport`, formula bar, and sheet tabs repaint/refresh cleanly.
  - **Flush Hook:** Attached `LedgerWindow` registers `session.before_command` to call `EditorController.commit()` (`editor_controller.py:608`) if an in-cell edit is active.

### 3. Command Package (`modules/spreadsheet/commands/`)
Group pure Control commands alongside the existing shell mixin boundaries:
- `cells.py` — `ledger.cell.set_values`, `set_formulas`, `clear` (values/formats/all), `fill_series`, `merge`, `unmerge`
- `formatting.py` — `ledger.format.font`, `fill`, `border`, `alignment`, `number_format`, `auto_format`, `conditional_format`
- `structure.py` — `ledger.row.insert/delete/resize/hide`, `ledger.col.insert/delete/resize/hide`, `ledger.sheet.add/rename/delete/move/tab_color`
- `data.py` — `ledger.data.sort`, `autofilter`, `custom_filter`, `validation`, `defined_name`, `subtotal`, `goal_seek`
- `objects.py` — `ledger.comment.set/delete`, `hyperlink.set/delete`, `chart.insert/update`, `drawing.insert/update`, `pivot.create/refresh`
- `protection.py` — `ledger.protect.sheet`, `protect.workbook` (and shared protection guard helper checked by all mutating commands)
- `read.py` — `ledger.read.range` (returns values, formulas, computed display text, number formats), `ledger.read.sheets`, `ledger.read.used_range`, `ledger.read.find`

All commands:
- Accept explicit `sheet: str | None` (defaults to active sheet) and `range: str` (`"A1:C10"` or cell list).
- Run `WorkbookModel.recalculate_cells` / `recalculate()` as needed before returning `CommandResult`.
- Wrap mutations in `session.undoable_edit(label=safe_tr(...), scope=...)`.
- When triggered from UI (`ActionSpec.command` + `params`), a thin View helper resolves `SelectionModel` → `{"sheet": ..., "range": ...}` and passes it to `CommandBus.execute`.

---

## Subtasks & Execution Order

- [ ] **L1** `[mvc-ledger] refactor(spreadsheet/io): implement FormatAdapter plugins and replace LedgerWindow open/save dispatch` *(Depends on Common C1)*
  - **Scope:** Create `modules/spreadsheet/io/adapters.py` wrapping `read_xlsx`/`write_xlsx`, `read_xls`, `read_xmlss_workbook`/`write_xmlss`, `read_csv`/`write_csv`, and `read_html_file`/`write_html`. Update `ui/shell/ledger_window.py` (`L827-868`, `L911-975`) to open/save via `FormatRegistry` + shared `open_source` pre-stage while preserving CSV wizard options and XLS password prompts.
  - **Files touched:** `src/atboffice/modules/spreadsheet/io/adapters.py`, `src/atboffice/ui/shell/ledger_window.py`, `tests/spreadsheet/test_ledger_format_adapters.py`.
  - **Acceptance:** Opening/saving every supported spreadsheet format works identically in GUI and headless calls; `test_issue418_xls_expectations.py` and corpus xlsx round-trips pass.

- [ ] **L2** `[mvc-ledger] feat(spreadsheet/control): add LedgerSession and extract changed-cell diff undo from GridViewport` *(Depends on Common C2, C5)*
  - **Scope:** Extract `_snapshot_state` / `_commit_undo` (`grid_viewport.py:1692-1780`) into QtWidget-free `SpreadsheetDiffRecorder` in `modules/spreadsheet/commands/session.py`. Create `LedgerSession` holding `WorkbookModel`, `SpreadsheetSelection`, and `UndoService`, wired to `LedgerWindow` and `EditorController.commit()` (`before_command` hook).
  - **Files touched:** `src/atboffice/modules/spreadsheet/commands/__init__.py`, `src/atboffice/modules/spreadsheet/commands/session.py`, `src/atboffice/modules/spreadsheet/views/grid_viewport.py`, `src/atboffice/ui/shell/ledger_window.py`, `tests/spreadsheet/test_ledger_session.py`.
  - **Acceptance:** Existing `GridViewport` undo/redo tests pass; headless `LedgerSession` records sparse cell diffs into `UndoService`; active cell editor commits automatically on `before_command`.

- [ ] **L3** `[mvc-ledger] refactor(spreadsheet/commands): extract command groups from shell mixins into Control commands` *(Depends on Common C3, C4; L2)*
  - **Scope:** Migrate commands in batches matching existing mixins (`cells` + `formatting` → `structure` → `data` → `objects` + `auditing` → `protection`) into `modules/spreadsheet/commands/`. Enforce sheet/cell protection inside Control commands. Rebind the `144` handlers in `ui/shell/ledger_window.py` and mixins via `ActionSpec.command` (or thin delegates during transition).
  - **Files touched:** `src/atboffice/modules/spreadsheet/commands/{cells,formatting,structure,data,objects,protection}.py`, `src/atboffice/ui/shell/ledger_{window,commands,data,formatting,objects,auditing,menus}.py`, `tests/spreadsheet/test_ledger_commands_*.py`.
  - **Acceptance:** Every migrated command executes via `CommandBus` both with a window and headless; `run_action_suites.py` spreadsheet steps pass (`0` fallback toasts); protection blocks unauthorized MCP & UI mutations consistently.

- [ ] **L4** `[mvc-ledger] feat(spreadsheet/commands): implement read/query commands and headless DAG recalculation` *(Depends on L2, L3)*
  - **Scope:** Implement `ledger.read.sheets`, `ledger.read.used_range`, `ledger.read.range` (values, formulas, formatted text, styles summary), and `ledger.read.find`. Ensure mutating commands trigger targeted `WorkbookModel.recalculate_cells()` (`L312`) / `recalculate()` (`L291`) deterministically in headless mode without needing UI paint events.
  - **Files touched:** `src/atboffice/modules/spreadsheet/commands/read.py`, `src/atboffice/modules/spreadsheet/commands/cells.py`, `tests/spreadsheet/test_ledger_read_commands.py`.
  - **Acceptance:** Headless test writes formulas (`=SUM(A1:A3)`), reads back recalculated values via `ledger.read.range`, and verifies cross-sheet DAG updates. (Unblocks Common `C7`.)

- [ ] **L5** `[mvc-ledger] refactor(ledger/dialogs): decouple spreadsheet dialogs so they emit command payloads to CommandBus` *(Depends on L3)*
  - **Scope:** Refactor Ledger dialogs (`Format Cells`, `Conditional Formatting`, `Data Validation`, `Sort`, `Goal Seek`, `Defined Names`, `CSV Import`, `Insert Function`, etc. in `modules/spreadsheet/dialogs/`) so dialogs return structured parameter dicts and the View calls `CommandBus.execute(...)`, rather than dialogs mutating `SheetDataModel` directly.
  - **Files touched:** `src/atboffice/modules/spreadsheet/dialogs/*.py`, `src/atboffice/ui/shell/ledger_*.py`, `tests/gui/test_ledger_dialogs_*.py`.
  - **Acceptance:** Dialog GUI tests pass; every dialog-driven edit works through `CommandBus` with the exact same parameters callable from MCP.

- [ ] **L6** `[mvc-ledger] test(spreadsheet): add end-to-end headless Ledger round-trip and command suite` *(Depends on L1, L4, L5)*
  - **Scope:** Add a headless integration test suite (no `QMainWindow`) covering: open `.xlsx` → inspect via `ledger.read.*` → apply cell, formula, formatting, row/col, sort, and sheet commands → undo/redo → save `.xlsx` → re-open and assert cell values, formulas, styles, and preserved OPC parts match expectations.
  - **Files touched:** `tests/spreadsheet/test_ledger_headless_e2e.py`.
  - **Acceptance:** Suite passes under `QT_QPA_PLATFORM=offscreen` without instantiating any `QWidget`.

- [ ] **L7** `[mvc-ledger] chore(spreadsheet): enable layer boundary gate and slim LedgerWindow` *(Depends on L3, L5, L6)*
  - **Scope:** Turn on strict import-boundary enforcement in `tests/architecture/test_layer_boundaries.py` for `modules/spreadsheet/commands/` and `modules/spreadsheet/io/`, and remove leftover dead delegate wrappers from `ui/shell/ledger_*.py`.
  - **Files touched:** `tests/architecture/test_layer_boundaries.py`, `src/atboffice/ui/shell/ledger_*.py`.
  - **Acceptance:** Boundary test passes; `LedgerWindow` and mixins contain only View wiring, dialog presentation, and `CommandBus` dispatch; full CI + `imgdiff.py` baseline passes with zero diff.

---

## Verification

In addition to the Common epic's [Verification Gate](./2026-12-17-mvc-refactor-epic-common.md#verification-no-behaviour-change-gate):
- Targeted Ledger tests: `QT_QPA_PLATFORM=offscreen pytest tests/spreadsheet tests/test_ledger_*.py tests/test_issue418_xls_expectations.py -n auto`
- Corpus & Action suites: `python scripts/run_action_suites.py` (Ledger steps) & `python scripts/run_corpus_audit.py` (xlsx/xls corpus)
- Visual parity: `python scripts/capture_atboffice_screens.py` + `python scripts/imgdiff.py`

---

## Risks & Hard Spots

| Hard Spot | Detail | Mitigation |
|---|---|---|
| **Active in-cell editor (`EditorController`)** | Typing in a cell stores un-committed text in the inline editor widget (`editor_controller.py:608`). | `before_command` hook commits active cell edits before executing any agent/UI command (`L2`). |
| **Sheet / Cell Protection** | Currently checked in UI handlers or viewport key handlers; an agent command could bypass it. | Move protection validation into a shared guard inside `modules/spreadsheet/commands/` returning `CommandError("protected")` (`L3`). |
| **Recalculation cost on bulk edits** | Full `WorkbookModel.recalculate()` after every single cell edit would slow down large workbooks or batch agent scripts. | Use `recalculate_cells(sheet_name, changed_cells)` (`L312`) for cell edits, support range/batch `set_values`/`set_formulas` commands, and offer an optional `recalculate: bool = True` flag for multi-step scripts (`L4`). |
| **Sparse diff undo coupling** | `_snapshot_state` in `grid_viewport.py:1730` currently reads `self.selection.snapshot()` alongside model data. | Store `before_sel` via `LedgerSession.selection` (`SpreadsheetSelection`) rather than `QWidget` viewport state (`L2`). |

---

## Cross-Epic Dependencies

- **Blocked by Common:** `L1` ← `C1`; `L2` ← `C2, C5`; `L3` ← `C3, C4`; `L7` ← `L3, L5, L6`.
- **Blocks Common:** `L4` (read commands + headless recalc) → `C7` (MCP server end-to-end spreadsheet pilot).
