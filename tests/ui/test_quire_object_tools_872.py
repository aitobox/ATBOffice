# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture Tools and Drawing Tools > Format in Quire (#872)."""

from __future__ import annotations

import io
import os
import zipfile

import pytest
from PySide6.QtCore import QBuffer, QByteArray
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QDialog, QFileDialog

from atboffice.modules.writer.commands import object_format
from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.commands.session import QuireSession
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.drawing import Crop
from atboffice.ui.shell import quire_object_tools as tools
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.vfs import etree as ET

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PT_PER_CM = 72.0 / 2.54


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


def _object(win):
    return _objects(_canvas(win).doc)[0]


def _encoded(image: QImage, kind: str = "PNG") -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, kind)
    return bytes(data.data())


def _png(w: int = 80, h: int = 40, color: int = 0x3366CC) -> bytes:
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(color)
    return _encoded(image)


def _noise(w: int, h: int) -> bytes:
    image = QImage(os.urandom(w * h * 4), w, h, w * 4, QImage.Format.Format_RGB32)
    return _encoded(image)


def _shape(win) -> None:
    canvas = _canvas(win)
    canvas.insert_shape("rect", 0, (100.0, 200.0, 80.0, 40.0))
    canvas._select_many([(0, _object(win))])


def _picture(win, data: bytes | None = None) -> None:
    win.insert_image_bytes(data or _png(), "png", "photo")
    canvas = _canvas(win)
    item = _object(win)
    canvas._select_many([(canvas._object_box(item)[0], item)])


def _reopen(doc) -> tuple[QuireSession, object]:
    session = QuireSession(model=read_docx(write_docx(doc)))
    return session, _objects(session.document)[0]


def _ids(win, set_id: str) -> tuple[set[str], set[str]]:
    win.set_theme("blue", style="ribbon")
    context = next(c for c in win.ribbon_bar.spec.contextual if c.set_id == set_id)
    ids, boxes = set(), set()
    for group in context.tabs[0].groups:
        for item in group.items:
            for part in getattr(item, "row", None) or (item,):
                if getattr(part, "widget_factory", None):
                    boxes.add(part.widget_factory(None).toolTip())
                else:
                    ids.add(getattr(part, "cmd", part))
    return ids, boxes


def test_format_tabs_offer_words_controls(quire):
    shared = {"selectionPane", "objectGroup", "objectSizePosition"}
    ids, boxes = _ids(quire, "picture")
    assert shared | {"pictureBorder", "pictureEffects", "changePicture", "compressPictures"} <= ids
    assert boxes == {"形状高度", "形状宽度"}
    assert all(quire.action_registry.has_command(aid) for aid in ids)
    ids, boxes = _ids(quire, "drawing")
    assert shared | {"shapeFill", "shapeOutline", "shapeEffects", "alignObjectText"} <= ids
    assert "textBox" in ids and boxes == {"形状高度", "形状宽度"}
    assert all(quire.action_registry.has_command(aid) for aid in ids)


def _trigger(menu, text: str) -> None:
    action = next(a for a in menu.actions() if a.text() == text)
    action.trigger()


def test_shape_fill_outline_and_effect_menus(quire):
    _shape(quire)
    _trigger(tools.fill_menu(quire)(), "红色")
    _trigger(tools.outline_menu(quire)(), "蓝色")
    outline = tools.outline_menu(quire)()
    weights = next(a.menu() for a in outline.actions() if a.text() == "粗细")
    _trigger(weights, "3 磅")
    dashes = next(a.menu() for a in outline.actions() if a.text() == "虚线线型")
    _trigger(dashes, "短划线")
    _trigger(tools.effects_menu(quire)(), "蓝色发光")
    item = _object(quire)
    assert item.fill.color == "#C00000"
    assert (item.line.color, item.line.width, item.line.dash) == ("#0070C0", 3.0, "dash")
    assert item.raw_data["glow"]["rad"] == 8.0
    checked = [a.text() for a in tools.fill_menu(quire)().actions() if a.isChecked()]
    assert checked == ["红色"]
    for _ in range(5):
        quire.undo()
    assert _object(quire).fill.color != "#C00000"
    assert "glow" not in (_object(quire).raw_data or {})
    for _ in range(5):
        quire.redo()
    assert _object(quire).line.dash == "dash"


def test_shape_style_of_a_reopened_file_is_patched_in_place(quire):
    _shape(quire)
    session, item = _reopen(_canvas(quire).doc)
    style = object_format.style_objects
    params = object_format.ObjectStyleParams
    style(session, params([0], fill="#112233", line="#445566", line_width=2.0))
    style(session, params([0], effect="shadow_bottom"))
    assert item.raw_xml is not None
    again_session, again = _reopen(session.document)
    assert (again.fill.color, again.line.color, again.line.width) == ("#112233", "#445566", 2.0)
    assert again.raw_data["shadow"]["angle"] == 90.0
    style(again_session, params([0], effect="none", line="none", fill="none"))
    _s, plain = _reopen(again_session.document)
    assert plain.fill.kind == "none" and not plain.line.visible
    assert "shadow" not in (plain.raw_data or {})


def test_picture_border_and_effects_survive_reopening(quire):
    _picture(quire)
    _trigger(tools.outline_menu(quire)(), "红色")
    _trigger(tools.effects_menu(quire)(), "橙色发光")
    session, item = _reopen(_canvas(quire).doc)
    assert (item.line.color, item.line.visible) == ("#C00000", True)
    assert item.raw_data["glow"]["color"].upper() == "#F79646"
    params = object_format.ObjectStyleParams([0], line_width=4.5, effect="shadow_center")
    object_format.style_objects(session, params)
    _s, again = _reopen(session.document)
    assert (again.line.color, again.line.width) == ("#C00000", 4.5)
    assert again.raw_data["shadow"]["blur"] == 8.0 and "glow" not in again.raw_data


def test_a_picture_has_no_fill(quire):
    _picture(quire)
    assert not quire.run_command("quire.object.style", {"objects": [0], "fill": "#112233"}).ok
    assert not quire.run_command("quire.object.style", {"objects": [0], "line": "red"}).ok
    assert not quire.run_command("quire.object.style", {"objects": [0]}).ok


def test_glow_and_border_are_drawn_around_a_picture(quire):
    _picture(quire)
    canvas = _canvas(quire)

    def ink(color: str) -> bool:
        canvas.select_float(None, None)
        image = canvas.viewport().grab().toImage()
        want = QColor(color)
        return any(
            abs(c.red() - want.red()) + abs(c.green() - want.green()) + abs(c.blue() - want.blue())
            < 40
            for x in range(0, image.width(), 2)
            for y in range(0, image.height(), 2)
            for c in (image.pixelColor(x, y),)
        )

    assert not ink("#C000C0")
    quire.run_command("quire.object.style", {"objects": [0], "line": "#C000C0", "line_width": 6.0})
    assert ink("#C000C0")


# -- size ----------------------------------------------------------------------------------


def test_size_boxes_follow_the_selection_and_resize(quire):
    _shape(quire)
    height = tools.object_size_box(quire, "height")(quire)
    width = tools.object_size_box(quire, "width")(quire)
    assert width.value() == pytest.approx(80.0 / PT_PER_CM, abs=0.01)
    width.setValue(5.0)
    item = _object(quire)
    assert (item.width, item.height) == (pytest.approx(5.0 * PT_PER_CM, abs=0.01), 40.0)
    quire.undo()
    assert _object(quire).width == 80.0
    _canvas(quire).select_float(None, None)
    assert not height.isEnabled() and not width.isEnabled()


def test_a_picture_keeps_its_ratio_when_one_side_changes(quire):
    _picture(quire)
    item = _object(quire)
    ratio = item.width / item.height
    quire.run_command("quire.object.set_size", {"objects": [0], "height": 100.0})
    assert _object(quire).width == pytest.approx(100.0 * ratio, abs=0.01)
    quire.run_command("quire.object.set_size", {"objects": [0], "width": 50.0, "height": 60.0})
    assert (_object(quire).width, _object(quire).height) == (50.0, 60.0)
    assert not quire.run_command("quire.object.set_size", {"objects": [0], "width": -5}).ok
    assert not quire.run_command("quire.object.set_size", {"objects": [0]}).ok


def test_resizing_a_group_scales_its_members(quire):
    canvas = _canvas(quire)
    canvas.insert_shape("rect", 0, (100.0, 200.0, 80.0, 40.0))
    canvas.insert_shape("ellipse", 0, (200.0, 260.0, 60.0, 60.0))
    quire.run_command("quire.object.group", {"objects": [0, 1]})
    before = [(c.x, c.y, c.item.width) for c in _object(quire).children]
    w = _object(quire).width
    quire.run_command("quire.object.set_size", {"objects": [0], "width": w * 2})
    after = [(c.x, c.y, c.item.width) for c in _object(quire).children]
    assert after == [pytest.approx((x * 2, y, cw * 2)) for x, y, cw in before]
    _s, group = _reopen(_canvas(quire).doc)
    assert group.width == pytest.approx(w * 2, abs=0.1)
    assert group.children[1].item.width == pytest.approx(120.0, abs=0.1)


# -- text ------------------------------------------------------------------------------------


def test_align_text_in_a_text_box(quire):
    canvas = _canvas(quire)
    canvas.insert_shape("textbox", 0, (100.0, 200.0, 120.0, 80.0))
    canvas._select_many([(0, _object(quire))])
    _trigger(tools.align_text_menu(quire)(), "底端对齐")
    assert _object(quire).v_anchor == "b"
    session, item = _reopen(canvas.doc)
    assert item.v_anchor == "b"
    params = object_format.AlignObjectTextParams([0], "center")
    object_format.align_object_text(session, params)
    assert _reopen(session.document)[1].v_anchor == "ctr"
    quire.undo()
    assert _object(quire).v_anchor != "b"


# -- pictures ----------------------------------------------------------------------------------


def _media(data: bytes) -> list[bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        document = ET.fromstring(z.read("word/document.xml"))
        rels = ET.fromstring(z.read("word/_rels/document.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels}
        key = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
        return [z.read("word/" + targets[b.get(key)]) for b in document.iter(f"{A}blip")]


def test_change_picture_keeps_width_border_and_place(quire, tmp_path, monkeypatch):
    _picture(quire)
    quire.run_command("quire.object.style", {"objects": [0], "line": "#C00000"})
    width = _object(quire).width
    new = tmp_path / "tall.png"
    new.write_bytes(_png(40, 80, 0xCC3333))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(new), ""))
    quire.action_registry.trigger_action("changePicture")
    item = _object(quire)
    assert (item.width, item.height) == (width, pytest.approx(width * 2, abs=0.01))
    assert item.line.color == "#C00000"
    assert _media(write_docx(_canvas(quire).doc)) == [new.read_bytes()]
    quire.undo()
    assert _object(quire).height != width * 2


def test_change_picture_of_a_reopened_file(quire, tmp_path):
    _picture(quire)
    session, item = _reopen(_canvas(quire).doc)
    new = tmp_path / "new.jpg"
    image = QImage(60, 30, QImage.Format.Format_RGB32)
    image.fill(0x00FF00)
    new.write_bytes(_encoded(image, "JPG"))
    object_format.change_picture(session, object_format.ChangePictureParams(0, str(new)))
    assert item.raw_xml is not None  # the rest of the picture's markup is kept
    data = write_docx(session.document)
    assert _media(data) == [new.read_bytes()]
    assert _media(write_docx(read_docx(data))) == [new.read_bytes()]


def test_change_picture_refuses_what_is_no_picture(quire, tmp_path):
    _picture(quire)
    bad = tmp_path / "a.png"
    bad.write_text("not a picture")
    run = quire.run_command
    assert not run("quire.picture.change", {"object": 0, "path": str(bad)}).ok
    assert not run("quire.picture.change", {"object": 0, "path": str(tmp_path / "none.png")}).ok
    _canvas(quire).insert_shape("rect", 0, (300.0, 400.0, 80.0, 40.0))
    kinds = [o.t for o in _objects(_canvas(quire).doc)]
    number = kinds.index("shape")
    good = tmp_path / "b.png"
    good.write_bytes(_png())
    assert not run("quire.picture.change", {"object": number, "path": str(good)}).ok


def test_compress_pictures_dialog(quire, monkeypatch):
    from atboffice.ui.shell.lectern_format_tools import CompressPicturesDialog

    data = _noise(900, 600)
    _picture(quire, data)
    item = _object(quire)
    item.crop = Crop(left=0.5)
    monkeypatch.setattr(CompressPicturesDialog, "exec", lambda _d: QDialog.DialogCode.Accepted)
    quire.action_registry.trigger_action("compressPictures")
    item = _object(quire)
    (stored,) = _media(write_docx(_canvas(quire).doc))
    assert len(stored) < len(data) / 4
    assert item.crop == Crop()
    assert QImage.fromData(stored).width() <= round(item.width / 72 * 150) + 1
    quire.undo()
    assert _media(write_docx(_canvas(quire).doc)) == [data]


def test_compress_reaches_pictures_of_a_reopened_file_and_skips_small_ones(quire):
    data = _noise(900, 600)
    _picture(quire, data)
    session, _item = _reopen(_canvas(quire).doc)
    params = object_format.CompressPicturesParams
    result = object_format.compress_pictures(session, params(ppi=96))
    assert result["pictures"] == 1 and result["saved_bytes"] > 0
    assert len(_media(write_docx(session.document))[0]) < len(data) / 4
    assert object_format.compress_pictures(session, params(ppi=96))["pictures"] == 0


def test_object_commands_without_a_selection_say_so(quire):
    for aid in ("changePicture", "compressPictures"):
        quire.action_registry.trigger_action(aid)
    _trigger(tools.fill_menu(quire)(), "红色")
    assert _objects(_canvas(quire).doc) == []
