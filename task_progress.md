# Epic #911: PowerPoint vs Lectern R5 (#912–#917)

**Branch:** `agent/epic-911-powerpoint-craft-diff-r5` (base `main@b31c8a4c`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #912 | Untouched charts | done: parts kept byte for byte; edited scatter charts state varyColors, numeric X axis and bounds |
| #913 | Untouched SmartArt | done: all parts and the drawing relationship kept; a copy gets its own parts |
| #914 | Action suite `FontDialog` | done: 7/7 steps, and the formatting is checked |
| #915 | Title size, prompt frame | done, with a different cause than the issue names (below) |
| #916 | Control pictures, small text | pictures done; the two Chinese templates could not be checked |
| #917 | Round 5 scenarios, harness | done: three scenarios, `forbid_added_prefixes`, ribbon style, evidence compare |

Worth knowing:

- #913: a resized diagram keeps its data, layout, colours and style but drops the cached drawing, which
  shows the old size. PowerPoint should then lay it out again; not checked in PowerPoint.
- #915: the title already inherited 44pt. It looked smaller because Tw Cen MT is missing on both machines:
  PowerPoint shows Arial, Lectern showed the narrower Carlito. Slides now use Arial for it too.
- #915: the date on `master-slides.pptx` is an empty placeholder with the layout's own prompt. Such prompts
  get a solid frame at the edge; stock prompts keep the dashed one.
- #916: smoothing was already on. Pictures shrunk to less than half are now averaged down first.
- #916: in the reference capture the small seal text is horizontal, so `vertical_text.py` is unchanged.
- #917: `tdf125554.pptx` is a file of the full corpus and not in the repository, so its scenario is skipped.
- Saving an edited slide with ActiveX controls writes them as pictures. Older than this epic, not fixed here.

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `POWERPNT.EXE` reopen,
`paired-actions` with pixel comparison, `core-archives-compare` and the full `ui-audit`.
