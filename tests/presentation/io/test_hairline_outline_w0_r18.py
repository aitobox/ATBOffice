# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1278: an outline of width 0 is a hairline and is saved as one."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.dialogs.format_shape import FormatShapeDialog
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.xml_utils import line_to_xml
from atboffice.modules.presentation.models.shape import Line
from tests.presentation.pptx_r9_helpers import (
    NS,
    SLIDE,
    add_textbox,
    edited,
    fixture,
    load,
    part,
    save,
    with_parts,
)

DECK = "tdf149551_vert_and_padding"


def test_both_arrows_keep_their_hairline() -> None:
    before, after, _data = edited(DECK)
    for slide in (before, after):
        lines = slide.findall(".//p:spPr/a:ln", NS)[:2]
        assert [ln.get("w") for ln in lines] == ["0", "0"]
        colors = [ln.find("a:solidFill/a:srgbClr", NS).get("val") for ln in lines]
        assert colors == ["3465A4", "3465A4"]


def test_only_a_missing_line_has_no_fill() -> None:
    nothing = "<a:ln><a:noFill/></a:ln>"
    assert line_to_xml(None) == line_to_xml(Line.none()) == nothing
    assert line_to_xml(Line(width=-1.0)) == nothing
    hairline = line_to_xml(Line(color="#3465A4", width=0.0))
    assert hairline.startswith('<a:ln w="0"') and '<a:srgbClr val="3465A4"/>' in hairline


def test_the_dialog_keeps_a_hairline(qtbot) -> None:
    pres = load(DECK)
    shape = pres.slides[0].shapes[0]
    dialog = FormatShapeDialog([shape], presentation=pres)
    qtbot.addWidget(dialog)
    dialog.apply_changes()
    assert (shape.line.type, shape.line.width) == ("solid", 0.0)

    shape.line = Line(color="#3465A4", width=2.0)
    dialog = FormatShapeDialog([shape], presentation=pres)
    qtbot.addWidget(dialog)
    dialog.color_lines_tab.line_weight_spin.setValue(0.0)
    dialog.apply_changes()
    assert shape.line.type == "none"


def test_a_weight_set_to_nothing_removes_hairlines_too(qtbot) -> None:
    pres = load(DECK)
    thick, hairline = pres.slides[0].shapes[:2]
    thick.line = Line(color="#3465A4", width=1.0)
    dialog = FormatShapeDialog([thick, hairline], presentation=pres)
    qtbot.addWidget(dialog)
    dialog.color_lines_tab.line_weight_spin.setValue(0.0)
    dialog.apply_changes()
    assert [thick.line.type, hairline.line.type] == ["none", "none"]


@pytest.mark.parametrize("inner", [b"", b"<a:round/>", b'<a:prstDash val="dash"/>'])
def test_a_width_of_nothing_without_a_fill_is_no_line(inner: bytes) -> None:
    fill = b'<a:solidFill><a:srgbClr val="3465A4"/></a:solidFill></a:ln>'

    def unfilled(slide: bytes) -> bytes:
        return slide.replace(fill, inner + b"</a:ln>")

    pres = read_pptx(with_parts(fixture(DECK), {SLIDE: unfilled}))
    add_textbox(pres)
    lines = part(save(pres)).findall(".//p:spPr/a:ln", NS)[:2]
    assert all(line.find("a:noFill", NS) is not None for line in lines)
