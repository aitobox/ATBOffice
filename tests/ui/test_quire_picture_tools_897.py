# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Corrections, effects, Remove Background, Picture Layout and Create Link (#897)."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QBuffer, QByteArray
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QInputDialog

from atboffice.modules.writer.commands import picture_tools, text_boxes
from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.commands.session import QuireSession
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.shape_text import layout_shape_text
from atboffice.modules.writer.models.document import Paragraph, Story, TextItem, plain_text, reindex
from atboffice.modules.writer.models.drawing import FloatProperties
from atboffice.modules.writer.models.picture_style import picture_effects
from atboffice.modules.writer.views.canvas_object_commands import pic_reset
from atboffice.ui.shell import quire_object_tools as tools
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.vfs import etree as ET

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
LONG = "one two three four five six seven eight nine ten " * 12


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


def _png() -> bytes:
    """A red square on white."""
    image = QImage(80, 60, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    painter.fillRect(25, 15, 30, 30, QColor("#C00000"))
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def _picture(win):
    win.insert_image_bytes(_png(), "png", "photo")
    return _select(win, 0)


def _select(win, *numbers: int):
    canvas = _canvas(win)
    items = _objects(canvas.doc)
    canvas._select_many([(canvas._object_box(items[n])[0], items[n]) for n in numbers])
    return items[numbers[0]]


def _trigger(menu, text: str) -> None:
    next(a for a in menu.actions() if a.text() == text).trigger()


def _checked(menu) -> list[str]:
    return [a.text() for a in menu.actions() if a.isChecked()]


def _document_xml(data: bytes) -> ET.Element:
    return ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))


def test_the_tabs_offer_the_controls(quire):
    quire.set_theme("blue", style="ribbon")
    for set_id, expected in (
        ("picture", {"picCorrections", "picArtistic", "picRemoveBackground", "picLayout"}),
        ("drawing", {"createLink"}),
    ):
        context = next(c for c in quire.ribbon_bar.spec.contextual if c.set_id == set_id)
        ids = {getattr(i, "cmd", i) for g in context.tabs[0].groups for i in g.items}
        assert expected <= ids
        assert all(quire.action_registry.has_command(aid) for aid in expected)


# -- corrections -------------------------------------------------------------------------


def test_corrections_are_saved_as_luminance_and_undone(quire):
    _picture(quire)
    _trigger(tools.corrections_menu(quire)(), "亮度: +20%  对比度: +20%")
    item = _objects(_canvas(quire).doc)[0]
    assert (item.brightness, item.contrast) == (0.2, 0.2)
    assert _checked(tools.corrections_menu(quire)()) == ["亮度: +20%  对比度: +20%"]
    saved = write_docx(_canvas(quire).doc)
    lum = next(_document_xml(saved).iter(f"{A}lum"))
    assert dict(lum.attrib) == {"bright": "20000", "contrast": "20000"}
    quire.undo()
    assert _objects(_canvas(quire).doc)[0].brightness == 0.0

    # In a reopened file the stored XML is patched; the rest of it stays.
    session = QuireSession(model=read_docx(saved))
    params = picture_tools.CorrectPicturesParams([0], brightness=-0.4, contrast=0.0)
    picture_tools.correct_pictures(session, params)
    (again,) = _objects(session.document)
    assert again.raw_xml is not None
    lums = list(_document_xml(write_docx(session.document)).iter(f"{A}lum"))
    assert [dict(el.attrib) for el in lums] == [{"bright": "-40000"}]
    picture_tools.correct_pictures(
        session, picture_tools.CorrectPicturesParams([0], brightness=0.0)
    )
    assert not list(_document_xml(write_docx(session.document)).iter(f"{A}lum"))


def test_commands_refuse_what_is_no_picture(quire):
    _canvas(quire).insert_shape("rect", 0, (100.0, 200.0, 80.0, 40.0))
    run = quire.run_command
    assert not run("quire.picture.correct", {"objects": [0], "brightness": 0.2}).ok
    assert not run("quire.picture.apply_effects", {"objects": [0], "effect": "blur"}).ok
    assert not run("quire.picture.caption", {"object": 0}).ok
    _picture(quire)
    kinds = [type(i).__name__ for i in _objects(_canvas(quire).doc)]
    number = kinds.index("PictureItem")
    assert not run("quire.picture.correct", {"objects": [number], "brightness": 2.0}).ok
    assert not run("quire.picture.correct", {"objects": [number]}).ok
    assert not run("quire.picture.apply_effects", {"objects": [number]}).ok


# -- effects -----------------------------------------------------------------------------


def _pixel(item, x: int, y: int) -> QColor:
    image = QImage.fromData(item.raw_data["bytes"])
    return image.pixelColor(x, y)


def test_artistic_effects_start_from_the_picture_as_it_was(quire):
    _picture(quire)
    original = _objects(_canvas(quire).doc)[0].raw_data["bytes"]
    assert _checked(tools.artistic_menu(quire)()) == ["无效果"]
    _trigger(tools.artistic_menu(quire)(), "马赛克")
    mosaic = _objects(_canvas(quire).doc)[0].raw_data["bytes"]
    _select(quire, 0)
    _trigger(tools.artistic_menu(quire)(), "虚化")
    assert _checked(tools.artistic_menu(quire)()) == ["虚化"]
    _trigger(tools.artistic_menu(quire)(), "马赛克")
    assert _objects(_canvas(quire).doc)[0].raw_data["bytes"] == mosaic != original
    _trigger(tools.artistic_menu(quire)(), "无效果")
    item = _objects(_canvas(quire).doc)[0]
    assert item.raw_data["bytes"] == original and picture_effects(item)["effect"] == ""
    quire.undo()
    assert _objects(_canvas(quire).doc)[0].raw_data["bytes"] == mosaic


def test_remove_background_toggles_and_is_saved(quire):
    _picture(quire)
    tools.toggle_background(quire)
    item = _objects(_canvas(quire).doc)[0]
    assert _pixel(item, 2, 2).alpha() == 0 and _pixel(item, 40, 30).alpha() == 255
    session = QuireSession(model=read_docx(write_docx(_canvas(quire).doc)))
    data = picture_tools.picture_bytes(session, _objects(session.document)[0])
    assert QImage.fromData(data).pixelColor(2, 2).alpha() == 0
    _select(quire, 0)
    tools.toggle_background(quire)
    assert _pixel(_objects(_canvas(quire).doc)[0], 2, 2).alpha() == 255


def test_effects_of_a_picture_read_from_a_file(quire):
    _picture(quire)
    session = QuireSession(model=read_docx(write_docx(_canvas(quire).doc)))
    params = picture_tools.PictureEffectsParams([0], effect="photocopy", remove_background=True)
    picture_tools.apply_picture_effects(session, params)
    again = QuireSession(model=read_docx(write_docx(session.document)))
    data = picture_tools.picture_bytes(again, _objects(again.document)[0])
    assert data == _objects(session.document)[0].raw_data["bytes"]


def test_a_plain_picture_has_no_background(quire):
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0x3366CC)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    quire.insert_image_bytes(bytes(data.data()), "png", "plain")
    _select(quire, 0)
    assert not tools.toggle_background(quire).ok
    assert quire.statusBar().currentMessage() == "在此图片中找不到可以删除的背景"


def test_reset_picture_undoes_effects(quire):
    _picture(quire)
    original = _objects(_canvas(quire).doc)[0].raw_data["bytes"]
    _trigger(tools.artistic_menu(quire)(), "柔化")
    _select(quire, 0)
    assert pic_reset(_canvas(quire))
    item = _objects(_canvas(quire).doc)[0]
    assert item.raw_data["bytes"] == original and picture_effects(item)["effect"] == ""


# -- layout ------------------------------------------------------------------------------


@pytest.mark.parametrize("floating", [True, False], ids=["floating", "inline"])
@pytest.mark.parametrize("label", ["图片下方标题", "图片上叠加标题", "图片右侧文字"])
def test_picture_layout_groups_picture_and_caption(quire, monkeypatch, label, floating):
    item = _picture(quire)
    if floating:
        item.float_pr = FloatProperties()
        _canvas(quire).refresh_layout()
        _select(quire, 0)
    width, height = item.width, item.height
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("My photo", True))
    if floating:
        _trigger(tools.picture_layout_menu(quire)(), label)
    else:
        layout = dict(tools._CAPTION_LAYOUTS)[label]
        params = {"object": 0, "layout": layout, "text": "My photo"}
        assert quire.run_command("quire.picture.caption", params).ok
    session = QuireSession(model=read_docx(write_docx(_canvas(quire).doc)))
    (group,) = _objects(session.document)
    picture, caption = (child.item for child in group.children)
    assert picture.image_part and plain_text(caption.story.blocks[0]) == "My photo"
    assert (picture.width, picture.height) == pytest.approx((width, height), abs=0.1)
    grown = {"图片下方标题": (0, 1), "图片上叠加标题": (0, 0), "图片右侧文字": (1, 0)}[label]
    assert (group.width > width + 1, group.height > height + 1) == tuple(map(bool, grown))
    assert (group.float_pr is not None) == floating
    quire.undo()
    assert not getattr(_objects(_canvas(quire).doc)[0], "children", None)


def test_picture_layout_can_be_cancelled(quire, monkeypatch):
    _picture(quire)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", False))
    assert tools.add_caption(quire, "below") is None
    assert not getattr(_objects(_canvas(quire).doc)[0], "children", None)


# -- linked text boxes -------------------------------------------------------------------


def _boxes(win, *texts: str) -> None:
    canvas = _canvas(win)
    for i, text in enumerate(texts):
        canvas.insert_shape("textbox", 0, (100.0, 100.0 + 120.0 * i, 150.0, 80.0))
        item = next(o for o in _objects(canvas.doc) if o.width == 150.0 and not hasattr(o, "tag"))
        item.tag = i
        item.story = Story(kind="textbox", blocks=[Paragraph(runs=[TextItem(text)])])
        item.name = f"box{i}"
    reindex(canvas.doc)
    canvas.refresh_layout()


def _named(win) -> dict[str, object]:
    return {o.name: o for o in _objects(_canvas(win).doc)}


def _select_named(win, *names: str) -> None:
    order = [o.name for o in _objects(_canvas(win).doc)]
    _select(win, *(order.index(n) for n in names))


def _shown(item) -> str:
    story = getattr(item, "_linked_flow_story", None) or item.story
    return "".join(plain_text(b) for b in story.blocks) if story else ""


def test_text_runs_on_into_the_linked_box(quire):
    _boxes(quire, LONG, "")
    _select_named(quire, "box1", "box0")  # the empty box was clicked first
    assert tools.create_link(quire).ok
    first, second = _named(quire)["box0"], _named(quire)["box1"]
    assert (first.chain.seq, second.chain.seq) == (0, 1) and second.story is None
    # The first box is filled: another line would not fit.
    lines = [tb.layout.height for tb in layout_shape_text(first, _canvas(quire).doc)]
    room = first.height - first.insets[1] - first.insets[3]
    assert room - lines[-1] < sum(lines) <= room
    assert _shown(second) and LONG.startswith(_shown(first) + _shown(second)[:20])
    quire.undo()
    assert _named(quire)["box0"].chain is None and _shown(_named(quire)["box1"]) == ""
    quire.redo()
    assert _named(quire)["box1"].chain.seq == 1


def test_linked_boxes_are_saved_and_unlinked_in_a_reopened_file(quire):
    _boxes(quire, LONG, "", "")
    link = text_boxes.link_text_boxes
    session = QuireSession(model=_canvas(quire).doc)
    order = {o.name: n for n, o in enumerate(_objects(session.document))}
    link(session, text_boxes.LinkTextBoxesParams(order["box0"], order["box1"]))
    link(session, text_boxes.LinkTextBoxesParams(order["box1"], order["box2"]))
    data = write_docx(session.document)
    root = _document_xml(data)
    heads = [el.get("id") for el in root.iter(f"{WPS}txbx")]
    tails = sorted((el.get("id"), el.get("seq")) for el in root.iter(f"{WPS}linkedTxbx"))
    assert len(heads) == 1 and tails == [(heads[0], "1"), (heads[0], "2")]

    again = QuireSession(model=read_docx(data))
    assert _document_xml(write_docx(again.document)).xpath("count(//*)") == root.xpath("count(//*)")
    number = next(n for n, o in enumerate(_objects(again.document)) if o.chain.seq == 0)
    text_boxes.unlink_text_box(again, text_boxes.UnlinkTextBoxParams(number))
    root = _document_xml(write_docx(again.document))
    ids = [el.get("id") for el in root.iter(f"{WPS}txbx")]
    linked = [el.get("id") for el in root.iter(f"{WPS}linkedTxbx")]
    assert set(ids) == {None, linked[0]} and len(ids) == 2 and len(linked) == 1
    with pytest.raises(Exception, match="没有链接"):
        text_boxes.unlink_text_box(again, text_boxes.UnlinkTextBoxParams(number))


def test_a_deleted_first_box_leaves_no_dangling_link(quire):
    _boxes(quire, LONG, "")
    _select_named(quire, "box0", "box1")
    assert tools.create_link(quire).ok
    data = write_docx(_canvas(quire).doc)
    doc = read_docx(data)
    for p in doc.main.blocks:
        p.runs = [r for r in p.runs if getattr(getattr(r, "chain", None), "seq", 1) != 0]
    reindex(doc)
    root = _document_xml(write_docx(doc))
    assert not list(root.iter(f"{WPS}linkedTxbx"))
    assert [el.get("id") for el in root.iter(f"{WPS}txbx")] == [None]


def test_link_refusals_say_why(quire):
    _boxes(quire, LONG, "text", "")
    _select_named(quire, "box0")
    assert tools.create_link(quire) is None
    assert quire.statusBar().currentMessage() == "请选择两个文本框"
    _select_named(quire, "box0", "box1")
    assert not tools.create_link(quire).ok
    assert quire.statusBar().currentMessage() == "目标文本框必须为空"
    _select_named(quire, "box0", "box2")
    assert tools.create_link(quire).ok
    order = [o.name for o in _objects(_canvas(quire).doc)]
    params = {"source": order.index("box0"), "target": order.index("box1")}
    assert not quire.run_command("quire.text_box.link", params).ok
    params = {"source": order.index("box1"), "target": order.index("box2")}
    assert not quire.run_command("quire.text_box.link", params).ok
    params = {"source": order.index("box1"), "target": order.index("box1")}
    assert not quire.run_command("quire.text_box.link", params).ok


def test_break_link_menu(quire):
    _boxes(quire, LONG, "")
    _select_named(quire, "box0", "box1")
    menu = tools.text_link_menu(quire)()
    assert [a.isEnabled() for a in menu.actions()] == [True, False]
    menu.actions()[0].trigger()
    _select_named(quire, "box0")
    menu = tools.text_link_menu(quire)()
    assert [a.isEnabled() for a in menu.actions()] == [False, True]
    menu.actions()[1].trigger()
    boxes = _named(quire)
    assert boxes["box0"].chain is None and boxes["box1"].chain is None
    assert _shown(boxes["box1"]) == "" and boxes["box1"].story is not None


def test_editing_a_linked_box_edits_the_text_it_shows(quire):
    _boxes(quire, "short", "")
    _select_named(quire, "box0", "box1")
    assert tools.create_link(quire).ok
    canvas = _canvas(quire)
    assert canvas.edit_float_text(_named(quire)["box1"])
    assert canvas.controller.drawing_owner() is _named(quire)["box0"]
    assert _named(quire)["box1"].story is None


def test_laying_out_a_linked_file_again_keeps_all_its_text(quire):
    """The boxes after the first hold no story in a file; laying them out used to fail."""
    _boxes(quire, LONG, "")
    _select_named(quire, "box0", "box1")
    assert tools.create_link(quire).ok
    doc = read_docx(write_docx(_canvas(quire).doc))
    for _ in range(3):
        paginate_document(doc)
    head = next(o for o in _objects(doc) if o.chain.seq == 0)
    assert "".join(plain_text(b) for b in head.story.blocks).strip() == LONG.strip()
    assert all(_shown(o) for o in _objects(doc))
    first = next(i for i, o in enumerate(_objects(_canvas(quire).doc)) if o.name == "box0")
    _select(quire, first)
    before = _shown(_named(quire)["box1"])
    _canvas(quire).refresh_layout()
    assert _shown(_named(quire)["box1"]) == before


def test_a_pasted_copy_is_not_linked(quire):
    _boxes(quire, "short", "")
    _select_named(quire, "box0", "box1")
    assert tools.create_link(quire).ok
    canvas = _canvas(quire)
    assert canvas.copy_objects() and canvas.paste_objects()
    assert sum(1 for o in _objects(canvas.doc) if o.chain is not None) == 2
    assert len(_objects(canvas.doc)) == 4
