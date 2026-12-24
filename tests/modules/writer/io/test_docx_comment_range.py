# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Comment range marks between blocks, rows and cells survive a save (#893)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import CommentRangeEnd, CommentRangeStart, reindex
from atboffice.modules.writer.models.revision import delete_comment
from atboffice.modules.writer.models.table import insert_rows
from atboffice.vfs import etree as ET

DOCS = Path(__file__).resolve().parents[3] / "docs" / "word"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MARKS = ("commentRangeStart", "commentRangeEnd", "commentReference")
SKELETON = {"body", "hdr", "tbl", "tr", "tc", "sdt", "sdtContent", "p", *MARKS}


def _package(body: str, header: str = "") -> bytes:
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ct = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    pkg_rel = "http://schemas.openxmlformats.org/package/2006"
    comments = "".join(
        f'<w:comment w:id="{i}" w:author="A"><w:p><w:r><w:t>c{i}</w:t></w:r></w:p></w:comment>'
        for i in range(4)
    )
    sect = '<w:sectPr><w:headerReference w:type="default" r:id="rId2"/></w:sectPr>'
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{pkg_rel}/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="/word/document.xml" ContentType="{ct}.document.main+xml"/>'
        f'<Override PartName="/word/header1.xml" ContentType="{ct}.header+xml"/>'
        f'<Override PartName="/word/comments.xml" ContentType="{ct}.comments+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{pkg_rel}/relationships"><Relationship Id="rId1" '
        f'Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": f'<Relationships xmlns="{pkg_rel}/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/comments" Target="comments.xml"/>'
        f'<Relationship Id="rId2" Type="{rel}/header" Target="header1.xml"/></Relationships>',
        "word/document.xml": f'<w:document xmlns:w="{W}" xmlns:r="{rel}"><w:body>{body}{sect}'
        "</w:body></w:document>",
        "word/header1.xml": f'<w:hdr xmlns:w="{W}">{header or _p("h")}</w:hdr>',
        "word/comments.xml": f'<w:comments xmlns:w="{W}">{comments}</w:comments>',
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return buffer.getvalue()


def _p(text: str) -> str:
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def _s(i: int) -> str:
    return f'<w:commentRangeStart w:id="{i}"/>'


def _e(i: int) -> str:
    return f'<w:commentRangeEnd w:id="{i}"/>'


def _tbl(rows: str) -> str:
    return f'<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="2000"/></w:tblGrid>{rows}</w:tbl>'


def _tr(cells: str) -> str:
    return f"<w:tr>{cells}</w:tr>"


def _tc(blocks: str) -> str:
    return f"<w:tc><w:tcPr/>{blocks}</w:tc>"


def _sdt(content: str, tag: str = "t") -> str:
    return (
        f'<w:sdt><w:sdtPr><w:tag w:val="{tag}"/></w:sdtPr>'
        f"<w:sdtContent>{content}</w:sdtContent></w:sdt>"
    )


def _skeleton(el: ET.Element) -> list:
    """Blocks and comment marks below ``el``, nested as they are in the file."""
    out: list = []
    for child in el:
        name = ET.QName(child.tag).localname
        if name in MARKS:
            out.append((name, child.get(f"{{{W}}}id")))
        elif name in SKELETON:
            out.append((name, _skeleton(child)))
        elif name == "r":
            out.extend(_skeleton(child))
    return out


def _part(data: bytes, name: str = "word/document.xml") -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return ET.fromstring(z.read(name))


def _story_parts(data: bytes) -> dict[str, ET.Element]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if n.startswith("word/") and n.endswith(".xml")]
        return {n: ET.fromstring(z.read(n)) for n in names}


def _counts(data: bytes) -> dict[str, int]:
    roots = _story_parts(data).values()
    return {m: sum(len(list(r.iter(f"{{{W}}}{m}"))) for r in roots) for m in MARKS}


CELL = _tc(_p("a"))
BODIES = {
    "body after table": _p("x") + _tbl(_tr(_tc(f"<w:p>{_s(0)}</w:p>"))) + _e(0) + _p("y"),
    "around table": _s(0) + _tbl(_tr(CELL)) + _e(0) + _p("y"),
    "end of body": _s(0) + _p("x") + _p("y") + _e(0),
    "table child": _tbl(_s(0) + _tr(CELL) + _e(0) + _s(1) + _tr(CELL) + _e(1)) + _p("y"),
    "row child": _tbl(_tr(_s(0) + CELL + _e(0) + _s(1) + CELL + _e(1))) + _p("y"),
    "cell child": _tbl(_tr(_tc(_s(0) + _p("a") + _e(0) + _s(1) + _p("b") + _e(1)))) + _p("y"),
    "nested table": _tbl(_tr(_tc(_s(0) + _tbl(_tr(CELL)) + _e(0) + _p("a")))) + _p("y"),
    "inside control": _sdt(_s(0) + _p("a") + _p("b") + _e(0)) + _p("y"),
    "around control": _s(0) + _sdt(_p("a") + _p("b")) + _e(0) + _p("y"),
    "control in control": _sdt(_sdt(_p("a"), "u") + _e(0)) + _e(1) + _p("y"),
    "row control": _tbl(_s(0) + _sdt(_tr(CELL) + _e(0)) + _e(1)) + _p("y"),
    "cell control": _tbl(_tr(_sdt(CELL + _e(0)) + _e(1))) + _p("y"),
    "mixed order": _p("x") + _e(0) + _e(1) + _s(2) + _e(2) + _s(3) + _p("y") + _e(3),
    "several levels": _tbl(_tr(CELL + _e(0)) + _e(1)) + _e(2) + _e(3) + _p("y"),
}


@pytest.mark.parametrize("body", BODIES.values(), ids=BODIES.keys())
def test_comment_range_marks_keep_their_place(body):
    source = _package(body)
    saved = write_docx(read_docx(source))
    assert _skeleton(_part(saved)) == _skeleton(_part(source))
    again = write_docx(read_docx(saved))
    assert _skeleton(_part(again)) == _skeleton(_part(source))


def test_comment_range_marks_in_a_header():
    source = _package(_p("x"), header=_s(0) + _tbl(_tr(CELL)) + _e(0) + _p("h"))
    saved = write_docx(read_docx(source))
    headers = [r for n, r in _story_parts(saved).items() if n.startswith("word/header")]
    assert _skeleton(_part(source, "word/header1.xml")) in [_skeleton(r) for r in headers]


def _commented_fixtures() -> list[Path]:
    found = []
    for path in sorted((*DOCS.glob("craft/*.docx"), *DOCS.glob("docx/*.docx"))):
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                if "word/comments.xml" in z.namelist():
                    found.append(path)
    return found


@pytest.mark.parametrize("path", _commented_fixtures(), ids=lambda p: p.stem)
def test_comment_range_counts_of_every_fixture(path):
    source = path.read_bytes()
    expected = _counts(source)
    saved = write_docx(read_docx(source))
    assert _counts(saved) == expected
    with zipfile.ZipFile(io.BytesIO(saved)) as z:
        assert not [n for n in z.namelist() if b"atb-lift" in z.read(n)]


def test_comment_range_marks_shade_the_whole_table():
    """The mark after the table closes the range in its last cell, not in the first."""
    doc = read_docx(_package(BODIES["body after table"]))
    marks = [it for p in reindexed(doc) for it in p.runs if hasattr(it, "comment_id")]
    assert [type(m) for m in marks] == [CommentRangeStart, CommentRangeEnd]
    assert marks[1].lift == 4


def test_comment_range_marks_after_edits():
    doc = read_docx(_package(_s(0) + _tbl(_tr(CELL) + _tr(CELL)) + _e(0) + _p("y")))
    insert_rows(doc.main.blocks[0], 1)
    skeleton = _skeleton(_part(write_docx(doc)))[0][1]
    assert [name for name, _ in skeleton] == [MARKS[0], "tbl", MARKS[1], "p"]

    # Out of its table, the mark still lands on valid ground: next to the paragraph.
    doc.main.blocks = [doc.main.blocks[0].rows[1].cells[0].blocks[0]]
    reindex(doc)
    assert _skeleton(_part(write_docx(doc)))[0][1] == [("p", []), (MARKS[1], "0")]


def test_deleting_the_comment_removes_its_marks():
    doc = read_docx(_package(BODIES["around table"]))
    assert delete_comment(doc, "0")
    assert not any(_counts(write_docx(doc)).values())


def reindexed(doc):
    reindex(doc)
    return doc.main.paras
