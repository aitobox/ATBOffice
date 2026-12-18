# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unique shape ids in the model, and in-progress text flushed before a command (#708)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from atboffice.modules.presentation.commands.session import LecternSession
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import (
    Shape,
    ensure_unique_shape_ids,
    iter_shapes,
)
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.tools import table_ops


def _box(shape_id: str, text: str = "", **kw: object) -> Shape:
    shape = Shape(id=shape_id, type="text", x=10, y=10, w=200, h=40, **kw)  # type: ignore[arg-type]
    shape.text = TextBody.from_plain_text(text)
    return shape


def test_duplicate_and_missing_ids_get_the_smallest_free_suffix() -> None:
    group = Shape(id="g", type="group", kids=[_box("a"), _box("")])
    shapes = [_box("a"), _box("a"), group, _box("a_2")]
    assert ensure_unique_shape_ids(shapes) == 4
    ids = [s.id for s in iter_shapes(shapes)]
    assert ids == ["a", "a_2", "g", "a_3", "text_1", "a_2_2"]
    assert len(set(ids)) == len(ids)
    # Running it again changes nothing.
    assert ensure_unique_shape_ids(shapes) == 0


def test_ids_already_used_elsewhere_are_avoided() -> None:
    used = {"title"}
    shapes = [_box("title")]
    ensure_unique_shape_ids(shapes, used)
    assert shapes[0].id == "title_2"
    assert used == {"title", "title_2"}


def _deck_with_two_boxes(path: Path) -> None:
    pres = Presentation.create_new(empty=True)
    slide = pres.add_slide("blank")
    slide.shapes[:] = [_box("one", "First"), _box("two", "Second")]
    write_pptx(pres, path)


def test_a_file_whose_shapes_share_an_id_loads_with_unique_ids(tmp_path: Path) -> None:
    good = tmp_path / "good.pptx"
    _deck_with_two_boxes(good)
    bad = tmp_path / "dupes.pptx"
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(bad, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "ppt/slides/slide1.xml":
                xml = data.decode("utf-8")
                # Every shape in the tree claims id 7 (the group root keeps 1).
                xml = re.sub(r'<p:cNvPr id="(?!1")\d+"', '<p:cNvPr id="7"', xml)
                data = xml.encode("utf-8")
            dst.writestr(info, data)

    pres = read_pptx(bad)
    shapes = list(iter_shapes(pres.slides[0].shapes))
    texts = {s.id: s.text.plain_text for s in shapes if s.text is not None}
    assert len(shapes) >= 2
    assert len({s.id for s in shapes}) == len(shapes)
    assert sorted(t for t in texts.values() if t) == ["First", "Second"]
    # Loading the same file twice gives the same ids.
    assert [s.id for s in iter_shapes(read_pptx(bad).slides[0].shapes)] == [s.id for s in shapes]


def test_a_session_edit_leaves_every_shape_with_a_unique_id(qapp) -> None:
    session = LecternSession(model=Presentation.create_new(empty=True))
    with session.edit(kind="canvas") as pres:
        slide = pres.add_slide("blank")
        slide.shapes[:] = [_box("dup", "a"), _box("dup", "b")]
    ids = [s.id for s in session.presentation.slides[0].shapes]
    assert ids == ["dup", "dup_2"]


def test_a_command_keeps_text_typed_into_an_open_shape_editor(qtbot, qapp) -> None:
    from atboffice.ui.shell.lectern_window import LecternWindow

    win = LecternWindow()
    qtbot.addWidget(win)
    qapp.processEvents()
    item = win.add_shape(_box("tb"))
    editor = item.start_text_editing()
    editor.setPlainText("Typed but not committed")

    session = win.ensure_session()
    session.flush_before_command()
    shape = next(s for s in win.presentation.slides[0].shapes if s.id == "tb")
    assert shape.text.plain_text == "Typed but not committed"
    assert item.is_editing_text is True

    with session.edit(kind="new_slide") as pres:
        pres.add_slide("text")
    session.commit("slides", origin="agent")
    shape = next(s for s in win.presentation.slides[0].shapes if s.id == "tb")
    assert shape.text.plain_text == "Typed but not committed"


def test_a_command_keeps_text_typed_into_an_open_table_cell(qtbot, qapp) -> None:
    from atboffice.ui.shell.lectern_window import LecternWindow

    win = LecternWindow()
    qtbot.addWidget(win)
    qapp.processEvents()
    table = Shape(
        id="tbl", type="table", x=100, y=100, w=240, h=90, tbl=table_ops.new_table(2, 2, 240, 90)
    )
    item = win.add_shape(table)
    editor = item.start_cell_editing(0, 0)
    editor.setPlainText("Cell text")

    win.ensure_session().flush_before_command()
    cell = table.tbl["rows"][0]["cells"][0]
    assert cell["text"] == "Cell text"
    assert item.is_editing_text is True
