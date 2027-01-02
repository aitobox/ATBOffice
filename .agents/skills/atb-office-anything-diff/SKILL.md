---
name: atb-office-anything-diff
description: Use when comparing ATBOffice editors (Quire, Ledger, Lectern) against Microsoft Office 2010 (WINWORD.EXE, EXCEL.EXE, POWERPNT.EXE) using craft-anything-cli, auditing toolbar/UI parity, sweeping document corpora, verifying live Office edit-reopen compatibility, or generating parity diff reports and remediation TODOs.
---

# ATB Office-Anything Diff

## Overview
Multi-round, evidence-backed parity engine comparing **Word** (`Quire`), **Excel** (`Ledger`), and **PowerPoint** (`Lectern`) against Office 2010 via `scripts/office_diff/office_craft_diff.py`.

**Core principle:** Zero hallucinated parity. Every finding requires live UI/reopen proof or an `ev_*` ID from `craft-anything-cli`; never edit `src/atboffice/` during an audit.

## Five Pillars (Per-Round Loop)
1. **GUI features**: Live UIA walkthroughs, AST stub check, `edit_actions_*.py`.
2. **Stored data**: Paired Office vs. ATB edits, `core-archives-compare` (`clean_room=False`), `lxml` invariants, bidirectional reopen.
3. **Parse & visual**: Corpus sweep + `web-pixels-compare --common-area` (SSIM, layout) + manual PNG review.
4. **Missing features**: `ui_matrix.csv` gaps weighted by real OOXML corpus prevalence.
5. **Interactive GUI CRUD & edit-mode fidelity**: Isolated copy-before-edit Qt GUI (`QTest`) step-by-step CRUD + edit-mode jump checks paired against persistent Office 2010 COM sessions (`interactive-crud`).

## Asset & Isolation Rules
- **CDN links for `tests/docs/`**: Whenever citing a sample document under `tests/docs/` in reports or TODOs, always convert it to its HTTPS CDN URL via `scripts/office_diff/asset_links.py` (`https://storage.aitobox.com/@s/atbcenter/ATBOffice/docs/<url-encoded-rel-path>`). Never upload original `tests/docs/` files to GitHub.
- **`_agent-assets` fallback for generated artifacts**: Only when a GitHub issue needs modified repro files or step/edit-mode diff screenshots (which are not on the CDN), upload them via `/atb-github-issue-creator`'s `upload-attachments` to the `_agent-assets` branch.
- **Copy-before-edit**: Always copy source fixtures to `screenshots/<app>_craft_diff/interactive_crud/<id>/work/` before editing; never modify or open `tests/docs/` files in write mode.

## Round Execution Contract (`$ATB_PY`)

```powershell
$ATB_PY = if ($env:ATB_PY) { $env:ATB_PY } else { "python" }
$RUNNER = ".agents/skills/atb-office-anything-diff/scripts/run_diff.py"
$APP    = "excel"        # word | excel | powerpoint
$DATE   = "2026-12-22"   # --date YYYY-MM-DD (defaults to today)
$ROUND  = "R1"

& $ATB_PY $RUNNER --app $APP --date $DATE ui-audit
& $ATB_PY $RUNNER --app $APP --date $DATE paired-actions --tier core
& $ATB_PY $RUNNER --app $APP --date $DATE interactive-crud --tier core
& $ATB_PY $RUNNER --app $APP --date $DATE corpus-sweep --workers 4 --archive-compare all
& $ATB_PY $RUNNER --app $APP --date $DATE tier2-visual-edit --target-total 55 --workers 4
& $ATB_PY $RUNNER --app $APP --date $DATE feature-gaps
& $ATB_PY $RUNNER --app $APP --date $DATE report --broken-count <N>
& $ATB_PY $RUNNER --app $APP --date $DATE round-ledger --round $ROUND --broken-count <N>

# Standalone paired random edit-mode audit (does NOT alter the 6 Shippability Gates)
& $ATB_PY $RUNNER --app $APP --date $DATE edit-mode-audit --sample-files 15 --elements-per-file 4 --seed 2026
& $ATB_PY $RUNNER --app $APP --date $DATE edit-mode-audit --file tests/docs/... --elements-per-file 4 --seed 2026
```

## Edit-Mode Visual Inspection & Problem Summary Loop
1. Run `edit-mode-audit` (Office 2010 runs first on an isolated copy to supply canvas size & anchors; ATBOffice runs second using **real `QTest` clicks with zero programmatic fallback**). Both sides verify active editor identity (`UNMATCHED` if Office fails to match; `CLICK_FAILED` if ATB click cannot enter edit mode).
2. Open the top `--top-review` suspicious **4-panel contact sheets** (`Office Idle | Office Edit` / `ATB Idle | ATB Edit`, or 2-panel sheets in `--skip-ms-live`) using `read_file`.
3. Tag every confirmed defect with the standard taxonomy in [references/report-templates.md](references/report-templates.md) (`FONT_SIZE_JUMP`, `ALIGNMENT_SHIFT`, `WRAP_REFLOW`, `ROTATION_OR_VERT_BROKEN`, `COLOR_OR_BG_LOSS`, `CLIPPING_OR_OVERFLOW`, `CLICK_FAILED`, `CARET_OR_SELECTION_OFFSET`).
4. Summarize recurring root causes and emit TODO cards; promote confirmed regressions into `interactive-crud` core scenarios when you want them enforced by Gate 6.

> `scripts/run_diff.py` is a thin wrapper that forwards directly to `scripts/office_diff/office_craft_diff.py`. Run `--tier focus:<topic>` after `--tier core` (or `--tier all` for both). Pass `--prev-bundle` / `--prev-summary` to `round-ledger` for Round N vs. N-1 deltas. Use `--archive-compare changed` only for speed on Word's 2,906 files.

### Default Output Paths
- Diff report: `docs/clone/YYYY-MM-DD-<app>-clone.md`
- TODO backlog: `docs/clone/YYYY-MM-DD-<app>-todo.md`
- Summary JSON: `docs/clone/YYYY-MM-DD-<app>-clone-summary.json`
- Corpus CSV: `docs/clone/YYYY-MM-DD-<app>-corpus-<N>.csv`

## References
- **App matrix & COM/adapter rules**: [references/app-profiles.md](references/app-profiles.md)
- **Scenario library & Round N ledger**: [references/scenarios-and-rounds.md](references/scenarios-and-rounds.md)
- **`craft-anything-cli`, dual-Python & PID rules**: [references/craft-cli-recipes.md](references/craft-cli-recipes.md)
- **Report, TODO & `.github-agent.yml` labels**: [references/report-templates.md](references/report-templates.md)

## Shippability Gates (ALL 6 required)
1. `ui_p0_blockers == 0` (no P0 `MISSING`/`STUB_OR_BROKEN`)
2. `ui_score_pct >= 80.0`
3. `tier2_broken_count == 0` (manually inspected PNGs)
4. `reopen_repair_or_fail_count == 0` (live Office 2010 reopen + paired + `interactive-crud` bidirectional reopen)
5. `critical_drop_file_count == 0` (includes `interactive-crud` per-step critical drops)
6. `crud_step_fail_count == 0` AND `edit_mode_distortion_count == 0` (for executed `interactive-crud` runs; `SKIPPED` when not run)

## Common Mistakes
| Mistake | Fix |
|---|---|
| Passing `--clean-room` to `core-archives-compare` | Omit it (`clean_room=False`; v0.7.0 rejects clean-room archive compare) |
| Passing `--output` to `runtime-ui-walkthrough-record` | Use `--duration-ms 30000` and save stdout JSON |
| Inline `--json '{...}'` in PowerShell 5.1 | Pipe JSON via stdin `--json -` |
| Using `atboffice.core.settings.get_settings` for UI style | Use `QSettings("ATBOffice", "ATBOffice")` / `"theme/ui_style"` |
| Calling `write_workbook` without `source_opc` | Pass `WriteOptions(preserve_unknown=True, extras={"source_opc": src})` |
| Running `win32com`/`PIL`/`numpy` under `ATB_PY` | Use `BASE_PY` (`Anaconda3\python.exe`) |
| Blind `taskkill /IM EXCEL.EXE` | Kill only spawned PIDs (`taskkill /F /T /PID <pid>`) |
| Labels `type: bug` or `priority: high` | Use `.github-agent.yml`: `bug`/`feature`/`enhancement`, `priority:high`/`medium`/`low` |
