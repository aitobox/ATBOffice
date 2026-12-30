# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1278: an outline of width 0 is a hairline and is saved as one."""

from __future__ import annotations

from atboffice.modules.presentation.dialogs.format_shape import FormatShapeDialog
from atboffice.modules.presentation.io.xml_utils import line_to_xml
from atboffice.modules.presentation.models.shape import Line
from tests.presentation.pptx_r9_helpers import NS, edited, load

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
