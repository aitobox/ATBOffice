# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1327: picture bullets (``a:buBlip``) are shown and saved."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.text import BulletInfo
from atboffice.modules.presentation.views.shape_clipboard import shapes_from_mime, shapes_to_mime
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from tests.presentation.pptx_r9_helpers import NS, SLIDE, add_textbox, fixture, load, part, save

DECK = "tdf114913"
RELS = "ppt/slides/_rels/slide1.xml.rels"
BU_BLIP = '<a:buBlip><a:blip r:embed="rId2"/></a:buBlip>'


def _paragraph(pres):
    (shape,) = [s for s in pres.slides[0].shapes if s.text and s.text.plain_text == "Test"]
    return shape.text.paragraphs[0]


def _changed(old: str, new: str, name: str = SLIDE, extra: dict[str, str] | None = None) -> bytes:
    """The deck with ``old`` replaced in the part ``name`` and parts of ``extra`` replaced."""
    out = io.BytesIO()
    with zipfile.ZipFile(fixture(DECK)) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.namelist():
            data = src.read(item)
            if item == name:
                assert old.encode() in data
                data = data.replace(old.encode(), new.encode(), 1)
            for part_name, text in (extra or {}).items():
                if item == part_name:
                    data = data.replace(b"</Relationships>", text.encode() + b"</Relationships>")
            dst.writestr(item, data)
    return out.getvalue()


def _picture_of(deck: bytes) -> bytes:
    """The picture the first ``a:buBlip`` of the slide names."""
    blip = part(deck).find(".//a:buBlip/a:blip", NS)
    rid = blip.get(f"{{{NS['r']}}}embed")
    (target,) = [r.get("Target") for r in part(deck, RELS) if r.get("Id") == rid]
    with zipfile.ZipFile(io.BytesIO(deck)) as zf:
        return zf.read("ppt/" + target.removeprefix("../"))


def _red(image) -> list[tuple[int, int]]:
    return [
        (x, y)
        for x in range(60, 400)
        for y in range(150, 280)
        if image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 80
    ]


def _render(pres):
    return render_slide_high_fidelity(pres.slides[0], pres, 1280, 720)


def test_the_bullet_is_saved_with_its_picture(qapp) -> None:
    with zipfile.ZipFile(fixture(DECK)) as zf:
        original = zf.read("ppt/media/image1.png")
    pres = load(DECK)
    add_textbox(pres)
    deck = save(pres)
    assert _picture_of(deck) == original
    p_pr = part(deck).find(".//a:buBlip", NS).getparent()
    assert p_pr.find("a:buChar", NS) is None
    again = read_pptx(io.BytesIO(deck))
    assert _paragraph(again).props["bu"] == _paragraph(pres).props["bu"]


def test_the_red_square_stands_on_the_line_beside_the_text(qapp) -> None:
    red = _red(_render(load(DECK)))
    xs, ys = [x for x, _ in red], [y for _, y in red]
    # PowerPoint 2010 shows a square of 19 to 20 pt at the left inset.
    assert max(xs) - min(xs) + 1 == pytest.approx(26, abs=2)
    assert max(ys) - min(ys) + 1 == pytest.approx(26, abs=2)
    assert min(xs) == pytest.approx(98, abs=2)


@pytest.mark.parametrize(
    ("size", "height"), [('<a:buSzPct val="50000"/>', 13), ('<a:buSzPts val="1400"/>', 13)]
)
def test_a_size_of_its_own_is_shown_and_saved(qapp, size, height) -> None:
    pres = read_pptx(io.BytesIO(_changed(BU_BLIP, size + BU_BLIP)))
    ys = [y for _, y in _red(_render(pres))]
    assert max(ys) - min(ys) + 1 == pytest.approx(height, abs=1)
    tag = size[3:10].strip()
    saved = part(save(pres)).find(f".//a:{tag}", NS)
    assert f'val="{saved.get("val")}"' in size
    assert saved.getnext().tag.endswith("buBlip")


def test_the_bullet_of_the_master_is_inherited(qapp) -> None:
    rel = (
        '<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/image" Target="../media/image1.png"/>'
    )
    master = "ppt/slideMasters/slideMaster1.xml"
    deck = _changed(
        '<a:buFont typeface="Arial" panose="020B0604020202020204" pitchFamily="34" charset="0"/>'
        '<a:buChar char="•"/>',
        BU_BLIP.replace("rId2", "rId99"),
        master,
        {"ppt/slideMasters/_rels/slideMaster1.xml.rels": rel},
    )
    source = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(deck)) as src, zipfile.ZipFile(source, "w") as dst:
        for item in src.namelist():
            data = src.read(item)
            if item == SLIDE:
                data = data.replace(BU_BLIP.encode(), b"")
            dst.writestr(item, data)
    pres = read_pptx(io.BytesIO(source.getvalue()))
    assert _paragraph(pres).props["bu"]["t"] == "blip"
    assert _red(_render(pres))
    add_textbox(pres)
    assert _picture_of(save(pres))


def test_a_picture_that_is_missing_leaves_the_inherited_bullet(qapp) -> None:
    pres = read_pptx(io.BytesIO(_changed('r:embed="rId2"', 'r:embed="rId77"')))
    assert _paragraph(pres).props["bu"]["t"] == "char"


def test_editing_the_text_keeps_the_bullet(qapp) -> None:
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem

    pres = load(DECK)
    (shape,) = [s for s in pres.slides[0].shapes if s.text and s.text.plain_text == "Test"]
    before = dict(shape.text.paragraphs[0].props["bu"])
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    editor.textCursor().insertText("ing")
    para = editor.to_text_body().paragraphs[0]
    assert para.runs[0].text == "Testing"
    assert para.props["bu"] == before
    editor.set_bullet_type("char", "•")
    assert editor.to_text_body().paragraphs[0].props["bu"]["t"] == "char"


def test_a_copied_shape_takes_the_picture_along(qapp) -> None:
    pres = load(DECK)
    shapes = [s for s in pres.slides[0].shapes if s.text and s.text.plain_text == "Test"]
    other = load("tdf89064")
    clip = shapes_from_mime(shapes_to_mime(shapes, pres, pres.slides[0]), other)
    pic = clip.shapes[0].text.paragraphs[0].props["bu"]["pic"]
    assert other.props["_media_map"][pic["media"]]


def test_the_model_keeps_the_picture() -> None:
    pic = {"media": "ppt/media/image1.png", "xml": "<x/>", "pct": 0.5}
    assert BulletInfo.from_dict(BulletInfo(type="blip", pic=pic).to_dict()).pic == pic
    assert BulletInfo.from_dict({"t": "char", "ch": "•", "pic": pic}).pic is None


def test_no_critical_part_is_lost(qapp) -> None:
    pres = load(DECK)
    add_textbox(pres)
    with zipfile.ZipFile(fixture(DECK)) as zf:
        kept = {n for n in zf.namelist() if n.startswith("ppt/") and not n.endswith("/")}
    with zipfile.ZipFile(io.BytesIO(save(pres))) as zf:
        assert kept <= set(zf.namelist())
