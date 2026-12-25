# Epic #965: Excel vs. Ledger Round 6 (#966–#971)

**Branch:** `agent/epic-965-excel-craft-diff-r6` (base `main@7fdf8d62`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #966 | Workbook protection, sheet view zooms, minimal sheet protection | done |
| #967 | CJK digit widths and automatic rows at 200% | done, two scores short, see below |
| #968 | First scroll of `coffeeSalesProject.xlsx` | done, in the comparison tool |
| #969 | Icon set shading, 3-D bar labels, row 1 height | done, scores short, see below |
| #970 | Seven Ribbon and Backstage controls | done |
| #971 | Checks for protection and views, round 7 scenarios | done |

Scores against the Excel captures attached to the issues, with the formula of `tier2-visual-edit`
(rendered on Linux with substitute fonts; the round 6 pictures score as the issues say):

| Workbook | mae_sim R6 -> now (target) | fg_score R6 -> now (target) |
|---|---|---|
| `5ba61f85707ee` | 0.919 -> 0.968 (0.95) | 0.891 -> 0.942 |
| `coffeeSalesProject` | 0.907 -> 0.951 (0.94) | 0.767 -> 0.870 |
| `5b7ae48746e06` | 0.927 -> 0.946 (0.95) | 0.493 -> 0.565 (0.65) |
| `5b7ae22d2f36c` | 0.925 -> 0.938 (0.95) | 0.770 -> 0.787 |
| `NoExtDataB1` | 0.912 -> 0.922 (0.94) | 0.564 -> 0.630 (0.68) |
| `stress020` | 0.924 -> 0.927 (0.94) | 0.432 -> 0.428 (0.60) |

Worth knowing:

- #967: The columns of `stress020` already matched Excel to a pixel before this change; its low score
  comes from fonts and headers. The two DengXian covers miss because Excel's rows are 18.5px and its
  columns 63.5px, and Ledger's grid has whole pixels. 微软雅黑's digit width is the font's own, not measured.
- #968: Ledger scrolled right. The tool pictured it without scroll bars and tabs, which Excel's
  picture has, so one row more fitted. All Excel files are now compared like for like, so their
  scores are not comparable with round 6.
- #969: All icons shown are of the lowest band in Excel too; what differed was the shading. Only the
  red icon is measured. Hair and thick borders still look different from Excel.
- #970: Ledger had no sparklines at all, so line and column came with win/loss. The conversion core
  was shared already (`utils/chinese_convert.py`). In a chart the text effects apply to the title.
  Customize Toolbar is a setting of the application, so it is no command and has no undo.
- #971: `tests/test_office_craft_diff_v2.py` of the verification plan does not exist.

Not run here, they need Windows with Office 2010: reopening in `EXCEL.EXE`, the live paired scenarios,
`ui-audit` and the corpus sweep.
