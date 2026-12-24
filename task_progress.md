# Epic #885: PowerPoint vs Lectern R4 parity (#886–#891)

**Branch:** `agent/epic-885-powerpoint-craft-diff-r4` (base `main@ba930a41`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #886 | WordArt warps | done: arcs start at the `adj` angle, `textButton` drawn, text keeps its size unless the arc is too short |
| #887 | Tab stops | done: `a:tabLst` read (Transitional and Strict), inherited, laid out, edited and saved |
| #888 | SmartArt text | done: sized from `primFontSz`/`secFontSz` and the real lProcess2 proportions |
| #889 | Chart text | done: `c:chartSpace/c:txPr` size is read; Office defaults where it is absent |
| #890 | Oblique 3-D light | done: front face and walls match the PowerPoint 2010 picture; date placeholder not reproduced |
| #891 | Round 4 scenarios | done: five scenarios, one of them `core` on a Strict deck |

Where the issues and the attached files differ:

- #888 asks for 24–28 pt; the picture and the layout definition give 38 pt, which is used.
- #889 says the charts omit their text sizes. Both state 18 pt for the whole chart, which was not read,
  so the title is 21.6 pt (120%) there. 18 pt bold and 10 pt apply where no size is stated.
- #890: the `00 MONTH 2022` placeholder is empty in the file. What shows is its prompt, only while
  editing, and it already sits inside its dashed frame (#863), so nothing was changed.
- #890: the direction of the light is known from one picture, so the new shading is limited to
  `legacyOblique*` cameras with the `threePt` rig.
- #891 expects 15 scenarios; the repository holds 9 (`powerpoint.json` of rounds 1-2 is not in it).

Also changed:

- Bulleted text from the second outline level on started too far right; it now lines up.
- SmartArt text of every layout stays in the box it was measured for, and CJK text and capitals count as wider.
- Charts on slides and in Quire measured points as pixels, a third too large. Markers are now sized in
  points, in Ledger too.

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `POWERPNT.EXE` reopen,
`paired-actions`, `core-archives-compare`, `ui-audit` and `corpus-sweep`. Tests check that no critical part
is lost when each Round 4 deck is edited and saved.
