# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Format Object options and drawn AutoShapes with theme colours (#569)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest

from atboffice.modules.writer.dialogs.format_object_dialog import FormatObjectDialog
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.drawing import (
    Crop,
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.views import canvas_object_commands, float_edit

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor " * 4


def _picture() -> PictureItem:
    return PictureItem(
        name="p.png",
        width=200.0,
        height=100.0,
        natural_width=400.0,
        natural_height=200.0,
        raw_data={"bytes": b"", "ext": "png"},
        image_part="media/p.png",
        float_pr=FloatProperties(
            wrap=WrapMode.SQUARE,
            pos_h=PositionH(rel="column", offset=10.0),
            pos_v=PositionV(rel="paragraph", offset=5.0),
        ),
    )


def _canvas(doc: Document):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    reindex(doc)
    view = WriterCanvasView()
    view.resize(900, 700)
    view.set_document(doc)
    return view


def _shapes(view) -> list[ShapeItem]:
    return [
        run
        for block in view.doc.main.blocks
        if isinstance(block, Paragraph)
        for run in block.runs
        if isinstance(run, ShapeItem)
    ]


def _vp(view, pt: QPointF) -> QPoint:
    rect = view.page_rect_canvas(0)
    return view.canvas_to_viewport(
        QPointF(rect.left() + view.pt_to_px(pt.x()), rect.top() + view.pt_to_px(pt.y()))
    ).toPoint()


# ---------------------------------------------------------------- Q16: Format Object


def test_lock_aspect_ratio_keeps_proportions(qapp) -> None:
    dlg = FormatObjectDialog(_picture())
    assert dlg.chk_lock_aspect.isChecked()  # pictures start locked, as in Word
    dlg.spin_width.setValue(100.0)
    assert dlg.spin_height.value() == pytest.approx(50.0)
    dlg.chk_lock_aspect.setChecked(False)
    dlg.spin_width.setValue(150.0)
    assert dlg.spin_height.value() == pytest.approx(50.0)


def test_scale_percent_follows_the_original_size(qapp) -> None:
    dlg = FormatObjectDialog(_picture())
    assert dlg.spin_scale_w.value() == pytest.approx(50.0)
    assert dlg.spin_scale_h.value() == pytest.approx(50.0)
    dlg.spin_scale_w.setValue(25.0)
    assert dlg.spin_width.value() == pytest.approx(100.0)
    assert dlg.spin_height.value() == pytest.approx(50.0)  # locked: height follows


def test_crop_alt_text_and_picture_adjustments_are_applied(qapp) -> None:
    pic = _picture()
    pic.crop = Crop(0.0, 0.0, 0.0, 0.0)
    dlg = FormatObjectDialog(pic)
    dlg.spin_crop_left.setValue(40.0)  # points of the original picture
    dlg.edit_alt_text.setPlainText("A red barn")
    dlg.spin_brightness.setValue(30.0)
    dlg.spin_contrast.setValue(-20.0)
    settings = dlg.get_settings()
    assert canvas_object_commands.apply_format_object_settings(pic, settings)
    assert pic.crop.left == pytest.approx(0.1)
    assert pic.alt_text == "A red barn"
    assert pic.brightness == pytest.approx(0.3)
    assert pic.contrast == pytest.approx(-0.2)
    assert pic.width == pytest.approx(180.0)  # the box shrinks with the crop


def test_shapes_have_alt_text_but_no_picture_controls(qapp) -> None:
    shape = ShapeItem(name="s", width=100.0, height=50.0, float_pr=FloatProperties())
    dlg = FormatObjectDialog(shape)
    assert not dlg.chk_lock_aspect.isChecked()
    assert dlg.grp_picture.isHidden()
    dlg.edit_alt_text.setPlainText("Arrow to step two")
    canvas_object_commands.apply_format_object_settings(shape, dlg.get_settings())
    assert shape.alt_text == "Arrow to step two"


def test_position_alignment_and_more_relative_to_choices(qapp) -> None:
    pic = _picture()
    dlg = FormatObjectDialog(pic)
    rels_h = {dlg.combo_rel_h.itemData(i) for i in range(dlg.combo_rel_h.count())}
    rels_v = {dlg.combo_rel_v.itemData(i) for i in range(dlg.combo_rel_v.count())}
    assert {"insideMargin", "outsideMargin", "leftMargin", "rightMargin"} <= rels_h
    assert {"topMargin", "bottomMargin"} <= rels_v
    dlg.combo_align_h.setCurrentIndex(dlg.combo_align_h.findData("center"))
    dlg.combo_rel_h.setCurrentIndex(dlg.combo_rel_h.findData("margin"))
    assert not dlg.spin_pos_h.isEnabled()  # an aligned position has no offset
    dlg.combo_align_v.setCurrentIndex(dlg.combo_align_v.findData("bottom"))
    dlg.combo_rel_v.setCurrentIndex(dlg.combo_rel_v.findData("page"))
    canvas_object_commands.apply_format_object_settings(pic, dlg.get_settings())
    assert (pic.float_pr.pos_h.align, pic.float_pr.pos_h.rel) == ("center", "margin")
    assert (pic.float_pr.pos_v.align, pic.float_pr.pos_v.rel) == ("bottom", "page")


# ---------------------------------------------------------------- Q17: AutoShapes


def test_autoshape_is_drawn_by_click_drag(qapp) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(TEXT)]), Paragraph(runs=[TextItem("End")])]
    view = _canvas(doc)
    view.show()
    view.start_shape_tool("oval")
    assert view.shape_tool == "oval"
    start, end = QPointF(150.0, 200.0), QPointF(270.0, 260.0)
    QTest.mousePress(
        view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _vp(view, start)
    )
    QTest.mouseMove(view.viewport(), _vp(view, end))
    QTest.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _vp(view, end)
    )
    shapes = _shapes(view)
    assert len(shapes) == 1
    assert shapes[0].geometry == "ellipse"
    fb = float_edit.box_for_item(view.pagination.pages[0], shapes[0])
    assert fb.x == pytest.approx(150.0, abs=1.0)
    assert fb.y == pytest.approx(200.0, abs=1.0)
    assert fb.w == pytest.approx(120.0, abs=1.0)
    assert fb.h == pytest.approx(60.0, abs=1.0)
    assert view.shape_tool is None  # one shape per tool use, as in Word
    assert view.selected_float() is shapes[0]
    view.history.undo()
    assert _shapes(view) == []
    view.hide()


def test_a_click_without_drag_places_a_default_size_shape_there(qapp) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(TEXT)])]
    view = _canvas(doc)
    view.show()
    view.start_shape_tool("rect")
    at = _vp(view, QPointF(300.0, 400.0))
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    shape = _shapes(view)[0]
    fb = float_edit.box_for_item(view.pagination.pages[0], shape)
    assert fb.x == pytest.approx(300.0, abs=1.0)
    assert fb.y == pytest.approx(400.0, abs=1.0)
    view.hide()


def test_escape_cancels_the_shape_tool(qapp) -> None:
    view = _canvas(Document())
    view.start_shape_tool("rect")
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert view.shape_tool is None


def test_default_shape_colours_come_from_the_document_theme(qapp) -> None:
    doc = Document()
    doc.theme_colors = {"accent1": "#C00000"}
    view = _canvas(doc)
    shape = view.insert_shape("rect")
    fill, line = QColor(shape.fill.color), QColor(shape.line.color)
    accent = QColor("#C00000")
    assert fill.hue() == accent.hue() and fill.lightness() > accent.lightness()
    assert line.hue() == accent.hue() and line.lightness() <= accent.lightness()


def test_reader_keeps_the_theme_colours(qapp, tmp_path) -> None:
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.io.docx_writer import write_docx

    path = tmp_path / "t.docx"
    write_docx(Document(), str(path))
    doc = read_docx(str(path))
    assert doc.theme_colors.get("accent1", "").startswith("#")


def test_autoshape_commands_start_drawing(qapp) -> None:
    from atboffice.ui.shell.quire_window import QuireWindow

    win = QuireWindow()
    try:
        canvas = win.writer_view.canvas_view
        before = len(_shapes(canvas))
        assert win.action_registry.trigger_action("drawRect") is True
        assert canvas.shape_tool == "rect"
        assert len(_shapes(canvas)) == before
    finally:
        win.set_modified(False)
        win.close()


def test_dialog_alt_text_and_alignment_survive_save_and_reopen(qapp, tmp_path) -> None:
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.io.docx_writer import write_docx

    doc = Document()
    view = _canvas(doc)
    shape = view.insert_shape("rect")
    dlg = FormatObjectDialog(shape)
    dlg.edit_alt_text.setPlainText("Step two")
    dlg.combo_align_h.setCurrentIndex(dlg.combo_align_h.findData("right"))
    dlg.combo_rel_h.setCurrentIndex(dlg.combo_rel_h.findData("insideMargin"))
    canvas_object_commands.apply_format_object_settings(shape, dlg.get_settings())
    path = tmp_path / "shape.docx"
    write_docx(view.doc, str(path))
    back = _shapes(_canvas(read_docx(str(path))))[0]
    assert back.alt_text == "Step two"
    assert (back.float_pr.pos_h.align, back.float_pr.pos_h.rel) == ("right", "insideMargin")


def test_a_line_drawn_upwards_keeps_its_direction(qapp) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(TEXT)])]
    view = _canvas(doc)
    view.show()
    view.start_shape_tool("line")
    start, end = QPointF(150.0, 300.0), QPointF(270.0, 240.0)  # bottom-left to top-right
    QTest.mousePress(
        view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _vp(view, start)
    )
    QTest.mouseMove(view.viewport(), _vp(view, end))
    QTest.mouseRelease(
        view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _vp(view, end)
    )
    line = _shapes(view)[0]
    assert line.flip_v and not line.flip_h
    view.hide()
