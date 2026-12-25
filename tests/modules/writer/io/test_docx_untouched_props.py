# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table, cell, font and bookmark details nobody edited survive a save (#957, #958)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    NoteRefItem,
    Paragraph,
    Story,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.properties import ShadingProperties
from atboffice.modules.writer.models.table import insert_rows
from atboffice.vfs import etree as ET
from atboffice.vfs.order import SCHEMA_ORDERS

CRAFT = Path(__file__).resolve().parents[3] / "docs" / "word" / "craft"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def body_of(data: bytes) -> Any:
    return ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))


def with_body(body: str) -> bytes:
    """A new document whose body is replaced with ``body``."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_docx(Document()))) as src, zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                data = (
                    f'<w:document xmlns:w="{W[1:-1]}"><w:body>{body}<w:sectPr/></w:body>'
                    "</w:document>"
                ).encode()
            z.writestr(name, data)
    return out.getvalue()


def table(tbl_pr: str = "", tc_pr: str = "") -> str:
    return (
        f"<w:tbl><w:tblPr>{tbl_pr}</w:tblPr><w:tblGrid><w:gridCol w:w='2000'/></w:tblGrid>"
        f"<w:tr><w:tc><w:tcPr>{tc_pr}</w:tcPr><w:p/></w:tc></w:tr></w:tbl><w:p/>"
    )


def attrs(el: Any) -> dict[str, str]:
    return {k.replace(W, ""): v for k, v in el.attrib.items()}


def values(root: Any, tag: str) -> list[dict[str, str]]:
    return [attrs(el) for el in root.iter(W + tag)]


@pytest.mark.parametrize(
    "width",
    [
        {"w": "0", "type": "auto"},
        {"w": "0", "type": "dxa"},
        {"w": "5000", "type": "pct"},
        {"w": "4321", "type": "dxa"},
    ],
)
def test_tbl_w_is_written_back(width: dict[str, str]) -> None:
    xml = f'<w:tblW w:w="{width["w"]}" w:type="{width["type"]}"/>'
    root = body_of(write_docx(read_docx(with_body(table(xml)))))
    assert values(root, "tblW") == [width]


def test_tbl_w_is_not_invented() -> None:
    root = body_of(write_docx(read_docx(with_body(table()))))
    assert values(root, "tblW") == []


def test_no_wrap_and_hide_mark_keep_their_state() -> None:
    on = body_of(write_docx(read_docx(with_body(table(tc_pr="<w:noWrap/><w:hideMark/>")))))
    assert values(on, "noWrap") == values(on, "hideMark") == [{}]
    off_xml = '<w:noWrap w:val="0"/><w:hideMark w:val="false"/>'
    off = body_of(write_docx(read_docx(with_body(table(tc_pr=off_xml)))))
    assert values(off, "noWrap") == values(off, "hideMark") == [{"val": "0"}]
    unset = body_of(write_docx(read_docx(with_body(table()))))
    assert values(unset, "noWrap") == values(unset, "hideMark") == []


def test_tc_pr_children_are_in_schema_order() -> None:
    tc_pr = (
        '<w:tcW w:w="2000" w:type="dxa"/><w:tcBorders><w:top w:val="single"/></w:tcBorders>'
        '<w:shd w:val="clear" w:color="auto" w:fill="auto"/><w:noWrap/>'
        '<w:tcMar><w:left w:w="20" w:type="dxa"/></w:tcMar><w:vAlign w:val="center"/><w:hideMark/>'
    )
    root = body_of(write_docx(read_docx(with_body(table(tc_pr=tc_pr)))))
    names = [ET.QName(el.tag).localname for el in next(root.iter(W + "tcPr"))]
    assert names == ["tcW", "tcBorders", "shd", "noWrap", "tcMar", "vAlign", "hideMark"]


def test_shd_reset_is_kept_until_the_person_clears_it() -> None:
    shd = '<w:shd w:val="clear" w:color="auto" w:fill="auto"/>'
    doc = read_docx(with_body(table(shd, shd)))
    want = {"val": "clear", "color": "auto", "fill": "auto"}
    assert values(body_of(write_docx(doc)), "shd") == [want, want]

    tbl = next(b for b in doc.main.blocks if isinstance(b, Table))
    tbl.rows[0].cells[0].tc_pr.shd = ShadingProperties()
    assert values(body_of(write_docx(doc)), "shd") == [want]


def test_shd_theme_attributes_of_a_cell_are_kept() -> None:
    shd = '<w:shd w:val="clear" w:color="auto" w:fill="FFFFFF" w:themeFill="background1"/>'
    root = body_of(write_docx(read_docx(with_body(table(tc_pr=shd)))))
    assert values(root, "shd")[0]["themeFill"] == "background1"


@pytest.mark.parametrize(
    "name",
    [
        "libreoffice__00028a1beb24__tdf123389.docx",
        "libreoffice__02220d7bc652__floattable-overlap-cell.docx",
        "libreoffice__073418b79748__hidemark.docx",
    ],
)
def test_tc_pr_of_real_files_survives(name: str) -> None:
    data = (CRAFT / name).read_bytes()
    before, after = body_of(data), body_of(write_docx(read_docx(data)))
    for tag in ("tblW", "noWrap", "hideMark"):
        assert values(after, tag) == values(before, tag)
    assert len(values(after, "shd")) == len(values(before, "shd"))
    order = SCHEMA_ORDERS["wordprocessingml_tcpr"]
    for tc_pr in after.iter(W + "tcPr"):
        ranks = [order.index(ET.QName(el.tag).localname) for el in tc_pr]
        assert ranks == sorted(ranks)


def saved(body: str) -> Any:
    return body_of(write_docx(read_docx(with_body(body))))


def run(r_pr: str, text: str = "x") -> str:
    return f"<w:r><w:rPr>{r_pr}</w:rPr><w:t>{text}</w:t></w:r>"


@pytest.mark.parametrize(
    "slots",
    [
        {"hint": "eastAsia"},
        {"ascii": "Arial", "hAnsi": "Arial"},
        {"ascii": "Arial"},
        {"hAnsi": "Arial"},
        {"ascii": "Arial", "hAnsi": "Calibri", "cs": "Tahoma"},
        {"eastAsia": "KaiTi", "hint": "eastAsia"},
        {"eastAsia": "SimSun"},
        {"cs": "Arial"},
    ],
)
def test_rfonts_keeps_exactly_the_slots_it_had(slots: dict[str, str]) -> None:
    xml = "<w:rFonts " + " ".join(f'w:{k}="{v}"' for k, v in slots.items()) + "/>"
    assert values(saved(f"<w:p>{run(xml)}</w:p>"), "rFonts") == [slots]


def test_rfonts_of_a_changed_face_covers_both_latin_slots() -> None:
    xml = '<w:rFonts w:ascii="Arial" w:hAnsi="Calibri" w:cs="Tahoma"/>'
    doc = read_docx(with_body(f"<w:p>{run(xml)}</w:p>"))
    doc.main.blocks[0].runs[0].r_pr.font = "Georgia"
    assert values(body_of(write_docx(doc)), "rFonts") == [
        {"ascii": "Georgia", "hAnsi": "Georgia", "cs": "Tahoma"}
    ]


def test_rfonts_hint_keeps_neighbouring_runs_apart() -> None:
    body = f"<w:p>{run('<w:rFonts w:hint=&quot;eastAsia&quot;/>')}{run('')}</w:p>"
    root = saved(body.replace("&quot;", '"'))
    assert [len(r.findall(f"{W}rPr/{W}rFonts")) for r in root.iter(W + "r")] == [1, 0]


def test_web_hidden_on_off_and_order() -> None:
    root = saved(
        "<w:p>"
        + run('<w:vanish/><w:webHidden/><w:color w:val="FF0000"/>')
        + run('<w:webHidden w:val="0"/>')
        + "</w:p>"
    )
    assert values(root, "webHidden") == [{}, {"val": "0"}]
    r_pr = next(root.iter(W + "r"))[0]
    names = [ET.QName(el.tag).localname for el in r_pr]
    assert names.index("vanish") < names.index("webHidden") < names.index("color")


def test_web_hidden_field_code_runs_keep_their_formatting() -> None:
    def fld(kind: str) -> str:
        return f'<w:r><w:rPr><w:webHidden/></w:rPr><w:fldChar w:fldCharType="{kind}"/></w:r>'

    code = "<w:r><w:rPr><w:webHidden/></w:rPr><w:instrText>{}</w:instrText></w:r>"
    empty = "<w:r><w:rPr><w:webHidden/></w:rPr></w:r>"
    body = (
        f"<w:p>{fld('begin')}{code.format('PAGE')}{code.format('REF a')}{empty}"
        f"{fld('separate')}{run('<w:webHidden/>', '3')}{fld('end')}</w:p>"
    )
    doc = read_docx(with_body(body))
    root = body_of(write_docx(doc))
    assert len(values(root, "webHidden")) == 7
    assert [t.text for t in root.iter(W + "instrText")] == ["PAGE", "REF a"]

    begin = next(r for r in doc.main.blocks[0].runs if isinstance(r, FieldBeginItem))
    begin.instr = " NUMPAGES "
    root = body_of(write_docx(doc))
    assert [t.text for t in root.iter(W + "instrText")] == [" NUMPAGES "]


BM = '<w:bookmarkStart w:id="{0}" w:name="b{0}"/>'
END = '<w:bookmarkEnd w:id="{0}"/>'


def outline(root: Any) -> list[str]:
    """Parent and id of every bookmark mark, in document order."""
    return [
        f"{ET.QName(el.getparent().tag).localname}:{ET.QName(el.tag).localname}:{el.get(W + 'id')}"
        for el in root.iter(W + "bookmarkStart", W + "bookmarkEnd")
    ]


def test_bookmark_marks_stay_where_the_file_has_them() -> None:
    cell = "<w:tc><w:tcPr/>{0}<w:p/>{1}</w:tc>"
    body = (
        "<w:p/>"
        + BM.format(1)
        + "<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w='900'/></w:tblGrid>"
        + BM.format(2)
        + "<w:tr>"
        + BM.format(3)
        + cell.format(BM.format(4), END.format(4))
        + END.format(3)
        + "</w:tr>"
        + END.format(2)
        + "</w:tbl>"
        + END.format(1)
        + '<w:sdt><w:sdtPr><w:id w:val="7"/></w:sdtPr><w:sdtContent>'
        + '<w:bookmarkStart w:id="5" w:name="_Toc1" w:displacedByCustomXml="prev"/>'
        + "<w:p><w:r><w:t>toc</w:t></w:r></w:p></w:sdtContent></w:sdt>"
        + END.format(5)
        + "<w:p/>"
    )
    source = with_body(body)
    doc = read_docx(source)
    root = body_of(write_docx(doc))
    assert outline(root) == outline(body_of(source))
    toc = next(el for el in root.iter(W + "bookmarkStart") if el.get(W + "id") == "5")
    assert attrs(toc) == {"id": "5", "name": "_Toc1", "displacedByCustomXml": "prev"}
    assert set(doc.props["bookmarks"]) == {"b1", "b2", "b3", "b4", "_Toc1"}
    assert b"atb-lift" not in ET.tostring(root)


def test_bookmark_marks_survive_an_edit_of_the_table() -> None:
    body = (
        "<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w='900'/></w:tblGrid><w:tr>"
        + BM.format(1)
        + "<w:tc><w:tcPr/><w:p/></w:tc>"
        + END.format(1)
        + "</w:tr></w:tbl><w:p/>"
    )
    doc = read_docx(with_body(body))
    insert_rows(doc.main.blocks[0], 0)
    root = body_of(write_docx(doc))
    assert outline(root) == ["tr:bookmarkStart:1", "tr:bookmarkEnd:1"]


def test_bookmark_columns_are_kept() -> None:
    mark = '<w:bookmarkStart w:id="1" w:name="c" w:colFirst="0" w:colLast="1"/>'
    root = saved(f"<w:p>{mark}{END.format(1)}{run('')}</w:p>")
    assert values(root, "bookmarkStart") == [
        {"id": "1", "name": "c", "colFirst": "0", "colLast": "1"}
    ]


@pytest.mark.parametrize(
    "name",
    [
        "openxml-sdk__14121c8fe842__crossTableComment.docx",
        "libreoffice__022c7f947eb9__tdf154478.docx",
        "libreoffice__f4333eb00714__tdf149711.docx",
    ],
)
def test_bookmark_web_hidden_and_rfonts_of_real_files_survive(name: str) -> None:
    data = (CRAFT / name).read_bytes()
    before = body_of(data)
    doc = read_docx(data)
    assert all(isinstance(b, Paragraph) or b.rows for b in doc.main.blocks)
    after = body_of(write_docx(doc))
    assert outline(after) == outline(before)
    assert len(values(after, "webHidden")) == len(values(before, "webHidden"))

    def count(root: Any, key: str, value: str) -> int:
        return sum(f.get(key) == value for f in values(root, "rFonts"))

    assert count(after, "hint", "eastAsia") == count(before, "hint", "eastAsia")
    assert count(after, "eastAsia", "SimSun") <= count(before, "eastAsia", "SimSun")


# -- the number in the text of a note (#962) -----------------------------------------------


def _notes(doc: Document, part: str = "footnotes") -> Any:
    data = write_docx(doc)
    return ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read(f"word/{part}.xml"))


def test_notes_keep_the_number_in_front_of_their_text() -> None:
    doc = read_docx((CRAFT / "atb__footnotes_endnotes.docx").read_bytes())
    for part, tag, count in (("footnotes", "footnoteRef", 3), ("endnotes", "endnoteRef", 2)):
        root = _notes(doc, part)
        marks = list(root.iter(W + tag))
        assert len(marks) == count
        for mark in marks:
            run_el = mark.getparent()
            style = run_el.find(f"{W}rPr/{W}rStyle").get(W + "val")
            assert style == tag.capitalize()[:-3] + "Reference"
            previous = run_el.getprevious()
            assert previous is not None and previous.tag == W + "pPr"


def test_a_note_without_a_number_in_the_file_does_not_get_one() -> None:
    doc = read_docx((CRAFT / "atb__footnotes_endnotes.docx").read_bytes())
    doc.fn["2"].number_mark = False
    assert len(list(_notes(doc).iter(W + "footnoteRef"))) == 2


def test_a_new_note_gets_a_number_unless_it_has_a_mark_of_its_own() -> None:
    doc = Document()
    doc.main.blocks = [
        Paragraph(runs=[NoteRefItem(note_id="1"), NoteRefItem(note_id="2", custom_mark="*")])
    ]
    for note_id in "12":
        text = [Paragraph(runs=[TextItem(" note")])]
        doc.fn[note_id] = Story(kind="footnote", blocks=text)
    reindex(doc)
    root = _notes(doc)
    numbered = [mark.getparent().getparent().getparent() for mark in root.iter(W + "footnoteRef")]
    assert [note.get(W + "id") for note in numbered] == ["1"]
    assert next(root.iter(W + "vertAlign")).get(W + "val") == "superscript"
