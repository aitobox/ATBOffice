# Declarative Scenarios & Multi-Round Ledger

## 1. Scenario Library (`scripts/office_diff/scenarios/<app>.json`)
Each app keeps a growing JSON list of same-document / same-action scenarios:
- `tier: "core"` — fixed regression suite executed every round.
- `tier: "focus:<topic>"` — targeted deep-dive scenarios added per round (e.g., `focus:tables_styles`, `focus:conditional_tables`, `focus:shapes_notes`).

Required fields per scenario:
```json
{
  "id": "xl-focus-02-pivot-refresh",
  "tier": "focus:pivot_tables",
  "topic": "pivot_tables",
  "title": "Preserve PivotTable definition across cell edit and reopen",
  "fixture": "tests/docs/full_corpus/excel/<sample>.xlsx",
  "gui_checks": [
    {"mode": "ribbon", "steps": [{"action": "press", "element": "Insert"}]}
  ],
  "office_ops": [
    {"op": "set_values", "range": "Z1", "values": [["Pivot Check"]]}
  ],
  "atb_ops": [
    {"cmd": "ledger.cell.set_values", "params": {"range": "Z1", "values": [["Pivot Check"]]}}
  ],
  "verify": {
    "compare_saved_archives": true,
    "bidirectional_reopen": true,
    "pixel_compare": true,
    "xml_checks": ["xl/workbook.xml", "xl/pivotTables/"]
  }
}
```

### Supported `office_ops` (Origin Office COM via `BASE_PY`)
- **Word**: `insert_after` (`text`)
- **Excel**: `set_values` (`range`, `values`), `set_formulas` (`range`, `formulas`), `set_comment` (`cell`, `text`), `set_bold` (`range`, `bold`)
- **PowerPoint**: `add_textbox` (`slide`, `text`), `set_notes` (`slide`, `text`), `add_comment` (`slide`, `text`)

### How to Run Focused Rounds
```powershell
$ATB_PY = if ($env:ATB_PY) { $env:ATB_PY } else { "python" }
$RUNNER = ".agents/skills/atb-office-anything-diff/scripts/run_diff.py"
# Run core regression only
& $ATB_PY $RUNNER --app excel paired-actions --tier core
# Run a specific focus topic or single scenario
& $ATB_PY $RUNNER --app excel paired-actions --tier focus:conditional_tables
& $ATB_PY $RUNNER --app excel paired-actions --scenario xl-core-01-cell-formula-comment --skip-ms-live
```

## 2. Expanding Scenarios Between Rounds
1. Check `feature-gaps` output (`screenshots/<app>_craft_diff/feature_gaps_summary.json`).
2. Pick the top 1–2 `P0`/`P1` corpus features with sample files listed in `sample_files`.
3. Append new `focus:<feature_id>` scenarios to `scripts/office_diff/scenarios/<app>.json`.
4. After fixes land, promote recurring bug fixtures to `tier: "core"` so they never regress.

## 3. Multi-Round `.cany` Ledger (`round-ledger`)
Artifacts live under gitignored `screenshots/<app>_craft_diff/rounds/`:
- `round_<R>_evidence.json` — verifiable exported `.cany` evidence bundle (`core-evidence-export`).
- `round_<R>_delta.json` & `round_<R>_delta.md` — structured & Markdown Round N vs. Round N-1 table.

```powershell
# Round 1 baseline
& $ATB_PY scripts/office_diff/office_craft_diff.py --app excel --date 2026-12-22 round-ledger --round R1 --broken-count 1

# Round 2 delta against Round 1
& $ATB_PY scripts/office_diff/office_craft_diff.py --app excel --date 2026-12-29 round-ledger --round R2 `
  --prev-bundle screenshots/excel_craft_diff/rounds/round_R1_evidence.json `
  --prev-summary docs/clone/2026-12-22-excel-clone-summary.json `
  --broken-count 0
```
Paste `round_<R>_delta.md` directly into the **Round Delta** section of `docs/clone/YYYY-MM-DD-<app>-clone.md`.

## 4. Interactive GUI CRUD Scenarios (`scripts/office_diff/scenarios/crud/<app>.json`)
Stored separately under `scenarios/crud/` so `paired_actions.load_scenarios()` (which globs `<app>_*.json`) is unaffected.

Each scenario uses semantic locators (`shape_name`/`text_contains`, `paragraph_text_contains`/`table_index+row+col`, `sheet+cell`) and a sequential `steps` list:
```json
{
  "id": "ppt-crud-01-textbox-edit-mode-and-crud",
  "tier": "core",
  "topic": "textbox_edit_mode",
  "title": "Click-to-edit existing PPTX textbox, update text, format, add/delete box, undo/redo",
  "fixture": "tests/docs/full_corpus/powerpoint/libreoffice__03152a8c7b79__smoketest.pptx",
  "steps": [
    {"step_id": "click-edit-hello", "op": "click_edit_shape", "slide": 0, "locator": {"shape_name": "TextShape 1", "text_contains": "Hello"}},
    {"step_id": "update-hello-text", "op": "update_shape_text", "slide": 0, "locator": {"shape_name": "TextShape 1"}, "mode": "append", "text": " [CRUD]"},
    {"step_id": "undo-step", "op": "undo"}
  ]
}
```

### Supported Interactive CRUD Operations
- **PowerPoint (Lectern)**: `click_edit_shape`, `update_shape_text`, `format_shape_text`, `move_shape`, `add_textbox`, `delete_shape`, `add_slide`, `delete_slide`, `update_notes`, `undo`, `redo`.
- **Word (Quire)**: `click_edit_paragraph`, `click_edit_textbox`, `click_edit_table_cell`, `update_text`, `format_text`, `insert_paragraph`, `delete_text`, `table_insert_row`, `table_delete_row`, `add_comment`, `undo`, `redo`.
- **Excel (Ledger)**: `click_edit_cell`, `update_cell_value`, `update_cell_formula`, `format_cell`, `insert_row`, `delete_row`, `clear_cell`, `add_comment`, `add_sheet`, `delete_sheet`, `undo`, `redo`.

### Hybrid Mode CLI Examples
```powershell
$ATB_PY = if ($env:ATB_PY) { $env:ATB_PY } else { "python" }
$RUNNER = ".agents/skills/atb-office-anything-diff/scripts/run_diff.py"
# Run core declarative CRUD scenarios
& $ATB_PY $RUNNER --app powerpoint interactive-crud --tier core
# Auto-probe an arbitrary fixture and export the generated scenario JSON
& $ATB_PY $RUNNER --app powerpoint interactive-crud `
  --file tests/docs/full_corpus/powerpoint/libreoffice__03152a8c7b79__smoketest.pptx `
  --export-scenario screenshots/powerpoint_craft_diff/probe_smoketest.json --skip-ms-live
# Auto-probe first 5 corpus files (with optional --visible window)
& $ATB_PY $RUNNER --app excel interactive-crud --probe-limit 5 --skip-ms-live
```

## 5. Paired Random Edit-Mode Audit (`edit-mode-audit`)
Standalone seeded random audit comparing MS Office 2010 and ATBOffice **in active edit mode on the exact same element**:
- **Stratified Element Kinds**:
  - PowerPoint: `textbox`, `placeholder`, `autoshape_text`, `table_cell` (`group_child_text` tracked in `unsupported_inventory`, excluded from sample budget)
  - Excel: `plain_cell`, `formatted_cell`, `wrapped_cell`, `merged_cell`, `formula_cell`
  - Word: `floating_textbox`, `table_cell`, `header_footer`, `styled_paragraph` (page 1 default; `--all-pages` for multi-page)
- **CLI Examples**:
```powershell
$ATB_PY = if ($env:ATB_PY) { $env:ATB_PY } else { "python" }
$RUNNER = ".agents/skills/atb-office-anything-diff/scripts/run_diff.py"
# Batch random audit across 15 diverse corpus files (4 elements each, reproducible seed)
& $ATB_PY $RUNNER --app powerpoint edit-mode-audit --sample-files 15 --elements-per-file 4 --seed 2026
# Single-file deep audit (filter to specific kinds or headless 2-panel mode)
& $ATB_PY $RUNNER --app excel edit-mode-audit --file tests/docs/full_corpus/excel/<sample>.xlsx --kinds formatted_cell,wrapped_cell --skip-ms-live
```
