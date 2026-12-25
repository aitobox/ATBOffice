# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Documents with hundreds of headers and footers open in reasonable time (#1017)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout import pagination
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models import revision
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    Story,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.properties import RevisionStamp, RunProperties

BOOK = Path(__file__).parents[2] / "docs/big_files/word/手把手教你读财报2021.docx"


def _field(instr: str) -> list[Any]:
    return [
        FieldBeginItem(instr=instr, field_type=instr.split()[0]),
        FieldSeparateItem(),
        TextItem("0"),
        FieldEndItem(),
    ]


def _doc(footer: list[Any], paragraphs: int = 200) -> Document:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("text " * 60)]) for _ in range(paragraphs)]
    doc.hf["f1"] = Story(kind="footer", blocks=[Paragraph(runs=footer)])
    doc.sect.refs.setdefault("ftr", {})["default"] = "f1"
    reindex(doc)
    return doc


def test_authors_of_many_stories_need_one_index(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("body")])]
    for i in range(30):
        stamp = RevisionStamp(author=f"Author {i % 3}")
        run = TextItem("x", r_pr=RunProperties(ins=stamp))
        doc.hf[f"h{i}"] = Story(kind="header", blocks=[Paragraph(runs=[run])])
    calls: list[int] = []
    real = revision.reindex
    monkeypatch.setattr(revision, "reindex", lambda d: calls.append(1) or real(d))
    assert revision.list_authors(doc) == ["Author 0", "Author 1", "Author 2"]
    assert len(calls) == 1


def _footer_text(page: Any) -> str:
    return "".join(
        po.text for frag in page.footer.fragments for ln in frag.lines for po in ln.portions
    ).replace(" ", "")


def test_reused_footers_show_the_number_of_their_own_page() -> None:
    result = paginate_document(_doc([*_field("PAGE"), TextItem("/"), *_field("NUMPAGES")]))
    total = len(result.pages)
    assert total > 5
    assert [_footer_text(p) for p in result.pages] == [f"{i + 1}/{total}" for i in range(total)]


def test_a_footer_is_laid_out_once_for_a_page_number(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = _doc(_field("PAGE"))
    pages = len(paginate_document(doc).pages)
    calls: list[int] = []
    real = pagination.layout_hf_story

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs["page_number"])
        return real(*args, **kwargs)

    monkeypatch.setattr(pagination, "layout_hf_story", spy)
    cache: dict[Any, Any] = {}
    for _ in range(3):  # the passes of one layout share the cache
        pagination._execute_single_pagination_pass(doc, hf_flags={}, static_hf_cache=cache)
    assert sorted(calls) == list(range(1, pages + 1))


def test_running_heads_are_not_shared_between_pages() -> None:
    doc = _doc(_field('STYLEREF "Heading 1"'))
    flags = pagination._classify_hf_story(doc.hf["f1"])
    assert flags[0] and flags[2] and not flags[3]
    assert pagination._classify_hf_story(_doc(_field("PAGE")).hf["f1"])[3]
    assert not pagination._classify_hf_story(_doc(_field("PAGEREF a")).hf["f1"])[3]


def test_evaluating_a_footer_leaves_its_stored_runs_alone() -> None:
    doc = _doc(_field("PAGE"))
    para = doc.hf["f1"].blocks[0]
    before = list(para.runs)
    shown = pagination._evaluate_hf_paragraph(para, doc, page_number=7, total_pages=9)
    assert [r.text for r in shown.runs if isinstance(r, TextItem)] == ["7"]
    assert para.runs == before and para.runs[2].text == "0"


def test_collection_rests_while_a_document_is_bound_and_goes_on_after(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gc

    from atboffice.modules.writer.views import canvas_view

    canvas = canvas_view.WriterCanvasView()
    qtbot.addWidget(canvas)
    seen: list[bool] = []
    real = canvas_view.paginate_document

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(gc.isenabled())
        return real(*args, **kwargs)

    monkeypatch.setattr(canvas_view, "paginate_document", spy)
    canvas.set_document(Document())
    assert seen == [False] and gc.isenabled()

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError

    monkeypatch.setattr(canvas_view, "paginate_document", fail)
    with pytest.raises(RuntimeError):
        canvas.set_document(Document())
    assert gc.isenabled()


@pytest.mark.skipif(not BOOK.exists(), reason="private corpus document not present")
def test_the_reported_book_has_words_page_count_and_an_empty_first_page() -> None:
    doc = read_docx(BOOK)
    result = paginate_document(doc)
    assert abs(len(result.pages) - 347) <= 10  # Word 2010: 347, LibreOffice: 339, WPS: 345
    first = [f.paragraph for f in result.pages[0].regions[0].columns[0].fragments]
    # Its first section holds only empty paragraphs: the page is blank in the file itself.
    assert all(p is None or not any(getattr(r, "text", "") for r in p.runs) for p in first)
