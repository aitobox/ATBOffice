# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Page Color, theme Effects, Selection Pane, Group and Insert Object in Quire (#871)."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QBuffer, QByteArray, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QInputDialog

from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.dialogs.insert_object import DocumentObjectDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.drawing import FloatProperties, PictureItem, ShapeItem
from atboffice.ui.panes.quire_selection_pane import show_selection_pane
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.vfs import etree as ET

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WPG = "{http://schemas.microsoft.com/office/word/2010/wordprocessingGroup}"


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _canvas(win):
    return win.writer_view.canvas_view


def _objects(doc) -> list:
    return [item for _p, item in anchored_objects(doc)]


def _boxes(win) -> dict[str, tuple[float, float]]:
    pages = _canvas(win).pagination.pages
    return {b.item.name: (round(b.x, 1), round(b.y, 1)) for p in pages for b in p.float_boxes}


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def _saved(win) -> bytes:
    return write_docx(_canvas(win).doc)


def _png() -> bytes:
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(0x3366CC)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def _two_shapes(win, picture: bool = False) -> None:
    canvas = _canvas(win)
    canvas.insert_shape("rect", 0, (100.0, 200.0, 80.0, 40.0)).name = "first"
    if picture:
        win.insert_image_bytes(_png(), "png", "photo")
        item = next(i for i in _objects(canvas.doc) if not isinstance(i, ShapeItem))
        item.name = "second"
        item.float_pr = FloatProperties(z_index=10**6)
        item.float_pr.pos_h.rel = item.float_pr.pos_v.rel = "page"
        item.float_pr.pos_h.offset, item.float_pr.pos_v.offset = 300.0, 260.0
    else:
        canvas.insert_shape("ellipse", 0, (300.0, 260.0, 60.0, 60.0)).name = "second"
    canvas.refresh_layout()


def _select_all(win) -> None:
    canvas = _canvas(win)
    canvas._select_many([(0, item) for item in _objects(canvas.doc)])


def test_ribbon_offers_the_new_layout_and_insert_controls(quire):
    quire.set_theme("blue", style="ribbon")
    tabs = {t.tab_id: t for t in quire.ribbon_bar.spec.tabs}

    def ids(tab: str) -> set[str]:
        return {getattr(i, "cmd", i) for g in tabs[tab].groups for i in g.items}

    assert {"pageColor", "themeEffects", "selectionPane", "objectGroup"} <= ids("layout")
    assert "insertObject" in ids("insert")
    for aid in ("pageColor", "themeEffects", "selectionPane", "objectGroup", "insertObject"):
        assert quire.action_registry.has_command(aid)


# -- Page Color ----------------------------------------------------------------------


def test_page_color_round_trip_and_undo(quire):
    assert quire.run_command("quire.page.set_color", {"color": "#ffffcc"}).ok
    parts = _parts(_saved(quire))
    background = ET.fromstring(parts["word/document.xml"]).find(f"{W}background")
    assert background.get(f"{W}color") == "FFFFCC"
    assert ET.fromstring(parts["word/settings.xml"]).find(f"{W}displayBackgroundShape") is not None
    again = read_docx(_saved(quire))
    assert again.background.color == "#FFFFCC"
    quire.undo()
    assert _canvas(quire).doc.background is None
    assert b"background" not in _parts(_saved(quire))["word/document.xml"]
    quire.redo()
    assert _canvas(quire).doc.background.color == "#FFFFCC"


def test_page_color_replaces_and_removes_the_color_of_a_file(quire):
    quire.run_command("quire.page.set_color", {"color": "#FFFFCC"})
    doc = read_docx(_saved(quire))
    from atboffice.modules.writer.commands.session import QuireSession

    session = QuireSession(model=doc)
    from atboffice.modules.writer.commands.page_design import PageColorParams, set_page_color

    set_page_color(session, PageColorParams("#112233"))
    root = ET.fromstring(_parts(write_docx(doc))["word/document.xml"])
    assert [b.get(f"{W}color") for b in root.findall(f"{W}background")] == ["112233"]
    set_page_color(session, PageColorParams("none"))
    assert b"background" not in _parts(write_docx(doc))["word/document.xml"]


def test_page_color_refuses_a_name(quire):
    assert not quire.run_command("quire.page.set_color", {"color": "reddish"}).ok


# -- theme effects -------------------------------------------------------------------


def test_theme_effects_are_written_to_the_theme(quire):
    assert quire.run_command("quire.theme.set_effects", {"effects": "soft"}).ok
    data = _saved(quire)
    parts = _parts(data)
    assert b"theme/theme1.xml" in parts["word/_rels/document.xml.rels"]
    assert b"/word/theme/theme1.xml" in parts["[Content_Types].xml"]
    styles = ET.fromstring(parts["word/theme/theme1.xml"]).findall(f".//{A}effectStyle")
    assert len(styles) == 3 and all(s.find(f".//{A}outerShdw") is not None for s in styles)
    # The second time the part exists and is edited in place.
    doc = read_docx(data)
    doc.settings["themeEffects"] = "none"
    theme = ET.fromstring(_parts(write_docx(doc))["word/theme/theme1.xml"])
    assert theme.find(f".//{A}outerShdw") is None
    assert theme.find(f".//{A}clrScheme") is not None
    quire.undo()
    assert "word/theme/theme1.xml" not in _parts(_saved(quire))


def test_theme_effects_change_shapes_that_follow_the_theme(quire):
    _two_shapes(quire)
    doc = read_docx(_saved(quire))
    themed, plain = _objects(doc)
    themed.raw_xml = themed.raw_xml.replace(
        "<wps:bodyPr",
        '<wps:style><a:lnRef idx="1"/><a:fillRef idx="1"/><a:effectRef idx="2"/>'
        '<a:fontRef idx="minor"/></wps:style><wps:bodyPr',
        1,
    )
    from atboffice.modules.writer.commands.page_design import ThemeEffectsParams, set_theme_effects
    from atboffice.modules.writer.commands.session import QuireSession

    session = QuireSession(model=doc)
    set_theme_effects(session, ThemeEffectsParams("soft"))
    assert themed.raw_data["shadow"]["blur"] == 9.0
    assert "shadow" not in (plain.raw_data or {})
    set_theme_effects(session, ThemeEffectsParams("none"))
    assert "shadow" not in themed.raw_data


# -- Selection Pane --------------------------------------------------------------------


def test_selection_pane_lists_hides_and_renames(quire, monkeypatch):
    _two_shapes(quire)
    pane = show_selection_pane(quire)
    assert [pane.list.item(i).text() for i in range(pane.list.count())] == ["second", "first"]
    pane.list.item(0).setSelected(True)
    assert _canvas(quire).selected_float().name == "second"
    pane.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert [o.hidden for o in _objects(_canvas(quire).doc)] == [False, True]
    again = _objects(read_docx(_saved(quire)))
    assert [o.hidden for o in again] == [False, True]
    pane.set_all_visible(False)
    assert all(o.hidden for o in _objects(_canvas(quire).doc))
    pane.set_all_visible(True)
    assert not any(o.hidden for o in _objects(_canvas(quire).doc))
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: ("logo", True))
    pane.list.clearSelection()
    pane.list.item(1).setSelected(True)
    pane.rename()
    assert _objects(_canvas(quire).doc)[0].name == "logo"
    quire.undo()
    assert _objects(_canvas(quire).doc)[0].name == "first"


def test_selection_pane_lists_a_floating_table(quire):
    canvas = _canvas(quire)
    canvas.insert_table(2, 2)
    table = canvas.get_current_table_context()["tbl"]
    table.tbl_pr.tblp = {"tblpX": "1440", "tblpY": "1440", "horzAnchor": "page"}
    canvas.refresh_layout()
    pane = show_selection_pane(quire)
    assert [pane.list.item(i).text() for i in range(pane.list.count())] == ["表格 1"]
    pane.list.item(0).setSelected(True)
    assert canvas.get_current_table_context()["tbl"] is table


def test_hidden_and_renamed_objects_of_a_file_keep_their_xml(quire):
    _two_shapes(quire)
    doc = read_docx(_saved(quire))
    from atboffice.modules.writer.commands.objects import (
        RenameObjectParams,
        ShowObjectsParams,
        rename_object,
        show_objects,
    )
    from atboffice.modules.writer.commands.session import QuireSession

    session = QuireSession(model=doc)
    show_objects(session, ShowObjectsParams([0], visible=False))
    rename_object(session, RenameObjectParams(1, "round"))
    first, second = _objects(read_docx(write_docx(doc)))
    assert (first.hidden, second.hidden, second.name) == (True, False, "round")


def test_a_hidden_object_is_not_drawn(quire):
    _two_shapes(quire)
    canvas = _canvas(quire)
    canvas.select_float(None, None)
    shown = canvas.grab().toImage()
    quire.run_command("quire.object.set_visible", {"objects": [0, 1], "visible": False})
    hidden = canvas.grab().toImage()
    quire.run_command("quire.object.set_visible", {"objects": [0, 1], "visible": True})
    assert hidden != shown
    assert canvas.grab().toImage() == shown


# -- Group -------------------------------------------------------------------------------


@pytest.mark.parametrize("picture", [False, True])
def test_group_and_ungroup_keep_every_object_in_place(quire, picture):
    _two_shapes(quire, picture)
    before = _boxes(quire)
    _select_all(quire)
    quire.action_registry.trigger_action("groupObjects")
    (group,) = _objects(_canvas(quire).doc)
    assert [c.item.name for c in group.children] == ["first", "second"]
    assert _canvas(quire).selected_float() is group
    first = before["first"]
    assert _boxes(quire)[group.name] == pytest.approx(first, abs=0.2)
    assert not group.is_invisible

    quire.action_registry.trigger_action("ungroupObjects")
    assert {k: pytest.approx(v, abs=0.2) for k, v in before.items()} == _boxes(quire)
    kinds = [isinstance(o, ShapeItem) for o in _objects(_canvas(quire).doc)]
    assert kinds == [True, not picture]
    quire.undo()
    assert len(_objects(_canvas(quire).doc)) == 1
    quire.undo()
    assert _boxes(quire) == before


@pytest.mark.parametrize("picture", [False, True])
def test_a_group_round_trips_and_ungroups_after_reopening(quire, picture):
    _two_shapes(quire, picture)
    before = _boxes(quire)
    _select_all(quire)
    quire.action_registry.trigger_action("groupObjects")
    data = _saved(quire)
    root = ET.fromstring(_parts(data)["word/document.xml"])
    wgp = root.find(f".//{WPG}wgp")
    assert len(wgp) == 4  # cNvGrpSpPr, grpSpPr and the two members

    from atboffice.modules.writer.commands.objects import UngroupObjectsParams, ungroup_objects
    from atboffice.modules.writer.commands.session import QuireSession

    doc = read_docx(data)
    (group,) = _objects(doc)
    assert len(group.children) == 2
    assert bool(group.children[1].item.image_part) == picture
    session = QuireSession(model=doc)
    ungroup_objects(session, UngroupObjectsParams([0]))
    reopened = read_docx(write_docx(doc))
    objects = _objects(reopened)
    assert [type(o) is PictureItem for o in objects] == [False, picture]
    boxes = {
        b.item.name: (b.x, b.y)
        for p in QuireSession(model=reopened).layout.pagination.pages
        for b in p.float_boxes
    }
    assert {k: pytest.approx(v, abs=0.3) for k, v in before.items()} == boxes


def test_ungrouping_a_flipped_group_mirrors_its_members(quire):
    from atboffice.modules.writer.commands.objects import UngroupObjectsParams, ungroup_objects
    from atboffice.modules.writer.commands.session import QuireSession

    _two_shapes(quire)
    quire.run_command("quire.object.group", {"objects": [0, 1]})
    group = _objects(_canvas(quire).doc)[0]
    group.flip_h = True
    doc = read_docx(_saved(quire))
    ungroup_objects(QuireSession(model=doc), UngroupObjectsParams([0]))
    first, second = _objects(read_docx(write_docx(doc)))
    assert first.flip_h and second.flip_h and not first.flip_v
    # "first" was at the left edge of the group and is now at its right edge.
    assert first.float_pr.pos_h.offset - second.float_pr.pos_h.offset == pytest.approx(180, abs=0.5)


def test_a_hidden_text_box_stays_hidden_when_saved():
    from atboffice.modules.writer.models.document import Document, Paragraph
    from atboffice.modules.writer.models.drawing import TextBoxItem

    box = TextBoxItem(name="note", float_pr=FloatProperties())
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[box])]
    write_docx(doc)
    box.hidden = True
    assert _objects(read_docx(write_docx(doc)))[0].hidden


def test_group_refuses_one_object_or_an_inline_one(quire):
    _two_shapes(quire)
    assert not quire.run_command("quire.object.group", {"objects": [0]}).ok
    quire.insert_image_bytes(_png(), "png", "inline")
    number = next(i for i, o in enumerate(_objects(_canvas(quire).doc)) if o.float_pr is None)
    others = [i for i in range(3) if i != number]
    assert not quire.run_command("quire.object.group", {"objects": [number, others[0]]}).ok
    assert not quire.run_command("quire.object.ungroup", {"objects": others}).ok


# -- Insert Object -----------------------------------------------------------------------


@pytest.mark.parametrize("link", [False, True])
def test_insert_object_round_trip(quire, tmp_path, monkeypatch, link):
    book = tmp_path / "book.xlsx"
    book.write_bytes(b"PK\x03\x04workbook")

    def fake_exec(dialog: DocumentObjectDialog):
        dialog.edit.setText(str(book))
        dialog.chk_link.setChecked(link)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(DocumentObjectDialog, "exec", fake_exec)
    quire.action_registry.trigger_action("insertObject")
    (item,) = _objects(_canvas(quire).doc)
    assert item.alt_text == "book.xlsx"

    data = _saved(quire)
    parts = _parts(data)
    root = ET.fromstring(parts["word/document.xml"])
    ole = root.find(".//{urn:schemas-microsoft-com:office:office}OLEObject")
    assert (ole.get("Type"), ole.get("ProgID")) == ("Link" if link else "Embed", "Excel.Sheet.12")
    rels = parts["word/_rels/document.xml.rels"].decode()
    if link:
        assert book.as_uri() in rels and 'TargetMode="External"' in rels
        assert not [n for n in parts if "embeddings" in n]
    else:
        assert parts["word/embeddings/object1.xlsx"] == book.read_bytes()

    # It survives another editing round, whatever is changed about the picture.
    doc = read_docx(data)
    (again,) = _objects(doc)
    assert (again.width, again.height) == (96.0, 72.0) and again.image_part
    from atboffice.modules.writer.views.canvas_object_commands import _clear_stale_raw_xml

    _clear_stale_raw_xml(again)
    again.width = 120.0
    after = _parts(write_docx(doc))
    assert b"OLEObject" in after["word/document.xml"]
    assert ("word/embeddings/object1.xlsx" in after) is not link
    quire.undo()
    assert _objects(_canvas(quire).doc) == []


def test_insert_object_refuses_missing_and_unknown_files(quire, tmp_path):
    run = quire.run_command
    assert not run("quire.object.insert", {"path": str(tmp_path / "gone.xlsx")}).ok
    (tmp_path / "a.txt").write_text("x")
    assert not run("quire.object.insert", {"path": str(tmp_path / "a.txt")}).ok
    assert _objects(_canvas(quire).doc) == []


def test_object_list_describes_what_is_there(quire):
    _two_shapes(quire)
    rows = quire.run_command("quire.object.list").data["objects"]
    assert [(r["name"], r["kind"], r["page"], r["visible"]) for r in rows] == [
        ("first", "shape", 1, True),
        ("second", "shape", 1, True),
    ]
