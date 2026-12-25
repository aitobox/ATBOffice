# Epic #988: Excel vs. Ledger Round 7 (#989–#994)

**Branch:** `agent/epic-988-excel-craft-diff-r7` (base `main@f2c680ec`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #993 | One selected tab after another sheet is active | done |
| #989 | Row heights, row header widths, one-line wrapped rows | done |
| #992 | Compact PivotTable levels and buttons | done; headers stay bold, as Excel's capture shows |
| #991 | 3-D bar thickness, faces and labels | partly done; the score targets are not reached, so it stays open |
| #990 | Page Layout rulers, paper size, prompts, padding | done |
| #994 | Round 8 scenarios and the grouped-sheets check | done, headless only |

The bodies of #989, #990 and #993 held the text of #994. Their scope was taken from their
titles, the epic and the attached files and captures.

Scores below are measured with Ledger rendered on Linux against the Excel halves of the
attached captures (`mae_sim` / `fg_score`, before → after).

| File | mae_sim | fg_score |
|---|---|---|
| stress020 | 0.9265 → 0.9325 | 0.428 → 0.547 |
| FormatKM | 0.9657 → 0.9729 | 0.552 → 0.785 |
| 5c3c366286843 | 0.9518 → 0.9805 | 0.914 → 0.955 |
| 5c4e6e066b2f5 | 0.9566 → 0.9618 | 0.600 → 0.650 |
| Pivot4 | 0.9634 → 0.9736 | 0.617 → 0.810 |
| 58616 | 0.9388 → 0.9427 | 0.698 → 0.773 |
| tdf121715 | 0.9703 → 0.9764 | 0.473 → 0.639 |
| 45540_form_Header | 0.9593 → 0.9649 | 0.539 → 0.725 |
| NoExtDataB1 | 0.9217 → 0.9215 | 0.629 → 0.623 |

#991 asks for 0.945 / 0.70 on NoExtDataB1. Its chart makes up 0.0165 of the 0.0785 that are
missing; the rest is outside the chart. Its colour scales already match Excel within one level
per channel.
