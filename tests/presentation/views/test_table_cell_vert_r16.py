# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1215: table cells with turned or stacked text (``a:tcPr/@vert``)."""

from __future__ import annotations

import io

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from tests.presentation.pptx_r9_helpers import NS, add_textbox, fixture, load, part, save

DECK = "tcPr-vert-roundtrip"
WANTED = ["vert", "vert270", "wordArtVert", None]


def _table(pres: Presentation):
    return next(s for s in pres.slides[0].shapes if s.type == "table")


def _directions(pres: Presentation) -> list[str | None]:
    return [c["tx"].vert for row in _table(pres).tbl["rows"] for c in row["cells"]]


def test_the_direction_is_read() -> None:
    assert _directions(load(DECK)) == WANTED


def test_the_text_is_taller_than_wide(qapp) -> None:
    pres = load(DECK)
    table = _table(pres)
    image = render_slide_high_fidelity(pres.slides[0], pres, 1280, round(1280 * pres.h / pres.w))
    scale = 1280 / pres.w
    cols, rows = table.tbl["cols"], [r["h"] for r in table.tbl["rows"]]
    for r, c in ((0, 0), (0, 1), (1, 0)):
        left = round((table.x + sum(cols[:c])) * scale) + 6
        top = round((table.y + sum(rows[:r])) * scale) + 6
        right, bottom = left + round(cols[c] * scale) - 12, top + round(rows[r] * scale) - 12
        back = image.pixelColor((left + right) // 2, bottom - 2).lightness()
        ink = [
            (x, y)
            for x in range(left, right)
            for y in range(top, bottom)
            if abs(image.pixelColor(x, y).lightness() - back) > 60
        ]
        xs, ys = [p[0] for p in ink], [p[1] for p in ink]
        assert max(ys) - min(ys) > 2 * (max(xs) - min(xs)), (r, c)


def test_a_save_leaves_the_cells_as_they_were() -> None:
    pres = load(DECK)
    add_textbox(pres)
    data = save(pres)
    before = part(fixture(DECK)).findall(".//a:tcPr", NS)
    after = part(data).findall(".//a:tcPr", NS)
    assert [dict(c.attrib) for c in after] == [dict(c.attrib) for c in before]
    # The direction of a cell stands in its a:tcPr alone.
    assert not [b for b in part(data).findall(".//a:tc/a:txBody/a:bodyPr", NS) if b.get("vert")]
    assert _directions(read_pptx(io.BytesIO(data))) == WANTED


def test_a_changed_direction_is_saved() -> None:
    pres = load(DECK)
    cells = _table(pres).tbl["rows"]
    cells[0]["cells"][0]["tx"].vert = None
    cells[1]["cells"][1]["tx"].vert = "eaVert"
    again = read_pptx(io.BytesIO(save(pres)))
    assert _directions(again) == [None, "vert270", "wordArtVert", "eaVert"]
