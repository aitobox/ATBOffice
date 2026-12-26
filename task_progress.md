# Epic #1053: Excel vs. Ledger Round 9

**Branch:** `agent/epic-1053-excel-craft-diff-r9` (base `main@95c07f9`)

One branch, one PR; issue-scoped commits. Excel is not available where this was made:
the reopen and similarity figures the issues ask for still need a run on Windows.

| Issue | Subject | Status |
|---|---|---|
| #1054 | Array (CSE) formulas | done: a file's array owns its range from loading on, and moves with rows and columns; `#SPILL!`/`#CALC!` are saved as `#VALUE!` |
| #1055 | SmartArt | done: drawn from the stored drawing, else laid out from the data by code shared with Quire; frames we cannot edit are written back as they were |
| #1056 | Gradients, hatches, diagonals, `&K`, `rPr` order | done: read, painted and kept when the cell is edited; theme colour codes of headers are hidden, not yet applied |
| #1057 | 3-D pie, custom labels | done: tilt, height and explosion; labels typed in or moved by hand; narrow slices labelled outside, clear of each other |
| #1058 | Data bar `autoMin`/`autoMax` | done: read, evaluated and saved; saving edited rules of an opened file no longer fails |
| #1059 | Comment anchor, scatter gridlines | done: open notes stand at their VML anchor; X gridlines read, painted and saved |
