# Epic #819: PowerPoint vs Lectern R2 parity (#820–#829)

**Branch:** `agent/epic-819-powerpoint-craft-diff-r2` (base `main@bbacffe2`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #820 | Inserted tables | done: Medium Style 2 on the first accent its white header text reads on (accent 1 on Office themes), content-area placement, thumbnail refresh, grid contrast on dark slides |
| #821 | Text boxes | done: no fill, no line by default |
| #822 | Dragging | done: Alt bypasses all snapping; a small nudge leaves the edge it was aligned to |
| #823 | Handles | done: a selected shape's handles sit on a layer above every shape |
| #824 | Status bar spelling | done: scored in Chinese and English |
| #825 | Pictures, prompts | done: free-area placement; a prompt hides when an object touches its text |
| #826 | Table dragging | done: move cursor on the frame, no cell left selected after a drag |
| #827 | Ribbon controls | done: 4 table and 4 Slide Master controls, plus Hide Background Graphics on Design |
| #828 | Capture harness | done in code: `--refresh-atb`, fresh `*_ui_before.json`, empty Office baselines rejected and captured again |
| #829 | Round 3 scenarios | done: `scripts/office_diff/scenarios/powerpoint_round3.json` |

Also fixed: cell margins were dropped on save; the master's date, footer and number
placeholders were not written.

Rescoring the R2 control matrix gives 96.26 % and no P0 blocker (R2: 92.98 %, 1 blocker).

`scenarios/powerpoint.json` and `tests/test_office_craft_diff_v2.py` are still not in this
repository, so the new scenarios and tests have files of their own.

Not run here, they need Windows with Office 2010: live `POWERPNT.EXE` reopen, paired actions
with SSIM, `ui-audit`, `tier2-visual-edit`, `core-archives-compare`, and the new capture of
the `test.ppsx` baseline.
