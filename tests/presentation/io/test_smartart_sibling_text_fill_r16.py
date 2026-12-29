# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1213: a diagram shape takes the text colour of the text point that belongs to it."""

from __future__ import annotations

from atboffice.modules.presentation.io.pptx_shape_parser import smartart_text_fills
from atboffice.modules.presentation.models.shape import iter_shapes
from atboffice.vfs import etree as ET
from tests.presentation.pptx_r9_helpers import edited, load

NS_DGM = 'xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram"'
NS_A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
COLORS = ET.fromstring(
    f"<dgm:colorsDef {NS_DGM} {NS_A}>"
    '<dgm:styleLbl name="node1"><dgm:txFillClrLst/></dgm:styleLbl>'
    '<dgm:styleLbl name="own"><dgm:txFillClrLst><a:schemeClr val="accent2"/></dgm:txFillClrLst>'
    "</dgm:styleLbl>"
    '<dgm:styleLbl name="revTx"><dgm:txFillClrLst meth="repeat"><a:schemeClr val="tx1"/>'
    "</dgm:txFillClrLst></dgm:styleLbl></dgm:colorsDef>"
)


def _fills(*points: tuple[str, str, str, str]) -> dict[str, str | None]:
    """Text colours for (id, node, presName, presStyleLbl) points."""
    xml = "".join(
        f'<dgm:pt modelId="{i}" type="pres"><dgm:prSet presAssocID="{node}" presName="{name}" '
        f'presStyleLbl="{label}"/></dgm:pt>'
        for i, node, name, label in points
    )
    data = ET.fromstring(f"<dgm:dataModel {NS_DGM}><dgm:ptLst>{xml}</dgm:ptLst></dgm:dataModel>")
    return {k: v.get("val") for k, v in smartart_text_fills(data, COLORS).items()}


def test_the_pyramid_has_dark_text(qapp) -> None:
    pres = load("tdf149551_SmartArt_Pyramid")
    runs = [
        run
        for shape in iter_shapes(pres.slides[0].shapes)
        if shape.text and shape.type != "group"  # the group holds the data, not the look
        for para in shape.text.paragraphs
        for run in para.runs
        if run.text.strip()
    ]
    assert len(runs) >= 3
    assert {str(run.color).lower() for run in runs} <= {"tx1", "dk1", "#000000"}


def test_the_text_point_counts_when_the_shape_says_nothing() -> None:
    fills = _fills(("1", "n", "level", "node1"), ("2", "n", "levelTx", "revTx"))
    assert fills == {"1": "tx1", "2": "tx1"}


def test_the_shape_s_own_colour_comes_first() -> None:
    fills = _fills(("1", "n", "level", "own"), ("2", "n", "levelTx", "revTx"))
    assert fills["1"] == "accent2"


def test_other_points_of_the_node_do_not_count() -> None:
    """The bullets under a heading are of the same node, and the heading stays white."""
    assert "1" not in _fills(("1", "n", "parentText", "node1"), ("2", "n", "childText", "revTx"))
    assert "1" not in _fills(("1", "n", "level", "node1"), ("2", "m", "levelTx", "revTx"))


def test_the_diagram_survives_a_save() -> None:
    edited("tdf149551_SmartArt_Pyramid")  # checks that every part is still there
