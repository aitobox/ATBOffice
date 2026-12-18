# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's format and insert commands, run headless through the command bus (#699)."""

from __future__ import annotations

from atboffice.control.commands import ERROR_INVALID_PARAMS
from atboffice.modules.writer.models.document import (
    BookmarkStartItem,
    BreakItem,
    FieldBeginItem,
    Paragraph,
    TabItem,
    TextItem,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.revision import set_tracking
from tests.writer.quire_command_helpers import Quire


def _rng(p0: int, o0: int, p1: int | None = None, o1: int | None = None) -> dict[str, object]:
    end = [p0, o0] if p1 is None else [p1, o1]
    return {"start": [p0, o0], "end": end}


def _paragraphs(q: Quire) -> list[Paragraph]:
    return [b for b in q.doc.main.blocks if isinstance(b, Paragraph)]


def test_every_quire_command_is_registered_for_the_writer_kind() -> None:
    q = Quire("x")
    names = {spec.name for spec in q.bus.registry.specs() if spec.kind == "writer"}
    assert {
        "quire.format.run",
        "quire.format.paragraph",
        "quire.format.style",
        "quire.insert.text",
        "quire.insert.paragraphs",
        "quire.insert.break",
        "quire.insert.field",
        "quire.insert.bookmark",
        "quire.insert.delete_bookmark",
        "quire.insert.hyperlink",
        "quire.table.insert",
        "quire.table.set_cells",
        "quire.table.insert_lines",
        "quire.table.delete_lines",
        "quire.table.merge",
        "quire.review.add_comment",
        "quire.review.delete_comment",
        "quire.review.track_changes",
        "quire.review.resolve_all",
        "quire.page.setup",
    } <= names


def test_builtin_providers_include_quire() -> None:
    from atboffice.control.commands import CommandRegistry, load_builtin_commands

    registry = CommandRegistry()
    load_builtin_commands(registry)
    assert registry.get("quire.insert.text") is not None


def test_insert_text_replaces_the_range_and_is_one_undo_step() -> None:
    q = Quire("Hello world")
    data = q.ok("quire.insert.text", text="there", range=_rng(0, 6, 0, 11))
    assert q.texts() == ["Hello there"]
    assert data["range"]["start"] == [0, 6] and data["range"]["end"] == [0, 11]
    assert q.session.revision == 1
    q.undo()
    assert q.texts() == ["Hello world"]
    q.redo()
    assert q.texts() == ["Hello there"]


def test_insert_text_keeps_tabs_and_line_breaks() -> None:
    q = Quire("")
    q.ok("quire.insert.text", text="a\tb\nc", range=_rng(0, 0))
    runs = _paragraphs(q)[0].runs
    assert any(isinstance(r, TabItem) for r in runs)
    assert any(isinstance(r, BreakItem) for r in runs)


def test_insert_text_at_the_caret_when_no_range() -> None:
    q = Quire("abc")
    para = _paragraphs(q)[0]
    q.session.set_selection(DocPos(para.id, 1))
    q.ok("quire.insert.text", text="X")
    assert q.texts() == ["aXbc"]
    assert q.session.pos == DocPos(para.id, 2)


def test_bad_ranges_are_invalid_params() -> None:
    q = Quire("abc")
    assert q.error("quire.insert.text", text="x", range=_rng(3, 0))["code"] == ERROR_INVALID_PARAMS
    assert q.error("quire.insert.text", text="x", range=_rng(0, 9))["code"] == ERROR_INVALID_PARAMS
    err = q.error("quire.insert.text", text="x", range={"start": [0, 0], "story_kind": "nope"})
    assert err["code"] == ERROR_INVALID_PARAMS
    assert q.error("quire.insert.text", text="")["code"] == ERROR_INVALID_PARAMS
    assert q.texts() == ["abc"]
    assert q.session.revision == 0


def test_tracked_insert_marks_new_text_as_inserted() -> None:
    q = Quire("abc")
    set_tracking(q.doc, True)
    q.ok("quire.insert.text", text="ZZ", range=_rng(0, 3))
    inserted = [r for r in _paragraphs(q)[0].runs if isinstance(r, TextItem) and r.r_pr.ins]
    assert [r.text for r in inserted] == ["ZZ"]


def test_format_run_bolds_part_of_a_paragraph() -> None:
    q = Quire("Hello world")
    q.ok("quire.format.run", bold=True, range=_rng(0, 0, 0, 5))
    runs = [r for r in _paragraphs(q)[0].runs if isinstance(r, TextItem)]
    assert [(r.text, bool(r.r_pr.b)) for r in runs] == [("Hello", True), (" world", False)]
    q.undo()
    assert not any(r.r_pr.b for r in _paragraphs(q)[0].runs if isinstance(r, TextItem))


def test_format_run_refuses_an_empty_range() -> None:
    q = Quire("Hello")
    assert q.error("quire.format.run", bold=True, range=_rng(0, 2))["code"] == ERROR_INVALID_PARAMS


def test_paragraph_format_and_style() -> None:
    q = Quire("Title", "Body")
    q.ok("quire.format.paragraph", alignment="center", range=_rng(0, 0))
    assert _paragraphs(q)[0].p_pr.jc == "center"
    q.ok("quire.format.style", style="Heading1", range=_rng(1, 0))
    assert _paragraphs(q)[1].p_pr.style == "Heading1"
    assert "Heading1" in q.doc.styles
    q.undo()
    assert _paragraphs(q)[1].p_pr.style != "Heading1"


def test_insert_paragraphs_after_the_range() -> None:
    q = Quire("one", "four")
    data = q.ok("quire.insert.paragraphs", texts=["two", "three"], range=_rng(0, 0))
    assert q.texts() == ["one", "two", "three", "four"]
    assert data["range"]["start"] == [1, 0]
    assert data["range"]["end"] == [2, 5]
    q.undo()
    assert q.texts() == ["one", "four"]


def test_insert_page_and_section_breaks() -> None:
    q = Quire("abcdef")
    q.ok("quire.insert.break", kind="page", range=_rng(0, 3))
    assert any(isinstance(r, BreakItem) for r in _paragraphs(q)[0].runs)
    q.undo()
    q.ok("quire.insert.break", kind="section", section_start="continuous", range=_rng(0, 3))
    paras = _paragraphs(q)
    assert [p.runs[0].text for p in paras] == ["abc", "def"]
    assert paras[0].sect is not None and paras[0].sect.sect_type == "continuous"


def test_insert_field_and_hyperlink() -> None:
    q = Quire("Page ")
    q.ok("quire.insert.field", code="PAGE", result="1", range=_rng(0, 5))
    begin = next(r for r in _paragraphs(q)[0].runs if isinstance(r, FieldBeginItem))
    assert begin.field_type == "PAGE"
    q.ok("quire.insert.hyperlink", target="example.com", text="site", range=_rng(0, 0))
    link = next(r for r in _paragraphs(q)[0].runs if isinstance(r, TextItem) and r.r_pr.link)
    assert link.text == "site" and link.r_pr.link["url"] == "example.com"
    q.ok("quire.insert.hyperlink", target="me@example.com", kind="email", range=_rng(0, 0))
    mail = next(
        r
        for r in _paragraphs(q)[0].runs
        if isinstance(r, TextItem) and r.r_pr.link and "mailto" in r.r_pr.link.get("url", "")
    )
    assert mail.r_pr.link["url"] == "mailto:me@example.com"


def test_bookmarks_add_refuse_duplicates_and_delete() -> None:
    q = Quire("Hello world")
    data = q.ok("quire.insert.bookmark", name="greet ing", range=_rng(0, 0, 0, 5))
    assert data["name"] == "greet_ing"
    names = [r.name for r in _paragraphs(q)[0].runs if isinstance(r, BookmarkStartItem)]
    assert names == ["greet_ing"]
    assert q.error("quire.insert.bookmark", name="greet_ing")["code"] == ERROR_INVALID_PARAMS
    q.ok("quire.insert.delete_bookmark", name="greet_ing")
    assert not any(isinstance(r, BookmarkStartItem) for r in _paragraphs(q)[0].runs)
    assert q.texts() == ["Hello world"]
    err = q.error("quire.insert.delete_bookmark", name="missing")
    assert err["code"] == ERROR_INVALID_PARAMS


def test_commands_carry_the_agent_origin_to_observers() -> None:
    q = Quire("abc")
    seen: list[str] = []
    q.session.add_observer(lambda change: seen.append(change.origin))
    q.ok("quire.insert.text", text="d", range=_rng(0, 3))
    assert seen == ["agent"]
