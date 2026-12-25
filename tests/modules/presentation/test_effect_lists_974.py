# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#974: effects Lectern does not model stay on shapes and text when a slide is edited."""

from __future__ import annotations

import copy
import io
import zipfile
from collections import Counter
from pathlib import Path

import pytest

from atboffice.drawing.effect_list import (
    EFFECT_ORDER,
    NS_A,
    effects_from_dict,
    merged_effects_xml,
    read_effects,
)
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shadow, Shape
from atboffice.modules.presentation.models.text import TextBody, TextRun
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[2] / "docs" / "powerpoint" / "craft"
TEXT = CRAFT / "openxml-sdk__4d9d00ccc894__Text_withEffects_200chars.pptx"
SHAPES = CRAFT / "openxml-sdk__58d2a602d089__AutoShapes_3D_Bevel_Reflection.pptx"
SLIDE = "ppt/slides/slide1.xml"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_XMLNS = f'xmlns:a="{NS_A}" xmlns:p="{_P}"'
_CLR = '<a:srgbClr val="112233"><a:alpha val="40000"/></a:srgbClr>'
_BODIES = {
    "blur": '<a:blur rad="12700"/>',
    "fillOverlay": f'<a:fillOverlay blend="over"><a:solidFill>{_CLR}</a:solidFill></a:fillOverlay>',
    "glow": f'<a:glow rad="63500">{_CLR}</a:glow>',
    "innerShdw": f'<a:innerShdw blurRad="63500" dist="50800" dir="2700000">{_CLR}</a:innerShdw>',
    "outerShdw": f'<a:outerShdw blurRad="50800" dist="38100" dir="2700000">{_CLR}</a:outerShdw>',
    "prstShdw": f'<a:prstShdw prst="shdw13" dist="53882" dir="13500000">{_CLR}</a:prstShdw>',
    "reflection": '<a:reflection blurRad="6350" stA="50000" endPos="35000" dir="5400000"/>',
    "softEdge": '<a:softEdge rad="63500"/>',
}
ALL = "<a:effectLst>" + "".join(_BODIES[name] for name in EFFECT_ORDER) + "</a:effectLst>"


def _slide(data: bytes) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return ET.fromstring(zf.read(SLIDE))


def _counts(data: bytes) -> Counter[str]:
    names = (ET.QName(el).localname for el in _slide(data).iter(f"{{{NS_A}}}*"))
    return Counter(name for name in names if name in EFFECT_ORDER)


def _with_shapes(xml: str) -> bytes:
    """The shapes fixture with ``xml`` at the end of its shape tree."""
    out = io.BytesIO()
    with zipfile.ZipFile(SHAPES) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == SLIDE:
                data = data.replace(b"</p:spTree>", xml.encode() + b"</p:spTree>")
            dst.writestr(name, data)
    return out.getvalue()


def _sp(name: str, props: str, text: str = "") -> str:
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="90" name="{name}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr>'
        '<a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{props}</p:spPr>{text}</p:sp>'
    )


def _edit(pres: Presentation) -> None:
    shape = Shape(id="new_box", type="text", x=10, y=10, text=TextBody.from_text("Unrelated"))
    pres.slides[0].shapes.append(shape)


def _named(pres: Presentation, name: str) -> Shape:
    return next(s for s in pres.slides[0].shapes if s.name == name)


def _effect_names(root: ET.Element, name: str, path: str) -> list[str]:
    props = next(
        el.getparent().getparent() for el in root.iter(f"{{{_P}}}cNvPr") if el.get("name") == name
    )
    found = props.find(path, {"a": NS_A, "p": _P})
    return [ET.QName(el).localname for el in found] if found is not None else []


@pytest.mark.parametrize("fixture", [TEXT, SHAPES], ids=["text", "shapes"])
def test_effects_of_the_corpus_survive_unrelated_edits(fixture: Path) -> None:
    data = fixture.read_bytes()
    before = _counts(data)
    assert before["reflection"] >= 4
    for _round in range(2):
        pres = read_pptx(data)
        _edit(pres)
        data = write_pptx(pres)
        after = _counts(data)
        assert all(after[name] >= count for name, count in before.items())


def test_shape_and_text_effects_keep_schema_order() -> None:
    text = (
        "<p:txBody><a:bodyPr/><a:p>"
        f'<a:r><a:rPr lang="en-US" u="dbl"><a:solidFill><a:srgbClr val="FF0000"/>'
        f"</a:solidFill>{ALL}"
        '<a:latin typeface="Arial"/></a:rPr><a:t>One</a:t></a:r>'
        f"<a:br><a:rPr>{ALL}</a:rPr></a:br>"
        f'<a:endParaRPr lang="en-US" sz="1200">{ALL}</a:endParaRPr></a:p></p:txBody>'
    )
    pres = read_pptx(_with_shapes(_sp("Full", ALL, text)))
    _edit(pres)
    root = _slide(write_pptx(pres))
    order = list(EFFECT_ORDER)
    assert _effect_names(root, "Full", "p:spPr/a:effectLst") == order
    assert _effect_names(root, "Full", ".//a:r/a:rPr/a:effectLst") == order
    assert _effect_names(root, "Full", ".//a:br/a:rPr/a:effectLst")
    assert "reflection" in _effect_names(root, "Full", ".//a:endParaRPr/a:effectLst")
    run = next(el for el in root.iter(f"{{{NS_A}}}rPr") if el.get("u") == "dbl")
    names = [ET.QName(el).localname for el in run]
    assert names.index("solidFill") < names.index("effectLst") < names.index("latin")


def test_changed_shadow_and_glow_join_the_kept_effects() -> None:
    pres = read_pptx(_with_shapes(_sp("Full", ALL)))
    shape = _named(pres, "Full")
    shape.glow = None
    shape.shadow = Shadow(color="#ABCDEF")
    root = _slide(write_pptx(pres))
    expected = [name for name in EFFECT_ORDER if name != "glow"]
    assert _effect_names(root, "Full", "p:spPr/a:effectLst") == expected
    assert root.find(f".//{{{NS_A}}}outerShdw/{{{NS_A}}}srgbClr[@val='ABCDEF']") is not None


def test_end_of_paragraph_effects_leave_its_other_formatting_alone() -> None:
    """``endParaRPr`` still follows the last run when only its effects are known."""
    pres = read_pptx(TEXT.read_bytes())
    para = pres.slides[0].shapes[0].text.paragraphs[0]  # type: ignore[union-attr]
    assert set(para.end_props) == {"fx"}
    _edit(pres)
    end = next(_slide(write_pptx(pres)).iter(f"{{{NS_A}}}endParaRPr"))
    assert end.get("b") == "1"
    assert end.find(f"{{{NS_A}}}effectLst/{{{NS_A}}}glow") is not None


def test_effects_of_groups_and_pictures_are_kept() -> None:
    soft = f"<a:effectLst>{_BODIES['softEdge']}</a:effectLst>"
    group = (
        '<p:grpSp><p:nvGrpSpPr><p:cNvPr id="91" name="G"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/>'
        f'<a:chOff x="0" y="0"/><a:chExt cx="914400" cy="914400"/></a:xfrm>{ALL}</p:grpSpPr>'
        f"{_sp('Kid', soft)}</p:grpSp>"
    )
    pres = read_pptx(_with_shapes(group))
    _edit(pres)
    root = _slide(write_pptx(pres))
    assert _effect_names(root, "G", "p:grpSpPr/a:effectLst") == list(EFFECT_ORDER)
    assert _effect_names(root, "Kid", "p:spPr/a:effectLst") == ["softEdge"]


def test_effects_survive_copies_and_text_editing(qapp) -> None:  # noqa: ANN001
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
    from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

    pres = read_pptx(TEXT.read_bytes())
    shape = pres.slides[0].shapes[1]
    run = shape.text.paragraphs[0].runs[0]  # type: ignore[union-attr]
    assert run.effects and set(run.effects) == {"reflection"}
    assert TextRun.from_dict(run.to_dict()) == run
    assert copy.deepcopy(shape).to_dict() == Shape.from_dict(shape.to_dict()).to_dict()
    item = ShapeGraphicsItem(shape)
    edited = ShapeTextEditorItem(item).to_text_body()
    assert edited.paragraphs[0].runs[0].effects == run.effects


def test_only_real_effects_are_taken_from_a_dict() -> None:
    xml = f'<a:softEdge xmlns:a="{NS_A}" rad="1"/>'
    assert effects_from_dict({"softEdge": xml}) == {"softEdge": xml}
    assert effects_from_dict({"glow": xml, "softEdge": "<broken", "x": "<x/>", "blur": 3}) is None
    assert effects_from_dict("softEdge") is None


def test_an_effect_with_a_picture_is_left_out(caplog) -> None:  # noqa: ANN001
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    overlay = (
        f'<p:spPr {_XMLNS} xmlns:r="{rel}"><a:effectLst><a:fillOverlay blend="over"><a:blipFill>'
        '<a:blip r:embed="rId9"/></a:blipFill></a:fillOverlay><!-- note --></a:effectLst></p:spPr>'
    )
    assert read_effects(ET.fromstring(overlay)) is None
    assert "fillOverlay" in caplog.text


def test_no_effects_write_no_list() -> None:
    assert merged_effects_xml({}, None) == ""
    assert read_effects(None) is None
