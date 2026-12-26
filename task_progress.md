# Epic #1038: PowerPoint vs. Lectern Round 9

**Branch:** `agent/epic-1038-powerpoint-craft-diff-r9` (base `main@09accbc`)

One branch, one PR; issue-scoped commits. PowerPoint is not available where this was made:
the reopen and similarity figures the issues ask for still need a run on Windows.

| Issue | Subject | Status |
|---|---|---|
| #1039 | Video and sound markup | done: valid `hlinkClick`, `a:videoFile` and `p14:media` in `nvPr`, crop, media calls. Changed playback is written anew, without the calls |
| #1040 | Pictures in placeholders | done: place, geometry and outline come from the layout; the placeholder is kept |
| #1041 | Table cell borders | done: the loaded `a:tcPr` is kept and only changes are written. Diagonal borders are not drawn yet |
| #1042 | Numbering, inherited fonts | done: all 16 boxes as in PowerPoint; fonts left out while the slide keeps its design and layout |
| #1043 | Bullets, date fields | done |
| #1044 | 3-D column chart | done for box columns in perspective; right-angle, stacked and cone charts are unchanged |
