# ATBOffice — Agent Guide

ATBOffice is an office suite in Python 3.12+ and PySide6 (Qt 6) with the look and
behaviour of Office 2003. It has three editors:

| App | Kind | Window class | Model package |
|-----|------|--------------|---------------|
| Quire | Word processor | `ui/shell/quire_window.py` | `modules/writer` |
| Ledger | Spreadsheet | `ui/shell/ledger_window.py` | `modules/spreadsheet` |
| Lectern | Presentations | `ui/shell/lectern_window.py` | `modules/presentation` |

The Start Center (`ui/shell/start_center.py`) opens them. `core/window_manager.py` owns
every open window.

## Set up, run, test

```bash
python -m pip install -e ".[dev]"

python -m atboffice           # Start Center
atboffice-quire               # or atboffice-ledger, atboffice-lectern

QT_QPA_PLATFORM=offscreen pytest -n auto      # whole suite, in parallel
QT_QPA_PLATFORM=offscreen pytest tests/core/test_i18n.py
```

CI (`.github/workflows/ci.yml`) runs on every pull request and on every push to `main`,
including squash merges, so a break on `main` shows up right after merge. Tag pushes run the
same job on Ubuntu, macOS and Windows. It runs, in order, and each must pass:

```bash
ruff check .
ruff format --check .
mypy src/atboffice/core
pytest -n auto
```

## Layout

```
src/atboffice/
├── core/          app, i18n, settings, action registry, undo, recovery, updater, window manager
├── model/         format adapters, the format registry, the decryption pre-stage (no Qt)
├── control/       document sessions, the command bus and its schemas, headless runtime
├── mcp/           the AI-agent tool surface: stdio server and opt-in localhost server
├── modules/       writer, spreadsheet, presentation, common: models, views, file I/O
├── drawing/       shapes and drawing objects shared by the editors
├── ui/            shell windows, menus, toolbars, dialogs, panes, styles (Luna 2003), icons
├── vfs/ platform/ utils/ deep/
└── resources/     locale catalogs, bundled fonts, spelling dictionaries
tests/             pytest suite; tests/conftest.py holds the shared fixtures
docs/              guides, task plans, design notes
scripts/           build, corpus audit and screenshot tools
```

## File formats

Use the mature libraries, not hand-written parsers:

- OOXML (docx, xlsx, pptx) is read and written with **lxml**, editing the package XML in
  place so parts we do not model survive a round trip.
- Encrypted Office files go through **msoffcrypto-tool**.
- Legacy `.xls` is read with **xlrd**.

Saving must never drop content the user did not touch. Add a round-trip test for any
format change.

## Rules for changes

1. **Get this 10000% right and ultra low risk.** Adding a feature must never
   introduce regressions into existing behaviour. Before editing, read all
   callers, invariants, and neighbouring paths affected by the change. Keep
   diffs tightly scoped and minimal, make changes additive or guarded rather
   than rewriting working paths, and verify both the new behaviour and
   unaffected paths with targeted tests and the full suite before finishing.
2. **Share common functionality across Quire, Ledger, and Lectern.** Whenever a
   capability applies to more than one editor (dialogs, task panes, commands,
   drawing/shapes, printing, formatting helpers, search, clipboard, I/O
   utilities), build or extend a single shared implementation in `modules/common/`,
   `drawing/`, `control/`, `core/`, or `ui/{components,dialogs,panes,printing}/`
   instead of maintaining three parallel copies under `modules/writer`,
   `modules/spreadsheet`, and `modules/presentation`. Check existing editors
   first; if a second editor needs the same feature, extract the shared core and
   keep only thin editor-specific adapters.
3. **Preserve existing document and UI layout.** Feature changes must not break
   established layout geometry or visual alignment:
   - *Document layout*: guard pagination, line/text wrapping, tables,
     headers/footers, floating objects, worksheet cell/row/column/page geometry,
     and slide placeholders, autofit, and z-order across `modules/writer/layout/`,
     `modules/spreadsheet/`, `modules/presentation/`, and `drawing/`. Before
     changing measurement, layout, or painting code, trace downstream geometry
     effects and run the relevant layout and render regression tests (plus
     round-trip checks when OOXML geometry is involved).
   - *UI layout*: keep menus, toolbars, dialogs, task panes, status bars, and
     Luna 2003 spacing free of clipping, overlap, unexpected resizing, or
     shifted controls across window sizes, zoom levels, and locales. Add or run
     UI/layout regression tests for every layout-touching change.
4. **Text is translated.** Every visible string goes through `safe_tr()` with the
   Chinese source text, and every window or dialog implements `retranslate_ui()`.
   The English for a Chinese source string lives in
   `resources/locale/source/zh-CN_to_en.json`; other languages are keyed by that
   English text in `resources/locale/<locale>.json`. Chinese (`zh-CN`) is the default.
5. **Commands go through the action registry.** Register a command with an
   `ActionSpec` and bind it with `action_registry.set_handler()`. Each editor hides
   the commands it has no handler for, so a menu item without a handler does not
   appear. A handler that raises shows the person a warning.
6. **New commands live in the Control layer.** Write the logic as a `CommandSpec`
   under `control/` or `modules/<editor>/commands/`, taking the session and a typed
   parameter dataclass, and bind the UI with `ActionSpec(command="...")` rather than
   `set_handler()`. The UI and an AI agent then run one implementation with one undo
   step; the parameter dataclass is also the schema an agent discovers. A Control
   module must not import `PySide6.QtWidgets`, `atboffice.ui`, or an editor's
   `views`/`dialogs`/`panes` — `tests/architecture/` enforces that. See
   `docs/guide/mvc-architecture.md`.
7. **Edits are undoable.** Document changes go through the document session's undo
   service (`core/undo.py`), one bounded history per document, and each step records
   who made it (`"ui"`, `"agent"`, `"script"`).
8. **Use the theme.** Colours come from `ThemeTokens` and the Luna palette in
   `ui/styles/luna_2003.py`; fonts from `ui_font()`. Do not hard-code colours or
   font families in widgets.
9. **No test-only code paths.** Product code never checks `PYTEST_CURRENT_TEST`.
   Tests stub dialogs and file pickers in `tests/conftest.py` or with `monkeypatch`.
10. **Errors are visible or logged.** Do not swallow an exception silently; log it with
    `logger.exception` or tell the person.
11. **Think about the edge cases first:** existing targets, permissions, full disks,
    cancelled operations, long work that would freeze the UI (use a worker thread).
12. Add tests with every change, and keep the suite green.
