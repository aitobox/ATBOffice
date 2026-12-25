# Epic #972: PowerPoint vs. Lectern Round 7 (#973–#977)

**Branch:** `agent/epic-972-powerpoint-craft-diff-r7` (base `main@77388ecc`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #973 | OLE objects through load and edit | done |
| #974 | Effects without a model | done |
| #975 | Unglued and custom connectors | done |
| #976 | Embedded fonts | done, not checked on the two Chinese decks |
| #977 | Round 7 scenarios | done, headless only |

Worth knowing:

- #973: An unedited frame is written back as it was, on the slide it came from. Copies, and objects
  changed in a way the frame cannot say (a border), are written from the model.
- #974: The effects are kept as markup, not drawn. A picture inside `a:fillOverlay` is not kept.
- #976: The attached Boldonse font is Embedded OpenType with MicroType Express compression, not
  ODTTF as the issue says, so `utils/microtype_express.py` unpacks it. The outlines of all 428 glyphs
  equal those `libeot` gives. More than 512 KB of compressed fonts is unpacked on a worker thread.
- #976: `hdmx`, `VDMX` and `DSIG` tables are left out of unpacked fonts.

Not run here: anything that needs Windows with Office 2010 (reopening in `POWERPNT.EXE`, the live
paired scenarios), and the corpus sweeps (15 OLE, 29 effect and 35 connector decks). The corpus and
the two Chinese decks of #976 are not in the repository; the attached fixtures were used instead.
