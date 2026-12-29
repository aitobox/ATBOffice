# Epic #1248: PowerPoint vs. Lectern, Round 17

**Branch:** `agent/epic-1248-powerpoint-craft-diff-r17` (base `main@b1acd48`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `POWERPNT.EXE` scenarios cannot run here; renders are compared with the
PowerPoint pictures attached to the issues.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1249 | recolouring and crop of picture fills | done |
| 2 | #1250 | ChartEx charts in `mc:AlternateContent` | done |
| 3 | #1251 | SmartArt Cycle Matrix | done |
| 4 | #1252 | WordArt of several lines round a circle | done |
| 5 | #1253 | `<a:buNone/>` on a paragraph | done |
| 6 | #1254 | soft edges of connectors | done |

Notes:
- #1249: a duotone is kept in the file but not painted, as for pictures. A rectangle whose picture is
  recoloured or cropped stays a filled shape; it is not turned into a picture on load. Extensions that
  name another part (the SVG of a picture) are left out, their relationship is not carried over.
- #1250: works for charts straight on the slide. A chart that is moved or resized in Lectern, or one in
  a group, is still written as its preview picture, like all other `mc:AlternateContent`.
- #1251: the layout is `cycle4` in the file; the proportions are those of its definition. Own fill and
  line colours of nodes are shown for this layout only.
- #1252: in the PowerPoint picture the last line stands on the ellipse of the box and the first one
  outside it, not the other way round as the issue proposes. Text without a size (`fromWordArt`) is
  stacked inwards; there is no picture of that case. VML WordArt still joins its lines.
- #1254: arrowheads of thick lines fade together with the line. There is no picture of a thick one.
