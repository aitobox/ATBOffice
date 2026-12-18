# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's table, review and page commands, run headless through the command bus (#699)."""

from __future__ import annotations

from atboffice.control.commands import ERROR_INVALID_PARAMS
from atboffice.modules.writer.models.document import CommentRangeStart, Paragraph, Table, plain_text
from atboffice.modules.writer.models.revision import is_tracking, list_revisions, set_tracking
from tests.writer.quire_command_helpers import Quire


def _tables(q: Quire) -> list[Table]:
    return [b for b in q.doc.main.blocks if isinstance(b, Table)]


def _cell_text(table: Table, r: int, c: int) -> str:
    return "\n".join(
        plain_text(b) for b in table.rows[r].cells[c].blocks if isinstance(b, Paragraph)
    )


def test_insert_a_filled_table_and_undo_it() -> None:
    q = Quire("Intro", "After")
    data = q.ok(
        "quire.table.insert",
        rows=2,
        cols=2,
        data=[["a", "b"], ["c", "d", "e"]],
        range={"start": [0, 0]},
    )
    assert data == {"table": 0, "rows": 2, "cols": 3}
    table = _tables(q)[0]
    assert q.doc.main.blocks.index(table) == 1
    assert [_cell_text(table, 1, c) for c in range(3)] == ["c", "d", "e"]
    q.undo()
    assert not _tables(q)
    assert q.texts() == ["Intro", "After"]


def test_a_table_at_the_end_gets_a_paragraph_after_it() -> None:
    q = Quire("Only")
    q.ok("quire.table.insert", rows=1, cols=1, range={"start": [0, 0]})
    assert isinstance(q.doc.main.blocks[-1], Paragraph)


def test_table_size_limits_are_invalid_params() -> None:
    q = Quire("x")
    assert q.error("quire.table.insert", rows=0, cols=2)["code"] == ERROR_INVALID_PARAMS
    assert q.error("quire.table.insert", rows=2, cols=99)["code"] == ERROR_INVALID_PARAMS


def test_set_cells_and_lines() -> None:
    q = Quire("x")
    q.ok("quire.table.insert", rows=2, cols=2, range={"start": [0, 0]})
    q.ok("quire.table.set_cells", table=0, values=[["1", "2"], ["3", "4"]])
    table = _tables(q)[0]
    assert _cell_text(table, 1, 1) == "4"
    assert q.error("quire.table.set_cells", table=0, values=[["x"]], row=5)["code"] == (
        ERROR_INVALID_PARAMS
    )
    assert q.error("quire.table.set_cells", table=3, values=[["x"]])["code"] == (
        ERROR_INVALID_PARAMS
    )
    q.ok("quire.table.insert_lines", table=0, what="rows", index=1)
    assert len(table.rows) == 3 and _cell_text(table, 2, 0) == "3"
    q.ok("quire.table.insert_lines", table=0, what="cols", index=2, count=2)
    assert len(table.grid) == 4
    q.ok("quire.table.delete_lines", table=0, what="rows", index=0)
    assert len(table.rows) == 2 and _cell_text(table, 1, 0) == "3"
    err = q.error("quire.table.delete_lines", table=0, what="cols", index=0, count=4)
    assert err["code"] == ERROR_INVALID_PARAMS
    q.undo()
    assert len(_tables(q)[0].rows) == 3


def test_merge_cells() -> None:
    q = Quire("x")
    q.ok("quire.table.insert", rows=2, cols=3, range={"start": [0, 0]})
    q.ok("quire.table.merge", table=0, row1=0, col1=0, row2=0, col2=1)
    assert len(_tables(q)[0].rows[0].cells) == 2


def test_comments_add_and_delete() -> None:
    q = Quire("Hello world")
    data = q.ok(
        "quire.review.add_comment", text="Check this", range={"start": [0, 0], "end": [0, 5]}
    )
    cid = data["comment_id"]
    assert cid in q.doc.comments
    paragraph = q.doc.main.blocks[0]
    assert any(isinstance(r, CommentRangeStart) for r in paragraph.runs)
    q.ok("quire.review.delete_comment", comment_id=cid)
    assert cid not in q.doc.comments
    assert q.error("quire.review.delete_comment", comment_id=cid)["code"] == ERROR_INVALID_PARAMS
    q.undo()
    assert cid in q.doc.comments


def test_track_changes_and_accept_or_reject_all() -> None:
    q = Quire("abc")
    q.ok("quire.review.track_changes", enabled=True)
    assert is_tracking(q.doc)
    q.ok("quire.insert.text", text="XY", range={"start": [0, 3]})
    assert list_revisions(q.doc)
    data = q.ok("quire.review.resolve_all", action="reject")
    assert data["resolved"] >= 1
    assert q.texts() == ["abc"]
    q.undo()
    assert q.texts() == ["abcXY"]
    q.ok("quire.review.resolve_all", action="accept")
    assert q.texts() == ["abcXY"] and not list_revisions(q.doc)


def test_track_changes_reports_the_state() -> None:
    q = Quire("abc")
    set_tracking(q.doc, False)
    assert q.ok("quire.review.track_changes", enabled=False) == {"tracking": False}
    assert q.ok("quire.review.track_changes", enabled=True) == {"tracking": True}
    q.undo()
    assert not is_tracking(q.doc)


def test_page_setup() -> None:
    q = Quire("abc")
    data = q.ok("quire.page.setup", paper="a4", orientation="landscape", margin_left=36)
    sect = q.doc.sect
    assert (round(sect.pg_w), round(sect.pg_h), sect.orient) == (842, 595, "landscape")
    assert sect.ml == 36 and data["orientation"] == "landscape"
    assert q.error("quire.page.setup", paper="tabloidx")["code"] == ERROR_INVALID_PARAMS
    assert q.error("quire.page.setup", margin_left=450, margin_right=400)["code"] == (
        ERROR_INVALID_PARAMS
    )
    q.undo()
    assert q.doc.sect.orient == "portrait" and round(q.doc.sect.pg_w) == 612
