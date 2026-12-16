# Implementation Plan: ATBOffice vs. Microsoft Office 2010 UI, Toolbar Actions & Key Items Diff

## Goal
Build and run an evidence-backed UI, toolbar/Ribbon action, key workspace item, shortcut, and runtime action-health audit comparing ATBOffice (`Quire`, `Ledger`, `Lectern`) against the local Microsoft Office 2010 binaries (`d:\backup\program\office2010\Office14\{WINWORD,EXCEL,POWERPNT}.EXE`), and produce the English Issue-Ready diff report at `docs/clone/MSOFFICE2010_UI_ACTIONS_DIFF.md` plus tracked JSON/CSV matrices and CI-safe unit tests.

## Global Constraints & Environment
- **Do NOT modify `src/atboffice/`**: This task delivers audit specs, scripts, unit tests, evidence, and the diff report only.
- **Dual Python environments on Windows**:
  - `MS_PY = C:\Users\Administrator\Anaconda3\python.exe` — has `win32com`, `win32gui`, `comtypes`, `PIL` (no `PySide6`). Use for live MS Office 2010 COM + screenshot extraction.
  - `ATB_PY = C:\Users\Administrator\Anaconda3\envs\ATBOffice\python.exe` — has `PySide6`, `pytest`, `ruff` (no `win32com`/`PIL`). Use with `$env:QT_QPA_PLATFORM = "offscreen"` and `$env:PYTHONPATH = "d:\work\aitobox\ATBOffice\src"` for ATBOffice introspection, screenshots, `run_action_suites.py`, `pytest`, and `ruff`.
- **PowerShell Pitfall**: Default Windows PowerShell 5.1 has script execution policy disabled (`profile.ps1` errors on startup). Always invoke `.ps1` scripts via:
  `powershell.exe -NoProfile -ExecutionPolicy Bypass -File <script.ps1> ...`
- **Git Tracking**:
  - Tracked: `docs/superpowers/specs/2026-12-16-msoffice2010-ui-actions-diff-design.md`, `docs/superpowers/plans/2026-12-16-msoffice2010-ui-actions-diff.md`, `docs/clone/MSOFFICE2010_UI_ACTIONS_DIFF.md`, `docs/clone/msoffice2010_ui_summary.json`, `docs/clone/msoffice2010_ui_matrix.csv`, `scripts/office_diff/{uia_dump_office.ps1,extract_msoffice_ui.py,extract_atboffice_ui.py,diff_msoffice_ui.py}`, `tests/test_msoffice_ui_diff.py`.
  - Untracked (already covered by `.gitignore`): `screenshots/msoffice2010_ui/{msoffice,atboffice}/`, `docs/clone/evidence/msoffice2010_ui/`.
- **Report Language**: Strictly English (preserve raw Chinese Office 2010 UI strings in parentheses/evidence columns for traceability).
- **CI Compliance**: `ruff check .`, `ruff format --check .`, and `pytest tests/test_msoffice_ui_diff.py` must pass without touching Windows/COM/Office14.

---

## Step 1: Save Approved Spec & Plan Documents
1. Write the approved design spec from this conversation to `docs/superpowers/specs/2026-12-16-msoffice2010-ui-actions-diff-design.md`.
2. Write this implementation plan to `docs/superpowers/plans/2026-12-16-msoffice2010-ui-actions-diff.md`.

---

## Step 2: Implement & Run ATBOffice Introspector + Action Suite Runner
**Create:** `scripts/office_diff/extract_atboffice_ui.py`

### Responsibilities & Functions
- `inspect_handler_ast(handler: Callable[..., Any]) -> dict[str, Any]`
- `extract_ribbon_tree(window: Any, spec: RibbonSpec) -> dict[str, Any]`
- `extract_classic_toolbars(window: Any) -> list[dict[str, Any]]`
- `extract_menubar(window: Any) -> list[dict[str, Any]]`
- `extract_action_registry(window: Any) -> dict[str, Any]`
- `extract_chrome_and_shortcuts(window: Any, app_key: str) -> dict[str, Any]`
- `capture_atboffice_screenshots(window: Any, app_key: str, out_dir: Path) -> list[str]`
- `main() -> int`

---

## Step 3: Implement & Run Live MS Office 2010 UIA + COM Extractor
**Create:**
- `scripts/office_diff/uia_dump_office.ps1`
- `scripts/office_diff/extract_msoffice_ui.py`

---

## Step 4: Implement Diff Engine, Parity Scorer & Unit Tests (TDD)
**Create:**
- `tests/test_msoffice_ui_diff.py`
- `scripts/office_diff/diff_msoffice_ui.py`

---

## Step 5: Visual Inspection & Authoritative Diff Report
**Create:** `docs/clone/MSOFFICE2010_UI_ACTIONS_DIFF.md`

---

## Step 6: Final Verification & Cleanliness Gate
Run `ruff check .`, `ruff format --check .`, `pytest`, and verify zero lingering Office processes and zero changes in `src/atboffice/`.
