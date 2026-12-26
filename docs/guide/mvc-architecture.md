# MVC Architecture — Model, View, Control and MCP

ATBOffice is migrating to a three-layer architecture with a fourth, optional
agent surface on top. The migration is a *strangler* migration: layers are
defined by **package role and import rules**, not by moving thousands of files.
An existing module keeps its path; what changes is what it is allowed to import
and who is allowed to mutate a document.

```
┌──────────────────────────────────────────────────────────────┐
│ MCP            atboffice/mcp/                                │
│                stdio server, opt-in localhost server, tools   │
└───────────────┬──────────────────────────────────────────────┘
                │ CommandBus.execute(..., origin="agent")
┌───────────────▼──────────────────────┐   ┌───────────────────┐
│ Control        atboffice/control/     │◄──┤ View   ui/**      │
│                session, commands,     │   │        modules/*/ │
│                schema, runtime        │   │        views|     │
│                modules/*/commands/    │   │        dialogs|   │
│                core/undo.py           │──►│        panes     │
└───────────────┬──────────────────────┘   └───────────────────┘
                │ reads and mutates
┌───────────────▼──────────────────────────────────────────────┐
│ Model          atboffice/model/  modules/*/models|io/  vfs/   │
│                document structures, format adapters, crypto   │
└──────────────────────────────────────────────────────────────┘
```

## 1. Layer rules

| Layer | Packages | May import | Must not import |
|---|---|---|---|
| **Model** | `atboffice/model/`, `modules/*/models/`, `modules/*/io/`, `vfs/` | stdlib, `lxml`, `xlrd`, `msoffcrypto`, `QtCore` (legacy models only) | `PySide6.QtWidgets`, `atboffice.ui`, `atboffice.control`, `modules/*/views|dialogs|panes` |
| **Control** | `atboffice/control/`, `modules/*/commands/`, `core/undo.py`, `core/search.py` | Model, `core/i18n.py`, `QtCore` (signals, marshalling, `QUndoCommand`) | `PySide6.QtWidgets`, `atboffice.ui`, `modules/*/views|dialogs|panes` |
| **View** | `ui/**`, `modules/*/views|dialogs|panes/`, `core/action_registry.py` | Control, Model (read-only for rendering), all of `PySide6` | hard-coded format dispatch; untracked mutation of a migrated command's model |
| **MCP** | `atboffice/mcp/` | Control, the Model registry, the `mcp` SDK | `PySide6.QtWidgets` except the single window-attach call in `mcp/windows.py` |

`atboffice/model/` is stricter than the table: it imports **no** `PySide6` at
all, so it works in a plain Python process with no Qt event loop.

These rules are executable. `tests/architecture/layer_rules.py` declares them as
data and `tests/architecture/test_layer_boundaries.py` walks every module with
`ast` and fails on a forbidden import:

```python
LayerRule(
    layer="Control",
    package="atboffice.control",
    forbidden=("PySide6.QtWidgets", "atboffice.ui"),
    exempt_modules=("atboffice.control.runtime",),  # QtGui bootstrap only
    enabled=True,
)
```

Each package has its own `enabled` switch. A package that has not been migrated
yet is listed with `enabled=False` and a comment naming the epic that turns it
on, so the gate never blocks work that is still in flight.

Run the gate on its own with:

```bash
QT_QPA_PLATFORM=offscreen pytest tests/architecture
```

## 2. Model layer

### Format adapters

`atboffice/model/formats.py` replaces the `if/elif` extension chains that used
to live in each shell window and in `WindowManager.detect_app_type`.

A format is an object satisfying the `FormatAdapter` protocol:

| Member | Meaning |
|---|---|
| `id` | stable identifier, e.g. `"atboffice.xlsx"` |
| `kind` | `"writer"`, `"spreadsheet"`, `"presentation"`, or a future kind such as `"pdf"` |
| `extensions` | lowercase suffixes including the dot |
| `priority` | higher wins; content sniffers sit above extension adapters |
| `sniffs_content` | `True` when `can_read` needs the file head |
| `capabilities` | `FormatCapabilities(can_read, can_write, lossless_preserve, supports_encrypted)` |
| `can_read(path, head)` | may inspect the first bytes of the file |
| `read(source, options)` | returns `ReadResult(model, warnings, metadata)` |
| `write(model, target, options)` | serializes back |

`ReadResult.warnings` is the replacement for a `QMessageBox` inside a parser. A
lossy text decode or a dropped feature is reported as data; the View decides
whether that becomes a toast, a status-bar line, or nothing at all in a headless
run.

`FormatRegistry` orders candidates by priority and asks each sniffing adapter
first, reading the file head at most once and only for the extensions that are
genuinely ambiguous (`.xml`, `.xls`, `.xlt`, `.doc`, `.dot` — the XMLSS, WordML
and HTML-disguised files in the corpus). `detect_kind(path)` returns the kind, and
`WindowManager.detect_app_type` is now a lookup of that kind in a three-entry map.

Adapters are registered per module and additionally discovered from the
`importlib.metadata` entry-point group `"atboffice.formats"`, so a third-party
format needs no change to `core/` or `ui/` at all (see §7).

### Decryption pre-stage

`atboffice/model/crypto.py` holds the policy that used to be inside
`BaseOfficeWindow.try_decrypt_if_encrypted`:

```python
source = open_source(path, password_provider)  # may be None
```

- Not encrypted → `DecryptedSource(is_encrypted=False)`, nothing else happens.
- Encrypted `.xls`/`.xlt` → the Excel default password is tried first, exactly as
  before.
- A password is needed and a provider was given → the provider is called; the GUI
  passes a dialog, a script passes a lambda.
- A password is needed and there is no provider → `PasswordRequiredError`.
- The provider returned `None` → `PasswordCancelled`.
- The package is damaged → `EncryptedPackageError`, carrying a `stage` field so
  the caller can tell "the default password was rejected" from "your password was
  rejected".

No `QtWidgets` import appears anywhere in this path, which is what lets the
headless runtime and MCP open encrypted files with an explicit password.

## 3. Control layer

### DocumentSession

A `DocumentSession` (`atboffice/control/session.py`) is one open document:

- `session_id`, `kind`, `model`, `path`, `read_only`
- `revision` — incremented once per committed command
- `dirty`, `history` (the session's `UndoService`), `selection`
- `lock` — one writer at a time
- observers, and `before_command` hooks

It has either **zero** attached windows (headless) or **one** (live co-editing);
`attach_window` refuses a second.

Every committed mutation emits a frozen `ChangeEvent(scope, detail, origin,
revision, session_id)`. The View repaints from it, and an MCP subscriber can
watch it, without either side importing the other.

`before_command` hooks exist for one specific hazard: the user is mid-typing in a
Ledger cell editor or a Lectern text box when an agent command arrives. The hook
flushes that transient widget state into the model *before* the command runs, so
nothing is silently overwritten.

`SessionManager` owns every live session and is the single source of truth for
"is this file already open?" — `WindowManager.find_window_for_path` resolves
through it, so a GUI open and an MCP open of the same path converge on one
session.

### Commands

A command is a `CommandSpec`:

```python
CommandSpec(
    name="ledger.cell.set_values",  # dotted namespace, the namespace is the editor
    label="设置单元格",  # Chinese source text, passed through safe_tr()
    run=_set_values,
    params_model=SetValuesParams,  # a dataclass
    undoable=True,
    kind="spreadsheet",
    scope="cells",
    read_only=False,
)
```

`params_model` is converted to JSON Schema by `atboffice/control/schema.py`, so
an agent can discover a command's arguments without a hand-written schema, and
the same schema validates and coerces incoming parameters. Scalars, `Path`,
`Literal`, `Enum`, sequences, mappings, unions and nested dataclasses are all
supported; an unsupported annotation fails loudly at registration time rather
than at call time.

`CommandBus.execute` is the single entry point for *every* mutation, from the UI
and from an agent alike:

1. Look the command up; unknown → `CommandError("unknown_command")`.
2. Coerce and validate the parameters → `invalid_params` with per-field paths.
3. Take the session's write lock (single writer per session).
4. If a window is attached and the caller is on another thread, marshal the call
   onto the Qt GUI thread with a blocking queued connection, so `WorkbookModel`,
   `QGraphicsScene` and the layout caches are never touched off-thread.
5. Check `expected_revision`; mismatch → `stale_revision` carrying the current
   revision, so the agent can re-read and retry.
6. Run the `before_command` hooks.
7. Run the body inside **one** `UndoService.macro(safe_tr(spec.label))`, tagged
   with the `origin`.
8. Increment the revision, emit the `ChangeEvent`, return
   `CommandResult(ok=True, revision=..., data=...)`.

Anything unexpected is logged with `logger.exception` and returned as
`CommandError("failed")`; the bus never lets an exception escape into an MCP
transport or a Qt signal handler.

`origin` is one of `"ui"`, `"agent"`, `"script"`. It is carried onto the undo
step, which is what makes an agent's edit show up in the window's history and
revert cleanly under `Ctrl+Z`.

### Headless runtime

`atboffice/control/runtime.py` boots a `QGuiApplication` (not a `QApplication`)
with `QT_QPA_PLATFORM=offscreen`. `QGuiApplication` is deliberate: the writer
layout engine and the slide renderer need real `QFontMetrics`, which a bare
`QCoreApplication` cannot provide, while the widget layer brings a Start Center,
recovery prompts and autosave timers that a server process must not start.

```python
from atboffice.control.runtime import open_headless_session, save_session, close_session

session = open_headless_session("report.xlsx")
bus.execute(session.session_id, "ledger.cell.set_values", {...}, origin="script")
save_session(session)
close_session(session)
```

`DocumentLoader` maps a kind to the existing `modules/*/io` reader and writer, so
headless save goes through exactly the same lossless OPC path as the GUI and
unmodelled parts survive the round trip. A password known from the open is reused
so an encrypted file stays encrypted.

## 4. View bridge

`ActionSpec` grew two optional fields:

```python
ActionSpec(
    action_id="ledger.cell.bold",
    text="加粗",
    command="ledger.format.bold",  # ← Control command name
    params=lambda: {"range": current_range()},  # ← callable, evaluated on trigger
)
```

When `command` is set, triggering the `QAction` calls
`CommandBus.execute(window.session_id, spec.command, spec.params(), origin="ui")`.
`ActionRegistry.has_command()` treats a set `command` as handled, so
`hide_unhandled_actions()` keeps migrated items visible.

Legacy `set_handler()` bindings keep working untouched — all 555 of them. The
migration is per-action, not per-window.

## 5. MCP surface

The agent surface is **generic on purpose**. Exposing one MCP tool per command
would put hundreds of schemas into every agent's context window. Instead
`atboffice/mcp/tools.py` exposes fifteen tools:

| Tool | Purpose |
|---|---|
| `list_sessions` | what is open, with revision, path, dirty and window state |
| `create_document` | start an empty document, optionally on screen |
| `open_document` | open a file headlessly (optionally with a password) |
| `show_document` | attach a GUI window to an existing headless session |
| `save_document` | save, or save-as to a new path; replaces another file only with `overwrite=True` |
| `export_document` | write PDF, PNG or another format without changing the open document |
| `read_document_overview` | headings, sheets or slides, and the current selection |
| `close_document` | close; refuses a dirty document without `discard=True` |
| `list_commands` | names, labels and summaries, optionally filtered by `kind` |
| `describe_command` | one command's JSON Schema and description |
| `execute_command` | run it, with optional `expected_revision` |
| `undo` / `redo` | move the session history by `steps` |
| `history` | the session's undo stack with the `origin` of each step |
| `get_runtime_status` | live desktop or headless, version, and what the person allows |

Two read-only resources answer the same JSON: `atboffice://sessions` and
`atboffice://session/{session_id}/overview`.

An agent therefore discovers capability at runtime: `list_commands` →
`describe_command` → `execute_command`. Adding a command to an editor makes it
available to agents with no change to the MCP layer.

### Transports

- **stdio** — `atboffice --mcp`, also installed as `atboffice-mcp`
  (`pip install -e ".[mcp]"`; packaged builds contain it). When the desktop
  application is running with its server on, `mcp/bridge.py` passes the client's
  messages on to it and the agent edits the open windows. Otherwise, or with
  `--headless`, the process works on files itself. The bridge imports no
  `PySide6`, so it starts at once.
- **localhost** — opt-in from the MCP Console or the Options dialog, **off by
  default**, and back with the application once enabled. It binds `127.0.0.1`
  only (any other host is refused outright), mints a fresh bearer token per run,
  compares it with `secrets.compare_digest`, and answers anything else with `401`.
  While it runs, `~/.atboffice/mcp-runtime.json` (readable by its owner alone)
  tells the bridge where it is.

A `ToolHost` (`mcp/host.py`) decides which thread a tool runs on: the GUI thread
in the desktop application, the main thread of a headless process. `mcp/policy.py`
decides what it may do to files. `mcp/telemetry.py` keeps the record of every call
that the status bar and the MCP Console show, with credentials removed before the
record exists. See the [user guide](mcp.md).

The `mcp` SDK is imported lazily inside functions, never at module import, so the
whole package — and its tests — work with the extra uninstalled.

## 6. Writing a new command

1. Put the logic in the **Control** layer: `modules/<editor>/commands/`, or
   `atboffice/control/` if it is editor-agnostic. The body takes the session and
   a typed parameter dataclass and mutates the **Model**. It must not import
   `QtWidgets` or reach into a view.
2. Declare a parameter dataclass. Every field needs a type annotation that
   `control/schema.py` supports; that annotation *is* the agent-facing schema.
3. Register a `CommandSpec` with a dotted `name` whose first segment is the
   editor, and a `label` holding the Chinese source text (`safe_tr()` translates
   it for both the menu and the undo step).
4. Bind the UI with `ActionSpec(command=...)`, not `set_handler()`. New features
   go through the bus so the UI and agents share one implementation.
5. Make the body undoable through the session history — the bus wraps it in a
   single macro, so do not open your own.
6. Add tests: the command through `CommandBus.execute`, its schema, and its undo
   step. Mutating the model directly in a test proves nothing about the path the
   product takes.

## 7. Extending the Model: plugin adapters

A third-party format is a package that publishes an entry point:

```toml
# in the plugin's own pyproject.toml
[project.entry-points."atboffice.formats"]
my_format = "my_package.adapter:MyFormatAdapter"
```

`FormatRegistry.load_plugins()` instantiates it, validates it against the
protocol, and inserts it by priority. A broken plugin is logged and skipped; it
never prevents the suite from starting.
`tests/core/test_format_plugin_entrypoint.py` proves the whole path with a real
entry point and **zero** changes to `core/window_manager.py` or `ui/shell/`.

### Blueprint (a): a LibreOfficeKit conversion adapter

Legacy binary formats (`.doc`, `.odt`, `.ppt`, `.odp`) do not need a new parser.
A LibreOfficeKit adapter converts and then hands off to the existing reader:

```python
class LokWriterAdapter(BaseFormatAdapter):
    id = "lok.writer"
    kind = "writer"
    extensions = (".doc", ".odt", ".rtf")
    priority = 5  # below the built-in sniffers, so a WordML-in-.doc
    # file still routes to the native XML reader
    capabilities = FormatCapabilities(
        can_read=True, can_write=False, lossless_preserve=False, supports_encrypted=False
    )

    def read(self, source, options):
        docx_bytes = lok_convert(source, target="docx")  # out-of-process
        result = get_format_registry().get("atboffice.docx").read(docx_bytes, options)
        return ReadResult(
            model=result.model,
            warnings=[*result.warnings, "通过 LibreOffice 转换打开，格式可能有损失"],
            metadata={**result.metadata, "converted_from": source_suffix(source)},
        )
```

Three things make this work without touching the shell: `priority` keeps the
native sniffers ahead of the converter, `capabilities.lossless_preserve=False`
tells the save path that this file cannot be written back in place, and the
lossy-conversion notice travels as a `ReadResult.warning` instead of a dialog.
Run the conversion out-of-process and treat its exit code as a read error —
`FormatRegistry.read` turns that into the normal unreadable-file path.

### Blueprint (b): a new `"pdf"` document kind

A fourth document kind is three pieces plus one line of wiring:

1. **Model** — `modules/pdf/models/` for the document structure and
   `modules/pdf/io/` for the parse and serialize, with an adapter whose
   `kind="pdf"` and `extensions=(".pdf",)`.
2. **Control** — `modules/pdf/commands/` registering `pdf.*` commands with the
   shared `CommandRegistry`. These become MCP-visible with no MCP change, and a
   `DocumentLoader` registration makes the kind headless-openable.
3. **View** — a window class in `ui/shell/`, plus an entry in
   `WindowManager.APP_TYPE_BY_KIND` mapping `"pdf"` to it. That map is the only
   core edit; `detect_app_type` already routes by whatever `kind` the registry
   reports.

Because the format registry, the command bus, the session, the undo service and
the MCP tool surface are all kind-agnostic, a new kind inherits open, save,
undo/redo, agent discovery, headless execution and live co-editing for free.
