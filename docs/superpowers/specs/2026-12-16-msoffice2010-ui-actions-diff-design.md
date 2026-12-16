# Design: ATBOffice vs. Microsoft Office 2010 UI, Toolbar Actions & Key Items Diff

## 1. Intent & Why
Produce an authoritative, evidence-backed diff comparing ATBOffice (**Quire**, **Ledger**, **Lectern**) against the local Microsoft Office 2010 binaries (`d:\backup\program\office2010\Office14\WINWORD.EXE`, `EXCEL.EXE`, `POWERPNT.EXE`), auditing all toolbar/Ribbon actions, contextual tools, key workspace UI items, shortcuts, and runtime action health. This report (`docs/clone/MSOFFICE2010_UI_ACTIONS_DIFF.md`) complements yesterday's document-rendering diff (`docs/clone/MSOFFICE2010_DIFF.md`) and outputs Issue-Ready remediation cards for fixing defects and improving UX parity.

## 2. Scope: Goals, Non-Goals & Anti-Goals
### Goals
- **Live MS Office 2010 Extraction**: Launch each `Office14` binary via COM with a minimal fixture (containing a table, image, shape, and chart so contextual tabs activate), extract every standard & contextual Ribbon tab, group, control, dialog launcher, QAT, File Backstage, high-impact dropdown menus (File, Paste, Borders, Table/Insert, Clear, Conditional Formatting, Slide Layout/Shapes), Status Bar, and app-specific workspace chrome via Windows UI Automation, plus live screenshots.
- **Live ATBOffice Introspection (Both UI Modes)**: Inspect `QuireWindow`, `LedgerWindow`, and `LecternWindow` offscreen across **Ribbon** (`quire_ribbon.py`, `ledger_ribbon.py`, `lectern_ribbon.py` — primary 1:1 structural baseline) and **Classic Office 2003 toolbars + menus + `ActionRegistry`** (`*_toolbars.py`, `action_registry.py`), capturing handlers, aliases, shortcuts, icons, tooltips, AST stub detection, Status Bar, key chrome widgets, and screenshots.
- **Runtime Action Health**: Run `scripts/run_action_suites.py` (`edit_actions_docx.py`, `edit_actions_xlsx.py`, `edit_actions_pptx.py`) to capture real pass/fail, fallback-toast, exception, and round-trip results per action.
- **English Issue-Ready Report**: Publish `docs/clone/MSOFFICE2010_UI_ACTIONS_DIFF.md` following `atb-clone-diff` rigor and `.github-agent.yml` labels, backed by tracked machine-readable JSON/CSV evidence in `docs/clone/` and local screenshots in `screenshots/msoffice2010_ui/`.

### Non-Goals
- No edits to ATBOffice product code (`src/atboffice/`) in this work.
- No re-audit of OOXML document rendering fidelity (already covered by `docs/clone/MSOFFICE2010_DIFF.md`).
- Out-of-scope Office 2010 enterprise features: Developer/VBA IDE, SharePoint/SkyDrive/Server/IRM, External SQL/Access/Web Query wizards, and third-party COM add-ins (`OUT_OF_SCOPE`).

### Anti-Goals
- **Zero hallucinated parity**: Actions backed only by `pass`, `NotImplementedError`, or fallback "not implemented" toasts are classified `STUB_OR_BROKEN`, never `MATCH`.
- **No blind downgrades**: Keep superior modern ATBOffice conveniences (`CommandSearchBox`, Theme Switcher, Start Center, compact File dropdown) as `Keep Modernized`.
- **No orphaned processes**: Clean up only the Office 2010 PIDs spawned by the extractor, with timeouts and modal-dialog guards.

## 3. Constraints
- **Dual Python environments on Windows**:
  - `C:\Users\Administrator\Anaconda3\python.exe` (`win32com`, `win32gui`, `comtypes`, `PIL`) + Windows PowerShell 5.1 `System.Windows.Automation` (`UIAutomationClient`) for live MS Office 2010 capture.
  - `C:\Users\Administrator\Anaconda3\envs\ATBOffice\python.exe` (`PySide6`, `QT_QPA_PLATFORM=offscreen`) for ATBOffice introspection, screenshots, and `run_action_suites.py`.
- **Language**: Report strictly in English, preserving raw Office 2010 locale strings (Chinese/English) in evidence tables for exact traceability.
- **CI cleanliness**: New scripts and tests must pass `ruff check .`, `ruff format --check .`, and `pytest` on Linux/offscreen using self-contained synthetic fixtures (no runtime dependency on Windows/Office14).

## 4. Approaches Considered
- **Option A (Chosen): Live Office 2010 UIA + ATBOffice Introspection + Runtime Action Audit** — Grounded in the actual `Office14` binaries and ATBOffice runtime suites; catches missing controls, Ribbon-vs-Classic gaps, visual chrome issues, and stub/toast handlers.
- **Option B (Rejected): Headless Spec Audit** — CI-only, but cannot inspect the actual `Office14` binaries/locale or capture live visual comparisons.
- **Option C (Rejected): Visual-First Chrome Diff** — Faster visual polish pass, but misses deep toolbar controls, shortcut gaps, and stubbed handlers.

## 5. Architecture, Decisions & Scoring Model
1. **UI Parity Posture**:
   - Keep ATBOffice's compact File dropdown, Command Search, and Theme Switcher as `Keep Modernized`.
   - Flag missing/broken actions, missing high-value Ribbon tabs/contextual tabs (e.g., Word *References*), `CLASSIC_ONLY` commands missing from Ribbon, and key workspace chrome gaps (e.g., Status Bar zoom slider & view buttons) as `Fix`.
2. **Extraction Depth & Viewports**:
   - Extract Office 2010 UIA trees at **`1600×900`** (so Ribbon groups stay unfolded), and capture matched visual chrome comparison screenshots at **`1280×800`** for both Office 2010 and ATBOffice (Ribbon + Classic).
   - Capture all top-level controls across every standard & contextual tab, plus expand high-impact dropdown menus (File, Paste, Borders, Table/Insert, Clear, Conditional Formatting, Slide Layout/Shapes) without exhaustively clicking every visual style gallery.
3. **Priority Rubric & Shippability Gate**:
   - `must` (P0, weight 3): Core authoring, formatting, file/edit, navigation, and key workspace chrome items (Home, core Insert/Layout/Formulas/Data/Slide Show/View, QAT, Status Bar essentials, Formula Bar, Rulers).
   - `should` (P1, weight 2): Intermediate & contextual tools (References/TOC/Footnotes, Review/Comments/Track Changes, Contextual Table/Picture/Drawing/Chart/Header-Footer/Master tools, Conditional Formatting, Sort/Filter/Freeze, Transitions/Animations).
   - `could` (P2, weight 1): Specialized Office 2010 tools (Mailings/Envelopes, Citations/Bibliography, Sparklines, SmartArt authoring, Equation gallery, Record/Broadcast Slide Show, Compare/Combine).
   - `OUT_OF_SCOPE` (excluded): Developer/VBA, SharePoint/Cloud/IRM, external DB/Web Query wizards, third-party add-ins.
   - **Status & credit**: `MATCH` = 1.0, `PARTIAL` = 0.5, `CLASSIC_ONLY` = 0.5, `STUB_OR_BROKEN` = 0.0, `MISSING` = 0.0.
   - **Verdict gate**: `NOT SHIPPABLE` if any `must` item is `MISSING` or `STUB_OR_BROKEN` (or overall score < 80%); any `must` item rated `CLASSIC_ONLY` or `PARTIAL` is explicitly called out as a P0/P1 Ribbon/behavior blocker.
4. **Context Menus & Non-Ribbon Keyboard Shortcuts**:
   - **Shortcuts**: Check both UIA/Ribbon shortcuts and a curated Office 2010 core shortcut baseline (`F2`, `Ctrl+1`, `Alt+=`, `Ctrl+Shift+L`, `F5`, `Shift+F5`, `Ctrl+D`, `Ctrl+H`, `Ctrl+K`, etc.) against ATBOffice `ActionRegistry`, `QShortcut`, and widget `keyPressEvent` handlers; report & score in a dedicated Shortcuts section so it doesn't distort the Ribbon control denominator.
   - **Context Menus**: Audit primary object context menus (Word body/table/image; Excel cell/row-col header/sheet tab; PowerPoint slide/shape/thumbnail) via ATBOffice menu/handler inspection vs. Office 2010, reported under Key Workspace Items.
5. **Deliverables & Git Tracking**:
   - **Tracked in git**:
     - `docs/superpowers/specs/2026-12-16-msoffice2010-ui-actions-diff-design.md` (this design)
     - `docs/clone/MSOFFICE2010_UI_ACTIONS_DIFF.md` (main report)
     - `docs/clone/msoffice2010_ui_summary.json` and `docs/clone/msoffice2010_ui_matrix.csv`
     - `scripts/office_diff/uia_dump_office.ps1`, `scripts/office_diff/extract_msoffice_ui.py`, `scripts/office_diff/extract_atboffice_ui.py`, `scripts/office_diff/diff_msoffice_ui.py`
     - `tests/test_msoffice_ui_diff.py`
   - **Untracked local artifacts** (covered by `.gitignore`):
     - `screenshots/msoffice2010_ui/{msoffice,atboffice}/`
     - `docs/clone/evidence/msoffice2010_ui/`

## 6. Left to the Builder
- UIA focus/activation retry timings and exact COM object-selection sequences to surface each contextual tab cleanly.
- Exact Chinese/English semantic alias dictionary mapping discovered `Office14` control names to ATBOffice `ActionRegistry` IDs.
- Grouping of findings into concrete Issue-Ready remediation Task Cards in Section 6 of the final report.
