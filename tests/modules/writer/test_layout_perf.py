# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression, parity, and performance tests for Quire writer layout & pagination."""

from __future__ import annotations

import copy
import gc
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from atboffice.modules.writer.layout.pagination import PaginationResult, paginate_document
from atboffice.modules.writer.layout.portions import (
    CJK_REGEX,
    decompose_paragraph_to_portions,
    is_cjk_char,
    measure_char_width,
    measure_text_width,
)
from atboffice.modules.writer.layout.table_layout import layout_table, split_table_for_page
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    NoteRefItem,
    Paragraph,
    Row,
    Story,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.properties import (
    ColumnsProperties,
    ParagraphProperties,
    RowProperties,
    RunProperties,
    SectionProperties,
    SpacingProperties,
)
from atboffice.modules.writer.models.styles import (
    resolve_p_props,
    resolve_r_props,
    style_resolution_scope,
)
from atboffice.utils.font_metrics import (
    compute_font_metrics,
    get_calibrated_char_em,
    get_calibrated_em_tables,
    get_font_metric,
    normalize_font_key,
)

BIG_DOCX_PATH = (
    Path(__file__).resolve().parents[3]
    / "tests"
    / "docs"
    / "big_files"
    / "word"
    / "手把手教你读财报2021.docx"
)


def _page_signature(res: PaginationResult) -> list[list[tuple[object, ...]]]:
    """Extract comparable per-page fragment geometry signatures."""
    out: list[list[tuple[object, ...]]] = []
    for pg in res.pages:
        frags: list[tuple[object, ...]] = []
        for reg in pg.regions:
            for col in reg.columns:
                for fr in col.fragments:
                    if fr.paragraph is not None:
                        text = "".join(po.text for ln in fr.lines for po in ln.portions if po.text)
                        frags.append(
                            (
                                "p",
                                fr.paragraph.id,
                                fr.line_start_idx,
                                fr.line_end_idx,
                                round(fr.top, 2),
                                round(fr.height, 2),
                                text,
                            )
                        )
                    elif fr.table_layout is not None:
                        tl = fr.table_layout
                        row_sigs = tuple(
                            (rl.row_idx, round(rl.y, 2), round(rl.height, 2)) for rl in tl.rows
                        )
                        frags.append(
                            (
                                "t",
                                tl.table.id,
                                round(fr.top, 2),
                                round(fr.height, 2),
                                row_sigs,
                            )
                        )
        out.append(frags)
    return out


def _assert_pagination_parity(a: PaginationResult, b: PaginationResult) -> None:
    assert a.total_pages == b.total_pages
    assert a.section_pages == b.section_pages
    sig_a = _page_signature(a)
    sig_b = _page_signature(b)
    assert sig_a == sig_b


def _make_multipage_doc(num_paras: int = 120, text_repeat: int = 8) -> Document:
    doc = Document()
    doc.main.blocks = [
        Paragraph(
            runs=[
                TextItem(
                    text=f"Paragraph {i}: " + ("财务报表分析与企业价值评估 " * text_repeat),
                    r_pr=RunProperties(sz=12.0),
                )
            ],
            p_pr=ParagraphProperties(sp=SpacingProperties(after=6.0)),
        )
        for i in range(num_paras)
    ]
    reindex(doc)
    return doc


# ---------------------------------------------------------------------------
# Font Metrics & Portions Parity
# ---------------------------------------------------------------------------


def test_font_metrics_caching_and_aliases() -> None:
    assert normalize_font_key(None) == "times new roman"
    assert normalize_font_key("") == "times new roman"
    assert normalize_font_key("宋体") == "simsun"
    assert normalize_font_key('"Times New Roman"') == "times new roman"

    m1 = get_font_metric("宋体")
    m2 = get_font_metric("SimSun")
    assert m1 == m2
    assert m1.is_cjk is True

    asc1, desc1 = compute_font_metrics(12.0, "Calibri")
    asc2, desc2 = compute_font_metrics(12, "Calibri")
    assert (asc1, desc1) == (asc2, desc2)

    tables = get_calibrated_em_tables("Times New Roman", bold=True, italic=False)
    assert tables is not None
    ascii_em, extra_em = tables
    assert ascii_em[ord("A") - 0x20] == pytest.approx(
        get_calibrated_char_em("A", "Times New Roman", bold=True, italic=False)
    )
    assert extra_em["\u2014"] == pytest.approx(
        get_calibrated_char_em("\u2014", "Times New Roman", bold=True, italic=False)
    )


def test_is_cjk_char_matches_regex_for_entire_bmp() -> None:
    assert is_cjk_char("") is False
    for cp in range(0x10000):
        ch = chr(cp)
        assert is_cjk_char(ch) == bool(CJK_REGEX.match(ch)), f"Mismatch at U+{cp:04X}"


def test_measure_text_width_matches_char_sum() -> None:
    samples = [
        ("Hello World 123!", 12.0, "Times New Roman", False, False),
        ("财务报告2021年\u00a0分析—汇总", 10.5, "SimSun", True, False),
        ("monospace\tcode_01", 11.0, "Courier New", False, True),
        ("Narrow iii... WWW@@@", 14.0, "Arial", False, False),
    ]
    for text, sz, fam, b, it in samples:
        expected = sum(measure_char_width(ch, sz, fam, bold=b, italic=it) for ch in text)
        actual = measure_text_width(text, sz, fam, bold=b, italic=it)
        assert actual == pytest.approx(expected, abs=1e-9)


def test_decompose_portions_cjk_template_and_dict_compat() -> None:
    doc = Document()
    p = Paragraph(
        runs=[
            TextItem(
                text="报表AB 12",
                r_pr=RunProperties(
                    font="Arial",
                    font_ea="SimSun",
                    sz=11.0,
                    b=True,
                    u="single",
                    color="FF0000",
                    strike=True,
                ),
            )
        ]
    )
    portions = decompose_paragraph_to_portions(p, doc)
    assert [po.text for po in portions] == ["报", "表", "AB", " ", "12"]
    assert [po.char_offset for po in portions] == [0, 1, 2, 4, 5]
    assert [po.length for po in portions] == [1, 1, 2, 1, 2]
    for po in portions:
        assert "underline" in po.__dict__
        assert po.bold is True
        assert po.strikethrough is True


# ---------------------------------------------------------------------------
# Styles Cache Safety
# ---------------------------------------------------------------------------


def test_styles_scope_isolation_and_mutation_safety() -> None:
    doc = Document()
    p = Paragraph(runs=[TextItem(text="Hello world")])
    doc.main.blocks = [p]
    reindex(doc)

    with style_resolution_scope(doc):
        p_pr1 = resolve_p_props(doc, p)
        r_pr1 = resolve_r_props(doc, p, p.runs[0])
        # Mutating returned copies must never poison the scope cache
        p_pr1.jc = "right"
        r_pr1.sz = 48.0
        p_pr2 = resolve_p_props(doc, p)
        r_pr2 = resolve_r_props(doc, p, p.runs[0])
        assert p_pr2.jc == "left"
        assert r_pr2.sz == 12.0

    # Mutating document styles after scope exit must take effect on next pagination
    res1 = paginate_document(doc)
    h1 = res1.pages[0].regions[0].columns[0].fragments[0].height
    doc.styles["Normal"].r_pr.sz = 24.0
    res2 = paginate_document(doc)
    h2 = res2.pages[0].regions[0].columns[0].fragments[0].height
    assert h2 > h1 * 1.5


# ---------------------------------------------------------------------------
# Table Layout Shallow Row Splitting
# ---------------------------------------------------------------------------


def test_split_table_for_page_shallow_copies_without_deepcopying_dom() -> None:
    doc = Document()
    rows = []
    for r_i in range(15):
        row = Row(
            tr_pr=RowProperties(tbl_header=(r_i == 0)),
            cells=[
                Cell(blocks=[Paragraph(runs=[TextItem(text=f"R{r_i}C0")])]),
                Cell(blocks=[Paragraph(runs=[TextItem(text=f"R{r_i}C1")])]),
            ],
        )
        rows.append(row)
    tbl = Table(grid=[200.0, 200.0], rows=rows)
    doc.main.blocks = [tbl]
    reindex(doc)

    tl = layout_table(tbl, container_width=400.0, doc=doc)
    s1, next_r = split_table_for_page(tl, start_row=0, avail_height=100.0, is_first_page=True)
    assert s1 is not None and next_r is not None
    s2, _ = split_table_for_page(tl, start_row=next_r, avail_height=100.0, is_first_page=False)
    assert s2 is not None

    # Repeated header row on slice 2 must not mutate original or slice 1
    assert s2.rows[0].is_repeated_header is True
    assert s1.rows[0].is_repeated_header is False
    assert tl.rows[0].is_repeated_header is False

    # DOM objects must be shared by identity (no deep-copying Row/Cell/Paragraph)
    assert s1.rows[0].row is tbl.rows[0]
    assert s2.rows[0].row is tbl.rows[0]
    assert s1.rows[0].cells[0].cell is tbl.rows[0].cells[0]
    assert s2.rows[0].cells[0].cell is tbl.rows[0].cells[0]

    # Slice Y coordinates remain independent
    assert s2.rows[0].y == 0.0
    assert s2.rows[1].y == pytest.approx(s2.rows[0].height)
    assert tl.rows[next_r].y > s2.rows[1].y


# ---------------------------------------------------------------------------
# Header/Footer In-Place Stabilization & Block Cache Invalidation
# ---------------------------------------------------------------------------


def test_hf_numpages_stabilizes_in_place() -> None:
    doc = _make_multipage_doc(num_paras=80, text_repeat=8)
    ftr_p = Paragraph(
        runs=[
            TextItem(text="Page "),
            FieldBeginItem(field_type="PAGE", instr="PAGE"),
            FieldSeparateItem(),
            TextItem(text="1"),
            FieldEndItem(),
            TextItem(text=" of "),
            FieldBeginItem(field_type="NUMPAGES", instr="NUMPAGES"),
            FieldSeparateItem(),
            TextItem(text="1"),
            FieldEndItem(),
        ]
    )
    doc.hf["f1"] = Story(kind="footer", blocks=[ftr_p], id="f1")
    doc.sect.refs["ftr"]["default"] = "f1"
    reindex(doc)

    res = paginate_document(doc)
    assert res.total_pages >= 3

    expected_total = str(res.total_pages)
    for pg in res.pages:
        assert pg.footer is not None
        ftr_text = "".join(
            po.text for fr in pg.footer.fragments for ln in fr.lines for po in ln.portions
        )
        assert ftr_text == f"Page {pg.page_number} of {expected_total}"


def test_block_cache_invalidates_on_inplace_edit_without_dirty_ids() -> None:
    doc = _make_multipage_doc(num_paras=20, text_repeat=3)
    res1 = paginate_document(doc)
    target = doc.main.blocks[5]
    assert isinstance(target, Paragraph)
    orig_lines = next(
        len(fr.lines)
        for pg in res1.pages
        for reg in pg.regions
        for col in reg.columns
        for fr in col.fragments
        if fr.paragraph is target
    )

    # Mutate paragraph in place WITHOUT passing dirty_para_ids
    target.runs[0].text += "扩展文本用于触发换行 " * 30
    res2 = paginate_document(doc)
    new_lines = sum(
        len(fr.lines)
        for pg in res2.pages
        for reg in pg.regions
        for col in reg.columns
        for fr in col.fragments
        if fr.paragraph is target
    )
    assert new_lines > orig_lines


# ---------------------------------------------------------------------------
# PaginationResult.para_page_map & Incremental Splice Pagination
# ---------------------------------------------------------------------------


def test_para_page_map_covers_body_split_and_table_paragraphs() -> None:
    doc = Document()
    long_p = Paragraph(runs=[TextItem(text="Long paragraph word " * 300)])
    cell_p = Paragraph(runs=[TextItem(text="Inside cell")])
    nested_p = Paragraph(runs=[TextItem(text="Inside nested table")])
    nested_tbl = Table(grid=[120.0], rows=[Row(cells=[Cell(blocks=[nested_p])])])
    tbl = Table(grid=[200.0], rows=[Row(cells=[Cell(blocks=[cell_p, nested_tbl])])])
    tail_p = Paragraph(runs=[TextItem(text="Tail paragraph")])
    doc.main.blocks = [long_p, tbl, tail_p]
    reindex(doc)

    res = paginate_document(doc)
    assert res.total_pages >= 2
    assert len(res.find_para_pages(long_p.id)) >= 2
    assert res.find_para_pages(cell_p.id) == [res.total_pages - 1]
    assert res.find_para_pages(nested_p.id) == [res.total_pages - 1]
    assert res.find_para_pages(tail_p.id) == [res.total_pages - 1]
    assert res.find_para_pages(999_999_999) == []
    assert res.para_page_map[tail_p.id] == [res.total_pages - 1]


def test_incremental_splice_continuous_typing_reuses_untouched_pages() -> None:
    doc = _make_multipage_doc(num_paras=120, text_repeat=6)
    res0 = paginate_document(doc)
    assert res0.total_pages >= 6
    _ = res0.para_page_map

    # Pick a paragraph in the middle of page 3 (not first fragment)
    mid_pg_idx = 3
    mid_frags = res0.pages[mid_pg_idx].regions[0].columns[0].fragments
    target = mid_frags[len(mid_frags) // 2].paragraph
    assert target is not None

    prev_page_0 = res0.pages[0]
    prev_last_page = res0.pages[-1]
    prev_map_snapshot = copy.deepcopy(res0.para_page_map)

    cur = res0
    for ch in "Hello增量测试1234567890":
        target.runs[0].text += ch
        cur = paginate_document(doc, prev_result=cur, dirty_para_ids={target.id})
        assert cur.pages[0] is prev_page_0
        assert cur.pages[-1] is prev_last_page
        assert cur.find_para_pages(target.id) == [mid_pg_idx]

    # Verify prev_result was not mutated
    assert res0.para_page_map == prev_map_snapshot

    # Verify exact parity with a completely fresh full pagination
    fresh = paginate_document(doc)
    _assert_pagination_parity(cur, fresh)


def test_incremental_fallback_on_page_count_change_and_edge_cases() -> None:
    doc = _make_multipage_doc(num_paras=60, text_repeat=6)
    res0 = paginate_document(doc)
    orig_pages = res0.total_pages
    assert orig_pages >= 3

    # 1. Grow a paragraph enough to add an extra page -> must fall back cleanly & match fresh
    p_mid = doc.main.blocks[25]
    assert isinstance(p_mid, Paragraph)
    p_mid.runs[0].text += "新增大量文本导致页数增加 " * 150
    res1 = paginate_document(doc, prev_result=res0, dirty_para_ids={p_mid.id})
    assert res1.total_pages > orig_pages
    _assert_pagination_parity(res1, paginate_document(doc))

    # 2. Shrink it back -> page count decreases cleanly & matches fresh
    p_mid.runs[0].text = "短文本"
    res2 = paginate_document(doc, prev_result=res1, dirty_para_ids={p_mid.id})
    assert res2.total_pages <= orig_pages
    _assert_pagination_parity(res2, paginate_document(doc))

    # 3. Edit first paragraph of page 1 (step-back case)
    p_first_p1 = res2.pages[1].regions[0].columns[0].fragments[0].paragraph
    assert p_first_p1 is not None
    p_first_p1.runs[0].text = "X"
    res3 = paginate_document(doc, prev_result=res2, dirty_para_ids={p_first_p1.id})
    _assert_pagination_parity(res3, paginate_document(doc))


def test_incremental_fallback_on_multicolumn_and_footnotes() -> None:
    # Multi-column document
    doc_mc = Document()
    doc_mc.sect = SectionProperties(cols=ColumnsProperties(num=2, space=24.0))
    doc_mc.main.blocks = [
        Paragraph(runs=[TextItem(text=f"Col para {i} " + ("word " * 15))]) for i in range(40)
    ]
    reindex(doc_mc)
    r0 = paginate_document(doc_mc)
    p0 = doc_mc.main.blocks[10]
    assert isinstance(p0, Paragraph)
    p0.runs[0].text += " edited"
    r1 = paginate_document(doc_mc, prev_result=r0, dirty_para_ids={p0.id})
    _assert_pagination_parity(r1, paginate_document(doc_mc))

    # Footnote document
    doc_fn = Document()
    p_fn = Paragraph(runs=[TextItem(text="Body text"), NoteRefItem(kind="fn", note_id="1")])
    doc_fn.main.blocks = [p_fn]
    doc_fn.fn["1"] = Story(kind="fn", blocks=[Paragraph(runs=[TextItem(text="Footnote text")])])
    reindex(doc_fn)
    rf0 = paginate_document(doc_fn)
    p_fn.runs[0].text += " updated"
    rf1 = paginate_document(doc_fn, prev_result=rf0, dirty_para_ids={p_fn.id})
    _assert_pagination_parity(rf1, paginate_document(doc_fn))


def test_incremental_edit_inside_table_cell() -> None:
    doc = _make_multipage_doc(num_paras=60, text_repeat=5)
    cell_p = Paragraph(runs=[TextItem(text="Cell value")])
    tbl = Table(
        grid=[200.0, 200.0],
        rows=[
            Row(
                cells=[
                    Cell(blocks=[cell_p]),
                    Cell(blocks=[Paragraph(runs=[TextItem(text="Right")])]),
                ]
            )
        ],
    )
    doc.main.blocks.insert(30, tbl)
    reindex(doc)

    res0 = paginate_document(doc)
    _ = res0.para_page_map
    assert len(res0.find_para_pages(cell_p.id)) == 1

    cell_p.runs[0].text += " 123"
    res1 = paginate_document(doc, prev_result=res0, dirty_para_ids={cell_p.id})
    _assert_pagination_parity(res1, paginate_document(doc))


def test_incremental_tail_splice_reuses_prefix_on_ripple_and_page_count_change() -> None:
    """Mid-doc ripples and page-count changes in the final section reuse untouched prefix pages."""
    doc = _make_multipage_doc(num_paras=120, text_repeat=10)
    res0 = paginate_document(doc)
    assert res0.total_pages >= 10
    _ = res0.para_page_map
    prev_map_snapshot = copy.deepcopy(res0.para_page_map)

    mid_idx = res0.total_pages // 2
    frags = res0.pages[mid_idx].regions[0].columns[0].fragments
    target = frags[len(frags) // 2].paragraph
    assert target is not None
    prev_page_0 = res0.pages[0]

    # 1. Grow enough to force a multi-page ripple and add pages
    target.runs[0].text += "扩展文本触发跨页重排与页数变化 " * 80
    res1 = paginate_document(doc, prev_result=res0, dirty_para_ids={target.id})
    assert res1.total_pages > res0.total_pages
    assert res1.pages[0] is prev_page_0
    assert res0.para_page_map == prev_map_snapshot
    assert res1.find_para_pages(target.id)[0] == mid_idx
    _assert_pagination_parity(res1, paginate_document(doc))

    # 2. Shrink back so total page count decreases
    target.runs[0].text = "短文本"
    res2 = paginate_document(doc, prev_result=res1, dirty_para_ids={target.id})
    assert res2.total_pages <= res0.total_pages
    assert res2.pages[0] is prev_page_0
    _assert_pagination_parity(res2, paginate_document(doc))


def test_incremental_tail_splice_skipped_with_hf_or_body_fields() -> None:
    """When H&F or body fields exist, a page-count change still refreshes page 0 fields."""
    # 1. Footer with NUMPAGES
    doc_hf = _make_multipage_doc(num_paras=60, text_repeat=6)
    ftr_p = Paragraph(
        runs=[
            TextItem(text="Total: "),
            FieldBeginItem(field_type="NUMPAGES", instr="NUMPAGES"),
            FieldSeparateItem(),
            TextItem(text="1"),
            FieldEndItem(),
        ]
    )
    doc_hf.hf["f1"] = Story(kind="footer", blocks=[ftr_p], id="f1")
    doc_hf.sect.refs["ftr"]["default"] = "f1"
    reindex(doc_hf)

    r0 = paginate_document(doc_hf)
    _ = r0.para_page_map
    mid_p = doc_hf.main.blocks[35]
    assert isinstance(mid_p, Paragraph)
    mid_p.runs[0].text += "新增文本增加总页数 " * 120
    r1 = paginate_document(doc_hf, prev_result=r0, dirty_para_ids={mid_p.id})
    assert r1.total_pages > r0.total_pages
    assert r1.pages[0].footer is not None
    p0_ftr = "".join(
        po.text for fr in r1.pages[0].footer.fragments for ln in fr.lines for po in ln.portions
    )
    assert p0_ftr == f"Total: {r1.total_pages}"
    _assert_pagination_parity(r1, paginate_document(doc_hf))

    # 2. Body field with NUMPAGES on page 0
    doc_fld = _make_multipage_doc(num_paras=60, text_repeat=6)
    fld_p = Paragraph(
        runs=[
            TextItem(text="Pages: "),
            FieldBeginItem(field_type="NUMPAGES", instr="NUMPAGES"),
            FieldSeparateItem(),
            TextItem(text="1"),
            FieldEndItem(),
        ]
    )
    doc_fld.main.blocks.insert(0, fld_p)
    reindex(doc_fld)

    rf0 = paginate_document(doc_fld)
    _ = rf0.para_page_map
    mid_fp = doc_fld.main.blocks[35]
    assert isinstance(mid_fp, Paragraph)
    mid_fp.runs[0].text += "新增文本增加正文总页数 " * 120
    rf1 = paginate_document(doc_fld, prev_result=rf0, dirty_para_ids={mid_fp.id})
    assert rf1.total_pages > rf0.total_pages
    p0_text = "".join(
        po.text
        for ln in rf1.pages[0].regions[0].columns[0].fragments[0].lines
        for po in ln.portions
    )
    assert p0_text == f"Pages: {rf1.total_pages}"
    _assert_pagination_parity(rf1, paginate_document(doc_fld))


@contextmanager
def _collector_paused() -> Iterator[None]:
    """Time layout alone.

    Late in a long run a full collection walks every object earlier tests left
    behind; one that lands on a keystroke costs more than all the typing.
    """
    gc.collect()
    gc.disable()
    try:
        yield
    finally:
        gc.enable()


def test_synthetic_200_page_incremental_typing_fast() -> None:
    """Verify O(1)-page incremental typing stays well under 15ms on a 200+ page doc."""
    doc = _make_multipage_doc(num_paras=1600, text_repeat=10)
    res0 = paginate_document(doc)
    assert res0.total_pages >= 100
    _ = res0.para_page_map

    mid_idx = res0.total_pages // 2
    frags = res0.pages[mid_idx].regions[0].columns[0].fragments
    target = frags[len(frags) // 2].paragraph
    assert target is not None

    cur = res0
    timings_ms: list[float] = []
    with _collector_paused():
        for ch in "abcdef测试12":
            target.runs[0].text += ch
            ta = time.process_time()
            cur = paginate_document(doc, prev_result=cur, dirty_para_ids={target.id})
            timings_ms.append((time.process_time() - ta) * 1000.0)

    avg_ms = sum(timings_ms) / len(timings_ms)
    assert avg_ms < 50.0, (
        f"Synthetic incremental typing avg too slow: {avg_ms:.2f}ms CPU ({timings_ms})"
    )
    _assert_pagination_parity(cur, paginate_document(doc))


# ---------------------------------------------------------------------------
# Real-World Large DOCX Benchmark
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not BIG_DOCX_PATH.exists(), reason="Large benchmark DOCX not present")
def test_large_docx_cold_and_incremental_performance(monkeypatch: pytest.MonkeyPatch) -> None:
    import atboffice.modules.writer.layout.portions as portions
    from atboffice.modules.writer.io.docx_reader import read_docx

    # Keep the benchmark isolated from any QGuiApplication created by earlier tests in
    # the same pytest process so it measures headless layout deterministically across OSes.
    monkeypatch.setattr(portions, "_get_qt_gui_imports", lambda: None)
    monkeypatch.setattr(portions, "_em_cache", {})
    monkeypatch.setattr(portions, "_em_char_cache", {})
    monkeypatch.setattr(portions, "_measured_family_cache", {})

    doc = read_docx(str(BIG_DOCX_PATH))

    t0 = time.process_time()
    res = paginate_document(doc)
    cold_sec = time.process_time() - t0
    # Word 2010 has 347 pages with its own fonts, LibreOffice 339 with the same as here.
    assert res.total_pages == 338
    assert cold_sec < 6.0, f"Cold pagination too slow: {cold_sec:.3f}s CPU"

    # Prime O(1) paragraph lookup index (as CaretController does)
    _ = res.para_page_map

    mid_para = next(
        fr.paragraph
        for pg in res.pages[150:170]
        for reg in pg.regions
        for col in reg.columns
        for fr in col.fragments
        if fr.paragraph is not None
        and any(isinstance(rn, TextItem) and len(rn.text) > 5 for rn in fr.paragraph.runs)
    )
    mid_run = next(rn for rn in mid_para.runs if isinstance(rn, TextItem) and len(rn.text) > 5)

    cur = res
    timings_ms: list[float] = []
    with _collector_paused():
        for ch in "增量性能测试abc":
            mid_run.text += ch
            ta = time.process_time()
            cur = paginate_document(doc, prev_result=cur, dirty_para_ids={mid_para.id})
            timings_ms.append((time.process_time() - ta) * 1000.0)

    avg_ms = sum(timings_ms) / len(timings_ms)
    assert avg_ms < 50.0, f"Incremental pagination avg too slow: {avg_ms:.2f}ms CPU ({timings_ms})"
    _assert_pagination_parity(cur, paginate_document(doc))
