# Report & TODO Templates

## 1. Deliverables Per App
- `docs/clone/YYYY-MM-DD-<app>-clone.md` — tracked English parity report (default, e.g., `docs/clone/2026-12-22-excel-clone.md`)
- `docs/clone/YYYY-MM-DD-<app>-todo.md` — tracked issue-ready remediation backlog
- `docs/clone/YYYY-MM-DD-<app>-clone-summary.json` — machine-readable summary
- `docs/clone/YYYY-MM-DD-<app>-corpus-<N>.csv` — full Tier-1 corpus sweep table
- `screenshots/<app>_craft_diff/` — gitignored raw `.cany`, PNGs, UIA dumps, temp saves, and `rounds/` bundles

*(Where `<app>` is `word`, `excel`, or `powerpoint`. Pass `--date YYYY-MM-DD` to align all subcommands on one date.)*

## 2. `YYYY-MM-DD-<app>-clone.md` Required Sections
1. **Round Delta (Round N vs. Round N-1)** — paste `screenshots/<app>_craft_diff/rounds/round_<R>_delta.md` (metrics delta including `crud_passed`, `crud_total`, `edit_mode_distortions` + evidence bundle counts).
2. **Executive Scorecard & Shippability Verdict** (`SHIPPABLE` / `NOT SHIPPABLE`, explicit table for all 6 gates).
3. **Pillar 1 — Existing GUI Features & Toolbar Parity** (weighted UI score, P0 `MISSING`, `STUB_OR_BROKEN`, `CLASSIC_ONLY`, live UIA walkthrough `dispatched`/`failed`, `edit_actions_*.py` results).
4. **Pillar 2 — Stored Data Consistency & Bidirectional Reopen** (Tier-1 corpus sweep by extension, `roundtrip_ok`, `zip_valid`, `xml_valid`, `critical_removed`, paired `office_saved vs atb_saved` archive diffs, and bidirectional reopen results).
5. **Pillar 3 — Parsing & Visual Fidelity** (`PASS` / `MINOR` / `MAJOR` / `BROKEN`, `web-pixels-compare` SSIM `perceptual_similarity`, `layout_similarity`, `mae_sim`/`fg_score`, prior `W-*`/`X-*`/`P-*` status, manual PNG notes).
6. **Pillar 4 — Corpus-Weighted Missing Features** (top `P0`/`P1`/`P2` gaps from `feature_gaps_summary.json`, recommended `focus:<topic>` scenarios for the next round).
7. **Pillar 5 — Interactive GUI CRUD & Edit-Mode Fidelity** (table from `screenshots/<app>_craft_diff/interactive_crud/interactive_crud_summary.json`: Scenario | Fixture (CDN link) | Step | Op | Status | Edit-Mode SSIM/Layout | Live-vs-Office SSIM | Save-vs-Reload SSIM | Office Reopen | Critical Drops | `ev_*`).
8. **`Fix` vs. `Keep Modernized` Decisions** (retain intentional modernizations such as `CommandSearchBox`, Theme Switcher, compact File dropdown).

### Fixture & Artifact Link Policy
- **Original `tests/docs/` samples**: Always cite using HTTPS CDN Markdown links produced by `scripts/office_diff/asset_links.py`:
  ``[`libreoffice__A019_min.docx`](https://storage.aitobox.com/@s/atbcenter/ATBOffice/docs/word/docx/libreoffice__A019_min.docx)``
- **Generated repros & diff screenshots (not on CDN)**: Keep paths local inside `screenshots/<app>_craft_diff/`; never invent CDN URLs for them.

## 3. `YYYY-MM-DD-<app>-todo.md` Issue-Ready Task Card Schema
Normalize labels **strictly** to `.github-agent.yml` (NO `type: bug`, NO space in `priority: high`):
- **Type labels**: `bug`, `feature`, `enhancement`
- **Priority labels**: `priority:high`, `priority:medium`, `priority:low`

Group cards under `## P0 Release Blockers`, `## P1 High-Value Parity & Fidelity`, and `## P2 Polish & Advanced Features`:

```markdown
### [TASK-<PREFIX>-01] <fix|feat>(<editor>/<scope>): <concise summary>
- **Parent Epic**: <Epic Title>
- **Step**: Step <k> of <N>
- **Labels**: `bug`, `priority:high`
- **Depends On**: None
- **Blocks**: None
- **Target Files**:
  - `src/atboffice/...`
  - `tests/...`
- **Scope & Specification**:
  - Origin reference: CDN link to source fixture (`https://storage.aitobox.com/@s/atbcenter/ATBOffice/docs/...`), `W-`/`X-`/`P-` ID, scenario/CRUD step ID, COM HRESULT, or `ev_*` ID.
  - Concrete root cause and minimal fix scope.
- **Acceptance Criteria**:
  - [ ] 1. Live Office 2010 reopen / paired-action / UIA check criterion.
  - [ ] 2. `QT_QPA_PLATFORM=offscreen pytest ... -v` command.
  - [ ] 3. `core-archives-compare` reports `0` removed critical parts.
```

## 4. Handoff to `/atb-github-issue-creator`
After `docs/clone/YYYY-MM-DD-<app>-todo.md` is reviewed, run `/atb-github-issue-creator` to create:
- Label `epic:<app>-craft-diff` (e.g., `epic:excel-craft-diff`, `epic:word-craft-diff`)
- Parent Epic with labels `epic`, `epic:<app>-craft-diff`, `priority:high`
- Sequential subtasks with reconciled `Depends On` / `Blocks` DAG links and exact `.github-agent.yml` labels
- **Original sample fixtures (`tests/docs/*`)**: Cite via CDN URL (`https://storage.aitobox.com/@s/atbcenter/ATBOffice/docs/...`); never upload them to git/GitHub.
- **Generated repros & diff screenshots (not on CDN)**: Only when attaching modified `.docx/.xlsx/.pptx` files or edit-mode/step PNGs that are not on the CDN, upload them via `/atb-github-issue-creator`'s `upload-attachments` to the `_agent-assets` branch and cite those URLs.
