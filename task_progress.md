# Epic #855: PowerPoint vs Lectern R3 parity (#856–#863)

**Branch:** `agent/epic-855-powerpoint-craft-diff-r3` (base `main@6cd2c614`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #856 | Strict OOXML | done: decks are edited through a Transitional view and saved Strict in every part, percentages included |
| #857 | Gate 4 and the COM helper | done: paired reopen failures count; tables, eaVert and the edited slide's picture |
| #858 | Stored normAutofit | done: text is laid out unhinted and indents are not scaled |
| #859 | Animation timeline | done: after-previous pars, previous/next conditions, build list, lengths read from behaviours |
| #860 | Transition duration | done: `p14:dur` in `mc:AlternateContent`; unknown effects and sounds survive an edit |
| #861 | Vertical text | done: stacked text breaks into PowerPoint's columns; CR line breaks; quote forms |
| #862 | Remaining ribbon controls | done: sound, after, delay, more options, object, equation |
| #863 | Slide pane and dark master | done: no tint, inherited text margins, monospaced stand-in for Poppins |

The bodies of #856, #859 and #860 on GitHub are copies of #863's. Their scope was taken from
the titles, the Epic and the attached files that PowerPoint saved.

Where the issue and PowerPoint's own output differ:

- #857 gives `msoTextOrientationVerticalFarEast` the value 6. Microsoft documents 4, which is used.
- #861: the attached text box is `wordArtVert`, so only stacked text got the taller advance. `eaVert`
  advances by one em in the reference picture, as before.
- #861 asks for corner brackets in place of curly quotes. PowerPoint draws turned curly quotes in
  the Mid-Autumn reference picture. The issue was followed.
- #863 calls the cover's faces monospaced. They are Poppins, which PowerPoint 2010 shows in Courier
  New where it is not installed.

Found on the way and fixed: `50%` in Strict files was read as 50 instead of 50000; the duration
boxes stored seconds as milliseconds; effect directions were saved with the wrong codes; editing a
slide dropped its embedded objects and flattened its formulas.

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `POWERPNT.EXE`
reopen, `paired-actions`, `ui-audit`, `core-archives-compare` and the `mae_sim` scores.
