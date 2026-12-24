# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Review > Compare marks the differences between two documents (#929)."""

from __future__ import annotations

import copy
import io
import time

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.compare import compare_documents
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    Table,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.properties import RevisionStamp
from atboffice.modules.writer.models.revision import accept_all_revisions, reject_all_revisions
from atboffice.modules.writer.models.table import create_simple_table
from tests.writer.quire_command_helpers import Quire, make_document

STAMP = RevisionStamp(author="Li", date="2026-12-24T00:00:00Z")


def _texts(doc: Document) -> list[str]:
    out = []
    for block in doc.main.blocks:
        if isinstance(block, Paragraph):
            out.append(plain_text(block))
        else:
            out += ["|".join(plain_text(c.blocks[0]) for c in r.cells) for r in block.rows]
    return out


def _marks(p: Paragraph) -> list[tuple[str, str]]:
    kind = {(True, False): "+", (False, True): "-", (False, False): " "}
    return [(kind[bool(r.r_pr.ins), bool(r.r_pr.del_rev)], r.text) for r in p.runs]


A, B, C, D = "The first paragraph.", "Second one here.", "A third paragraph.", "最后一段文字。"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ([A, B, C], [A, B, C]),
        ([A, B, C], [A, C]),
        ([A, C], [A, B, C]),
        ([A, B], [A, B, C, D]),
        ([A, B, C, D], [A, B]),
        ([B, C], [A, B, C]),
        ([A, B, C], [C]),
        ([A, B], [C, D]),
        ([A], [A.replace("first", "very first")]),
        ([D], ["最后两段文字！"]),
        ([A, "", B], [A, B, ""]),
        (["one two three"], ["one three four"]),
        ([A, B, C], [C, A, B]),
        ([""], [A]),
        ([A], [""]),
    ],
    ids=lambda v: str(len(v)),
)
def test_accept_gives_the_new_text_and_reject_the_old(old: list[str], new: list[str]) -> None:
    older, newer = make_document(*old), make_document(*new)
    compare_documents(older, newer, STAMP)
    # The marks survive the file, too.
    newer = read_docx(io.BytesIO(write_docx(newer)))
    accepted, rejected = copy.deepcopy(newer), copy.deepcopy(newer)
    accept_all_revisions(accepted)
    reject_all_revisions(rejected)
    assert _texts(accepted) == new
    assert _texts(rejected) == old


def test_words_are_marked_one_by_one() -> None:
    older, newer = make_document("The quick brown fox"), make_document("The slow brown fox")
    found = compare_documents(older, newer, STAMP)
    assert _marks(newer.main.blocks[0]) == [
        (" ", "The "),
        ("-", "quick"),
        ("+", "slow"),
        (" ", " brown fox"),
    ]
    assert (found.inserted, found.deleted, found.unmarked) == (1, 1, 0)
    assert newer.main.blocks[0].runs[1].r_pr.del_rev.author == "Li"


def test_an_inserted_heading_leaves_no_trace_when_rejected() -> None:
    older, newer = make_document(A, C), make_document(A, B, C)
    newer.main.blocks[1].p_pr.style = "Heading1"
    compare_documents(older, newer, STAMP)
    reject_all_revisions(newer)
    assert _texts(newer) == [A, C]
    assert [p.p_pr.style for p in newer.main.blocks] == ["Normal", "Normal"]


def test_existing_revisions_count_as_accepted() -> None:
    older = make_document("one two")
    older.main.blocks[0].runs.append(TextItem(" three"))
    older.main.blocks[0].runs[-1].r_pr.ins = copy.copy(STAMP)
    newer = make_document("one two three")
    found = compare_documents(older, newer, STAMP)
    assert (found.inserted, found.deleted) == (0, 0)
    assert _marks(newer.main.blocks[0]) == [(" ", "one two three")]


def _table(*rows: str) -> Table:
    table = create_simple_table(len(rows), rows[0].count("|") + 1, 300.0)
    for row, text in zip(table.rows, rows):
        for cell, part in zip(row.cells, text.split("|")):
            cell.blocks = [Paragraph(runs=[TextItem(part)])]
    return table


def _with_table(*rows: str) -> Document:
    doc = make_document(A)
    doc.main.blocks += [_table(*rows), Paragraph()]
    return doc


def test_table_cells_are_compared_and_row_changes_reported() -> None:
    older, newer = _with_table("a|b", "c|d", "e|f"), _with_table("a|b", "c|changed", "e|f")
    found = compare_documents(older, newer, STAMP)
    assert (found.inserted, found.deleted, found.unmarked) == (1, 1, 0)
    reject_all_revisions(newer)
    assert _texts(newer) == [A, "a|b", "c|d", "e|f", ""]

    older, newer = _with_table("a|b"), _with_table("a|b", "new|row")
    assert compare_documents(older, newer, STAMP).unmarked == 1
    assert accept_all_revisions(newer) and _texts(newer) == [A, "a|b", "new|row", ""]


def test_a_deleted_table_is_shown_as_text() -> None:
    older, newer = _with_table("a|b", "c|d"), make_document(A, "")
    found = compare_documents(older, newer, STAMP)
    assert found.unmarked == 1
    assert "a\tb" in _texts(newer)
    accept_all_revisions(newer)
    assert _texts(newer) == [A, ""]


def test_command_compares_with_a_file_in_one_undo_step(tmp_path) -> None:
    path = tmp_path / "old.docx"
    path.write_bytes(write_docx(make_document(A, B)))
    q = Quire(A, B + " More.")
    data = q.ok("quire.review.compare", original=str(path), author="Li")
    assert data == {"inserted": 1, "deleted": 0, "unmarked": 0}
    assert ("+", " More.") in _marks(q.doc.main.blocks[1])
    q.session.history.undo()
    assert not any(r.r_pr.ins for p in q.doc.main.blocks for r in p.runs)
    assert "missing.docx" in q.error("quire.review.compare", original="missing.docx")["message"]


def test_an_unchanged_table_stays_when_a_paragraph_moves_past_it() -> None:
    older, newer = make_document("delta"), make_document("new para")
    older.main.blocks += [_table("a|b"), Paragraph()]
    newer.main.blocks += [_table("a|b"), Paragraph(runs=[TextItem("delta")])]
    assert compare_documents(older, newer, STAMP).unmarked == 0
    reject_all_revisions(newer)
    assert _texts(newer) == ["delta", "a|b", ""]


def test_a_replaced_picture_of_the_same_size_is_a_difference() -> None:
    def with_picture(data: bytes) -> Document:
        doc = make_document("text ")
        item = PictureItem(width=50.0, height=50.0, raw_data={"bytes": data, "ext": "png"})
        doc.main.blocks[0].runs.append(item)
        return doc

    same = compare_documents(with_picture(b"1"), with_picture(b"1"), STAMP)
    assert (same.inserted, same.unmarked) == (0, 0)
    other = compare_documents(with_picture(b"1"), with_picture(b"2"), STAMP)
    assert (other.inserted, other.unmarked) == (1, 1)


def test_a_changed_field_result_stays_inside_the_field() -> None:
    def with_field(result: str) -> Document:
        doc = make_document("")
        doc.main.blocks[0].runs = [
            TextItem("See page "),
            FieldBeginItem("PAGEREF", " PAGEREF x "),
            FieldSeparateItem(),
            TextItem(result),
            FieldEndItem(),
        ]
        return doc

    newer = with_field("two three")
    compare_documents(with_field("one"), newer, STAMP)
    reject_all_revisions(newer)
    assert [r.t for r in newer.main.blocks[0].runs] == ["text", "fb", "fs", "text", "fe"]
    assert _texts(newer) == ["See page one"]


def test_long_changed_passages_are_compared_quickly() -> None:
    lines = [" ".join(f"word{(i * 7 + k) % 90}" for k in range(150)) for i in range(60)]
    older, newer = make_document(*lines), make_document(*(f"{t} new" for t in lines))
    started = time.process_time()
    assert compare_documents(older, newer, STAMP).inserted == 60
    assert time.process_time() - started < 5.0
