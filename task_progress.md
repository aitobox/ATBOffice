# Epic #800: PowerPoint vs Lectern R1 parity (#801–#814)

**Branches:** `agent/epic-800-powerpoint-craft-diff-r1` (merged as #817), then `agent/epic-800-lectern-custom-layouts` (base `main@63880d58`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #801 | Slide timing | done: only sound and video get a media node, inside `p:audio`/`p:video`; a kept timeline follows renumbered shapes |
| #802 | Brownbag background and title | already right on `main`; regression test added |
| #803 | Golden Mid-Autumn slide | done: `spc` is read, inherited, drawn and saved; `algn="dist"` spreads the line. The gold fill was already right |
| #804 | Red Mid-Autumn title | done with a measured size for the stand-in face. The deck's own embedded font (MicroType Express) is not decoded |
| #805 | Section, Theme Effects | done: `lectern.section.*`, `lectern.design.set_effects`; section list and custom shows stay in step with the slides on save |
| #806 | Grid Settings, New Window, Move Split | done |
| #807 | Slide Show controls | done: custom shows, recording, media controls, resolution, screen. Narration needs a microphone and was only tested without one |
| #808 | Save & Send, spelling, language | done |
| #809 | Black placeholder borders | done: "no line" is saved as no line, an inherited outline is left out |
| #810 | Gradient and 3-D arrow | done: camera fitted to PowerPoint's picture, 3-D markup kept on save. The gradient was already right |
| #811 | East Asian vertical text | done: inherited from the layout, Latin on its side, bullets, line spacing, all `vert` modes |
| #812 | Contextual tabs, Review, Animations | done except Translate: Insert Layout and Insert Placeholder added on the second branch |
| #813 | Ribbon tabs as TabItem | already right on `main` (#735); test for Lectern added |
| #814 | Round 2 scenarios | not done: `scripts/office_diff/scenarios/powerpoint.json`, `office_craft_diff.py` and `tests/test_office_craft_diff_v2.py` are not in this repository |

Not offered in #812: Translate (it needs an online service to be chosen).

Custom layouts (#812, second branch): a design owns its layouts (`models/custom_layouts.py`),
`lectern.layout.*` edits them, `io/layout_parts.py` saves them. Layouts a person made in
PowerPoint are loaded and patched in place, Strict decks included.

Also fixed: duplicating a slide with animations raised `TypeError`.

Live `POWERPNT.EXE` reopen, visual pair, `ui-audit` and `craft-anything-cli` gates cannot run here.
