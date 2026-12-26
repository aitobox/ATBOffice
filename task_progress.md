# Epic #1029: PowerPoint vs. Lectern Round 8

**Branch:** `agent/epic-1029-powerpoint-craft-diff-r8` (base `main@686d5cf`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #1030 | Holes in the cloud callout | done: clouds and double arrow callouts are one outline; bevel, sun and multidocument fill solid |
| #1031 | Vertical quotes, badge over the seal | partly: quotes lie on their side and columns break as in PowerPoint's capture. The badge overlap could not be reproduced: the 41 MB deck is not in the repository, and the R6 capture and synthetic badges show no shift |
| #1032 | Decks with large embedded fonts | cause fixed: unpacking no longer competes with opening (synthetic deck 8.0 s to 1.6 s). The two named decks (55 and 101 MB) are not in the repository and were not run |
| #1033 | Prompts on dark masters, covered title | prompts done on `master-slides.pptx`. The title rule was fixed on a synthetic slide after `tdf106867.pptx`, which is not in the repository |
| #1034 | Reflection and glow | done for shapes, pictures, grouped shapes and text. Bevels are not painted; `古韵中秋`'s typeface needs the deck |
| #1035 | Theme name, Home on wide windows | done; the groups were already open from 1440 px since #1028, now under test |
