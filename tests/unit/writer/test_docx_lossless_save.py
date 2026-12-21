# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for DOCX save fidelity (data that used to be lost on save)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io import read_docx, write_docx

CORPUS = Path(__file__).resolve().parents[2] / "docs" / "word" / "docx"


def _corpus(name: str) -> bytes:
    path = CORPUS / name
    if not path.exists():
        pytest.skip(f"corpus file missing: {name}")
    return path.read_bytes()


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name).decode("utf-8")


def _count(xml: str, local: str) -> int:
    return len(re.findall(rf"<w:{local}\b", xml))


def test_comment_references_survive_save() -> None:
    src = _corpus("openxml-sdk__Comment066.docx")
    before = _count(_part(src, "word/document.xml"), "commentReference")
    out = write_docx(read_docx(src))
    assert before > 0
    assert _count(_part(out, "word/document.xml"), "commentReference") == before


def test_footnote_references_survive_save() -> None:
    src = _corpus("libreoffice__tdf153255.docx")
    before = _count(_part(src, "word/document.xml"), "footnoteReference")
    out = write_docx(read_docx(src))
    assert before > 0
    assert _count(_part(out, "word/document.xml"), "footnoteReference") == before


def test_unchanged_styles_part_is_carried() -> None:
    src = _corpus("openxml-sdk__Comment066.docx")
    out = write_docx(read_docx(src))
    assert _part(out, "word/styles.xml") == _part(src, "word/styles.xml")


def test_edited_style_is_patched_in_place() -> None:
    src = _corpus("openxml-sdk__Comment066.docx")
    before = _part(src, "word/styles.xml")
    latent = _count(before, "lsdException")
    doc = read_docx(src)
    style = next(s for s in doc.styles.values() if not s.builtin and s.style_type == "paragraph")
    style.r_pr.b = True
    styles = _part(write_docx(doc), "word/styles.xml")
    assert _count(styles, "lsdException") == latent
    element = re.search(
        rf'<w:style\b[^>]*w:styleId="{re.escape(style.id)}".*?</w:style>', styles, re.S
    )
    assert element is not None and "<w:b/>" in element.group(0)


def test_markup_compatibility_prefixes_stay_declared() -> None:
    src = _corpus("poi__60316.docx")
    xml = _part(write_docx(read_docx(src)), "word/document.xml")
    declared = set(re.findall(r'xmlns:([A-Za-z0-9]+)="', xml))
    referenced: set[str] = set()
    for attr in re.findall(r'(?:Requires|Ignorable)="([^"]*)"', xml):
        referenced.update(attr.split())
    assert referenced, "fixture should use mc:Requires / mc:Ignorable"
    assert referenced <= declared
    assert not re.search(r"<ns\d+:", xml)


def _rename_header(data: bytes, old: str, new: str) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            name = info.filename.replace(old, new)
            payload = src.read(info.filename)
            if name.endswith(".rels") or name == "[Content_Types].xml":
                payload = payload.replace(old.encode(), new.encode())
            out.writestr(name, payload)
    return buf.getvalue()


def test_header_part_names_are_not_mangled() -> None:
    src = _corpus("poi__headerPic.docx")
    names = zipfile.ZipFile(io.BytesIO(src)).namelist()
    header = next(n for n in names if re.fullmatch(r"word/header\d*\.xml", n))
    old = header.rsplit("/", 1)[1]
    data = _rename_header(src, old, "reportHeader.xml")
    out = write_docx(read_docx(data))
    out_names = zipfile.ZipFile(io.BytesIO(out)).namelist()
    assert "word/reportHeader.xml" in out_names
    assert "word/eportHeader.xml" not in out_names


def test_unchanged_comments_part_is_carried() -> None:
    src = _corpus("openxml-sdk__Comment066.docx")
    out = write_docx(read_docx(src))
    assert _part(out, "word/comments.xml") == _part(src, "word/comments.xml")


def test_edited_and_deleted_comments_update_package() -> None:
    from atboffice.modules.writer.models.document import Paragraph, plain_text
    from atboffice.modules.writer.models.revision import delete_all_comments, insert_comment

    src = _corpus("openxml-sdk__Comment066.docx")
    doc = read_docx(src)
    assert doc.comments
    p = next(b for b in doc.main.blocks if isinstance(b, Paragraph))
    added = insert_comment(doc, (p, 0), (p, 0), text="Added comment note", author="Tester")

    edited_bytes = write_docx(doc)
    reopened = read_docx(edited_bytes)
    assert added.id in reopened.comments
    assert any(
        "Added comment note" in plain_text(b)
        for b in reopened.comments[added.id].blocks
        if isinstance(b, Paragraph)
    )

    delete_all_comments(reopened)
    cleared_bytes = write_docx(reopened)
    with zipfile.ZipFile(io.BytesIO(cleared_bytes)) as zf:
        names = set(zf.namelist())
        assert "word/comments.xml" not in names
        rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")
        assert "relationships/comments" not in rels_xml
    assert len(read_docx(cleared_bytes).comments) == 0


# --- #752: parts Word refuses to open -------------------------------------------

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"


def _xml(data: bytes, name: str):
    from lxml import etree

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return etree.fromstring(z.read(name))


def _rels(data: bytes) -> dict[str, tuple[str, str]]:
    root = _xml(data, "word/_rels/document.xml.rels")
    return {
        r.get("Id"): (r.get("Type").rsplit("/", 1)[1], r.get("Target")) for r in root.iter(PKG_REL)
    }


def test_editor_made_header_is_saved_as_a_header_part() -> None:
    """A header the editor adds (story kind ``hdr``) is not saved as a footer."""
    from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
    from atboffice.modules.writer.views.doc_actions import _hf_story

    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text="Body")])]
    _hf_story(doc, "hdr").blocks[0].runs.append(TextItem(text="Head"))
    _hf_story(doc, "ftr").blocks[0].runs.append(TextItem(text="Foot"))
    out = write_docx(doc)

    rels = _rels(out)
    sect = _xml(out, "word/document.xml").find(f".//{W}body/{W}sectPr")
    hdr = sect.find(f"{W}headerReference")
    ftr = sect.find(f"{W}footerReference")
    assert rels[hdr.get(f"{R}id")][0] == "header"
    assert rels[ftr.get(f"{R}id")][0] == "footer"
    hdr_part = "word/" + rels[hdr.get(f"{R}id")][1]
    assert _xml(out, hdr_part).tag == f"{W}hdr"
    assert "Head" in "".join(_xml(out, hdr_part).itertext())

    # A second save keeps the mapping.
    again = write_docx(read_docx(io.BytesIO(out)))
    rels2 = _rels(again)
    sect2 = _xml(again, "word/document.xml").find(f".//{W}body/{W}sectPr")
    assert rels2[sect2.find(f"{W}headerReference").get(f"{R}id")][0] == "header"
    assert rels2[sect2.find(f"{W}footerReference").get(f"{R}id")][0] == "footer"


def test_table_properties_follow_schema_order() -> None:
    """``tblBorders`` comes before ``shd``, ``tblLayout`` and ``tblCellMar`` (CT_TblPrBase)."""
    from atboffice.modules.writer.models.document import (
        Cell,
        Document,
        Paragraph,
        Row,
        Table,
        TextItem,
    )
    from atboffice.modules.writer.models.properties import BorderProperties, TableProperties

    tbl = Table(
        grid=[100.0],
        tbl_pr=TableProperties(
            cell_mar={"l": 5.0, "r": 5.0},
            borders={"top": BorderProperties(val="single", sz=0.5)},
            layout="fixed",
            w=100.0,
            w_type="dxa",
            row_band=2,
        ),
    )
    tbl.rows.append(Row(cells=[Cell(blocks=[Paragraph(runs=[TextItem(text="x")])])]))
    doc = Document()
    doc.main.blocks = [tbl, Paragraph()]
    out = write_docx(doc)
    tbl_pr = _xml(out, "word/document.xml").find(f".//{W}tblPr")
    order = [c.tag.split("}")[1] for c in tbl_pr]
    expected = [
        "tblStyleRowBandSize",
        "tblW",
        "tblBorders",
        "tblLayout",
        "tblCellMar",
    ]
    assert [name for name in order if name in expected] == expected


def test_builtin_list_styles_save_numeric_num_ids() -> None:
    """The List Bullet / List Number placeholders are never saved as ``w:numId``."""
    from atboffice.modules.writer.models.document import Document, Paragraph, TextItem

    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text="x")])]
    out = write_docx(doc)
    for part in ("word/styles.xml", "word/document.xml"):
        for el in _xml(out, part).iter(f"{W}numId"):
            assert el.get(f"{W}val").isdigit(), part


def test_saved_placeholder_num_ids_are_repaired_on_resave() -> None:
    """A file an earlier Quire saved with ``numId="__bul"`` is repaired on the next save."""
    from atboffice.modules.writer.models.document import Document, Paragraph, TextItem

    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text="x")])]
    data = write_docx(doc)
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as zin, zipfile.ZipFile(buf, "w") as zout:
        for info in zin.infolist():
            body = zin.read(info.filename)
            if info.filename == "word/styles.xml":
                body = body.replace(
                    b"</w:style>",
                    b'<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="__bul"/>'
                    b"</w:numPr></w:pPr></w:style>",
                    1,
                )
            zout.writestr(info, body)
    broken = buf.getvalue()
    assert b'w:val="__bul"' in _part(broken, "word/styles.xml").encode()
    fixed = write_docx(read_docx(broken))
    assert b"__bul" not in _part(fixed, "word/styles.xml").encode()


def test_resave_does_not_duplicate_hyperlink_relationships() -> None:
    """Each save reuses the link's relationship instead of adding another one."""
    from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
    from atboffice.modules.writer.models.properties import RunProperties

    doc = Document()
    link = {"url": "https://example.org/x"}
    doc.main.blocks = [
        Paragraph(runs=[TextItem(text="a", r_pr=RunProperties(link=link))]),
        Paragraph(runs=[TextItem(text="b", r_pr=RunProperties(link=dict(link)))]),
    ]
    out = write_docx(doc)
    for _ in range(2):
        out = write_docx(read_docx(out))
    hyperlinks = [v for v in _rels(out).values() if v[0] == "hyperlink"]
    assert hyperlinks == [("hyperlink", "https://example.org/x")]
    ids = {h.get(f"{R}id") for h in _xml(out, "word/document.xml").iter(f"{W}hyperlink")}
    assert len(ids) == 1 and ids <= set(_rels(out))
