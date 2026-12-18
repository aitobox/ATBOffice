# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.read.*`` find their targets and hand ranges to the editing commands (#701)."""

from __future__ import annotations

from atboffice.control.commands import ERROR_INVALID_PARAMS
from atboffice.modules.writer.models.document import Paragraph, TabItem, TextItem
from atboffice.modules.writer.models.position import DocPos
from tests.writer.quire_command_helpers import Quire, make_document


def _report() -> Quire:
    q = Quire("Report", "Intro text with a TODO here.", "Results", "More TODO items")
    q.ok("quire.format.style", style="Heading1", range={"start": [0, 0]})
    q.ok("quire.format.style", style="Heading2", range={"start": [2, 0]})
    return q


def test_read_commands_are_read_only() -> None:
    q = _report()
    revision = q.session.revision
    q.ok("quire.read.outline")
    q.ok("quire.read.text")
    q.ok("quire.read.find", query="TODO")
    q.ok("quire.read.selection")
    assert q.session.revision == revision
    specs = {s.name: s for s in q.bus.registry.specs()}
    assert all(specs[n].read_only for n in specs if n.startswith("quire.read."))


def test_outline_lists_headings_with_ranges_to_edit() -> None:
    q = _report()
    q.ok("quire.insert.bookmark", name="results", range={"start": [2, 0], "end": [2, 7]})
    q.ok("quire.table.insert", rows=2, cols=3, range={"start": [3, 0]})
    q.ok("quire.review.add_comment", text="Check", range={"start": [1, 0], "end": [1, 5]})
    outline = q.ok("quire.read.outline")
    assert [(h["level"], h["text"]) for h in outline["headings"]] == [
        (1, "Report"),
        (2, "Results"),
    ]
    assert outline["bookmarks"] == [
        {
            "name": "results",
            "range": {"story_kind": "main", "story_id": None, "start": [2, 0], "end": [2, 7]},
        }
    ]
    assert outline["tables"] == [{"table": 0, "rows": 2, "cols": 3, "after_paragraph": 3}]
    assert outline["comments"][0]["text"] == "Check"
    assert outline["sections"][-1]["orientation"] == "portrait"
    assert outline["stories"][0] == {"story_kind": "main", "story_id": None, "paragraphs": 11}
    # A heading's range goes straight back into an editing command.
    second = outline["headings"][1]["range"]
    q.ok("quire.format.run", italic=True, range=second)
    assert q.ok("quire.read.selection") is not None
    assert all(r.r_pr.i for r in q.doc.main.blocks[2].runs if isinstance(r, TextItem))
    assert q.ok("quire.read.outline", max_level=1)["headings"] == outline["headings"][:1]


def test_find_returns_ranges_that_replace_the_matches() -> None:
    q = _report()
    found = q.ok("quire.read.find", query="todo")
    assert found["count"] == 2 and not found["more"]
    first, second = found["matches"]
    assert first["range"]["start"] == [1, 18] and first["range"]["end"] == [1, 22]
    assert first["text"] == "TODO" and "TODO" in first["context"]
    # Replace from the end so the earlier range stays valid.
    q.ok("quire.insert.text", text="DONE", range=second["range"])
    q.ok("quire.insert.text", text="DONE", range=first["range"])
    assert q.texts()[1] == "Intro text with a DONE here."
    assert q.texts()[3] == "More DONE items"
    assert q.ok("quire.read.find", query="TODO", match_case=True)["count"] == 0


def test_find_options() -> None:
    q = Quire("cat catalog Cat", "dog 2026-12-18 dog")
    assert q.ok("quire.read.find", query="cat", whole_word=True)["count"] == 2
    assert q.ok("quire.read.find", query="cat", whole_word=True, match_case=True)["count"] == 1
    dates = q.ok("quire.read.find", query=r"\d{4}-\d\d-\d\d", regex=True)
    assert dates["matches"][0]["range"]["start"] == [1, 4]
    limited = q.ok("quire.read.find", query="dog", limit=1)
    assert limited["count"] == 1 and limited["more"]
    err = q.error("quire.read.find", query="(", regex=True)
    assert err["code"] == ERROR_INVALID_PARAMS
    assert q.error("quire.read.find", query="")["code"] == ERROR_INVALID_PARAMS


def test_find_maps_offsets_across_tabs() -> None:
    doc = make_document("")
    para = doc.main.blocks[0]
    para.runs = [TextItem("a"), TabItem(), TextItem("needle b")]
    q = Quire(doc=doc)
    match = q.ok("quire.read.find", query="needle")["matches"][0]
    assert match["range"]["start"] == [0, 2] and match["range"]["end"] == [0, 8]


def test_read_text_by_paragraphs_range_and_table() -> None:
    q = _report()
    page = q.ok("quire.read.text", paragraph=1, count=2)
    assert [p["text"] for p in page["paragraphs"]] == ["Intro text with a TODO here.", "Results"]
    assert page["paragraphs"][1]["level"] == 2 and page["more"] and page["total"] == 4
    part = q.ok("quire.read.text", range={"start": [1, 6], "end": [2, 3]})
    assert part["text"] == "text with a TODO here.\nRes"
    q.ok("quire.table.insert", data=[["a", "b"], ["c", "d"]], range={"start": [3, 0]})
    assert q.ok("quire.read.text", table=0)["cells"] == [["a", "b"], ["c", "d"]]
    assert q.error("quire.read.text", table=4)["code"] == ERROR_INVALID_PARAMS
    paragraphs = q.ok("quire.read.text")["paragraphs"]
    assert any(p.get("in_table") for p in paragraphs)


def test_read_selection() -> None:
    q = Quire("Hello world")
    para = q.doc.main.blocks[0]
    assert isinstance(para, Paragraph)
    q.ok("quire.format.run", bold=True, range={"start": [0, 0], "end": [0, 5]})
    q.session.set_selection(DocPos(para.id, 0), DocPos(para.id, 5))
    sel = q.ok("quire.read.selection")
    assert sel["text"] == "Hello" and not sel["collapsed"]
    assert sel["range"]["end"] == [0, 5]
    q.session.set_selection(DocPos(para.id, 2))
    sel = q.ok("quire.read.selection")
    assert sel["collapsed"] and sel["format"]["bold"] is True
