# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Run, paragraph and table details nobody edited survive a save (#983)."""

from __future__ import annotations

import io
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Document,
    NoteRefItem,
    Paragraph,
    Story,
    TextItem,
)
from atboffice.modules.writer.models.table import create_simple_table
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


def props(root: Any, tag: str) -> list[dict[str, dict[str, str]]]:
    """The children of every ``tag`` with their attributes; ``false`` reads as ``0``."""
    return [
        {
            el.tag.replace(W, ""): {
                k.replace(W, ""): "0" if v == "false" else v for k, v in el.attrib.items()
            }
            for el in parent
        }
        for parent in root.iter(W + tag)
    ]


def in_order(parent: Any, family: str) -> bool:
    order = SCHEMA_ORDERS[family]
    ranks = [order.index(el.tag.replace(W, "")) for el in parent]
    return ranks == sorted(ranks)


def run(r_pr: str, text: str = "x") -> str:
    return f"<w:r><w:rPr>{r_pr}</w:rPr><w:t>{text}</w:t></w:r>"


THEME_FONTS = (
    '<w:rFonts w:asciiTheme="minorHAnsi" w:eastAsiaTheme="minorEastAsia" '
    'w:hAnsiTheme="minorHAnsi" w:cstheme="minorBidi"/>'
)
THEME_COLOR = '<w:color w:val="365F91" w:themeColor="accent1" w:themeShade="BF"/>'


@pytest.mark.parametrize(
    "xml",
    [
        "<w:noProof/>",
        '<w:noProof w:val="0"/>',
        "<w:b/><w:bCs/><w:i/><w:iCs/>",
        '<w:bCs w:val="0"/><w:iCs w:val="0"/>',
        THEME_FONTS,
        '<w:rFonts w:asciiTheme="majorHAnsi" w:ascii="Cambria" w:hAnsi="Arial"/>',
        THEME_COLOR,
        '<w:color w:val="auto"/>',
        '<w:color w:val="auto" w:themeColor="text1"/>',
        "<w:rtl/>",
        '<w:lang w:val="en-US"/>',
        '<w:lang w:eastAsia="zh-CN"/>',
        '<w:lang w:bidi="ar-SA"/>',
        '<w:lang w:val="de-DE" w:eastAsia="ja-JP" w:bidi="he-IL"/>',
    ],
)
def test_run_lang_theme_and_no_proof_are_written_back(xml: str) -> None:
    source = with_body(f"<w:p>{run(xml)}</w:p>")
    after = body_of(write_docx(read_docx(source)))
    assert props(after, "rPr") == props(body_of(source), "rPr")
    assert all(in_order(el, "wordprocessingml_rpr") for el in after.iter(W + "rPr"))


@pytest.mark.parametrize(
    "xml",
    [
        "<w:bidi/>",
        '<w:bidi w:val="0"/>',
        "<w:adjustRightInd/>",
        '<w:autoSpaceDE w:val="0"/><w:adjustRightInd w:val="0"/><w:snapToGrid w:val="0"/>',
        '<w:bidi/><w:jc w:val="start"/>',
        '<w:bidi/><w:jc w:val="end"/>',
        '<w:bidi/><w:jc w:val="right"/>',
        '<w:jc w:val="left"/>',
    ],
)
def test_paragraph_bidi_and_right_indent_are_written_back(xml: str) -> None:
    source = with_body(f"<w:p><w:pPr>{xml}</w:pPr><w:r><w:t>x</w:t></w:r></w:p>")
    after = body_of(write_docx(read_docx(source)))
    assert props(after, "pPr") == props(body_of(source), "pPr")
    assert all(in_order(el, "wordprocessingml_ppr") for el in after.iter(W + "pPr"))


def test_plain_text_gains_no_lang() -> None:
    source = with_body("<w:p><w:r><w:t>x</w:t></w:r></w:p>")
    after = body_of(write_docx(read_docx(source)))
    assert not [el.tag for el in after.iter(W + "lang", W + "rPr", W + "pPr")]


def test_new_document_names_its_languages_once() -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("x")])]
    data = write_docx(doc)
    assert not list(body_of(data).iter(W + "lang"))
    styles = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/styles.xml"))
    [lang] = styles.find(f"{W}docDefaults").iter(W + "lang")
    assert dict(lang.attrib) == {W + "val": "en-US", W + "eastAsia": "zh-CN"}


def test_runs_that_differ_in_lang_alone_stay_apart() -> None:
    runs = run('<w:lang w:val="en-US"/>', "a") + "<w:r><w:t>b</w:t></w:r>"
    after = body_of(write_docx(read_docx(with_body(f"<w:p>{runs}</w:p>"))))
    assert [bool(list(r.iter(W + "lang"))) for r in after.iter(W + "r")] == [True, False]


def test_theme_font_is_dropped_for_the_edited_face_only() -> None:
    doc = read_docx(with_body(f"<w:p>{run(THEME_FONTS)}</w:p>"))
    doc.main.blocks[0].runs[0].r_pr.font = "Verdana"
    [r_pr] = props(body_of(write_docx(doc)), "rPr")
    assert r_pr["rFonts"] == {
        "ascii": "Verdana",
        "hAnsi": "Verdana",
        "eastAsiaTheme": "minorEastAsia",
        "cstheme": "minorBidi",
    }


def test_theme_color_is_dropped_when_the_color_is_edited() -> None:
    doc = read_docx(with_body(f"<w:p>{run(THEME_COLOR)}</w:p>"))
    doc.main.blocks[0].runs[0].r_pr.color = "#FF0000"
    [r_pr] = props(body_of(write_docx(doc)), "rPr")
    assert r_pr["color"] == {"val": "FF0000"}


def test_tbl_cell_mar_is_written_only_when_set() -> None:
    def tbl(mar: str) -> str:
        return (
            f"<w:tbl><w:tblPr>{mar}</w:tblPr><w:tblGrid><w:gridCol w:w='2000'/></w:tblGrid>"
            "<w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl>"
        )

    # Margins equal to the default ones still override the style when they are written.
    same = '<w:tblCellMar><w:left w:w="108" w:type="dxa"/><w:right w:w="108" w:type="dxa"/>'
    doc = read_docx(with_body(tbl("") + "<w:p/>" + tbl(same + "</w:tblCellMar>") + "<w:p/>"))
    first, second = body_of(write_docx(doc)).iter(W + "tbl")
    assert not list(first.iter(W + "tblCellMar"))
    [mar] = second.iter(W + "tblCellMar")
    assert [el.tag for el in mar] == [W + "left", W + "right"]


def test_tbl_cell_mar_of_an_inserted_table_comes_from_the_style() -> None:
    doc = Document()
    doc.main.blocks = [create_simple_table(1, 1), Paragraph()]
    assert not list(body_of(write_docx(doc)).iter(W + "tblCellMar"))


COUNTED = ("noProof", "bCs", "iCs", "bidi", "adjustRightInd", "tblCellMar")
THEME_ATTRS = ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme", "themeColor", "themeShade")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "libreoffice__022c7f947eb9__tdf154478.docx",
            {"noProof": 30, "iCs": 2, "asciiTheme": 5, "eastAsiaTheme": 6, "themeColor": 2},
        ),
        (
            "libreoffice__02220d7bc652__floattable-overlap-cell.docx",
            {"bCs": 4, "adjustRightInd": 5},
        ),
        ("libreoffice__00028a1beb24__tdf123389.docx", {"noProof": 2, "lang": 0, "tblCellMar": 0}),
    ],
)
def test_no_proof_theme_and_lang_of_the_fixtures(name: str, expected: dict[str, int]) -> None:
    def count(data: bytes) -> Counter[str]:
        root = body_of(data)
        found = Counter({tag: len(list(root.iter(W + tag))) for tag in COUNTED})
        found.update(k.replace(W, "") for el in root.iter(f"{W}*") for k in el.attrib)
        return found

    source = (CRAFT / name).read_bytes()
    saved = write_docx(read_docx(source))
    before, after = count(source), count(saved)
    keys = (*COUNTED, *THEME_ATTRS)
    assert {k: after[k] for k in keys} == {k: before[k] for k in keys}
    langs = [len(list(body_of(d).iter(W + "lang"))) for d in (source, saved)]
    assert langs[1] <= langs[0]
    assert {k: after[k] for k in expected if k != "lang"} == {
        k: v for k, v in expected.items() if k != "lang"
    }
    assert langs[1] == expected.get("lang", langs[1])


@pytest.mark.parametrize(
    ("xml", "face", "value", "slots"),
    [
        ('w:eastAsiaTheme="minorEastAsia"', "font", "Times New Roman", ("ascii", "hAnsi")),
        ('w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi"', "font_ea", "SimSun", ("eastAsia",)),
    ],
)
def test_theme_font_beside_a_chosen_default_face(
    xml: str, face: str, value: str, slots: tuple[str, ...]
) -> None:
    """Picking the face Quire starts with is an edit too, when the run did not name one."""
    doc = read_docx(with_body(f"<w:p>{run(f'<w:rFonts {xml}/>')}</w:p>"))
    r_pr = doc.main.blocks[0].runs[0].r_pr
    setattr(r_pr, face, value)
    setattr(r_pr, f"{face}_explicit", True)
    [saved] = props(body_of(write_docx(doc)), "rPr")
    assert [saved["rFonts"].get(slot) for slot in slots] == [value] * len(slots)
    assert any(name.endswith("Theme") for name in saved["rFonts"])


def test_paragraph_bidi_alignment_that_is_chosen() -> None:
    """Word swaps left and right in a right-to-left paragraph, but not start and end."""
    doc = read_docx(with_body("<w:p><w:pPr><w:bidi/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>"))
    for jc, written in (("right", "start"), ("left", "end"), ("center", "center")):
        doc.main.blocks[0].p_pr.jc = jc
        doc.main.blocks[0].p_pr.jc_explicit = True
        data = write_docx(doc)
        assert props(body_of(data), "pPr")[0]["jc"] == {"val": written}
        assert read_docx(data).main.blocks[0].p_pr.jc == jc


def test_new_document_keeps_the_cell_margins_in_the_table_style() -> None:
    root = ET.fromstring(
        zipfile.ZipFile(io.BytesIO(write_docx(Document()))).read("word/styles.xml")
    )
    style = next(el for el in root if el.get(W + "styleId") == "TableNormal")
    margins = {el.tag.replace(W, ""): el.get(W + "w") for el in next(style.iter(W + "tblCellMar"))}
    assert margins == {"top": "0", "left": "108", "bottom": "0", "right": "108"}


def test_kept_xml_of_a_strict_file_is_strict() -> None:
    """A Strict file is saved Strict (#1319), so what is kept has to be too."""
    strict = "http://purl.oclc.org/ooxml/wordprocessingml/main"
    note = Document()
    note.main.blocks = [Paragraph(runs=[TextItem("x"), NoteRefItem(kind="fn", note_id="1")])]
    note.fn["1"] = Story(kind="footnote", blocks=[Paragraph(runs=[TextItem("n")])])
    kept = b'<w:footnotePr><w:numFmt w:val="lowerRoman"/></w:footnotePr>'
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(write_docx(note))) as src,
        zipfile.ZipFile(out, "w") as z,
    ):
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                data = data.replace(
                    b"<w:pgSz ",
                    kept + b"<w:pgSz ",
                )
            z.writestr(name, data.replace(W[1:-1].encode(), strict.encode()))
    saved = write_docx(read_docx(out.getvalue()))
    with zipfile.ZipFile(io.BytesIO(saved)) as z:
        for name in ("word/document.xml", "word/footnotes.xml"):
            assert W[1:-1].encode() not in z.read(name)
            assert strict.encode() in z.read(name)
        assert b"lowerRoman" in z.read("word/document.xml")
        assert b"<w:separator" in z.read("word/footnotes.xml")
