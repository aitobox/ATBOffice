# [Epic] MVC Refactor — Shared Core (Model Contracts, Control Layer, Session & MCP)

> **Suggested GitHub Labels:** `epic`, `epic:mvc-common`, `priority:high`
> **Related Epics:**
> - [Ledger MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-ledger.md) (Pilot editor)
> - [Quire MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-quire.md)
> - [Lectern MVC Refactor Epic](./2026-12-17-mvc-refactor-epic-lectern.md)

## Overview

This epic establishes the shared **Model–View–Control (MVC)** foundation across ATBOffice so that:

1. **Clear three-layer separation:** Model owns document structures and file parsing/serialization; View owns GUI rendering, menus, toolbars, and widgets; Control owns document sessions, command execution, and undo coordination.
2. **Pluggable Model adapters:** File format readers/writers are decoupled behind a registry and adapter protocol so future parsers (e.g., LibreOfficeKit conversion adapters, PDF editing models, additional formats) can plug in without modifying shell windows.
3. **Agent-ready Control layer (MCP):** View events and external AI agents both invoke the same explicit, parameterised Control commands, supporting **both** live co-editing inside an open window (user sees updates in real time and can undo them) **and** headless file manipulation without a GUI.
4. **Zero functional regression:** All work proceeds via an incremental strangler migration; existing features, round-trip fidelity, UI parity, and tests remain intact at every PR.

### Recommended Execution Order Across Epics

1. **Common Foundation (`C0`–`C4`)** — safety-net gates, format registry, `DocumentSession`, `CommandBus`, and `ActionRegistry` bridge.
2. **Ledger Pilot (`L1`–`L7`)** — spreadsheet commands address explicit coordinates (e.g. `Sheet1!A1:B3`), making it the lowest-risk editor to prove the full pipeline end to end.
3. **Common MCP & Co-Editing (`C5`–`C10`)** — session-owned undo, headless boot, MCP server (`atboffice-mcp` + in-app opt-in), live window attach, docs, and plugin proof.
4. **Quire (`Q1`–`Q9`)** and **Lectern (`P1`–`P8`)** — word processor and presentation migrations (can run sequentially or in parallel once `C4`/`C5` land).

---

## Current State

Verified against the repository (`~250k` lines under `src/atboffice/`, `4,137` test functions across `462` test files):

| Area | Current Implementation | Coupling / Gap |
|---|---|---|
| **Models & IO** | `modules/{writer,spreadsheet,presentation}/models/` and `modules/*/io/` use pure Python dataclasses and `lxml` in-place XML patching (`vfs/opc.py`). | Only 3 model files import `PySide6` (`modules/spreadsheet/models/workbook_model.py:12`, `selection_model.py:11`, `modules/writer/models/mailmerge.py:598-600`). However, format dispatch is hardcoded `if/elif` by extension inside each window (`ui/shell/quire_window.py:1837-1886`, `ledger_window.py:911-975`, `lectern_window.py:4084-4091`), and `WindowManager.detect_app_type()` (`core/window_manager.py:115`) hardcodes extension/content sniffing. |
| **Action / Command Bus** | `core/action_registry.py` defines `ActionSpec` (`L24`) and `ActionRegistry` (`L40`), managing `QAction` instances, aliases, and `hide_unhandled_actions()` (`L249`). | `555` `set_handler()` bindings across the shell attach directly to GUI window methods or canvas-bound helpers (`quire_window.py`: 190, `lectern_window.py`: 170, `ledger_window.py`: 144, `quire_commands.py`: 39, etc.). Commands assume a live `QMainWindow` and live caret/selection. |
| **Undo / History** | `core/undo.py` provides `UndoService` (`QUndoStack`, `AppliedCommand`, `record`, `record_states`, `track`, `macro`). | `UndoService` is owned by view/window instances (`quire_window` via `canvas_view`, `ledger_window` via `grid_viewport`, `lectern_window` via `lectern_history.py`). No `origin` tag distinguishes user vs. agent edits. |
| **Open / Save / Encryption** | `ui/shell/base_window.py` handles `try_decrypt_if_encrypted` (`L629`), `check_legacy_or_disguised_file` (`L701`), `open_file` (`L756`), `save_file` (`L1136`). | Decryption (`msoffcrypto-tool`) and legacy warnings are coupled to `QWidget` dialogs (`QMessageBox`, password prompt), blocking headless reuse. |
| **Packaging / MCP** | `pyproject.toml:16-23` lists `PySide6`, `lxml`, `msoffcrypto-tool`, `packaging`, `requests`, `xlrd`; `project.scripts` (`L35-39`) defines `atboffice`, `atboffice-quire`, `atboffice-ledger`, `atboffice-lectern`. | No `mcp` SDK dependency or MCP server entry point exists yet. |

---

## Goals, Non-Goals & Anti-Goals

### Goals
- Define formal `Model`, `Control`, and `View` layer boundaries enforced by automated architecture tests.
- Introduce a pluggable `FormatAdapter` + `FormatRegistry` (with `importlib.metadata` entry points) and decoupled pre-open decryption/warning channels.
- Introduce `DocumentSession`, `SessionManager`, `CommandSpec`, `CommandRegistry`, and `CommandBus` so commands run identically from UI actions or MCP requests.
- Support both **live co-editing** (GUI window attached to the same `DocumentSession` as MCP) and **headless mode** (`QT_QPA_PLATFORM=offscreen`, no window).
- Expose an MCP server (`atboffice-mcp` stdio + opt-in in-app localhost server) with generic session/command tools.

### Non-Goals
- **Office visual fidelity / UI parity:** Reproducing Microsoft Office 2003/2010 visuals (User Goal 3) is tracked in dedicated UI parity epics (e.g., `#659`) and is **out of scope** for this architectural refactor. These epics only guarantee **zero visual regression** via screenshot diffs.
- **Big-bang directory relocation:** Physically moving existing `modules/*/models`, `modules/*/io`, or `modules/*/views` packages is a non-goal (would invalidate imports across `4,137` tests and obscure git history). Layers are defined by package role and import rules.
- **Implementing LibreOfficeKit or PDF editors:** Implementing LOK bindings or a PDF editor (4th document kind with its own model and view) is out of scope; this epic establishes the adapter contracts and proves entry-point loading with a test-only stub adapter plus architecture guidance.
- **OT / CRDT real-time merge:** Concurrent user + agent edits use serialized command queueing with optimistic `expected_revision` checking, not conflict-free replicated data types.
- **Removing `QtCore` from Control/Models:** `WorkbookModel` (`QObject`) and `UndoService` (`QUndoStack`) use `QtCore`/`QtGui` non-widget primitives. Replacing `QtCore` signals or `QUndoStack` with pure-Python equivalents is deferred (optional future work).

### Anti-Goals
- Duplicating edit logic into separate "GUI handlers" and "MCP handlers" (violates single-source Control).
- Exposing hundreds of per-action MCP tool definitions that bloat agent context windows instead of generic `list_commands` / `describe_command` / `execute_command` tools.
- Allowing Control modules to import `PySide6.QtWidgets`, `atboffice.ui`, or `modules/*/views|dialogs|panes`.
- Editing existing tests just to make them pass a refactored behaviour change.

---

## Design

### 1. Layer Definition & Import Rules (No Mass File Moves)

| Layer | Packages | Allowed Dependencies | Forbidden Dependencies |
|---|---|---|---|
| **Model** | `atboffice/model/`, `modules/*/models/`, `modules/*/io/`, `vfs/` | Python stdlib, XML/format libs (`lxml`, `xlrd`, `msoffcrypto-tool`), `QtCore` (legacy `WorkbookModel` / `SelectionModel` only; no new `PySide6` imports in models/IO) | `PySide6.QtWidgets`, `atboffice.ui`, `atboffice.control`, `modules/*/views\|dialogs\|panes` |
| **Control** | `atboffice/control/`, `modules/*/commands/`, `core/undo.py`, `core/search.py` | **Model** layer, `core/i18n.py`, `QtCore` (signals/marshalling; `QUndoCommand` in `core/undo.py`) | `PySide6.QtWidgets`, `atboffice.ui`, `modules/*/views\|dialogs\|panes` |
| **View** | `ui/**`, `modules/*/views/`, `modules/*/dialogs/`, `modules/*/panes/`, `core/action_registry.py` | **Control** layer, **Model** (read-only rendering & layout), `PySide6` | Direct un-tracked mutation of document models for migrated commands; hardcoded format dispatch |
| **MCP** | `atboffice/mcp/` | **Control** layer, **Model** registry, `mcp` SDK | `PySide6.QtWidgets`, `modules/*/views\|dialogs\|panes` (except `SessionManager` window-attach call) |

*(Note: `modules/writer/models/mailmerge.py:598-600` currently imports `QtGui`/`QtPrintSupport` for mail-merge printing; moving print execution out of `mailmerge.py` or exempting print helpers until Quire migration is tracked in the Quire epic.)*

### 2. Model Layer: `atboffice/model/formats.py`

- **`FormatAdapter` Protocol:**
  - `id: str` (e.g., `"atboffice.docx"`, `"atboffice.xlsx"`, `"atboffice.xls"`, `"atboffice.pptx"`)
  - `kind: Literal["writer", "spreadsheet", "presentation"] | str` (extensible to `"pdf"` later)
  - `extensions: tuple[str, ...]` and `priority: int`
  - `capabilities: FormatCapabilities` (`can_read`, `can_write`, `lossless_preserve`, `supports_encrypted`)
  - `can_read(path: Path | None, head: bytes) -> bool` (handles XML-disguised `.doc`/`.xls` or RTF-in-`.doc` sniffing cleanly)
  - `read(source: Path | bytes, options: ReadOptions) -> ReadResult` — returns `ReadResult(model=..., warnings=[...], metadata=...)` instead of showing `QMessageBox` directly (e.g., lossy TXT decoding warnings become `ReadResult.warnings`).
  - `write(model: Any, target: Path | IO[bytes], options: WriteOptions) -> None`
- **`FormatRegistry`:**
  - Registers built-in adapters per module and discovers external plugins via `importlib.metadata.entry_points(group="atboffice.formats")`.
  - Orders candidates by `priority` (allowing a future LibreOfficeKit adapter to register `.doc`, `.odt`, `.ppt`, `.odp` at lower or configurable priority).
  - `WindowManager.detect_app_type()` (`core/window_manager.py:115`) delegates to `FormatRegistry.detect_kind(path, head_bytes)`.
- **Shared Decryption Pre-Stage (`atboffice/model/crypto.py`):**
  - `open_source(path: Path, password_provider: Callable[[str], str | None] | None) -> DecryptedSource` wraps `msoffcrypto-tool` and encrypted XLS handling without importing `QtWidgets`. GUI windows pass a dialog-based `password_provider`; headless/MCP passes explicit password from `ReadOptions` or raises a typed `PasswordRequiredError`.

### 3. Control Layer: `DocumentSession`, `SessionManager`, & `CommandBus`

- **`DocumentSession` (`atboffice/control/session.py`):**
  - Holds `session_id: str`, `kind: str`, `model: Any`, `path: Path | None`, `revision: int` (monotonically incremented on every committed mutation), `history: UndoService`, `selection: Any` (plain dataclass per editor), `dirty: bool`, and `observers: list[Callable[[ChangeEvent], None]]`.
  - `ChangeEvent(scope: str, detail: dict[str, Any], origin: str, revision: int)` notifies attached Views (triggering relayout/repaint) and any MCP subscribers without `QtWidgets` dependencies.
  - `before_command` hooks allow an attached View to flush transient in-place editor state (e.g., Ledger cell editor, Lectern text/table cell editor) into the model before an agent command executes.
- **`SessionManager` (`atboffice/control/session.py`):**
  - Owns all active `DocumentSession` objects (both headless and windowed).
  - Replaces path-duplication checks in `WindowManager.find_window_for_path()` (`core/window_manager.py:264`): opening a file in GUI or MCP checks `SessionManager` first. A session has `0` windows (headless) or `1` attached window (live co-editing).
- **`CommandSpec`, `CommandRegistry`, & `CommandBus` (`atboffice/control/commands.py`):**
  - `CommandSpec(name, label, params_model, run, undoable=True, kind=...)` where `name` uses dotted namespaces (`"ledger.cell.set_values"`, `"quire.format.bold"`, `"lectern.slide.add"`), `label` is the Chinese source text for `safe_tr()`, and `params_model` is a dataclass/typed schema converted to JSON Schema for MCP discovery.
  - `CommandBus.execute(session_id, name, params, *, origin="ui"|"agent"|"script", expected_revision: int | None = None) -> CommandResult`:
    1. Serializes execution per session; when a GUI window is attached, marshals execution onto the Qt GUI thread (`QMetaObject.invokeMethod` / queued callable) so `QGraphicsScene`, `WorkbookModel`, and layout caches are never mutated off-thread.
    2. Checks `expected_revision`; if mismatched, rejects with `CommandError(code="stale_revision", current_revision=..., detail=...)`.
    3. Invokes `session.before_command` hooks (flush active inline editors).
    4. Runs inside a single `UndoService.macro(safe_tr(spec.label))` when `undoable=True`, tagging the step with `origin` (so UI history/status can show agent actions and user `Ctrl+Z` cleanly reverts them).
    5. Increments `session.revision`, emits `ChangeEvent`, and returns `CommandResult(ok=True, revision=..., data=...)` or typed `CommandError` (`unknown_command`, `invalid_params`, `stale_revision`, `protected`, `failed`). All unexpected exceptions are logged via `logger.exception` and surfaced cleanly.

### 4. View Bridge (`core/action_registry.py`)

- Extend `ActionSpec` (`core/action_registry.py:24`) with two optional fields:
  - `command: str | None = None`
  - `params: Callable[[], dict[str, Any]] | None = None`
- When `ActionSpec.command` is set, triggering the `QAction` invokes `CommandBus.execute(window.session_id, spec.command, spec.params() if spec.params else {}, origin="ui")` instead of a legacy `handler`.
- `ActionRegistry.has_command()` (`L230`) treats `spec.command is not None` as handled so `hide_unhandled_actions()` (`L249`) keeps migrated commands visible.
- Existing `set_handler()` bindings continue working unchanged during migration; windows migrate handler-by-handler.

### 5. Headless Boot & MCP Server (`atboffice/mcp/`)

- **Headless Runtime:** Boots `QGuiApplication` with `QT_QPA_PLATFORM=offscreen` (preserving `QtGui` font metrics needed by writer layout and slide rendering) without creating `StartCenter`, recovery drafts, or autosave timers unless configured.
- **MCP Packaging:** Add an optional `[project.optional-dependencies] mcp = ["mcp>=1.0"]` extra in `pyproject.toml` and entry point `atboffice-mcp = "atboffice.mcp.server:main"` (stdio transport for headless CLI agents).
- **In-App MCP Server:** Opt-in toggle in Options dialog, bound strictly to `127.0.0.1` with a generated per-session bearer token; displays a subtle status-bar indicator whenever an external agent is connected/editing.
- **Generic Tool Surface (avoids tool-schema explosion):**
  - `list_sessions`, `open_document`, `show_document` (attaches a GUI window to an existing headless session), `save_document`, `close_document`
  - `list_commands(kind)`, `describe_command(name)` (returns JSON Schema + description), `execute_command(session_id, name, params, expected_revision)`
  - `undo(session_id, steps=1)`, `redo(session_id, steps=1)`
  - Plus per-editor read/inspection tools (`ledger.read.*`, `quire.read.*`, `lectern.*`) defined in the three editor epics.

---

## Subtasks & Execution Order

- [ ] **C0** `[mvc-common] test(arch): establish zero-regression baseline and layer boundary test skeleton` *(No dependencies)*
  - **Scope:** Record baseline metrics (CI checks, `scripts/run_action_suites.py`, `scripts/run_corpus_audit.py`, `scripts/capture_atboffice_screens.py` + `scripts/imgdiff.py`) and add `tests/architecture/test_layer_boundaries.py` with per-package opt-in switches (initially enabled for `atboffice.model` and `atboffice.control` once created).
  - **Files touched:** `tests/architecture/test_layer_boundaries.py`, `docs/testing/` (baseline note if needed).
  - **Acceptance:** `ruff check .`, `ruff format --check .`, `mypy src/atboffice/core`, `pytest -n auto` pass; boundary test passes and fails intentionally when a dummy forbidden import is tested.

- [ ] **C1** `[mvc-common] feat(model): add FormatAdapter protocol, FormatRegistry, entry-point discovery, and shared decryption pre-stage` *(Depends on C0)*
  - **Scope:** Create `atboffice/model/formats.py` (`FormatAdapter`, `FormatCapabilities`, `ReadOptions`, `ReadResult`, `WriteOptions`, `FormatRegistry` with `importlib.metadata` group `"atboffice.formats"`) and `atboffice/model/crypto.py` (`open_source` extracted from `BaseOfficeWindow.try_decrypt_if_encrypted` at `ui/shell/base_window.py:629`). Update `WindowManager.detect_app_type` (`core/window_manager.py:115`) to query `FormatRegistry` while keeping identical return values for all existing extensions/headers.
  - **Files touched:** `src/atboffice/model/__init__.py`, `src/atboffice/model/formats.py`, `src/atboffice/model/crypto.py`, `src/atboffice/core/window_manager.py`, `src/atboffice/ui/shell/base_window.py`, `tests/core/test_format_registry.py`.
  - **Acceptance:** Unit tests cover priority ordering, header sniffing, `ReadResult.warnings`, encrypted package pre-stage (correct password, wrong password, cancelled prompt), and `detect_app_type` parity across all corpus extensions.

- [ ] **C2** `[mvc-common] feat(control): implement DocumentSession, SessionManager, and ChangeEvent` *(Depends on C1)*
  - **Scope:** Create `atboffice/control/session.py` with `DocumentSession` (revision counter, observer callbacks, `before_command` hooks, headless or window-attached lifecycle) and `SessionManager`. Integrate `WindowManager.find_window_for_path` (`core/window_manager.py:264`) and `BaseOfficeWindow` open/close lifecycle with `SessionManager` while preserving single-window-per-file activation behaviour.
  - **Files touched:** `src/atboffice/control/__init__.py`, `src/atboffice/control/session.py`, `src/atboffice/core/window_manager.py`, `src/atboffice/ui/shell/base_window.py`, `tests/core/test_document_session.py`.
  - **Acceptance:** Sessions can be created headless or attached to windows; duplicate opens resolve to the active session/window; observers receive `ChangeEvent`s; zero QtWidgets imports in `atboffice/control/`.

- [ ] **C3** `[mvc-common] feat(control): implement CommandSpec, CommandRegistry, CommandBus, typed errors, and JSON Schema generation` *(Depends on C2)*
  - **Scope:** Create `src/atboffice/control/commands.py` (`CommandSpec`, `CommandRegistry`, `CommandBus`, `CommandResult`, `CommandError`, dataclass-to-JSON-Schema helper). Enforce single-writer serialization, `expected_revision` optimistic concurrency check, `before_command` flush hooks, and GUI-thread marshalling when a window is attached.
  - **Files touched:** `src/atboffice/control/commands.py`, `src/atboffice/control/schema.py`, `tests/core/test_command_bus.py`.
  - **Acceptance:** Tests verify schema generation, valid execution incrementing `revision`, `stale_revision` rejection, `unknown_command`/`invalid_params`/`failed` error codes, `logger.exception` logging on unexpected failures, and off-thread marshalling onto the GUI thread.

- [ ] **C4** `[mvc-common] feat(core): bridge ActionRegistry ActionSpec to CommandBus` *(Depends on C3)*
  - **Scope:** Add `command: str | None = None` and `params: Callable[[], dict[str, Any]] | None = None` to `ActionSpec` (`core/action_registry.py:24`), update `has_command()` (`L230`) and trigger dispatch in `ActionRegistry`, keeping 100% backward compatibility with `set_handler()`.
  - **Files touched:** `src/atboffice/core/action_registry.py`, `src/atboffice/ui/shell/base_window.py`, `tests/core/test_action_registry.py`.
  - **Acceptance:** Command-bound `ActionSpec` invokes `CommandBus.execute(..., origin="ui")`, remains visible after `hide_unhandled_actions()`, and all existing `set_handler()` tests pass unmodified.

- [ ] **C5** `[mvc-common] feat(core/undo): move UndoService ownership to DocumentSession with origin tagging` *(Depends on C2, C3)*
  - **Scope:** Have `DocumentSession` own `UndoService` (`core/undo.py`) and attach `origin` metadata (`"ui" | "agent" | "script"`) to `AppliedCommand` / macro steps. `BaseOfficeWindow` binds its undo/redo actions to `session.history`. Support `undo(steps)` / `redo(steps)` through `CommandBus` or session API.
  - **Files touched:** `src/atboffice/core/undo.py`, `src/atboffice/control/session.py`, `src/atboffice/control/commands.py`, `src/atboffice/ui/shell/base_window.py`, `tests/core/test_undo_origin.py`.
  - **Acceptance:** Agent commands create undoable steps tagged `"agent"` that a user can undo with `Ctrl+Z` (and vice versa); existing undo/redo tests across all editors remain green.

- [ ] **C6** `[mvc-common] feat(runtime): add headless QGuiApplication bootstrap for offscreen Control/Model execution` *(Depends on C1, C3)*
  - **Scope:** Add `atboffice/control/runtime.py` to initialize an offscreen `QGuiApplication` (`QT_QPA_PLATFORM=offscreen`) cleanly without launching `StartCenter`, recovery prompts, or autosave timers, exposing `open_headless_session` / `save_session` / `close_session`.
  - **Files touched:** `src/atboffice/control/runtime.py`, `src/atboffice/core/app.py`, `tests/core/test_headless_runtime.py`.
  - **Acceptance:** A standalone Python process with no display opens a workbook/document, executes commands, saves to disk, and exits cleanly without creating recovery drafts.

- [ ] **C7** `[mvc-common] feat(mcp): implement atboffice-mcp stdio server and opt-in localhost in-app MCP server` *(Depends on C3, C5, C6, and Ledger L4)*
  - **Scope:** Add optional `[project.optional-dependencies] mcp` in `pyproject.toml`, `atboffice/mcp/server.py` (generic tools: `list_sessions`, `open_document`, `save_document`, `close_document`, `list_commands`, `describe_command`, `execute_command`, `undo`, `redo`, plus forwarding registered per-editor read tools), CLI script `atboffice-mcp`, and opt-in localhost (`127.0.0.1` + token) server toggle in Options dialog with status-bar agent indicator.
  - **Files touched:** `pyproject.toml`, `src/atboffice/mcp/__init__.py`, `src/atboffice/mcp/server.py`, `src/atboffice/ui/dialogs/options_dialog.py` (or options panel), `src/atboffice/ui/shell/base_window.py`, `tests/mcp/test_mcp_server.py`.
  - **Acceptance:** End-to-end MCP client test (over stdio and localhost) opens an `.xlsx` file, discovers `ledger.*` commands, executes edits, reads back ranges via `ledger.read.range`, undoes, and saves without error. Disabled by default in GUI until opted in.

- [ ] **C8** `[mvc-common] feat(mcp/ui): support show_document and live user + agent co-editing in an open window` *(Depends on C2, C5, C7)*
  - **Scope:** Implement `show_document(session_id)` to attach a GUI window (`WindowManager`) to an existing headless session, and allow MCP to connect to an already-open GUI window's session. Ensure agent edits marshal to the GUI thread, flush active editors via `before_command`, update the window via `ChangeEvent`, and appear in the window's undo stack and status indicator.
  - **Files touched:** `src/atboffice/mcp/server.py`, `src/atboffice/core/window_manager.py`, `src/atboffice/ui/shell/base_window.py`, `tests/mcp/test_live_coediting.py`.
  - **Acceptance:** GUI test opens a Ledger window, runs an MCP `execute_command` concurrently, verifies `GridViewport` updates immediately, verifies `stale_revision` returns current state when revision mismatches, and verifies `Ctrl+Z` reverts the agent's edit.

- [ ] **C9** `[mvc-common] docs(arch): document MVC layers, Control command authoring, and update AGENTS.md` *(Depends on C4, C7)*
  - **Scope:** Write `docs/guide/mvc-architecture.md` (and `zh-CN` if bilingual docs tests require it — verify `tests/test_bilingual_docs.py`) and add an `AGENTS.md` rule stating that new features/commands must be implemented in the Control layer and bound via `ActionSpec.command`.
  - **Files touched:** `docs/guide/mvc-architecture.md`, `AGENTS.md`.
  - **Acceptance:** `tests/test_bilingual_docs.py` and `pytest tests/docs/` pass.

- [ ] **C10** `[mvc-common] test(model): prove FormatAdapter plugin extensibility with entry-point stub and LOK/PDF integration guide` *(Depends on C1, C9)*
  - **Scope:** Add a test-only dummy `FormatAdapter` package/fixture loaded via `importlib.metadata` entry point `"atboffice.formats"` proving third-party format discovery, sniffing, read, and write without editing core/shell code. Document concrete integration blueprints in `docs/guide/mvc-architecture.md` for (a) a LibreOfficeKit conversion adapter (`.doc`/`.odt`/`.ppt`/`.odp` → OOXML bytes → existing reader) and (b) a future `"pdf"` document kind (new model + view + `FormatAdapter`).
  - **Files touched:** `tests/core/test_format_plugin_entrypoint.py`, `docs/guide/mvc-architecture.md`.
  - **Acceptance:** Plugin test passes with zero changes to `core/window_manager.py` or `ui/shell/`.

---

## Verification ("No Behaviour Change" Gate)

Every PR under this epic (and the three editor epics) must pass **all** of the following before merge:

1. **CI Core Checks:**
   - `ruff check .`
   - `ruff format --check .`
   - `mypy src/atboffice/core` (and expand `mypy` coverage to `src/atboffice/model` & `src/atboffice/control` in `C1`–`C3`)
   - `QT_QPA_PLATFORM=offscreen pytest -n auto` (all `4,137+` tests green; no existing test assertions relaxed or rewritten except explicitly listed mechanical import updates)
2. **Runtime Action Suites & Corpus Fidelity:**
   - `python scripts/run_action_suites.py` (`23/23` edit steps & `11/11` round-trips pass, `0` fallback toasts, `0` exceptions)
   - `python scripts/run_corpus_audit.py` (no regression against OOXML round-trip baseline)
3. **Zero Visual Regression Gate:**
   - `python scripts/capture_atboffice_screens.py` + `python scripts/imgdiff.py` shows zero pixel/ROI regression against pre-refactor baseline.
4. **Architecture Boundary Gate:**
   - `QT_QPA_PLATFORM=offscreen pytest tests/architecture/test_layer_boundaries.py` passes for all migrated packages.

---

## Risks & Hard Spots

| Risk | Impact | Mitigation |
|---|---|---|
| **GUI-thread safety during MCP edits** | Mutating `QObject` models (`WorkbookModel`) or `QGraphicsScene` from an asyncio/MCP worker thread causes crashes. | `CommandBus` enforces single-writer queueing and marshals execution onto the Qt GUI thread whenever a window is attached (`C3`, `C8`). |
| **In-place editor state desync** | User is mid-typing inside a Ledger cell or Lectern shape while an agent sends a command, overwriting or losing text. | `session.before_command` flushes active inline editors (`sync_to_model` / `commit`) before any command runs (`C3`, `L2`, `P3`). |
| **Font metrics in headless mode** | Writer layout (`modules/writer/layout/`) and Lectern rendering (`slide_renderer.py`) require `QFontMetrics` / `QPainter`. | `C6` initializes `QGuiApplication` with `QT_QPA_PLATFORM=offscreen` (not `QApplication` widgets) so font metrics work in headless servers/CI. |
| **Untranslated command labels** | Undo stack entries or menu items built from `CommandSpec.label` bypass `safe_tr()`. | `CommandSpec.label` stores Chinese source text; `CommandBus` and `ActionRegistry` pass it through `safe_tr()` (`AGENTS.md` Rule 1). |
| **Localhost MCP security** | An unauthenticated local HTTP/WS endpoint could let untrusted local processes edit open files. | In-app MCP server is opt-in (off by default), binds only `127.0.0.1`, requires a per-run bearer token, and shows a live status-bar indicator (`C7`). |

---

## Cross-Epic Dependencies

- **Common `C0`–`C4`** are prerequisites for command extraction in **Ledger (`L2`–`L3`)**, **Quire (`Q2`–`Q4`)**, and **Lectern (`P2`–`P4`)**.
- **Common `C1`** (FormatAdapter/Registry) is a prerequisite for **Ledger `L1`**, **Quire `Q1`**, and **Lectern `P1`**.
- **Ledger `L4`** (first editor read tools + headless recalc) is a prerequisite for **Common `C7`** (so the MCP server ships with a working end-to-end spreadsheet pilot).
- **Common `C5`** (session-owned undo) is a prerequisite for **Quire `Q5`** and **Lectern `P2`** full undo integration.
