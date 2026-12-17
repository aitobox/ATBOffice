# MVC Refactor — Zero-Regression Baseline

Recorded for Epic #675 (`C0`, issue #676) at `main@87ed3ae`, before any Model/Control
code was added. Every PR under the MVC epics (#675, #687, #695, #705) is measured
against these numbers: the refactor is a strangler migration, so a change in any of
them is a regression to explain, not a new baseline to adopt.

## How to reproduce

```bash
python -m pip install -e ".[dev]"

ruff check .
ruff format --check .
mypy src/atboffice/core
QT_QPA_PLATFORM=offscreen pytest -n auto
```

On Linux the Qt platform plugin needs the usual offscreen runtime libraries
(`libegl1`, `libgl1`, `libxkbcommon0`, `libdbus-1-3`, `libfontconfig1`); without
them `tests/conftest.py` fails to import `PySide6.QtPrintSupport`.

## Baseline at `main@87ed3ae`

| Gate | Command | Baseline |
|---|---|---|
| Lint | `ruff check .` | `All checks passed!` |
| Format | `ruff format --check .` | `1549 files already formatted` |
| Types | `mypy src/atboffice/core` | `Success: no issues found in 17 source files` |
| Tests | `QT_QPA_PLATFORM=offscreen pytest -n auto` | all green (see note below) |

Suite size at the baseline commit: 466 test files under `tests/`, 530 modules under
`src/atboffice/`.

The runtime fidelity gates (`scripts/run_action_suites.py`,
`scripts/run_corpus_audit.py`, `scripts/capture_atboffice_screens.py` +
`scripts/imgdiff.py`) are part of the epic's verification gate. `run_corpus_audit.py`
and the screenshot diff need the downloaded corpora and a captured image baseline
(`scripts/fetch_corpora.py`), which are not committed to the repository; run them
wherever that baseline lives and compare against it rather than regenerating it.

## Architecture gate

`tests/architecture/test_layer_boundaries.py` enforces the import rules in
`tests/architecture/layer_rules.py`. Each rule is **opt-in** via `LayerRule.enabled`,
so a package joins the gate only once its epic has migrated it.

| Layer | Package | Gated | Owner |
|---|---|---|---|
| Model | `atboffice.model` | yes | #675 `C1` |
| Control | `atboffice.control` | yes | #675 `C2`/`C3` |
| MCP | `atboffice.mcp` | yes | #675 `C7` |
| Model (writer) | `atboffice.modules.writer.models` | no | #695 Quire |
| Model (spreadsheet) | `atboffice.modules.spreadsheet.models` | no | #687 Ledger |
| Model (presentation) | `atboffice.modules.presentation.models` | no | #705 Lectern |
| Control (ledger commands) | `atboffice.modules.spreadsheet.commands` | no | #687 `L7` |
| Control (quire commands) | `atboffice.modules.writer.commands` | no | #695 `Q9` |
| Control (lectern commands) | `atboffice.modules.presentation.commands` | no | #705 `P8` |

A rule whose package does not exist yet contributes no files and cannot fail, so the
gate can name a package before the task that creates it lands.

The checker is itself covered: `test_checker_reports_a_forbidden_import` feeds it a
dummy `from PySide6.QtWidgets import QMessageBox` in a Control module and asserts the
violation is reported, so the gate cannot pass merely because the checker stopped
looking.

### Running just the gate

```bash
QT_QPA_PLATFORM=offscreen pytest tests/architecture/test_layer_boundaries.py
```
