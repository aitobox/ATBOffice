# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Phonetic guides, Asian layout, Chinese conversion and w14 effects without a window (#929)."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.writer.io.clipboard_fragment import fragment_text
from atboffice.modules.writer.io.clipboard_html import paragraph_html
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.io.html_io import write_html
from atboffice.modules.writer.layout.portions import decompose_paragraph_to_portions
from atboffice.modules.writer.models import text_effects as fx
from atboffice.modules.writer.models.asian_layout import EqItem, parse_eq
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    RubyItem,
    Story,
    TextItem,
    plain_text,
    plen,
)
from atboffice.modules.writer.models.properties import RevisionStamp, RunProperties
from atboffice.modules.writer.models.styles import Style
from atboffice.vfs import etree as ET
from tests.writer.quire_command_helpers import Quire

NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{NS}}}"


def _range(start: int, end: int, para: int = 0) -> dict:
    return {"start": [para, start], "end": [para, end]}


def _xml(doc: Document) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc))) as z:
        return ET.fromstring(z.read("word/document.xml"))


def _reread(doc: Document) -> Document:
    return read_docx(io.BytesIO(write_docx(doc)))


def _para(doc: Document, index: int = 0) -> Paragraph:
    return doc.main.blocks[index]


def _kinds(doc: Document) -> list[str]:
    return [r.t for r in _para(doc).runs]


# -- phonetic guide ---------------------------------------------------------------------


def test_phonetic_guide_is_added_saved_edited_and_undone() -> None:
    q = Quire("学拼音吧")
    guides = [["拼", "pīn"], ["音", "yīn"]]
    q.ok("quire.text.phonetic_guide", range=_range(1, 3), guides=guides, alignment="center")
    assert q.texts() == ["学拼音吧"]
    back = _reread(q.doc)
    rubies = [r for r in _para(back).runs if isinstance(r, RubyItem)]
    assert [(r.base, r.rt, r.pr["rubyAlign"], r.pr["hps"]) for r in rubies] == [
        ("拼", "pīn", "center", "12"),
        ("音", "yīn", "center", "12"),
    ]
    # A guide over the guided text replaces it; an empty reading takes one away.
    q.ok("quire.text.phonetic_guide", range=_range(1, 3), guides=[["拼音", "pīnyīn"]])
    assert _kinds(q.doc) == ["text", "ruby", "text"]
    q.ok("quire.text.phonetic_guide", range=_range(1, 2), guides=[["拼音", ""]])
    assert (_kinds(q.doc), q.texts()) == (["text"], ["学拼音吧"])
    q.session.history.undo()
    assert _kinds(q.doc) == ["text", "ruby", "text"]


def test_phonetic_guide_refuses_other_text() -> None:
    q = Quire("拼音", "第二段")
    assert q.error("quire.text.phonetic_guide", range=_range(0, 2), guides=[["拼", "pīn"]])
    assert q.error("quire.text.phonetic_guide", range=_range(1, 1), guides=[])
    across = {"start": [0, 0], "end": [1, 1]}
    assert q.error("quire.text.phonetic_guide", range=across, guides=[["拼音第", "x"]])
    assert q.texts() == ["拼音", "第二段"]


def test_wide_reading_makes_room() -> None:
    q = Quire("装")
    q.ok("quire.text.phonetic_guide", range=_range(0, 1), guides=[["装", "zhuāng"]], size=12)
    (portion,) = decompose_paragraph_to_portions(_para(q.doc), q.doc)
    assert portion.width > 1.5 * portion.font_size


# -- enclosed and combined characters ---------------------------------------------------


@pytest.mark.parametrize(
    ("shape", "symbol"),
    [("circle", "○"), ("square", "□"), ("triangle", "△"), ("diamond", "◇")],
)
@pytest.mark.parametrize("enlarge", [True, False])
def test_enclosed_character_is_a_word_eq_field(shape: str, symbol: str, enlarge: bool) -> None:
    q = Quire("甲乙丙")
    q.ok("quire.text.enclose", range=_range(1, 2), enclosure=shape, enlarge=enlarge)
    root = _xml(q.doc)
    code = "".join(e.text for e in root.iter(f"{W}instrText"))
    assert code == f"eq \\o\\ac({symbol},乙)"
    assert [e.get(f"{W}fldCharType") for e in root.iter(f"{W}fldChar")] == ["begin", "end"]
    back = _para(_reread(q.doc))
    assert [type(r).__name__ for r in back.runs] == ["TextItem", "EqItem", "TextItem"]
    assert (plain_text(back), plen(back)) == ("甲乙丙", 3)
    eq = back.runs[1].layout()
    sizes = [back.runs[1].props_at(part.at).sz for part in (eq.first, eq.second)]
    assert sizes[0] > sizes[1] and (12.0 in sizes)
    q.ok("quire.text.enclose", range=_range(1, 2), enclosure="none")
    assert _kinds(q.doc) == ["text"] and q.texts() == ["甲乙丙"]


def test_enclose_inserts_typed_text_and_checks_it() -> None:
    q = Quire("甲")
    q.ok("quire.text.enclose", range=_range(1, 1), text="12")
    assert q.texts() == ["甲12"] and plen(_para(q.doc)) == 2
    for text in ("", "甲乙", "123", ",", "("):
        assert q.error("quire.text.enclose", range=_range(1, 1), text=text), text


def test_combined_characters_round_trip_and_come_apart() -> None:
    q = Quire("前合并字符后")
    q.ok("quire.text.combine_characters", range=_range(1, 5))
    back = _para(_reread(q.doc))
    eq = back.runs[1].layout()
    assert (eq.kind, eq.first.text, eq.second.text) == ("combine", "合并", "字符")
    assert eq.first.rise > 0 > eq.second.rise
    q.ok("quire.text.combine_characters", range=_range(1, 2), remove=True)
    assert q.texts() == ["前合并字符后"] and _kinds(q.doc) == ["text"]
    assert q.error("quire.text.combine_characters", range=_range(0, 1))
    assert Quire("一二三四五六七").error("quire.text.combine_characters", range=_range(0, 7))


@pytest.mark.parametrize(
    "code",
    ["EQ \\f(1,2)", "eq \\o\\ac(○)", "eq \\o\\ac(X,a)", "eq \\o\\ac(○,\\f(1,2))", "PAGE", ""],
)
def test_other_eq_fields_are_left_alone(code: str) -> None:
    assert parse_eq(code) is None


def _field(code: str, extra: str = "", attrs: str = "") -> bytes:
    def run(inner: str) -> str:
        return f"<w:r>{inner}</w:r>"

    body = (
        "<w:p>"
        + run(f'<w:fldChar w:fldCharType="begin"{attrs}/>')
        + run(f'<w:instrText xml:space="preserve">{code}</w:instrText>')
        + extra
        + run('<w:fldChar w:fldCharType="end"/>')
        + "</w:p><w:sectPr/>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_docx(Document()))) as src, zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                xml = f'<w:document xmlns:w="{NS}"><w:body>{body}</w:body></w:document>'
                data = xml.encode()
            z.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize(
    ("code", "extra", "attrs"),
    [
        ("eq \\f(1,2)", "", ""),
        (
            "eq \\o\\ac(○,1)",
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>',
            "",
        ),
        ("eq \\o\\ac(○,1)", "", ' w:fldLock="1"'),
    ],
    ids=("fraction", "with result", "locked"),
)
def test_eq_fields_quire_cannot_draw_stay_fields(code: str, extra: str, attrs: str) -> None:
    doc = read_docx(io.BytesIO(_field(code, extra, attrs)))
    assert not any(isinstance(r, EqItem) for r in _para(doc).runs)
    root = _xml(doc)
    assert "".join(e.text for e in root.iter(f"{W}instrText")) == code
    begin = next(root.iter(f"{W}fldChar"))
    assert (begin.get(f"{W}fldLock") == "1") is bool(attrs)


# -- two lines in one, fit text ---------------------------------------------------------


def test_two_lines_in_one_round_trips_and_takes_half_the_width() -> None:
    q = Quire("前双行合一后")
    q.ok("quire.text.two_lines_in_one", range=_range(1, 5), brackets="square")
    back = _reread(q.doc)
    layout = _para(back).runs[1].r_pr.ea_layout
    assert (layout["combine"], layout["combineBrackets"]) == ("1", "square")
    portions = decompose_paragraph_to_portions(_para(back), back)
    (block,) = [po for po in portions if po.pieces]
    assert [p.text for p in block.pieces] == ["[", "双行", "合一", "]"]
    assert (block.text, block.length, block.char_offset) == ("双行合一", 4, 1)
    plain = decompose_paragraph_to_portions(_para(Quire("双行合一").doc), Document())
    assert block.width < sum(po.width for po in plain)
    q.ok("quire.text.two_lines_in_one", range=_range(1, 5), remove=True)
    assert all(r.r_pr.ea_layout is None for r in _para(q.doc).runs)


def test_fit_text_fills_the_width() -> None:
    q = Quire("前调整宽度后")
    q.ok("quire.text.fit_width", range=_range(1, 5), width=100)
    back = _reread(q.doc)
    fit = _para(back).runs[1].r_pr.fit_text
    assert fit["val"] == "2000"
    portions = decompose_paragraph_to_portions(_para(back), back)
    assert sum(po.width for po in portions if po.text in "调整宽度") == pytest.approx(100.0)
    q.ok("quire.text.fit_width", range=_range(1, 5))
    assert all(r.r_pr.fit_text is None for r in _para(q.doc).runs)


# -- tracked changes, other formats -----------------------------------------------------


def test_tracked_layout_is_an_insertion_and_a_deletion() -> None:
    q = Quire("甲乙丙")
    q.ok("quire.review.track_changes", enabled=True)
    q.ok("quire.text.enclose", range=_range(1, 2))
    runs = _para(q.doc).runs
    marks = [(r.t, bool(r.r_pr.ins), bool(r.r_pr.del_rev)) for r in runs]
    assert marks == [
        ("text", False, False),
        ("text", False, True),
        ("eq", True, False),
        ("text", False, False),
    ]
    assert _reread(q.doc).main.blocks[0].runs[2].r_pr.ins is not None
    q.ok("quire.review.resolve_all", action="reject")
    assert q.texts() == ["甲乙丙"] and _kinds(q.doc) == ["text"]


def test_other_formats_keep_the_characters() -> None:
    q = Quire("甲乙丙")
    q.ok("quire.text.enclose", range=_range(0, 1))
    q.ok("quire.text.phonetic_guide", range=_range(1, 2), guides=[["乙", "yǐ"]])
    assert fragment_text(q.doc.main.blocks) == "甲乙丙"
    html = write_html(q.doc)
    assert "<ruby>乙<rt>yǐ</rt></ruby>" in html and "甲" in html


# -- Chinese conversion -----------------------------------------------------------------


def test_convert_selection_keeps_formatting_and_the_rest() -> None:
    doc = Document()
    bold = RunProperties(b=True)
    doc.main.blocks = [Paragraph(runs=[TextItem("汉字转"), TextItem("换汉字", bold)])]
    q = Quire(doc=doc)
    assert q.ok("quire.text.convert_chinese", to="traditional", range=_range(0, 4))["changed"]
    assert q.texts() == ["漢字轉換汉字"]
    assert [(r.text, r.r_pr.b) for r in _para(q.doc).runs] == [
        ("漢字轉", False),
        ("換汉字", True),
    ]
    q.session.history.undo()
    assert q.texts() == ["汉字转换汉字"]


def test_convert_everything_reaches_headers_and_guides() -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("头发"), RubyItem(base="发", rt="fà")])]
    doc.hf["rId9"] = Story(blocks=[Paragraph(runs=[TextItem("页眉")])])
    q = Quire(doc=doc)
    q.ok("quire.text.convert_chinese", to="traditional", everything=True)
    assert plain_text(_para(q.doc)).startswith("頭髮")
    assert plain_text(q.doc.hf["rId9"].blocks[0]) == "頁眉"
    q.ok("quire.text.convert_chinese", to="simplified", everything=True)
    assert plain_text(_para(q.doc)) == "头发发"
    assert q.ok("quire.text.convert_chinese", to="simplified", everything=True)["changed"] == 0
    assert q.error("quire.text.convert_chinese", to="simplified", range=_range(1, 1))


# -- w14 text effects -------------------------------------------------------------------


def test_w14_markup_survives_with_the_order_word_wants() -> None:
    ligatures = f'<w14:ligatures xmlns:w14="{fx.NS_W14}" w14:val="all"/>'
    w14 = {
        "ligatures": ligatures,
        "textOutline": fx.outline_xml("#FF0000", 0.75),
        "shadow": fx.shadow_xml(
            {"blur": 4.0, "dist": 3.0, "angle": 45.0, "color": "#000000", "alpha": 0.4}
        ),
    }
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("A", RunProperties(w14=w14, b=True))])]
    root = _xml(doc)
    r_pr = next(r for r in root.iter(f"{W}rPr") if r.getparent().tag == f"{W}r")
    names = [ET.QName(c).localname for c in r_pr]
    assert names[-3:] == ["shadow", "textOutline", "ligatures"] and names[0] == "b"
    assert "w14" in root.get(
        "{http://schemas.openxmlformats.org/markup-compatibility/2006}Ignorable"
    )
    back = _para(_reread(doc)).runs[0].r_pr
    assert back.w14 == w14
    effects = fx.text_effects(back.w14)
    assert effects["line"] == {"color": "#FF0000", "alpha": 1.0, "width": 0.75}
    assert effects["shadow"]["alpha"] == pytest.approx(0.4)
    assert effects["shadow"]["angle"] == pytest.approx(45.0)
    assert set(effects) == {"line", "shadow"}


def test_plain_w14_colour_is_not_an_effect() -> None:
    fill = (
        f'<w14:textFill xmlns:w14="{fx.NS_W14}"><w14:solidFill>'
        '<w14:srgbClr w14:val="FF0000"/></w14:solidFill></w14:textFill>'
    )
    assert fx.text_effects({"textFill": fill}) == {}
    assert fx.text_effects({"glow": "<broken"}) == {}
    assert fx.text_effects(None) == {}


FILL = (
    f'<w14:textFill xmlns:w14="{fx.NS_W14}"><w14:solidFill>'
    '<w14:srgbClr w14:val="FF0000"/></w14:solidFill></w14:textFill>'
)
GLOW = fx.glow_xml({"rad": 3.0, "color": "#123456", "alpha": 0.5})


def test_w14_comes_before_a_tracked_format_change_and_inside_it() -> None:
    old = {"b": True, "w14": {"glow": GLOW}}
    props = RunProperties(w14={"textFill": FILL, "glow": GLOW}, i=True)
    props.chg = RevisionStamp(author="Li", old=old)
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("A", props)])]
    r_pr = next(r for r in _xml(doc).iter(f"{W}rPr") if r.getparent().tag == f"{W}r")
    names = [ET.QName(c).localname for c in r_pr]
    assert names[-3:] == ["glow", "textFill", "rPrChange"]
    assert _para(_reread(doc)).runs[0].r_pr.chg.old["w14"] == {"glow": GLOW}


def test_effects_of_a_paragraph_mark_and_a_style_are_saved() -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("A")], r_pr=RunProperties(w14={"glow": GLOW}))]
    doc.styles["Glow"] = Style(id="Glow", name="Glow", r_pr=RunProperties(w14={"glow": GLOW}))
    back = _reread(doc)
    assert _para(back).r_pr.w14 == {"glow": GLOW}
    assert back.styles["Glow"].r_pr.w14 == {"glow": GLOW}


def test_a_new_colour_replaces_the_w14_fill_only() -> None:
    q = Quire("A")
    _para(q.doc).runs[0].r_pr = RunProperties(w14={"textFill": FILL, "glow": GLOW})
    q.ok("quire.format.run", range=_range(0, 1), color="0000FF")
    assert _para(q.doc).runs[0].r_pr.w14 == {"glow": GLOW}


def test_sizes_follow_the_style() -> None:
    q = Quire("国家大事")
    q.doc.styles["Big"] = Style(id="Big", name="Big", r_pr=RunProperties(sz=20.0, sz_explicit=True))
    _para(q.doc).p_pr.style = "Big"
    q.ok("quire.text.enclose", range=_range(0, 1))
    q.ok("quire.text.phonetic_guide", range=_range(1, 2), guides=[["家", "jiā"]])
    q.ok("quire.text.combine_characters", range=_range(2, 4))
    ring, guide, pair = _para(q.doc).runs
    eq = ring.layout()
    assert (ring.props_at(eq.first.at).sz, ring.props_at(eq.second.at).sz) == (30.0, 20.0)
    assert (guide.pr["hps"], guide.pr["hpsBaseText"], guide.base_r_pr.sz) == ("20", "40", 20.0)
    assert pair.props_at(pair.layout().first.at).sz == 10.0


def test_enclosed_and_guided_characters_can_be_formatted() -> None:
    q = Quire("国家大事")
    q.ok("quire.text.enclose", range=_range(0, 1))
    q.ok("quire.text.phonetic_guide", range=_range(1, 2), guides=[["家", "jiā"]])
    q.ok("quire.text.combine_characters", range=_range(2, 4))
    before = _para(q.doc).runs[2].layout().first.rise
    assert q.ok("quire.format.run", range=_range(0, 3), size=24, bold=True, color="FF0000")["runs"]
    ring, guide, pair = _para(_reread(q.doc)).runs
    eq = ring.layout()
    assert (ring.props_at(eq.first.at).sz, ring.props_at(eq.second.at).sz) == (36.0, 24.0)
    assert ring.r_pr.color == "#FF0000" and ring.r_pr.b
    assert (guide.base_r_pr.sz, guide.rt_r_pr.sz, guide.pr["hps"]) == (24.0, 12.0, "24")
    assert pair.props_at(pair.layout().first.at).sz == 12.0
    assert pair.layout().first.rise == 2 * before


def test_two_lines_are_a_tracked_format_change() -> None:
    q = Quire("双行合一")
    q.ok("quire.review.track_changes", enabled=True)
    q.ok("quire.text.two_lines_in_one", range=_range(0, 4))
    assert _para(_reread(q.doc)).runs[0].r_pr.chg is not None
    q.ok("quire.review.resolve_all", action="reject")
    assert _para(q.doc).runs[0].r_pr.ea_layout is None


def test_conversion_and_html_clipboard_reach_the_new_characters() -> None:
    q = Quire("国家大事")
    q.ok("quire.text.enclose", range=_range(0, 1))
    q.ok("quire.text.phonetic_guide", range=_range(1, 2), guides=[["家", "jiā"]])
    q.ok("quire.text.convert_chinese", to="traditional", everything=True)
    assert q.texts() == ["國家大事"]
    copied = paragraph_html(_para(q.doc))
    assert "國" in copied and "<ruby>" in copied and "jiā</rt>" in copied
