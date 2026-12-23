# Epic #842: Excel vs Ledger R2 parity (#843–#852)

**Branch:** `agent/epic-842-excel-craft-diff-r2` (base `main@89485298`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #843 | Empty cells in comparisons | done: an empty cell equals "", 0 and FALSE; template rows without data stay blank |
| #844 | ISBLANK("") and ""+1 | done: FALSE and #VALUE!; percent and sign operators work, also on arrays |
| #845 | Stale action_suite.xlsx | done: the harness answered the overwrite question wrongly; all three suites write a new file or fail |
| #846 | Menu bugs | done: one object menu, whole-column menu, protected tab, no accelerator used twice |
| #847 | Excel 2010 menu commands | done: Paste Options, Sort, Filter, Insert Copied Cells, Define Name, object commands |
| #848 | Dashboard rendering | done: pictures fill their frame, anchors follow the cells, captures at 100 % zoom, template widths |
| #849 | SUMIFS date criteria | done: read as typed; a date without a year is in the current year |
| #850 | Excel scenarios | done: `excel_round3.json`; a scenario can replace an earlier one |
| #851 | feature_gaps labels, evidence ids | done: `control_name` read; archive evidence goes into the `.cany` project |
| #852 | Contextual tabs, Format as Table | done: picture and chart tools; tables made in Ledger are saved |

Found on the way and fixed: tables made in Ledger were never saved; hidden chart axes and
chart fills were lost on save; picture borders, effects and flips were not drawn.

`scenarios/excel.json` and `docs/clone/2026-12-23-excel-*.md` are not in this repository.
`5ba20cb53b837.xlsx` opens with the totals stored in the file; they become 0 on the first
recalculation, as Ledger does not recalculate a workbook when it opens.

In `5c3c41855cd00.xlsx` the labels are two paragraphs in the file (`应收账款` / `汇总统计表`);
Ledger shows both.

Not run here, they need Windows with Excel 2010 and craft-anything-cli: live `EXCEL.EXE`
reopen, `core-archives-compare`, `web-pixels-compare`, `ui-audit` and `round-ledger`. The UI
score was estimated with the control list in `docs/clone` (83.6 % before, 89.5 % after).
