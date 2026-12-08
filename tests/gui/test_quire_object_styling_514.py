# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Inline object selection, drawing colours, rotate/crop handles and effects (#514)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.writer.dialogs.format_object_dialog import FormatObjectDialog
from atboffice.modules.writer.models.document import all_stories
from atboffice.modules.writer.models.drawing import PictureItem, ShapeItem, WrapMode, WrapSide
from atboffice.modules.writer.views import float_edit, picture_effects
from atboffice.ui.components.color_picker import ColorPickerButton
from atboffice.ui.shell.quire_window import QuireWindow

LEFT = Qt.MouseButton.LeftButton
NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _vp(canvas: Any, page_idx: int, x_pt: float, y_pt: float) -> QPoint:
    r = canvas.page_rect_canvas(page_idx)
    return QPoint(
        int(r.left() + canvas.pt_to_px(x_pt) - canvas.horizontalScrollBar().value()),
        int(r.top() + canvas.pt_to_px(y_pt) - canvas.verticalScrollBar().value()),
    )


def _png(color: str = "#336699", w: int = 40, h: int = 30) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def _objects(doc: Any, cls: type) -> list[Any]:
    return [
        r
        for st in all_stories(doc)
        for p in st.paras
        for r in p.runs
        if isinstance(r, cls) and (cls is ShapeItem or not isinstance(r, ShapeItem))
    ]


def _reopen(qtbot: Any, path: Path) -> QuireWindow:
    win = QuireWindow()
    qtbot.addWidget(win)
    assert win.open_file(path) is True
    return win


def test_clicking_an_inline_picture_selects_it_and_wrap_makes_it_float(quire) -> None:
    canvas = quire.writer_view.canvas_view
    assert quire.insert_image_bytes(_png(), "png", "inline") is True
    pic = _objects(canvas.doc, PictureItem)[0]
    assert pic.float_pr is None
    page = canvas.pagination.pages[0]
    boxes = float_edit.inline_boxes(page, canvas._line_geometry)
    fb = next(b for b in boxes if b.item is pic)

    QTest.mouseClick(
        canvas.viewport(), LEFT, NONE, _vp(canvas, 0, fb.x + fb.w / 2, fb.y + fb.h / 2)
    )
    assert canvas.selected_float() is pic
    assert quire.action_registry.is_enabled("wrap_square")
    assert quire.action_registry.is_enabled("picMoreBright")

    assert quire.action_registry.trigger_action("wrap_square") is True
    assert pic.float_pr is not None and pic.float_pr.wrap == WrapMode.SQUARE
    quire.undo()
    assert _objects(canvas.doc, PictureItem)[0].float_pr is None


def test_inline_picture_resize_handle_is_undoable(quire) -> None:
    canvas = quire.writer_view.canvas_view
    assert quire.insert_image_bytes(_png(), "png", "inline") is True
    pic = _objects(canvas.doc, PictureItem)[0]
    canvas.select_float(0, pic)
    page_idx, fb = canvas._selected_float_box()
    w0 = pic.width
    vp = canvas.viewport()
    QTest.mousePress(vp, LEFT, NONE, _vp(canvas, page_idx, fb.x + fb.w, fb.y + fb.h / 2))
    QTest.mouseMove(vp, _vp(canvas, page_idx, fb.x + fb.w + 20, fb.y + fb.h / 2))
    QTest.mouseRelease(vp, LEFT, NONE, _vp(canvas, page_idx, fb.x + fb.w + 20, fb.y + fb.h / 2))
    assert _objects(canvas.doc, PictureItem)[0].width > w0 + 10
    quire.undo()
    assert _objects(canvas.doc, PictureItem)[0].width == pytest.approx(w0)


def test_drawing_toolbar_and_ribbon_colour_pickers_style_the_selected_shape(quire) -> None:
    canvas = quire.writer_view.canvas_view
    quire.insert_shape("rect")
    shape = _objects(canvas.doc, ShapeItem)[0]
    pickers = {p.objectName(): p for p in quire.findChildren(ColorPickerButton)}

    pickers["Quire_DrawFillColor"].color_applied.emit("#FF0000")
    assert shape.fill.kind == "solid" and shape.fill.color == "#FF0000"
    pickers["Quire_DrawLineColor"].color_applied.emit("#00FF00")
    assert shape.line.visible and shape.line.color == "#00FF00"
    pickers["Quire_DrawFillColor"].color_applied.emit("none")
    assert shape.fill.kind == "none"
    quire.undo()
    assert _objects(canvas.doc, ShapeItem)[0].fill.color == "#FF0000"
    # The ribbon buttons call the same canvas methods.
    assert canvas.set_float_line_color("none") is True
    assert not _objects(canvas.doc, ShapeItem)[0].line.visible


def test_rotate_handle_and_crop_mode_drags(quire) -> None:
    canvas = quire.writer_view.canvas_view
    assert quire.insert_image_bytes(_png(), "png", "pic") is True
    pic = _objects(canvas.doc, PictureItem)[0]
    canvas.select_float(0, pic)
    assert quire.action_registry.trigger_action("wrap_square") is True
    pic = canvas.selected_float()
    page_idx, fb = canvas._selected_float_box()

    # Rotate handle above the top edge: drag to the right of the centre = 90 degrees.
    knob = float_edit.rotate_point(fb.x, fb.y, fb.w, fb.h)
    assert float_edit.handle_at(fb, knob, 2.0) == "rot"
    drag = float_edit.FloatDrag(page_idx, pic, "rot", knob, (fb.x, fb.y, fb.w, fb.h))
    cx, cy = fb.x + fb.w / 2, fb.y + fb.h / 2
    assert float_edit.apply_drag(drag, QPointF(cx + 50, cy))
    assert pic.rotation == pytest.approx(90.0)

    # Crop mode: the right handle crops instead of stretching.
    pic.rotation = 0.0
    canvas.refresh_layout()
    assert quire.action_registry.trigger_action("picCrop") is True
    assert canvas.crop_mode
    page_idx, fb = canvas._selected_float_box()
    w0 = pic.width
    vp = canvas.viewport()
    QTest.mousePress(vp, LEFT, NONE, _vp(canvas, page_idx, fb.x + fb.w, fb.y + fb.h / 2))
    QTest.mouseMove(vp, _vp(canvas, page_idx, fb.x + fb.w - 10, fb.y + fb.h / 2))
    QTest.mouseRelease(vp, LEFT, NONE, _vp(canvas, page_idx, fb.x + fb.w - 10, fb.y + fb.h / 2))
    cropped = canvas.selected_float()
    assert cropped.crop.right > 0.1
    assert cropped.width < w0
    quire.undo()
    assert canvas.selected_float() is None or canvas.selected_float().crop.right == 0.0


def test_picture_adjustments_change_pixels() -> None:
    img = QImage(4, 4, QImage.Format.Format_ARGB32)
    img.fill(QColor(200, 40, 40))
    gray = picture_effects.apply_adjustments(img, 0.0, 0.0, "gray")
    c = gray.pixelColor(1, 1)
    assert c.red() == c.green() == c.blue()
    bright = picture_effects.apply_adjustments(img, 0.3, 0.0, "auto")
    assert bright.pixelColor(1, 1).green() > 40 + 60
    bw = picture_effects.apply_adjustments(img, 0.0, 0.0, "bw")
    assert bw.pixelColor(1, 1).red() in (0, 255)


def test_picture_and_shape_effects_paint_and_round_trip(quire, qtbot, tmp_path) -> None:
    canvas = quire.writer_view.canvas_view
    assert quire.insert_image_bytes(_png(), "png", "pic") is True
    pic = _objects(canvas.doc, PictureItem)[0]
    canvas.select_float(0, pic)
    reg = quire.action_registry
    assert reg.trigger_action("picMoreBright") is True
    assert reg.trigger_action("picLessContrast") is True
    assert reg.trigger_action("pic_color_gray") is True
    assert reg.trigger_action("draw_shadow_1") is True

    quire.insert_shape("line")
    line_shape = _objects(canvas.doc, ShapeItem)[0]
    assert reg.trigger_action("draw_dash_dash") is True
    assert reg.trigger_action("draw_arrow_1") is True
    assert reg.trigger_action("draw_shadow_1") is True
    assert line_shape.line.tail is not None
    canvas.grab()  # paints adjusted picture, shadows and arrow heads

    out = tmp_path / "effects.docx"
    assert quire.save_file(out, confirm_overwrite=False) is True
    other = _reopen(qtbot, out)
    try:
        r_pic = _objects(other.writer_view.canvas_view.doc, PictureItem)[0]
        assert r_pic.brightness == pytest.approx(0.1)
        assert r_pic.contrast == pytest.approx(-0.1)
        assert picture_effects.color_mode(r_pic) == "gray"
        assert picture_effects.shadow_spec(r_pic) is not None
        r_line = _objects(other.writer_view.canvas_view.doc, ShapeItem)[0]
        assert r_line.line.dash == "dash"
        assert r_line.line.tail is not None and r_line.line.tail["type"] == "triangle"
        assert picture_effects.shadow_spec(r_line) is not None
    finally:
        other.set_modified(False)
        other.close()


def test_washout_round_trips_as_word_lum_values(quire, qtbot, tmp_path) -> None:
    canvas = quire.writer_view.canvas_view
    assert quire.insert_image_bytes(_png(), "png", "pic") is True
    canvas.select_float(0, _objects(canvas.doc, PictureItem)[0])
    assert quire.action_registry.trigger_action("pic_color_wash") is True
    out = tmp_path / "wash.docx"
    assert quire.save_file(out, confirm_overwrite=False) is True
    import zipfile

    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert 'bright="70000"' in xml and 'contrast="-70000"' in xml
    other = _reopen(qtbot, out)
    try:
        r_pic = _objects(other.writer_view.canvas_view.doc, PictureItem)[0]
        assert picture_effects.color_mode(r_pic) == "washout"
    finally:
        other.set_modified(False)
        other.close()


def test_format_object_dialog_no_fill_wrap_side_distance_and_position(quire, monkeypatch) -> None:
    canvas = quire.writer_view.canvas_view
    quire.insert_shape("rect")
    shape = _objects(canvas.doc, ShapeItem)[0]
    shape.float_pr.wrap = WrapMode.SQUARE

    def fake_exec(dlg: FormatObjectDialog) -> int:
        dlg.btn_no_fill.click()
        dlg.combo_side.setCurrentIndex(dlg.combo_side.findData("left"))
        for spin, value in zip(dlg.dist_spins, (1.0, 2.0, 3.0, 4.0), strict=True):
            spin.setValue(value)
        dlg.spin_pos_h.setValue(100.0)
        dlg.combo_rel_h.setCurrentIndex(dlg.combo_rel_h.findData("page"))
        dlg.spin_pos_v.setValue(50.0)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(FormatObjectDialog, "exec", fake_exec)
    assert quire.action_registry.trigger_action("formatObject") is True
    fp = shape.float_pr
    assert shape.fill.kind == "none"
    assert fp.side == WrapSide.LEFT
    assert (fp.dist.top, fp.dist.bottom, fp.dist.left, fp.dist.right) == (1.0, 2.0, 3.0, 4.0)
    assert fp.pos_h.offset == pytest.approx(100.0) and fp.pos_h.rel == "page"
    assert fp.pos_v.offset == pytest.approx(50.0)


def test_wordart_edit_edits_the_selected_wordart_in_place(quire, monkeypatch) -> None:
    canvas = quire.writer_view.canvas_view
    assert quire.insert_image_bytes(_png(), "png", "wa") is True
    pic = _objects(canvas.doc, PictureItem)[0]
    pic.raw_data = {"wordart_spec": {"text": "Hi", "style": {}}}
    canvas.select_float(0, pic)
    calls: list[Any] = []
    monkeypatch.setattr(
        "atboffice.modules.writer.views.canvas_object_commands.wa_format",
        lambda c, parent=None: calls.append(c) or True,
    )
    gallery: list[bool] = []
    monkeypatch.setattr(quire, "open_wordart_gallery", lambda: gallery.append(True))
    quire.action_registry.trigger_action("wordartEdit")
    assert calls == [canvas] and gallery == []
    canvas.select_float(None, None)
    quire.edit_selected_wordart()
    assert gallery == [True]


def test_dml_line_ends_parse_and_compare() -> None:
    a = DmlLine(visible=True, tail={"type": "triangle", "w": "med", "len": "med"})
    assert a != DmlLine(visible=True)
