# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#912, #913: charts and SmartArt nobody edited keep their parts byte for byte."""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData, SeriesData
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import SourcePackage

CRAFT = Path(__file__).parents[2] / "docs" / "powerpoint" / "craft"
SCATTER = CRAFT / "poi__e52b242513cc__scatter-chart.pptx"
SMARTART = CRAFT.parent / "pptx" / "libreoffice__smartart-text.pptx"
NS = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
REL_DRAWING = "http://schemas.microsoft.com/office/2007/relationships/diagramDrawing"
CT_DRAWING = "application/vnd.ms-office.drawingml.diagramDrawing+xml"
SLIDE_RELS = "ppt/slides/_rels/slide1.xml.rels"


def _names(data: bytes) -> set[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.testzip() is None
        assert len(zf.namelist()) == len(set(zf.namelist()))
        return set(zf.namelist())


def _part(data: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name)


def _add_textbox(pres: Presentation) -> None:
    pres.slides[0].shapes.append(
        Shape(id="new_box", type="text", x=10, y=10, text=TextBody.from_text("Unrelated"))
    )


def _frame(pres: Presentation, slide: int = 0) -> Shape:
    return next(s for s in pres.slides[slide].shapes if s.is_chart or s.sa)


def _assert_no_dangling_rels(data: bytes) -> None:
    package = SourcePackage.from_bytes(data)
    for owner in package.parts():
        for rel in package.get_relationships(owner):
            if not rel.is_external:
                assert package.has_part(rel.resolve_target(owner)), (owner, rel.target)


def _with_drawing() -> bytes:
    """The SmartArt file as PowerPoint 2010 saves it: with a cached drawing part."""
    drawing = (
        '<dsp:drawing xmlns:dsp="http://schemas.microsoft.com/office/drawing/2008/diagram" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><dsp:spTree>'
        '<dsp:nvGrpSpPr><dsp:cNvPr id="0" name=""/><dsp:cNvGrpSpPr/></dsp:nvGrpSpPr><dsp:grpSpPr/>'
        '<dsp:sp modelId="{1}"><dsp:nvSpPr><dsp:cNvPr id="0" name=""/><dsp:cNvSpPr/></dsp:nvSpPr>'
        '<dsp:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="1270000"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></dsp:spPr></dsp:sp>'
        "</dsp:spTree></dsp:drawing>"
    )
    ext = (
        '<dgm:extLst><a:ext xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'uri="http://schemas.microsoft.com/office/drawing/2008/diagram">'
        '<dsp:dataModelExt xmlns:dsp="http://schemas.microsoft.com/office/drawing/2008/diagram" '
        'relId="rId6" minVer="http://schemas.openxmlformats.org/drawingml/2006/diagram"/>'
        "</a:ext></dgm:extLst></dgm:dataModel>"
    )
    rel = f'<Relationship Id="rId6" Type="{REL_DRAWING}" Target="../diagrams/drawing1.xml"/>'
    override = f'<Override PartName="/ppt/diagrams/drawing1.xml" ContentType="{CT_DRAWING}"/>'
    out = io.BytesIO()
    with zipfile.ZipFile(SMARTART) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name).decode("utf-8") if name.endswith((".xml", ".rels")) else None
            if data is None:
                dst.writestr(name, src.read(name))
                continue
            if name == "ppt/diagrams/data1.xml":
                assert "dataModelExt" not in data
                data = data.replace("</dgm:dataModel>", ext)
            elif name == SLIDE_RELS:
                data = data.replace("</Relationships>", rel + "</Relationships>")
            elif name == "[Content_Types].xml":
                data = data.replace("</Types>", override + "</Types>")
            dst.writestr(name, data)
        dst.writestr("ppt/diagrams/drawing1.xml", drawing)
    return out.getvalue()


SOURCES = {
    "chart": lambda: SCATTER.read_bytes(),
    "smartart": lambda: SMARTART.read_bytes(),
    "smartart_with_drawing": _with_drawing,
}


def _is_frame_part(name: str) -> bool:
    return name.startswith(("ppt/charts/", "ppt/diagrams/", "ppt/embeddings/"))


@pytest.mark.parametrize("kind", SOURCES)
def test_untouched_chart_and_smartart_parts_survive_another_edit(kind: str) -> None:
    source = SOURCES[kind]()
    pres = read_pptx(source)
    _add_textbox(pres)
    _frame(pres).translate(12.0, 7.0)  # a move is not an edit of the content
    saved = write_pptx(pres)
    assert _names(saved) == _names(source)
    for name in filter(_is_frame_part, _names(source)):
        assert _part(saved, name) == _part(source, name), name
    before = {(r.id, r.type) for r in SourcePackage.from_bytes(source).get_relationships(SLIDE)}
    after = {(r.id, r.type) for r in SourcePackage.from_bytes(saved).get_relationships(SLIDE)}
    assert after == before


SLIDE = "ppt/slides/slide1.xml"


@pytest.mark.parametrize("kind", SOURCES)
def test_copied_chart_and_smartart_own_copies_of_their_parts(kind: str) -> None:
    source = SOURCES[kind]()
    pres = read_pptx(source)
    twin = _frame(pres).clone()
    twin.id = "twin"
    pres.slides[0].shapes.append(twin)
    saved = write_pptx(pres)
    _assert_no_dangling_rels(saved)
    package = SourcePackage.from_bytes(saved)
    added = {n for n in _names(saved) - _names(source) if not n.endswith(".rels")}
    originals = {n for n in _names(source) if _is_frame_part(n) and not n.endswith(".rels")}
    assert len(added) == len(originals)
    for name in added:
        original = name.replace("_2.", ".")
        assert original in originals
        assert package.get_content_type(name) == package.get_content_type(original)
        if "/data" not in name:
            assert _part(saved, name) == _part(source, original)
    if kind == "smartart_with_drawing":
        rels = {r.id: r.target for r in package.get_relationships(SLIDE)}
        data = ET.fromstring(_part(saved, "ppt/diagrams/data1_2.xml"))
        ext = next(el for el in data.iter() if el.tag.endswith("}dataModelExt"))
        assert rels[ext.get("relId")].endswith("drawing1_2.xml")
    assert [bool(s.is_chart or s.sa) for s in read_pptx(saved).slides[0].shapes].count(True) == 2


@pytest.mark.parametrize("kind", SOURCES)
def test_duplicated_slide_before_the_original_leaves_it_alone(kind: str) -> None:
    source = SOURCES[kind]()
    pres = read_pptx(source)
    twin = copy.deepcopy(pres.slides[0])
    twin.id = "twin_slide"
    twin.pres_slide_id = None
    pres.slides.insert(0, twin)
    saved = write_pptx(pres)
    _assert_no_dangling_rels(saved)
    for name in filter(_is_frame_part, _names(source)):
        assert _part(saved, name) == _part(source, name), name
    owners = [
        {r.target for r in SourcePackage.from_bytes(saved).get_relationships(part)}
        for part in (SLIDE, "ppt/slides/slide2.xml")
    ]
    assert not {t for t in owners[0] & owners[1] if "charts" in t or "diagrams" in t}


@pytest.mark.parametrize("kind", SOURCES)
def test_frame_moved_to_a_new_deck_brings_its_parts(kind: str) -> None:
    source = SOURCES[kind]()
    deck = Presentation()
    slide = deck.add_slide(layout="blank")
    slide.shapes.append(copy.deepcopy(_frame(read_pptx(source))))
    saved = write_pptx(deck)
    _assert_no_dangling_rels(saved)
    wanted = {_part(source, n) for n in _names(source) if _is_frame_part(n) and "/data" not in n}
    wanted = {data for data in wanted if b"<Relationships" not in data}
    assert wanted <= {_part(saved, n) for n in _names(saved)}


def test_edited_smartart_is_written_from_the_model() -> None:
    pres = read_pptx(SMARTART)
    shape = _frame(pres)
    shape.sa["items"] = [{"id": "a", "text": "Edited node"}]
    saved = write_pptx(pres)
    data = [n for n in _names(saved) if n.startswith("ppt/diagrams/data_diag_")]
    assert len(data) == 1
    assert b"Edited node" in _part(saved, data[0])
    assert _frame(read_pptx(saved)).sa["items"][0]["text"] == "Edited node"


def test_undone_smartart_edit_counts_as_untouched() -> None:
    pres = read_pptx(SMARTART)
    _add_textbox(pres)
    shape = _frame(pres)
    before = copy.deepcopy(shape.sa)
    shape.sa["items"] = [{"id": "a", "text": "Edited node"}]
    shape.sa = before
    assert _names(write_pptx(pres)) == _names(SMARTART.read_bytes())


def test_resized_smartart_keeps_its_content_but_not_the_old_drawing() -> None:
    source = _with_drawing()
    pres = read_pptx(source)
    shape = _frame(pres)
    shape.w *= 1.5
    saved = write_pptx(pres)
    _assert_no_dangling_rels(saved)
    rels = SourcePackage.from_bytes(saved).get_relationships(SLIDE)
    assert not [r for r in rels if r.type == REL_DRAWING]
    assert b"dataModelExt" not in _part(saved, "ppt/diagrams/data1_2.xml")
    assert _part(saved, "ppt/diagrams/layout1_2.xml") == _part(source, "ppt/diagrams/layout1.xml")


def _scatter_xml(chart: ChartData) -> ET.Element:
    return ET.fromstring(chart_to_xml(chart).encode("utf-8"))


def test_edited_scatter_chart_keeps_one_colour_name_and_numeric_x_axis() -> None:
    pres = read_pptx(SCATTER)
    shape = _frame(pres)
    chart = ChartData.from_dict(shape.chart)
    chart.series[0].vals[0] = 5.5
    shape.chart = chart.to_dict()
    saved = write_pptx(pres)
    root = ET.fromstring(_part(saved, "ppt/charts/chart2.xml"))
    assert root.find(".//c:scatterChart/c:varyColors", NS).get("val") == "0"
    assert root.findtext(".//c:ser/c:tx//c:v", None, NS) == "Sales"
    assert root.find(".//c:catAx", NS) is None
    assert [a.find("c:axPos", NS).get("val") for a in root.findall(".//c:valAx", NS)] == ["b", "l"]
    again = ChartData.from_dict(_frame(read_pptx(saved)).chart)
    assert again.series[0].vals[0] == 5.5
    assert again.series[0].xs == [1.0, 2.0, 3.0, 4.0]


@pytest.mark.parametrize("kind", ["scatter", "bubble"])
def test_scatter_axis_bounds_and_marker_round_trip(kind: str) -> None:
    series = SeriesData(
        name="Sales", vals=[1.0, 2.0], xs=[0.5, 4.5], marker={"sym": "diamond", "size": 7.0}
    )
    axes = {"c": {"min": 0.0, "max": 12345678.0, "major": 0.5}, "v": {"min": -2.0, "max": 8.0}}
    chart = ChartData(kind=kind, series=[series], ax=axes)
    root = _scatter_xml(chart)
    scaling = root.find(".//c:valAx/c:scaling", NS)
    assert [el.tag.rsplit("}")[-1] for el in scaling] == ["orientation", "max", "min"]
    again = parse_chart_xml(chart_to_xml(chart))
    for key, wanted in axes.items():
        assert {name: again.ax[key][name] for name in wanted} == wanted
    if kind == "scatter":
        assert again.series[0].marker == series.marker
