# Epic #949: PowerPoint vs. Lectern Round 6 (#950–#955)

**Branch:** `agent/epic-949-powerpoint-craft-diff-r6` (base `main@a9372514`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #951 | Untouched `ppt/media` parts are reused on save | done |
| #950 | ActiveX `<p:controls>` survive a slide edit | done |
| #952 | Arial ahead of Calibri for Tw Cen MT | done |
| #953 | Gradient fills are mirrored with flipped shapes | done |
| #954 | Distributed vertical text, line height of a badge | done |
| #955 | Round 6 scenarios and stricter save checks | done |

Worth knowing:

- #950: A preview that is moved, resized, renamed or given alternative text takes its control along, in
  the slide and in the VML drawing. One with a border or another picture is saved as a picture, and so is
  a copy of a control or of its slide.
- #951: Video, audio and poster parts are reused as well. A new picture is written once per save.
- #954: A character was cut at its own cell wherever the line of its face is taller than the em. The two
  decks of the issue are not in the repository, and its pictures of the badge show no overlap. What was
  found and fixed is a line sized by a small first run with a larger run after it.
- #955: `powerpoint.json`, which holds `ppt-focus-03-image-text-layout`, is not in the repository. Instead
  every PowerPoint scenario now fails when a save writes a picture of the source file again.

Not run here, they need Windows with Office 2010: reopening in `POWERPNT.EXE`, the SSIM comparison and
`core-archives-compare`.

Known limits: a fill with `rotWithShape="0"` still turns with a rotated shape, as before.
