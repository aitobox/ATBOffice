# Epic #776: Excel vs Ledger R1 parity and save fixes (#777–#786)

**Branch:** `agent/epic-776-excel-craft-diff-r1`  ·  **Base:** `main@5bb9c73`

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #777 | Strict save and the ActiveX `vmlDrawing` link | done: the purl `vmlDrawing` relationship type stays Transitional inside Strict packages, as Excel writes it |
| #778 | Formulas and rules missing an argument | done: `=SUM()` and other calls missing a required argument are refused in the editor and the Function Wizard, written value-only if they reach the writer; `between`/`notBetween` rules need both values (dialog and writer) |
| #779 | Contextual ribbon controls | done: drawing size/arrange/styles, Table Style Options, chart Switch Row/Column and type galleries, Show Formulas, calculation, comments navigation and Page Layout Scale to Fit; offline UI re-score 71.33% → 84.10% |
| #780 | DPI scaling and shape labels | done: 宋体/等线 use Excel's max digit width 8 at 11 pt (72 px default columns); shape text keeps Excel's insets, is sized in sheet pixels at any DPI and a one-line label no longer wraps |
| #781 | Opening scroll and fill | done: the selection shade paints over cell fills, the merged active cell stays clear, and a saved selection that starts above `topLeftCell` opens at its first row. Inferred from one Excel 2010 baseline |
| #782 | Password to modify | done: `<fileSharing>` asks for the password on open (OK / Read Only / Cancel), read-only saves only to a new name, `ledger.protect.write_access` for agents, `<fileSharing>` kept on save |
| #783 | 3-D horizontal bar perspective | done: a `bar3DChart` with `barDir="bar"` and right-angle axes off is projected as Excel does (rotY, rotX, perspective); column charts keep #770's oblique view |
| #784 | Scenario fixtures | not done: `scripts/office_diff/scenarios/excel.json` and `tests/test_office_craft_diff_v2.py` are not in this repository |
| #785 | ActiveX fixture to core | not done: depends on `scenarios/excel.json` (see #784) |
| #786 | `feature_gaps.py` and `.cany` project flag | not done: `scripts/office_diff/feature_gaps.py` and `paired_actions.py` are not in this repository |

Live `EXCEL.EXE` reopen, visual pair and `craft-anything-cli` gates cannot run on Linux CI.
