# [Epic] MVC Refactor — Lectern (Presentations)

> **Suggested GitHub Labels:** `epic`, `epic:mvc-lectern`, `priority:high`
> **Parent / Foundation Epic:** [Shared Core MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-common.md)
> **Sibling Epics:** [Ledger MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-ledger.md) | [Quire MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-quire.md)

## Overview

Lectern is ATBOffice's presentation editor (`~50.5k` lines in `modules/presentation/` + `~8.7k` lines in `ui/shell/lectern_*.py`), with `lectern_window.py` alone at `4,521` lines (`170` `set_handler()` bindings).

This epic migrates Lectern onto the shared MVC architecture so that:
1. Presentation formats (`.pptx`, `.pptm`, `.ppsx`, `.potx`, plus encrypted OOXML packages and legacy `.ppt/.pps/.pot` rejection/future-LOK hook) are dispatched through `FormatRegistry`, preserving `_DesignFileReader` worker-thread loading (`lectern_window.py:4505-4522`).
2. `LecternSession` owns `Presentation`, selection state, and synchronous whole-deck diff undo (`lectern_history.py`), while attached `SlideCanvas` / `Workspace` views observe `ChangeEvent`s without holding undocumented source-of-truth state in `QGraphicsScene` items.
3. Active in-place editors (`TextEditor.sync_to_model()` at `text_editor.py:2284`, `TableCellEditor.sync_to_model()` at `table_cell_editor.py:67`) flush via `session.before_command`, and every shape gets a guaranteed unique `Shape.id` for deterministic agent addressing.
4. Presentation commands (`modules/presentation/commands/`) and read/render tools (`lectern.list_slides`, `lectern.get_slide`, `lectern.render_slide_png`) run identically from GUI actions and MCP agents with zero functional or visual regression.

---

## Current State

| Layer / Concern | Current Implementation | Coupling / Gap |
|---|---|---|
| **Model** | `modules/presentation/models/` (`Presentation`, `Slide`, `Shape`, `text.py`, `comment.py`, `media_item.py`, `layouts.py`, `designs.py`, `placeholder_resolver.py`) has **zero** `PySide6` imports. `Shape.id: str` (`shape.py:251`). | `pptx_shape_parser.py` assigns fallback IDs like `"sp_1"` (`L559`), `"pic_1"` (`L760`), `"chart_1"` (`L882`), `"diag_1"` (`L1013`), `"tbl_1"` (`L1096`), `"grp_1"` (`L1412`) when `cNvPr/@id` is missing — allowing duplicate `Shape.id` values on a slide. |
| **IO / Formats** | `read_pptx` (`pptx_reader.py:755`), `write_pptx` (`pptx_writer.py:1129`), plus lossless patching (`writer_patch.py`, `writer_shapes.py`, `writer_slide.py`, `writer_text.py`, `writer_templates.py`). | `lectern_window.py` dispatches `.pptx/.pptm/.ppsx/.potx` inline on open (`L4084-4091`) and save (`L4018-4060`), rejecting legacy `.ppt/.pps/.pot` on save (`L4044`). `_DesignFileReader(QThread)` (`L4505-4522`) also imports `read_pptx` directly (`L4515`) to load design templates off the UI thread. |
| **Shell & Commands** | `170` `set_handler()` bindings in `ui/shell/lectern_window.py` (`4,521` lines) + `lectern_commands.py` (`1,580` lines). | Handlers mix model edits, `QGraphicsScene` item manipulation, toast/dialog prompts, and manual workspace refreshes. |
| **Undo** | `ui/shell/lectern_history.py` (`200` lines) snapshots `Presentation` (`snapshot_presentation` `L59`) and diffs at the end of the event-loop turn (`note_edit` `L125`, `flush` `L146`), triggered by registry commands, `set_modified(True)`, or workspace `content_edited`. | Lives under `ui/shell/` taking `window`, and relies on a `QTimer` event-loop turn (`safe_single_shot`) rather than synchronous command-scoped commits needed for headless/MCP commands. |
| **In-Place Editors & Scene** | `SlideCanvas.sync_active_text_editing()` (`slide_canvas.py:208-218`) calls `ed.sync_to_model()` on `TextEditor` (`text_editor.py:2284`) and `TableCellEditor` (`table_cell_editor.py:67`). | While editing text/cells in place, typed content lives inside the Qt editor widget until `sync_to_model()` or `finish_text_editing()` runs. `slide_renderer.py:19` also imports `QGraphicsItem`/`QGraphicsPathItem` from `PySide6.QtWidgets`. |
| **Tests** | `tests/presentation/` (`9` files), `tests/unit/presentation/`, `tests/test_lectern_*.py`, `tests/test_msoffice2010_*lectern*.py`, `tests/gui/test_phase14_lectern_*.py`. | Strong coverage of PPTX round-trips, SmartArt, charts, tables, placeholders, alternateContent, templates, and slide commands. |

---

## Goals, Non-Goals & Anti-Goals

### Goals
- Register `.pptx`, `.pptm`, `.ppsx`, `.potx` as `FormatAdapter` plugins and route both `LecternWindow` and `_DesignFileReader` (`QThread`) through `FormatRegistry`.
- Extract `LecternHistory` (`lectern_history.py`) into `LecternSession` with synchronous `commit_step()` for Control commands and debounced merge support for interactive pane typing (`notes`, `outline`, `nudge`).
- Ensure `Shape.id` uniqueness across each slide (and stable ID generation for newly inserted shapes) so MCP agents can reliably target shapes.
- Flush active `TextEditor` / `TableCellEditor` widgets via `session.before_command` before any command executes, and guarantee `QGraphicsScene` items are strictly projections of the `Presentation` model.
- Extract slide, shape, text, table, chart, SmartArt, animation/transition, notes, and comment commands into `modules/presentation/commands/` and implement `lectern.list_slides`, `lectern.get_slide`, and `lectern.render_slide_png`.

### Non-Goals
- **Office visual fidelity / UI parity:** Covered by UI parity epics (`#659`); this epic enforces zero visual regression via `imgdiff.py`.
- **Implementing `.ppt` / `.odp` / `.pdf` parsers:** Only existing PPTX-family formats are wrapped as adapters here (legacy `.ppt/.pps/.pot` warnings remain; future LOK adapter plugs into `FormatRegistry` per `C10`).
- **Migrating slideshow playback / presenter HUD / zoom / view-mode toggles to Control:** Interactive presentation playback (`modules/presentation/slideshow/`) and pure view modes (Normal / Slide Sorter / Notes / Reading View / Zoom) stay in View, except slide-navigation/read inspection exposed for agents if needed.

### Anti-Goals
- Allowing `QGraphicsItem` scene positions or editor widgets to become a secondary source of truth not reflected in `Presentation` / `Slide` / `Shape`.
- Mutating `QGraphicsScene` from a background MCP thread without marshalling onto the GUI thread (`C3`).

---

## Design

### 1. Format Adapters & Worker-Thread Loading (`P1`)
- Create `modules/presentation/io/adapters.py`:
  - `PptxFormatAdapter` (`.pptx`, `.pptm`, `.ppsx`, `.potx`; encrypted via `open_source` pre-stage; read/write/lossless via `read_pptx`/`write_pptx`).
  - `WriteOptions(format=...)` preserves the target extension format (`pptx`/`pptm`/`ppsx`/`potx` at `lectern_window.py:4059`).
  - `_DesignFileReader(QThread)` (`lectern_window.py:4505`) resolves and calls the adapter from `FormatRegistry` inside `run()` (keeping template loading off the UI thread).

### 2. `LecternSession`, Synchronous History & Shape Identity (`P2`, `P3`)
- **`LecternSession` (`modules/presentation/commands/session.py`):**
  - Owns `model: Presentation`, `selection: PresentationSelection` (current slide index, selected shape IDs, active note/outline focus), and `LecternDiffRecorder` (extracted from `lectern_history.py`).
  - **Synchronous vs. Interactive Undo:** When `CommandBus.execute(...)` runs a Control command, `LecternSession` commits the presentation diff synchronously at the end of the command (one `AppliedCommand` macro per command, tagged with `origin`). Interactive pane typing (`notes`, `outline`, `nudge`) keeps `_MERGEABLE_KINDS` (`lectern_history.py:33`) merging.
  - **Observer Sync:** Emits `ChangeEvent(scope="slides" | "shapes" | "slide_order" | "theme" | "animations" | "notes", detail=...)` so attached `Workspace` / `SlideCanvas` / `SorterView` / `NotesView` / `ThumbnailPane` rebuild or update affected items.
- **Flush & Scene Discipline (`P3`):**
  - Attached `LecternWindow` registers `session.before_command` calling `canvas_view.scene().sync_active_text_editing()` (`slide_canvas.py:208`) before every command (and ending/committing when structural changes affect the edited shape).
  - Audit `pptx_shape_parser.py` and `Shape` creation helpers so duplicate/empty `Shape.id` values are deduplicated deterministically on load and new shapes receive unique IDs.
  - Audit interactive drag/resize/rotate in `SlideCanvas` / `ShapeItem` to verify coordinates always commit into `Shape` models immediately on mouse release (no deferred state held solely on `QGraphicsItem`).

### 3. Command Package (`modules/presentation/commands/`)
- `slides.py` — `lectern.slide.add`, `delete`, `duplicate`, `move`, `set_layout`, `set_background`, `set_hide`, `apply_design`
- `shapes.py` — `lectern.shape.insert`, `move`, `resize`, `rotate`, `delete`, `set_z_order`, `group`, `ungroup`, `set_fill`, `set_line`, `set_geometry`
- `text.py` — `lectern.text.set`, `format_run`, `format_paragraph`, `set_bullets`
- `tables.py` — `lectern.table.insert`, `set_cell`, `add_row`, `add_col`, `delete_row`, `delete_col`, `set_style`
- `visuals.py` — `lectern.chart.insert/update_data`, `lectern.smartart.insert/update_nodes`
- `effects.py` — `lectern.transition.set`, `lectern.animation.add/update/remove`
- `notes_comments.py` — `lectern.notes.set`, `lectern.comment.add/reply/delete`
- `read.py` — `lectern.read.list_slides`, `lectern.read.get_slide` (shapes with IDs, bounds, text, tables, notes, comments), `lectern.read.render_slide_png`

*(Note on `lectern.read.render_slide_png`: `slide_renderer.py:19` currently imports `QGraphicsItem`/`QGraphicsPathItem` from `PySide6.QtWidgets`. `P5` either extracts a pure `QtGui` `QPainter` path or documents/handles `QApplication` initialization for PNG rendering without breaking `modules/presentation/commands/` import rules.)*

---

## Subtasks & Execution Order

- [ ] **P1** `[mvc-lectern] refactor(presentation/io): implement FormatAdapter plugin and wire LecternWindow + DesignFileReader` *(Depends on Common C1)*
  - **Scope:** Create `modules/presentation/io/adapters.py` wrapping `read_pptx`/`write_pptx` (`.pptx`, `.pptm`, `.ppsx`, `.potx` + encrypted packages via `open_source`). Update `lectern_window.py` open (`L4084-4091`), save (`L4018-4060`), and `_DesignFileReader` (`L4505-4522`) to use `FormatRegistry` while keeping worker-thread execution and `.ppt/.pps/.pot` unsupported-format guards.
  - **Files touched:** `src/atboffice/modules/presentation/io/adapters.py`, `src/atboffice/ui/shell/lectern_window.py`, `tests/presentation/test_lectern_format_adapters.py`.
  - **Acceptance:** All existing PPTX open/save, template design loading, and corpus round-trip tests pass unchanged.

- [ ] **P2** `[mvc-lectern] feat(presentation/control): add LecternSession and synchronous presentation diff undo` *(Depends on Common C2, C5)*
  - **Scope:** Move `snapshot_presentation` and diff-recording logic from `ui/shell/lectern_history.py` into `LecternSession` (`modules/presentation/commands/session.py`). Support synchronous step commit for `CommandBus` commands and debounced merge for interactive `notes`/`outline`/`nudge` edits. Wire `LecternWindow` / `Workspace` observers to `ChangeEvent`.
  - **Files touched:** `src/atboffice/modules/presentation/commands/__init__.py`, `src/atboffice/modules/presentation/commands/session.py`, `src/atboffice/ui/shell/lectern_history.py`, `src/atboffice/ui/shell/lectern_window.py`, `tests/presentation/test_lectern_session.py`.
  - **Acceptance:** Headless `LecternSession` records diff-based undo/redo steps synchronously; GUI history retains `_MERGEABLE_KINDS` behaviour and passes existing undo tests.

- [ ] **P3** `[mvc-lectern] fix(presentation): enforce unique Shape IDs, flush inline editors on before_command, and verify scene-model sync` *(Depends on P2)*
  - **Scope:** Deduplicate/guarantee unique `Shape.id` values in `pptx_shape_parser.py` and shape constructors (replacing colliding `"sp_1"`/`"pic_1"` fallbacks). Wire `session.before_command` to `SlideCanvas.sync_active_text_editing()` (`slide_canvas.py:208`). Audit `ShapeItem` / `SlideCanvas` interactions to confirm no persistent state lives exclusively on `QGraphicsItem`s.
  - **Files touched:** `src/atboffice/modules/presentation/io/pptx_shape_parser.py`, `src/atboffice/modules/presentation/models/shape.py`, `src/atboffice/modules/presentation/views/slide_canvas.py`, `src/atboffice/ui/shell/lectern_window.py`, `tests/presentation/test_shape_ids_and_flush.py`.
  - **Acceptance:** Every shape on a parsed or newly modified slide has a unique `Shape.id`; running a command while `TextEditor` or `TableCellEditor` is active preserves in-progress text without loss.

- [ ] **P4** `[mvc-lectern] refactor(presentation/commands): extract Lectern command groups from lectern_window and lectern_commands` *(Depends on Common C3, C4; P2, P3)*
  - **Scope:** Migrate the `170` handlers in `lectern_window.py` and `lectern_commands.py` in groups (`slides`, `shapes`, `text`, `tables`, `visuals`, `effects`, `notes_comments`) into `modules/presentation/commands/` keyed by `(slide_index, shape_id)`. Rebind UI actions via `ActionSpec.command` + `params` reading `Selection`; keep slideshow playback and pure view toggles in View.
  - **Files touched:** `src/atboffice/modules/presentation/commands/{slides,shapes,text,tables,visuals,effects,notes_comments}.py`, `src/atboffice/ui/shell/lectern_{window,commands}.py`, `tests/presentation/test_lectern_commands_*.py`.
  - **Acceptance:** All migrated commands run both headlessly and via UI actions; `run_action_suites.py` Lectern steps pass (`0` fallback toasts); `test_phase14_lectern_slide_commands.py` passes.

- [ ] **P5** `[mvc-lectern] feat(presentation/commands): implement read tools (list_slides, get_slide, render_slide_png)` *(Depends on Common C3; P2, P3)*
  - **Scope:** Implement `lectern.read.list_slides`, `lectern.read.get_slide` (structured shapes, text, tables, notes, comments), and `lectern.read.render_slide_png` (resolving `slide_renderer.py:19` `QtWidgets` coupling by keeping rendering behind a registered renderer hook or pure-`QtGui` offscreen render path).
  - **Files touched:** `src/atboffice/modules/presentation/commands/read.py`, `src/atboffice/modules/presentation/views/slide_renderer.py` (if decoupled from `QtWidgets`), `tests/presentation/test_lectern_read_commands.py`.
  - **Acceptance:** Headless agent test inspects a `.pptx` deck, reads shape IDs/coordinates, and renders a non-empty PNG thumbnail offscreen.

- [ ] **P6** `[mvc-lectern] refactor(presentation/dialogs): decouple Lectern dialogs and task panes to emit command payloads` *(Depends on P4)*
  - **Scope:** Refactor dialogs and panes (`Slide Background`, `Layout`, `Animation`, `Transition`, `Chart Datasheet`, `SmartArt`, `Format Shape` in `modules/presentation/dialogs/` and `panes/`) to send explicit parameters through `CommandBus.execute` rather than mutating `Presentation` directly.
  - **Files touched:** `src/atboffice/modules/presentation/dialogs/*.py`, `src/atboffice/modules/presentation/panes/*.py`, `src/atboffice/ui/shell/lectern_*.py`, `tests/gui/test_phase14_lectern_polish.py`.
  - **Acceptance:** Pane and dialog tests pass; all document edits go through `CommandBus` and record clean undo steps.

- [ ] **P7** `[mvc-lectern] test(presentation): add headless Lectern round-trip and command integration suite` *(Depends on P1, P5, P6)*
  - **Scope:** End-to-end headless test (no `QMainWindow`): open `.pptx` → `lectern.read.list_slides` / `get_slide` → add slide, insert/move/format shape, edit text & table, add notes → undo/redo → save `.pptx` → re-open and assert slide structure, shape IDs, and preserved OPC parts.
  - **Files touched:** `tests/presentation/test_lectern_headless_e2e.py`.
  - **Acceptance:** Passes under `QT_QPA_PLATFORM=offscreen`.

- [ ] **P8** `[mvc-lectern] chore(presentation): enable layer boundary gate and slim LecternWindow` *(Depends on P4, P6, P7)*
  - **Scope:** Enable `tests/architecture/test_layer_boundaries.py` for `modules/presentation/models/`, `modules/presentation/io/`, and `modules/presentation/commands/`; remove dead legacy wrappers from `lectern_window.py` (`4,521` lines) and `lectern_commands.py`.
  - **Files touched:** `tests/architecture/test_layer_boundaries.py`, `src/atboffice/ui/shell/lectern_{window,commands}.py`.
  - **Acceptance:** Boundary test passes; full CI + `imgdiff.py` baseline passes with zero diff.

---

## Verification

In addition to the Common epic's [Verification Gate](./2026-12-17-mvc-refactor-epic-common.md#verification-no-behaviour-change-gate):
- Targeted Lectern tests: `QT_QPA_PLATFORM=offscreen pytest tests/presentation tests/unit/presentation tests/test_lectern_*.py tests/test_msoffice2010_*lectern*.py tests/gui/test_phase14_lectern_*.py -n auto`
- Corpus & Action suites: `python scripts/run_action_suites.py` (Lectern steps) & `python scripts/run_corpus_audit.py` (pptx corpus)
- Visual parity: `python scripts/capture_atboffice_screens.py` + `python scripts/imgdiff.py`.

---

## Risks & Hard Spots

| Hard Spot | Detail | Mitigation |
|---|---|---|
| **Colliding fallback `Shape.id` values** | `pptx_shape_parser.py` falls back to static `"sp_1"` / `"pic_1"` / `"tbl_1"` when source IDs are absent. | Enforce per-slide uniqueness on parse and shape creation in `P3` before extracting shape commands. |
| **In-place editors (`TextEditor`, `TableCellEditor`)** | Edits stay in Qt widgets until `sync_to_model()` (`text_editor.py:2284`, `table_cell_editor.py:67`). | `session.before_command` calls `sync_active_text_editing()` (`slide_canvas.py:208`) before executing any command (`P3`). |
| **`slide_renderer.py` imports `QtWidgets`** | `slide_renderer.py:19` imports `QGraphicsItem` and `QGraphicsPathItem`, blocking pure `QGuiApplication` PNG export. | Decouple `render_slide_png` behind a renderer service or factor out `QPainter`-only rendering in `P5`. |
| **`lectern_window.py` size (`4,521` lines) & worker thread** | Open/save and `_DesignFileReader` are embedded in the window module. | Keep `_DesignFileReader` running off the UI thread via `FormatRegistry` (`P1`) and progressively shrink `lectern_window.py` through `P4`–`P8`. |

---

## Cross-Epic Dependencies

- **Blocked by Common:** `P1` ← `C1`; `P2` ← `C2, C5`; `P4` ← `C3, C4`; `P5` ← `C3`; `P7` ← `C6`.
- **Independent of Ledger / Quire** once Common `C1`–`C5` land (can run sequentially after Quire or in parallel).
