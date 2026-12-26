# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1041: a table cell keeps what its a:tcPr says beyond the model."""

from __future__ import annotations

import copy

import pytest

from atboffice.modules.presentation.io.source_cells import kept_cell_properties, note_cell
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.tools import table_ops
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import NS, edited, load, part, save

DECK = "tdf123090"


def _canonical(el) -> str:
    return ET.tostring(el, method="c14n").decode()


def _cells(root) -> list:
    return root.findall(".//a:tc/a:tcPr", NS)


def _tags(el) -> list[str]:
    return [ET.QName(child).localname for child in el]


@pytest.fixture(scope="module")
def slides():
    return edited(DECK)


def test_untouched_cells_are_saved_as_they_were(slides) -> None:
    before, after, _data = slides
    assert [_canonical(c) for c in _cells(after)] == [_canonical(c) for c in _cells(before)]
    assert after.findall(".//a:lnTlToBr", NS) and after.findall(".//a:lnBlToTr", NS)
    colours = {c.get("val") for c in after.iterfind(".//a:tcPr//a:schemeClr", NS)}
    assert colours == {"tx1"}


def test_the_frame_keeps_its_extensions(slides) -> None:
    ids = [root.find(".//p:nvPr//p14:modId", NS).get("val") for root in slides[:2]]
    assert ids[0] == ids[1]


def _saved_cell(change) -> tuple:
    pres = load(DECK)
    table = pres.slides[0].shapes[0]
    before = _cells(part(save(pres)))[0]
    change(table.tbl)
    return before, _cells(part(save(pres)))[0]


def test_a_new_border_replaces_only_that_border() -> None:
    line = {"w": 3.0, "c": "#FF0000", "dash": "solid"}
    before, after = _saved_cell(lambda t: table_ops.apply_borders(t, (0, 0, 0, 0), "left", line))
    assert after.find("a:lnL", NS).get("w") == "38100"
    assert after.find("a:lnL//a:srgbClr", NS).get("val") == "FF0000"
    for tag in ("lnR", "lnT", "lnB", "lnTlToBr", "lnBlToTr"):
        assert _canonical(after.find(f"a:{tag}", NS)) == _canonical(before.find(f"a:{tag}", NS))
    assert _tags(after) == _tags(before)
    assert after.get("horzOverflow") == "overflow"


def test_new_shading_and_margins_keep_the_borders() -> None:
    def change(tbl) -> None:
        table_ops.apply_shading(tbl, (0, 0, 0, 0), "#00FF00")
        table_ops.set_margins(tbl, (0, 0, 0, 0), (1.0, 2.0, 3.0, 4.0))
        tbl["rows"][0]["cells"][0]["tx"].anchor = "b"

    before, after = _saved_cell(change)
    assert _tags(after) == [t.replace("noFill", "solidFill") for t in _tags(before)]
    margins = [after.get(name) for name in ("marL", "marT", "marR", "marB")]
    assert margins == ["12700", "25400", "38100", "50800"]
    assert after.get("anchor") == "b"


def test_the_markup_survives_the_dictionary_form() -> None:
    pres = load(DECK)
    slide = pres.slides[0]
    slide.shapes[0] = Shape.from_dict(copy.deepcopy(slide.shapes[0].to_dict()))
    slide.shapes[0].x += 5
    assert part(save(pres)).findall(".//a:lnTlToBr", NS)


def test_a_picture_fill_is_not_carried_to_where_its_part_is_missing() -> None:
    a, r = NS["a"], NS["r"]
    tc_pr = ET.fromstring(
        f'<a:tcPr xmlns:a="{a}" xmlns:r="{r}"><a:lnTlToBr w="12700"/>'
        '<a:blipFill><a:blip r:embed="rId9"/></a:blipFill></a:tcPr>'
    )
    cell: dict = {"fill": {"t": "none"}, "bd": {}, "own": {"fill": False, "bd": []}}
    note_cell(cell, tc_pr)
    kept = ET.fromstring(kept_cell_properties(cell, lambda _c: ""))
    assert _tags(kept) == ["lnTlToBr"]


def test_a_cell_made_in_app_is_written_from_the_model() -> None:
    assert kept_cell_properties({"fill": None}, lambda _c: "unused") == ""
