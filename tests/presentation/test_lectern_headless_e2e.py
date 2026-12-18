# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A deck edited end to end without a window (#712, Epic #705 P7).

Open a .pptx, read it, edit it through ``lectern.*`` commands, undo and
redo, save, open the saved file again and check what came back: slide
structure, unique shape ids the commands take, text, the table, notes, and
package parts Lectern does not edit, kept byte for byte.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

from atboffice.control.commands import CommandBus, CommandRegistry
from atboffice.control.session import SessionManager
from atboffice.modules.presentation.commands import lectern_commands
from atboffice.modules.presentation.io.adapters import read_presentation, write_presentation
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.text import TextBody

CUSTOM_XML = b'<?xml version="1.0" encoding="UTF-8"?>\n<custData id="705"/>'


def _source_deck(path: Path) -> None:
    pres = Presentation.create_new(title="Board update")
    pres.add_slide("text")
    for slide, title in zip(pres.slides, ("Board update", "Numbers"), strict=True):
        ph = next(s for s in slide.shapes if s.placeholder is not None)
        ph.text = TextBody.from_plain_text(title)
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_pptx(pres))) as src:
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
            for item in src.infolist():
                out.writestr(item.filename, src.read(item.filename))
            out.writestr("customXml/item1.xml", CUSTOM_XML)
    path.write_bytes(buffer.getvalue())


def _parts(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as z:
        return {
            n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if not n.endswith("/")
        }


def test_open_read_edit_undo_save_and_reopen(qapp, tmp_path: Path) -> None:
    source = tmp_path / "board.pptx"
    _source_deck(source)
    before = _parts(source)

    manager = SessionManager()
    registry = CommandRegistry()
    registry.register_all(lectern_commands())
    bus = CommandBus(registry, manager)
    opened = read_presentation(source)
    session = manager.create(kind="presentation", model=opened.model, path=source)

    def run(name: str, **params):  # type: ignore[no-untyped-def]
        result = bus.execute(session.session_id, name, params, origin="agent")
        assert result.ok, result.error.as_dict() if result.error else result
        return result.data

    listing = run("lectern.read.list_slides")
    assert [s["title"] for s in listing["slides"]] == ["Board update", "Numbers"]
    slide2 = run("lectern.read.get_slide", slide=1)
    title_id = next(s["id"] for s in slide2["shapes"] if s.get("placeholder"))

    added = run("lectern.slide.add", layout="blank", index=2)["slide"]
    assert added == 2
    box = run("lectern.shape.insert", slide=2, geom="roundRect", text="Revenue up 12%")["shape_id"]
    run("lectern.shape.move", slide=2, shape_id=box, x=72, y=96)
    run("lectern.text.format_run", slide=2, shape_id=box, format={"bold": True, "size": 28})
    run("lectern.text.set", slide=1, shape_id=title_id, text="Numbers for Q4")
    table = run("lectern.table.insert", slide=2, rows=2, cols=2, y=300)["shape_id"]
    run(
        "lectern.table.set_cell",
        slide=2,
        shape_id=table,
        values=[["Region", "Sales"], ["West", "42"]],
    )
    run("lectern.notes.set", slide=2, text="Pause here for questions")

    # Two steps back and forward again land on the same deck.
    history = session.history
    history.undo()
    history.undo()
    assert run("lectern.read.get_slide", slide=2)["notes"] == ""
    history.redo()
    history.redo()

    final = run("lectern.read.get_slide", slide=2)
    assert final["notes"] == "Pause here for questions"
    saved = tmp_path / "board-edited.pptx"
    write_presentation(session.presentation, saved)

    reopened = read_presentation(saved).model
    assert len(reopened.slides) == 3
    again = manager.create(kind="presentation", model=reopened)

    def run_again(name: str, **params):  # type: ignore[no-untyped-def]
        result = bus.execute(again.session_id, name, params, origin="agent")
        assert result.ok, result.error.as_dict() if result.error else result
        return result.data

    read_back = run_again("lectern.read.get_slide", slide=2)
    # A .pptx stores numeric shape ids, so the file's ids replace the
    # session's own (sh_1, tbl_1); they are unique and the commands take them.
    ids = [s["id"] for s in read_back["shapes"]]
    assert len(set(ids)) == len(ids)
    assert ids == [s["id"] for s in run_again("lectern.read.get_slide", slide=2)["shapes"]]
    box_again = next(s for s in read_back["shapes"] if s.get("text") == "Revenue up 12%")
    assert (box_again["x"], box_again["y"]) == (72, 96)
    table_again = next(s for s in read_back["shapes"] if "table" in s)
    assert table_again["table"] == [["Region", "Sales"], ["West", "42"]]
    assert read_back["notes"] == "Pause here for questions"
    first_run = reopened.slides[2].shapes[0].text.paragraphs[0].runs[0]
    assert first_run.bold is True and first_run.size == 28
    titles = run_again("lectern.read.list_slides")["slides"]
    assert [s["title"] for s in titles][:2] == ["Board update", "Numbers for Q4"]
    run_again("lectern.shape.move", slide=2, shape_id=box_again["id"], dx=10)
    assert reopened.slides[2].shapes[0].x == 82

    after = _parts(saved)
    assert after["customXml/item1.xml"] == before["customXml/item1.xml"]
    assert after["ppt/slides/slide1.xml"] == before["ppt/slides/slide1.xml"]
