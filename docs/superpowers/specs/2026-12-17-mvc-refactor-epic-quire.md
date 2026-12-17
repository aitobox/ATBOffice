# [Epic] MVC Refactor — Quire (Word Processor)

> **Suggested GitHub Labels:** `epic`, `epic:mvc-quire`, `priority:high`
> **Parent / Foundation Epic:** [Shared Core MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-common.md)
> **Sibling Epics:** [Ledger MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-ledger.md) | [Lectern MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-lectern.md)

## Overview

Quire is ATBOffice's word processor (`~62k` lines in `modules/writer/` + `~6.4k` lines in `ui/shell/quire_*.py`). Unlike Ledger, where edits target explicit cell coordinates, Quire's editing logic (`doc_actions.py`, `canvas_input.py`, `canvas_editing.py`) currently takes a live `canvas` widget and relies on the active caret and selection.

This epic migrates Quire onto the shared MVC architecture so that:
1. All writer formats (`.docx/.docm/.dotx`, `.rtf`, `.html/.htm`, `.md/.markdown`, `.zip` markdown bundle, `.txt`) are registered `FormatAdapter` plugins.
2. Position types (`DocPos`, `Selection`) move from View code (`caret_controller.py`) into the Model layer so Control commands address explicit document ranges (story + block + offset) without a canvas.
3. Word-processing commands (`modules/writer/commands/`) run identically via GUI actions/dialogs and headless/live MCP agents, feeding into `UndoService` (`TextEditRecorder` slice diffs + document snapshots).
4. Typing/IME throughput remains un-degraded (verified by benchmark), and zero functional or visual regressions occur.

---

## Current State

| Layer / Concern | Current Implementation | Coupling / Gap |
|---|---|---|
| **Model** | `modules/writer/models/document.py` defines pure Python dataclasses (`Document` `L421`, `Story` `L407`, `Paragraph` `L287`, `Table` `L395`, `RunItem` subclasses `L34-251`). | Only `modules/writer/models/mailmerge.py:598-600` imports `PySide6` (`QtCore`/`QtGui`/`QtPrintSupport` for printing). **Gap:** `DocPos` (`L99`) and `Selection` (`L110`) live inside `modules/writer/views/caret_controller.py` instead of the Model layer. |
| **IO / Formats** | `read_docx` (`docx_reader.py:4140`), `write_docx` (`docx_writer.py:2724`), `RtfReader` / `write_rtf` (`rtf_io.py:589`, `L595`), `read_html` / `write_html` (`html_io.py:713`, `L923`), `MarkdownReader` / `write_markdown` / `write_markdown_zip` (`markdown_io.py:563-612`), `decode_text` (`text_io.py`). | Dispatch `if/elif` lives in `ui/shell/quire_window.py` (save `L1765-1800`, open `L1837-1886`). Lossy TXT decoding triggers `QMessageBox.warning` directly inside open (`L1865-1870`), and `do_save` checks `confirm_compatibility_losses` (`L1780`). |
| **Shell & Commands** | `190` `set_handler()` bindings in `ui/shell/quire_window.py` (`3,333` lines) + `39` in `quire_commands.py` (`929` lines). | Most edit logic sits in `modules/writer/views/doc_actions.py` (`1,816` lines) where functions take `canvas: Any` and read caret/selection directly (e.g., `insert_items` `L209`, `insert_field` `L232`, `insert_break` `L277`, `add_bookmark` `L392`, `insert_hyperlink` `L446`, `insert_footnote` `L470`, `insert_caption` `L497`, `insert_cross_reference` `L575`). `_page_of(canvas, para)` (`L566`) queries live layout pages. |
| **Undo** | `modules/writer/views/text_history.py` (`TextEditRecorder`) records slice diffs per story with typing merge (`TYPING_MERGE_ID`). `canvas_view.py:294-330` implements `_snapshot_doc` / `run_undoable` (`_SNAPSHOT_PARTS` via `record_states`). | `TextEditRecorder` lives in `views/` and takes `canvas_view` (`canvas_view.py:171`); `run_undoable` combines snapshot undo with `self.refresh_layout()`. |
| **Layout & Paint** | `modules/writer/layout/portions.py:833,930` uses `QtGui` (`QFont`, `QFontMetricsF`, `QGuiApplication`) — no `QtWidgets`. | Commands that query page numbers (like cross-references) or trigger relayout depend on `canvas_view.refresh_layout()`. |
| **Tests** | `tests/writer/`, `tests/unit/writer/`, `tests/test_quire_*.py`, `tests/ui/test_quire_*.py`, `tests/gui/test_quire_*.py`, `tests/test_msoffice2010_writer.py`. | Extensive coverage of DOCX round-trip, numbering, tables, fields, fonts, templates, strict OOXML, and UI wiring. |

---

## Goals, Non-Goals & Anti-Goals

### Goals
- Move `DocPos` and `Selection` (and story/range reference types) into `modules/writer/models/position.py` with backward-compatible re-exports in `caret_controller.py`.
- Register all Quire formats as `FormatAdapter` plugins and surface TXT lossy-decoding warnings / compatibility losses via `ReadResult.warnings` / `WriteOptions`.
- Build `QuireSession` (`Document`, `Selection`, `UndoService`, `TextEditRecorder`, optional `LayoutService`) and connect `ChangeEvent` → `canvas_view` relayout/repaint.
- Extract editing commands from `doc_actions.py`, `quire_window.py`, and `quire_commands.py` into pure Control functions `(session, target_range, params)` in `modules/writer/commands/`, leaving old `canvas`-taking signatures as thin transitional wrappers until callers migrate.
- Route typing/IME through `quire.text.insert` without regressing typing latency or `TYPING_MERGE_ID` word-boundary undo merging.
- Provide agent read tools (`quire.read.outline`, `quire.read.text`, `quire.read.find`, `quire.read.selection`).

### Non-Goals
- **Office visual fidelity / UI parity:** Covered by UI parity epics (`#659`); this epic enforces zero visual regression via `imgdiff.py`.
- **Migrating view-only actions to Control:** Pure GUI state actions (zoom level, view mode Print/Web/Draft, ruler/gridline toggles, task-pane visibility) stay in View (`QuireWindow` / `WriterView`).
- **Physical directory relocation** or rewriting `docx_reader.py` / `docx_writer.py` XML patching internals.

### Anti-Goals
- Making MCP agents fake caret clicks instead of passing explicit `(story, block_index, offset)` ranges.
- Breaking `TextEditRecorder` word-boundary typing merge or triggering full-document `copy.deepcopy` on every keystroke.

---

## Design

### 1. Model Position Types & MailMerge Cleanup (`Q2`)
- Create `modules/writer/models/position.py` owning `DocPos`, `Selection`, and a serializable `DocRange(story_kind: str, story_id: str | None, start: tuple[int, int], end: tuple[int, int])` for MCP/Control addressing.
- `modules/writer/views/caret_controller.py` imports and re-exports `DocPos` and `Selection` so zero existing view/test imports break.
- Isolate `QtPrintSupport` / `QtGui` print invocation out of `modules/writer/models/mailmerge.py:598-600` into a View/printing helper so `modules/writer/models/` becomes 100% `PySide6`-free.

### 2. Format Adapters (`modules/writer/io/adapters.py`)
- `DocxFormatAdapter` (`.docx`, `.docm`, `.dotx`; encrypted via `open_source` pre-stage; read/write/lossless)
- `RtfFormatAdapter` (`.rtf`, RTF-in-`.doc` via `{\rtf` header sniffing)
- `HtmlWriterFormatAdapter` (`.html`, `.htm`, HTML-in-`.doc`/`.xml` via header sniffing)
- `MarkdownFormatAdapter` (`.md`, `.markdown`) & `MarkdownZipFormatAdapter` (`.zip` bundle)
- `TextFormatAdapter` (`.txt`; returns `ReadResult.warnings` when `decode_text().lossy` is `True` so `QuireWindow` displays the warning dialog in GUI mode and MCP returns the warning in metadata)

### 3. `QuireSession` & `LayoutService` (`modules/writer/commands/session.py`)
- `QuireSession` extends `DocumentSession` (`kind="writer"`):
  - Owns `model: Document`, `selection: Selection`, `history: UndoService`, `TextEditRecorder`, and snapshot helper (`_SNAPSHOT_PARTS` extracted from `canvas_view.py:282-320`).
  - `LayoutService` interface: computes page geometry/pagination using `modules/writer/layout/` (`QGuiApplication` offscreen font metrics in headless mode, or `canvas_view`'s live layout cache when attached). Resolves `_page_of(para)` (`doc_actions.py:566`) without requiring a `QWidget`.
  - When `QuireSession` emits `ChangeEvent(scope="blocks" | "styles" | "section" | "selection")`, attached `CanvasView` updates its caret/selection and calls `refresh_layout()` / repaint.

### 4. Command Package (`modules/writer/commands/`)
- **Explicit classification:**
  - **Migrated to Control:** `format.py` (bold, italic, underline, font, paragraph alignment/spacing/indents, styles, bullets/numbering), `insert.py` (text, paragraph, breaks, symbols, date/time, fields, bookmarks, hyperlinks, footnotes/endnotes, captions, cross-references, images/shapes), `tables.py` (insert table, row/col ops, merge/split, cell shading/borders), `review.py` (track changes accept/reject, comments), `sections.py` (page setup, margins, headers/footers, columns), `read.py` (`quire.read.outline`, `quire.read.text`, `quire.read.find`, `quire.read.selection`).
  - **Explicitly View-Only (stay in `QuireWindow` / `WriterView`):** zoom, view mode switching (`ViewMode.PRINT`/`WEB`/`OUTLINE`), ruler/status-bar toggles, navigation/task pane visibility.
- `doc_actions.py` functions (`insert_items`, `insert_field`, `apply_paragraph_changes`, etc.) remain temporarily as 3-line adapters that read `canvas.controller.selection` and call the corresponding `modules/writer/commands/` function.

---

## Subtasks & Execution Order

- [ ] **Q1** `[mvc-quire] refactor(writer/io): implement FormatAdapter plugins and replace QuireWindow open/save dispatch` *(Depends on Common C1)*
  - **Scope:** Create `modules/writer/io/adapters.py` covering `.docx/.docm/.dotx`, `.rtf`, `.html/.htm`, `.md/.markdown`, `.zip` (markdown zip), and `.txt` (emitting `ReadResult.warnings` for lossy decode). Replace hardcoded `if/elif` dispatch in `ui/shell/quire_window.py` (`L1765-1800`, `L1837-1886`).
  - **Files touched:** `src/atboffice/modules/writer/io/adapters.py`, `src/atboffice/ui/shell/quire_window.py`, `tests/writer/test_writer_format_adapters.py`.
  - **Acceptance:** All existing DOCX/RTF/HTML/MD/TXT open/save tests pass; TXT lossy warning still shows `QMessageBox` in GUI and surfaces as `ReadResult.warnings` headlessly; compatibility loss prompt preserved on save.

- [ ] **Q2** `[mvc-quire] refactor(writer/models): move DocPos/Selection to models, isolate mailmerge Qt print, and add QuireSession` *(Depends on Common C2, C5)*
  - **Scope:** Move `DocPos` and `Selection` from `caret_controller.py` (`L99-110`) to `modules/writer/models/position.py` (with re-exports), extract print rendering from `modules/writer/models/mailmerge.py:598-600`, move `TextEditRecorder` (`text_history.py`) and `_snapshot_doc` (`canvas_view.py:282-320`) ownership into `QuireSession` (`modules/writer/commands/session.py`), and provide `LayoutService` abstraction.
  - **Files touched:** `src/atboffice/modules/writer/models/position.py`, `src/atboffice/modules/writer/models/mailmerge.py`, `src/atboffice/modules/writer/views/caret_controller.py`, `src/atboffice/modules/writer/views/text_history.py`, `src/atboffice/modules/writer/views/canvas_view.py`, `src/atboffice/modules/writer/commands/session.py`, `tests/writer/test_quire_session.py`.
  - **Acceptance:** `modules/writer/models/` has zero `PySide6` imports; `QuireSession` snapshots and `TextEditRecorder` slices work without a `CanvasView`.

- [ ] **Q3** `[mvc-quire] feat(writer/views): wire CanvasView relayout and caret sync to QuireSession ChangeEvents` *(Depends on Q2)*
  - **Scope:** Subscribe `CanvasView` / `QuireWindow` to `QuireSession` `ChangeEvent`s so model changes initiated by either UI actions or MCP commands trigger targeted relayout, navigation-dock updates, and caret clamping cleanly on the GUI thread.
  - **Files touched:** `src/atboffice/modules/writer/views/canvas_view.py`, `src/atboffice/ui/shell/quire_window.py`, `tests/gui/test_quire_session_sync.py`.
  - **Acceptance:** Programmatic session mutations (simulating an agent edit) immediately re-render `CanvasView` and clamp stale caret positions without crashing.

- [ ] **Q4** `[mvc-quire] refactor(writer/commands): extract Quire command groups from doc_actions and quire_window into Control` *(Depends on Common C3, C4; Q2, Q3)*
  - **Scope:** Classify View-only vs. Control actions, then extract Control commands in groups (`format`, `insert`, `tables`, `review`, `sections`) into `modules/writer/commands/` accepting explicit `(session, target_range, params)`. Keep thin wrapper delegates in `doc_actions.py` during transition, and migrate the `190` + `39` handlers in `quire_window.py` / `quire_commands.py` to `ActionSpec.command`. Replace `_page_of(canvas, para)` (`doc_actions.py:566`) with `session.layout_service.page_of(para)`.
  - **Files touched:** `src/atboffice/modules/writer/commands/{format,insert,tables,review,sections}.py`, `src/atboffice/modules/writer/views/doc_actions.py`, `src/atboffice/ui/shell/quire_{window,commands}.py`, `tests/writer/test_quire_commands_*.py`.
  - **Acceptance:** All migrated commands execute both headlessly (explicit range) and via GUI (`ActionSpec.params` reading `Selection`); `run_action_suites.py` Quire steps pass (`0` fallback toasts).

- [ ] **Q5** `[mvc-quire] refactor(writer/input): route typing and IME commits through quire.text.insert preserving merge and latency` *(Depends on Q2, Q4)*
  - **Scope:** Route typing and IME text commits (`canvas_input.py:1230,1676`) through `quire.text.insert` while preserving `TextEditRecorder` slice diffs and `TYPING_MERGE_ID` word-boundary undo merging (`text_history.py:36`). Add a typing-latency microbenchmark before/after to verify zero regression.
  - **Files touched:** `src/atboffice/modules/writer/commands/text.py`, `src/atboffice/modules/writer/views/canvas_input.py`, `src/atboffice/modules/writer/views/caret_controller.py`, `tests/writer/test_typing_latency_and_merge.py`.
  - **Acceptance:** Word-boundary undo merging behaves identically; typing benchmark shows no statistically significant slowdown over pre-refactor baseline.

- [ ] **Q6** `[mvc-quire] feat(writer/commands): implement Quire read and inspection commands for MCP` *(Depends on Common C3; Q2)*
  - **Scope:** Implement `quire.read.outline` (headings, sections, bookmarks), `quire.read.text` (by paragraph range / story / table), `quire.read.find` (regex/text search returning `DocRange` coordinates), and `quire.read.selection`.
  - **Files touched:** `src/atboffice/modules/writer/commands/read.py`, `tests/writer/test_quire_read_commands.py`.
  - **Acceptance:** Headless tests read structure, search text, get explicit `DocRange` targets, and feed those directly into `Q4` mutating commands.

- [ ] **Q7** `[mvc-quire] refactor(writer/dialogs): decouple Quire dialogs to return command payloads to CommandBus` *(Depends on Q4)*
  - **Scope:** Refactor writer dialogs (`Font`, `Paragraph`, `Bullets & Numbering`, `Page Setup`, `Insert Table`, `Bookmark`, `Hyperlink`, `Footnote`, `Cross-Reference`, `Find & Replace` in `modules/writer/dialogs/`) so they return validated parameter dicts and `QuireWindow` dispatches them via `CommandBus.execute`.
  - **Files touched:** `src/atboffice/modules/writer/dialogs/*.py`, `src/atboffice/ui/shell/quire_{window,commands}.py`, `tests/ui/test_quire_*.py`.
  - **Acceptance:** Existing writer dialog tests pass; zero direct `Document` mutations remain inside `modules/writer/dialogs/`.

- [ ] **Q8** `[mvc-quire] test(writer): add headless Quire round-trip and command integration suite` *(Depends on Q1, Q5, Q6, Q7)*
  - **Scope:** End-to-end headless tests (no `QMainWindow`): open `.docx` → `quire.read.outline` / `find` → insert paragraphs, format runs/paragraphs, insert table/bookmark/field → undo/redo → save `.docx` → re-open and verify content + preserved OOXML parts.
  - **Files touched:** `tests/writer/test_quire_headless_e2e.py`.
  - **Acceptance:** Passes under `QT_QPA_PLATFORM=offscreen` without `QWidget` instantiation.

- [ ] **Q9** `[mvc-quire] chore(writer): enable layer boundary gate and slim QuireWindow` *(Depends on Q4, Q7, Q8)*
  - **Scope:** Enable `tests/architecture/test_layer_boundaries.py` for `modules/writer/models/`, `modules/writer/io/`, and `modules/writer/commands/`; remove transitional `doc_actions.py` wrappers no longer called.
  - **Files touched:** `tests/architecture/test_layer_boundaries.py`, `src/atboffice/modules/writer/views/doc_actions.py`, `src/atboffice/ui/shell/quire_*.py`.
  - **Acceptance:** Boundary test passes; full CI + `imgdiff.py` shows zero diff.

---

## Verification

In addition to the Common epic's [Verification Gate](./2026-12-17-mvc-refactor-epic-common.md#verification-no-behaviour-change-gate):
- Targeted Quire tests: `QT_QPA_PLATFORM=offscreen pytest tests/writer tests/unit/writer tests/test_quire_*.py tests/ui/test_quire_*.py -n auto`
- Corpus & Action suites: `python scripts/run_action_suites.py` (Quire steps) & `python scripts/run_corpus_audit.py` (docx corpus)
- Typing benchmark (`Q5`) & visual parity (`scripts/capture_atboffice_screens.py` + `scripts/imgdiff.py`).

---

## Risks & Hard Spots

| Hard Spot | Detail | Mitigation |
|---|---|---|
| **Caret-relative `doc_actions.py` API** | `1,816` lines of functions assume `canvas` + live caret/selection. | Move `DocPos`/`Selection` to `models/position.py` first (`Q2`), implement explicit-range Control functions, and keep `doc_actions` as thin adapters until `Q9`. |
| **Layout-dependent commands** | Cross-references call `_page_of(canvas, para)` (`doc_actions.py:566`); `portions.py:833` uses `QFontMetricsF`. | Introduce `LayoutService` backed by `modules/writer/layout/` + offscreen `QGuiApplication` (`C6`, `Q2`). |
| **Typing performance & IME** | Routing every keystroke through `CommandBus` could add snapshot or dispatch overhead. | Keep `TextEditRecorder` slice-only diff + `TYPING_MERGE_ID` (`Q5`), gate on a latency benchmark, and bypass JSON-Schema validation on the raw GUI keystroke fast path (while keeping schema for `quire.text.insert` from MCP). |
| **MailMerge Qt print import** | `modules/writer/models/mailmerge.py:598-600` imports `QPrinter` / `QPainter`. | Move print execution into a View/printing service during `Q2` so `models/` is completely Qt-free. |

---

## Cross-Epic Dependencies

- **Blocked by Common:** `Q1` ← `C1`; `Q2` ← `C2, C5`; `Q4` ← `C3, C4`; `Q6` ← `C3`; `Q8` ← `C6`.
- **Independent of Ledger / Lectern** once Common `C1`–`C5` land (can run after Ledger pilot or in parallel with Lectern).
