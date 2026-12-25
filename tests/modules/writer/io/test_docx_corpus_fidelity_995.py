# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What LibreOffice kept and Quire lost when a .docx is saved (#997 to #1001)."""

from __future__ import annotations

import io
import zipfile
from collections import Counter
from pathlib import Path

import pytest
from lxml import etree

from atboffice.modules.writer.io import read_docx, write_docx
from atboffice.modules.writer.io.clipboard_fragment import extract_fragment
from atboffice.modules.writer.layout.pagination import _p_pr_fp, _r_pr_fp, paginate_document
from atboffice.modules.writer.models.document import Table, TextItem, reindex
from atboffice.modules.writer.models.field import (
    FieldContext,
    evaluate_field,
    insert_field,
    update_fields,
)
from atboffice.modules.writer.models.properties import ParagraphProperties, RunProperties
from atboffice.modules.writer.models.revision import (
    list_revisions,
    reject_all_revisions,
    reject_revision,
)
from atboffice.modules.writer.models.styles import merge_p_props, merge_r_props

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NS = {"w": W, "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"}
_DOCS = Path(__file__).resolve().parents[3] / "docs"
_CORPUS = _DOCS / "full_corpus" / "word"

_TYPES = (
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/></Types>'
)
_RELS = (
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
)


def _docx(body: str) -> bytes:
    spaces = (
        f'xmlns:w="{W}" xmlns:wp="{_NS["wp"]}" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", _TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr(
            "word/document.xml", f"<w:document {spaces}><w:body>{body}</w:body></w:document>"
        )
    return buf.getvalue()


def _root(data: bytes) -> etree._Element:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return etree.fromstring(z.read("word/document.xml"))


def _saved(body: str) -> etree._Element:
    return _root(write_docx(read_docx(_docx(body))))


def _shape(element: etree._Element) -> tuple[str, dict[str, str]]:
    return etree.QName(element).localname, {
        etree.QName(k).localname: v for k, v in element.attrib.items()
    }


def _langs(data: bytes) -> set[tuple[tuple[str, str], ...]]:
    return {tuple(sorted(_shape(el)[1].items())) for el in _root(data).iter(f"{{{W}}}lang")}


# -- languages (#997) ---------------------------------------------------------


def test_runs_without_lang_are_saved_without_lang() -> None:
    assert _saved("<w:p><w:r><w:t>a</w:t></w:r></w:p>").find(".//w:lang", _NS) is None


@pytest.mark.parametrize("attrs", [{"bidi": "fa-IR"}, {"val": "de-DE"}, {"eastAsia": "ja-JP"}])
def test_lang_attributes_round_trip(attrs: dict[str, str]) -> None:
    text = " ".join(f'w:{k}="{v}"' for k, v in attrs.items())
    root = _saved(f"<w:p><w:r><w:rPr><w:lang {text}/></w:rPr><w:t>a</w:t></w:r></w:p>")
    assert [_shape(el)[1] for el in root.iter(f"{{{W}}}lang")] == [attrs]


@pytest.mark.parametrize("digest", ["0007e985d7b0", "00829d3e2d6e", "02220d7bc652"])
def test_lang_values_of_the_evidence_files_round_trip(digest: str) -> None:
    source = next((_DOCS / "word" / "craft").glob(f"*{digest}*")).read_bytes()
    assert _langs(write_docx(read_docx(source))) == _langs(source)


# -- direction (#998) and properties without a model (#1000) ------------------


@pytest.mark.parametrize(
    "xml",
    [
        '<w:rtl w:val="0"/>',
        "<w:rtl/>",
        "<w:cs/>",
        '<w:kern w:val="0"/>',
        '<w:kern w:val="28"/>',
        '<w:spacing w:val="0"/>',
        '<w:spacing w:val="-10"/>',
        '<w:position w:val="0"/>',
        '<w:vertAlign w:val="baseline"/>',
        "<w:outline/>",
        "<w:shadow/>",
        "<w:emboss/>",
        "<w:imprint/>",
        '<w:em w:val="underDot"/>',
        '<w:snapToGrid w:val="0"/>',
        "<w:specVanish/>",
    ],
)
def test_run_property_round_trips_on_its_run_only(xml: str) -> None:
    root = _saved(
        f"<w:p><w:r><w:t>a</w:t></w:r><w:r><w:rPr>{xml}</w:rPr><w:t>b</w:t></w:r>"
        "<w:r><w:t>c</w:t></w:r></w:p>"
    )
    want = _shape(etree.fromstring(f'<w:x xmlns:w="{W}">{xml}</w:x>')[0])
    runs = root.findall(".//w:r", _NS)
    assert ["".join(r.itertext()) for r in runs] == ["a", "b", "c"]
    assert [[_shape(el) for el in r.iterfind("w:rPr/*", _NS)] for r in runs] == [[], [want], []]


@pytest.mark.parametrize(
    "xml",
    [
        "<w:bidi/>",
        "<w:pageBreakBefore/>",
        '<w:pageBreakBefore w:val="0"/>',
        '<w:keepNext w:val="0"/>',
        '<w:keepLines w:val="0"/>',
        "<w:widowControl/>",
        "<w:suppressLineNumbers/>",
        '<w:textDirection w:val="tbRl"/>',
        '<w:textAlignment w:val="center"/>',
    ],
)
def test_paragraph_property_round_trips(xml: str) -> None:
    root = _saved(f"<w:p><w:pPr>{xml}</w:pPr><w:r><w:t>a</w:t></w:r></w:p>")
    want = _shape(etree.fromstring(f'<w:x xmlns:w="{W}">{xml}</w:x>')[0])
    assert want in [_shape(el) for el in root.iterfind(".//w:pPr/*", _NS)]


def test_table_and_cell_direction_round_trip() -> None:
    root = _saved(
        '<w:tbl><w:tblPr><w:bidiVisual/></w:tblPr><w:tr><w:tc><w:tcPr><w:tcW w:w="900" '
        'w:type="dxa"/><w:textDirection w:val="btLr"/></w:tcPr><w:p/></w:tc></w:tr></w:tbl><w:p/>'
    )
    assert root.find(".//w:tblPr/w:bidiVisual", _NS) is not None
    assert _shape(root.find(".//w:tcPr/w:textDirection", _NS)) == ("textDirection", {"val": "btLr"})


def test_values_written_as_off_override_the_style() -> None:
    doc = read_docx(
        _docx(
            '<w:p><w:pPr><w:pageBreakBefore/><w:widowControl w:val="0"/></w:pPr>'
            '<w:r><w:rPr><w:rtl/><w:spacing w:val="40"/></w:rPr><w:t>a</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pageBreakBefore w:val="0"/><w:widowControl/></w:pPr>'
            '<w:r><w:rPr><w:rtl w:val="0"/><w:spacing w:val="0"/></w:rPr><w:t>b</w:t></w:r></w:p>'
        )
    )
    style, own = doc.main.blocks[:2]
    p_pr = merge_p_props(style.p_pr, own.p_pr)
    assert (p_pr.page_break_before, p_pr.widow_control) == (False, True)
    r_pr = merge_r_props(style.runs[0].r_pr, own.runs[0].r_pr)
    assert (r_pr.rtl, r_pr.spacing) == (False, 0.0)


# -- fields (#999) ------------------------------------------------------------


def _field(instr: str, result: str) -> str:
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve"> {instr} </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f'<w:r><w:t>{result}</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


_TARGET = (
    '<w:bookmarkStart w:id="7" w:name="here"/><w:r><w:t>x</w:t></w:r><w:bookmarkEnd w:id="7"/>'
)


def test_layout_keeps_the_page_references_of_the_file(qapp) -> None:
    body = f"<w:p>{_field('PAGEREF here', '42')}{_field('PAGEREF gone', '43')}</w:p>"
    doc = read_docx(_docx(f"{body}<w:p>{_TARGET}</w:p>"))
    paginate_document(doc)
    text = "".join(_root(write_docx(doc)).itertext())
    assert "42" in text and "43" in text
    assert "not defined" not in text


def test_update_finds_a_bookmark_in_a_table(qapp) -> None:
    page = "<w:p><w:pPr><w:pageBreakBefore/></w:pPr><w:r><w:t>two</w:t></w:r></w:p>"
    table = f"<w:tbl><w:tr><w:tc><w:p>{_TARGET}</w:p></w:tc></w:tr></w:tbl><w:p/>"
    doc = read_docx(_docx(f"<w:p>{_field('PAGEREF here', '42')}</w:p>{page}{table}"))
    result = paginate_document(doc)
    update_fields(doc, result)
    assert [r.text for r in doc.main.blocks[0].runs if isinstance(r, TextItem)] == ["2"]


def test_page_field_in_a_table_cell_shows_its_own_page(qapp) -> None:
    page = "<w:p><w:pPr><w:pageBreakBefore/></w:pPr><w:r><w:t>two</w:t></w:r></w:p>"
    table = f"<w:tbl><w:tr><w:tc><w:p>{_field('PAGE', '9')}</w:p></w:tc></w:tr></w:tbl><w:p/>"
    doc = read_docx(_docx(f"<w:p/>{page}{table}"))
    paginate_document(doc)
    cell = doc.main.blocks[2].rows[0].cells[0]
    assert [r.text for r in cell.blocks[0].runs if isinstance(r, TextItem)] == ["2"]


def test_a_missing_bookmark_is_an_error_only_on_update(qapp) -> None:
    doc = read_docx(_docx("<w:p/>"))
    para = doc.main.blocks[0]
    insert_field(para, 0, "PAGEREF", "PAGEREF gone", cached_text="5")
    result = paginate_document(doc)
    assert [r.text for r in para.runs if isinstance(r, TextItem) and r.text] == ["5"]
    update_fields(doc, result)
    assert "not defined" in "".join(r.text for r in para.runs if isinstance(r, TextItem))


@pytest.mark.parametrize(
    ("switch", "section", "want"),
    [
        (r"\* roman", "decimal", "iv"),
        (r"\* Roman", "decimal", "IV"),
        (r"\* ROMAN", "decimal", "IV"),
        (r"\* alphabetic", "decimal", "d"),
        (r"\* ALPHABETIC", "decimal", "D"),
        (r"\* Arabic", "lowerRoman", "4"),
        (r"\* MERGEFORMAT", "lowerRoman", "iv"),
        ("", "upperRoman", "IV"),
    ],
)
def test_page_number_switches(switch: str, section: str, want: str) -> None:
    ctx = FieldContext(page_number=4, total_pages=4, page_number_format=section)
    doc = read_docx(_docx("<w:p/>"))
    assert evaluate_field(f"PAGE {switch}", doc, ctx) == want
    if section == "decimal":
        assert evaluate_field(f"NUMPAGES {switch}", doc, ctx) == want


# -- structure (#1001) --------------------------------------------------------


def _drawing(kind: str, cx: int, graphic: str) -> str:
    place = (
        '<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column">'
        "<wp:posOffset>9</wp:posOffset>"
        '</wp:positionH><wp:positionV relativeFrom="paragraph"><wp:posOffset>9</wp:posOffset>'
        "</wp:positionV>"
    )
    anchor = (
        ' simplePos="0" relativeHeight="1" behindDoc="0" locked="0" layoutInCell="1" '
        'allowOverlap="1"'
    )
    floats = kind == "anchor"
    return (
        f"<w:r><w:drawing><wp:{kind}{anchor if floats else ''}>{place if floats else ''}"
        f'<wp:extent cx="{cx}" cy="{cx}"/>{"<wp:wrapNone/>" if floats else ""}'
        f'<wp:docPr id="{cx}" name="d{cx}"/><a:graphic><a:graphicData uri="http://schemas.'
        f'microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr/><wps:spPr>'
        f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cx}"/></a:xfrm><a:prstGeom '
        f'prst="rect"><a:avLst/></a:prstGeom></wps:spPr>{graphic}<wps:bodyPr/></wps:wsp>'
        f"</a:graphicData></a:graphic></wp:{kind}></w:drawing></w:r>"
    )


def test_drawing_in_a_text_box_stays_inline_with_its_size() -> None:
    inner = _drawing("inline", 127000, "")
    text = f"<wps:txbx><w:txbxContent><w:p>{inner}</w:p></w:txbxContent></wps:txbx>"
    root = _saved(f"<w:p>{_drawing('anchor', 1270000, text)}</w:p>")
    inline = root.find(".//w:txbxContent//wp:inline", _NS)
    assert inline is not None
    assert inline.find("wp:extent", _NS).get("cx") == "127000"
    assert len(root.findall(".//wp:anchor", _NS)) == 1


def test_table_in_a_paragraph_is_read_behind_it() -> None:
    table = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>in</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    body = (
        f"<w:tbl><w:tr><w:tc><w:p><w:r><w:t>out</w:t></w:r>{table}</w:p></w:tc></w:tr></w:tbl>"
        "<w:p><w:r><w:t>end</w:t></w:r></w:p>"
    )
    doc = read_docx(_docx(body))
    blocks = doc.main.blocks[0].rows[0].cells[0].blocks
    assert [isinstance(b, Table) for b in blocks] == [False, True, False]
    assert "".join(_root(write_docx(doc)).itertext()) == "outinend"


_CHANGED = (
    '<w:p><w:pPr><w:pStyle w:val="New"/><w:jc w:val="center"/>'
    '<w:pPrChange w:id="1" w:author="Ann" w:date="2020-01-02T03:04:05Z"><w:pPr>'
    '<w:pStyle w:val="Old"/><w:spacing w:after="0"/></w:pPr></w:pPrChange></w:pPr>'
    "<w:r><w:t>a</w:t></w:r></w:p>"
)


def test_tracked_paragraph_formatting_round_trips() -> None:
    change = _saved(_CHANGED).find(".//w:pPr/w:pPrChange", _NS)
    assert change.get(f"{{{W}}}author") == "Ann"
    assert change.get(f"{{{W}}}date") == "2020-01-02T03:04:05Z"
    assert [_shape(el) for el in change.iterfind("w:pPr/*", _NS)] == [
        ("pStyle", {"val": "Old"}),
        ("spacing", {"after": "0"}),
    ]


def test_rejecting_tracked_paragraph_formatting_restores_it() -> None:
    doc = read_docx(_docx(_CHANGED))
    change = next(r for r in list_revisions(doc, doc.main) if r.type == "pchg")
    reject_revision(doc, change)
    para = doc.main.blocks[0]
    assert (para.p_pr.style, para.p_pr.jc, para.p_pr.chg) == ("Old", "left", None)


def test_permission_ranges_round_trip_where_they_stand() -> None:
    body = (
        '<w:p><w:permStart w:id="1" w:edGrp="everyone"/><w:r><w:t>a</w:t></w:r>'
        '<w:permEnd w:id="1"/></w:p>'
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc>"
        '<w:permStart w:id="2" w:ed="x@y"/><w:tc><w:p><w:r><w:t>c</w:t></w:r></w:p></w:tc>'
        '<w:permEnd w:id="2"/></w:tr></w:tbl><w:p/>'
    )
    marks = [el for el in _saved(body).iter() if "perm" in str(el.tag)]
    assert [_shape(el) for el in marks] == [
        ("permStart", {"id": "1", "edGrp": "everyone"}),
        ("permEnd", {"id": "1"}),
        ("permStart", {"id": "2", "ed": "x@y"}),
        ("permEnd", {"id": "2"}),
    ]
    parents = [etree.QName(el.getparent()).localname for el in marks]
    assert parents == ["p", "p", "tr", "tr"]


def test_rejecting_an_inserted_paragraph_leaves_the_next_one_alone() -> None:
    stamp = 'w:id="9" w:author="Ann"'
    inserted = (
        f"<w:p><w:pPr><w:rPr><w:ins {stamp}/></w:rPr><w:pPrChange {stamp}><w:pPr>"
        '<w:pStyle w:val="Old"/><w:jc w:val="center"/></w:pPr></w:pPrChange></w:pPr>'
        f"<w:ins {stamp}><w:r><w:t>new</w:t></w:r></w:ins></w:p>"
    )
    plain = '<w:p><w:pPr><w:pStyle w:val="Q"/></w:pPr><w:r><w:t>kept</w:t></w:r></w:p>'
    doc = read_docx(_docx(inserted + plain))
    reject_all_revisions(doc)
    (para,) = doc.main.paras
    assert (para.p_pr.style, para.p_pr.jc) == ("Q", "left")


def test_nested_table_is_not_taken_by_a_text_box_and_stays_in_its_section() -> None:
    table = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>in</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    text = (
        "<wps:txbx><w:txbxContent><w:p><w:r><w:t>box</w:t></w:r></w:p></w:txbxContent></wps:txbx>"
    )
    size = '<w:sectPr><w:pgSz w:w="9000" w:h="9000"/></w:sectPr>'
    body = f"<w:p><w:pPr>{size}</w:pPr>{table}{_drawing('inline', 1270000, text)}</w:p><w:p/>"
    doc = read_docx(_docx(body))
    host, lifted, end = doc.main.blocks[:3]
    assert isinstance(lifted, Table)
    assert host.sect is None and end.sect is not None and end.sect.pg_w == 450
    assert "".join(_root(write_docx(doc)).itertext()).count("in") == 1


@pytest.mark.parametrize(
    ("result", "settings", "want"),
    [("42", "", "42"), ("", "", "2"), ("0", "<w:updateFields/>", "2")],
)
def test_layout_fills_page_references_the_file_leaves_open(
    qapp, result: str, settings: str, want: str
) -> None:
    page = f"<w:p><w:pPr><w:pageBreakBefore/></w:pPr>{_TARGET}</w:p>"
    data = _docx(f"<w:p>{_field('PAGEREF here', result)}</w:p>{page}")
    if settings:
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings"
        buf = io.BytesIO(data)
        with zipfile.ZipFile(buf, "a") as z:
            z.writestr("word/settings.xml", f'<w:settings xmlns:w="{W}">{settings}</w:settings>')
            z.writestr(
                "word/_rels/document.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                f'relationships"><Relationship Id="rId1" Type="{rel}" Target="settings.xml"/>'
                "</Relationships>",
            )
        data = buf.getvalue()
    doc = read_docx(data)
    paginate_document(doc)
    texts = [r.text for r in doc.main.paras[0].runs if isinstance(r, TextItem) and r.text]
    assert texts == [want]


def test_layout_notices_an_explicit_off() -> None:
    run, para = RunProperties(), ParagraphProperties()
    before = _r_pr_fp(run), _p_pr_fp(para)
    for name in ("spacing_explicit", "rtl_off", "position_explicit", "vert_explicit"):
        assert _r_pr_fp(RunProperties(**{name: True})) != before[0]
    for name in ("keep_next_off", "keep_lines_off", "page_break_before_off"):
        assert _p_pr_fp(ParagraphProperties(**{name: True})) != before[1]
    assert _p_pr_fp(ParagraphProperties(widow_control_explicit=True)) != before[1]


def test_copied_text_brings_no_permission_marks() -> None:
    from atboffice.modules.writer.models.position import DocPos

    body = (
        '<w:p><w:permStart w:id="1" w:edGrp="everyone"/><w:r><w:t>abc</w:t></w:r>'
        '<w:permEnd w:id="1"/></w:p>'
    )
    doc = read_docx(_docx(body))
    reindex(doc)
    para = doc.main.paras[0]
    (copied,) = extract_fragment(doc, DocPos(para.id, 0), DocPos(para.id, 3))
    assert [r.t for r in copied.runs] == ["text"]
    assert [r.t for r in para.runs] == ["perm", "text", "perm"]


# -- the evidence files, when scripts/fetch_corpora.py was run ----------------

_KEPT = ("bidi", "bidiVisual", "textDirection", "em", "outline", "shadow", "emboss", "imprint")
_KEPT += ("pageBreakBefore", "pPrChange", "permStart", "permEnd", "inline")
_EVIDENCE = (
    "0c32503396d6 0dd6eeffe617 046a43ff5c33 04bda1433522 27d50c1e94c2 683c9c1c8736 298361c9b2c3 "
    "8bb54411459a 077d6065368d 28df0cb75c61 5a653ca43883 505e9b3cc55b 16cc05f2b84d 577d587fc59b "
    "ff31451728d4 c7e43013b2e6 85edfe608fc5"
).split()


@pytest.mark.parametrize("digest", _EVIDENCE)
def test_evidence_file_keeps_its_formatting(digest: str) -> None:
    path = next(_CORPUS.glob(f"*{digest}*"), None) if _CORPUS.is_dir() else None
    if path is None:
        pytest.skip("Optional full_corpus not downloaded")

    def counts(data: bytes) -> Counter[str]:
        found: Counter[str] = Counter()
        for el in _root(data).iter(etree.Element):
            name, attrs = _shape(el)
            if name in _KEPT:
                found[name] += 1
            elif name == "pStyle" and attrs.get("val") != "Normal":
                found[f"pStyle {attrs.get('val')}"] += 1
        return found

    source = path.read_bytes()
    assert counts(write_docx(read_docx(source))) == counts(source)
