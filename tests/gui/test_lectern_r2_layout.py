# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PowerPoint parity round 2: tables, pictures and dragging on the slide (#820-#826)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest

from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Line, PlaceholderInfo, Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody
from atboffice.modules.presentation.tools import placement, table_ops
from atboffice.modules.presentation.tools.pictures import picture_shape_from_bytes
from atboffice.modules.presentation.views.shape_item import (
    HandleType,
    ShapeGraphicsItem,
    TransformHandleItem,
)
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView, SlideScene
from atboffice.modules.presentation.views.smart_guides import SmartGuideController
from atboffice.ui.shell.lectern_window import LecternWindow

ALT = Qt.KeyboardModifier.AltModifier
NONE = Qt.KeyboardModifier.NoModifier
LEFT = Qt.MouseButton.LeftButton


def _png(w: int = 260, h: int = 180, color: str = "#FF0000") -> bytes:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data().data())


def _render(scene: SlideScene) -> QImage:
    img = QImage(960, 540, QImage.Format.Format_RGB32)
    img.fill(QColor("#FFFFFF"))
    painter = QPainter(img)
    scene.render(painter, QRectF(0, 0, 960, 540), QRectF(0, 0, 960, 540))
    painter.end()
    return img


def _blank(*shapes: Shape, bg: Fill | None = None) -> tuple[Presentation, Slide]:
    pres = Presentation()
    slide = Slide(id="s1", layout="blank", shapes=list(shapes), bg=bg)
    pres.slides[:] = [slide]
    return pres, slide


@pytest.fixture
def canvas(qtbot):
    """Build a shown canvas at 100 % for the given shapes; returns (view, scene)."""

    def build(*shapes: Shape) -> tuple[SlideCanvasView, SlideScene]:
        pres, slide = _blank(*shapes)
        scene = SlideScene(slide, pres)
        view = SlideCanvasView(scene)
        qtbot.addWidget(view)
        view._keep = scene
        view.resize(1300, 800)
        view.set_zoom(1.0)
        view.show()
        return view, scene

    return build


def _drag(view, start: QPointF, dx: float, dy: float, mod=NONE, steps: int = 5) -> None:
    def at(x: float, y: float) -> QPoint:
        return view.mapFromScene(QPointF(x, y))

    port = view.viewport()
    QTest.mousePress(port, LEFT, mod, at(start.x(), start.y()))
    for i in range(1, steps + 1):
        pos = at(start.x() + dx * i / steps, start.y() + dy * i / steps)
        _move(port, pos, mod)
    QTest.mouseRelease(port, LEFT, mod, at(start.x() + dx, start.y() + dy))


def _move(port, pos: QPoint, mod, buttons=LEFT) -> None:
    """QTest.mouseMove cannot hold a button or a modifier."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    local, glob = QPointF(pos), QPointF(port.mapToGlobal(pos))
    event = QMouseEvent(QEvent.Type.MouseMove, local, glob, Qt.MouseButton.NoButton, buttons, mod)
    QApplication.sendEvent(port, event)


def _table(rows: int = 3, cols: int = 3, **kw) -> Shape:
    box = {"x": 200.0, "y": 150.0, "w": 300.0, "h": 120.0, **kw}
    return Shape(
        id="tbl", type="table", tbl=table_ops.new_table(rows, cols, box["w"], box["h"]), **box
    )


# ------------------------------------------------------------------ #820 table style


def test_new_table_has_powerpoints_default_opaque_style() -> None:
    tbl = table_ops.new_table(4, 2, 200.0, 120.0)
    assert tbl["style_id"] == "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"
    assert tbl["firstRow"] and tbl["bandRow"]
    fills = [row["cells"][0]["fill"] for row in tbl["rows"]]
    assert fills[0]["c"] == "accent1"
    assert fills[1] == fills[3] != fills[2]
    assert all(f["t"] == "solid" and f["a"] == 1.0 for f in fills)
    header = tbl["rows"][0]["cells"][0]
    assert header["bd"]["b"]["w"] == 3.0
    assert header["own"] == {"fill": False, "bd": []}, "the style is not saved into the cells"
    run = header["tx"].paragraphs[0].runs[0]
    assert run.bold and run.color == "lt1"


def test_table_style_follows_added_and_removed_rows() -> None:
    tbl = table_ops.new_table(3, 2, 200.0, 90.0)
    tbl["rows"][0]["cells"][0]["tx"].paragraphs[0].runs[0].text = "Head"
    table_ops.apply_shading(tbl, (1, 0, 1, 0), "#123456")
    table_ops.insert_row(tbl, 0)
    assert tbl["rows"][0]["cells"][0]["fill"]["c"] == "accent1"
    old_head = tbl["rows"][1]["cells"][0]
    run = old_head["tx"].paragraphs[0].runs[0]
    assert (run.text, run.bold, run.color) == ("Head", False, "dk1")
    assert old_head["fill"]["c"] != "accent1"
    assert tbl["rows"][2]["cells"][0]["fill"]["c"] == "#123456", "own shading stays"
    table_ops.delete_rows(tbl, 0, 0)
    run = tbl["rows"][0]["cells"][0]["tx"].paragraphs[0].runs[0]
    assert run.bold and run.color == "lt1"


def test_restyling_keeps_the_size_an_empty_cell_has() -> None:
    tbl = table_ops.new_table(2, 2, 200.0, 40.0)
    small = Paragraph(end_props={"sz": 9.0})
    tbl["rows"][1]["cells"][0]["tx"] = TextBody(paragraphs=[small])
    table_ops.insert_row(tbl, 2)
    assert [r.size for r in small.runs] == [9.0]


def test_default_table_style_survives_save_and_load(tmp_path) -> None:
    from atboffice.modules.presentation.io.pptx_reader import read_pptx
    from atboffice.modules.presentation.io.pptx_writer import write_pptx

    pres, _slide = _blank(_table())
    write_pptx(pres, tmp_path / "t.pptx")
    back = read_pptx(tmp_path / "t.pptx")
    shape = next(s for s in back.slides[0].shapes if s.type == "table")
    assert shape.tbl["style_id"] == "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"
    cell = shape.tbl["rows"][0]["cells"][0]
    assert cell["fill"]["t"] == "solid" and not cell["own"]["fill"]


@pytest.mark.parametrize("bg", ["#FFFFFF", "#1B263B"])
def test_new_table_shows_on_light_and_dark_slides(qapp, bg) -> None:
    pres, slide = _blank(_table(), bg=Fill.solid(bg))
    img = _render(SlideScene(slide, pres))
    for x, y in ((215, 165), (215, 205), (215, 245)):
        assert img.pixelColor(x, y) != QColor(bg)


@pytest.mark.parametrize("bg", ["#FFFFFF", "#1B263B"])
def test_plain_table_grid_contrasts_with_the_background(qapp, bg) -> None:
    shape = _table()
    shape.tbl = {
        "cols": [100.0] * 3,
        "rows": [{"h": 40.0, "cells": [table_ops.empty_cell() for _ in range(3)]}] * 3,
    }
    pres, slide = _blank(shape, bg=Fill.solid(bg))
    img = _render(SlideScene(slide, pres))
    line = max(
        abs(img.pixelColor(x, 170).lightness() - QColor(bg).lightness()) for x in range(296, 305)
    )
    assert line > 120


def test_insert_table_goes_to_the_content_area_and_refreshes_the_thumbnail(qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)  # closed and freed with the test
    ws = win.presentation_view.workspace
    ws.current_slide.layout = "text"
    ws.current_slide.shapes.clear()
    zone = placement.content_zone(ws.presentation, ws.current_slide)

    def thumbnail() -> QImage:
        return ws.thumbnail_list.item(0).icon().pixmap(160, 120).toImage()

    ws._refresh_current_thumbnail()
    before = thumbnail()
    win.insert_table(3, 4)
    shape = ws.current_slide.shapes[-1]
    assert (shape.x, shape.y, shape.w) == pytest.approx(zone[:3])
    assert shape.y + shape.h <= zone[1] + zone[3]
    qtbot.waitUntil(lambda: thumbnail() != before)


def test_insert_table_keeps_clear_of_body_text() -> None:
    body = Shape(
        id="b", type="text", x=48, y=126, w=864, h=356,
        placeholder=PlaceholderInfo("body", 1), text=TextBody.from_plain_text("One\nTwo"),
    )  # fmt: skip
    pres, slide = _blank(body)
    x, y, w, h = placement.table_box(pres, slide, 3)
    tx, ty, tw, th = placement.text_box(body)
    assert x >= tx + tw or y >= ty + th
    assert x >= 0 and y >= 0 and x + w <= pres.w and y + h <= pres.h


# ------------------------------------------------------------------ #821 text boxes


def test_text_boxes_default_to_no_fill_and_no_line() -> None:
    box = Shape(id="t", type="text")
    assert (box.fill, box.line) == (Fill.none(), Line.none())
    auto = Shape(id="r", type="shape", geom="ellipse")
    assert (auto.fill, auto.line) == (Fill(), Line())
    assert type(auto.fill) is Fill and type(box.line) is Line
    red = Shape(id="f", type="text", fill=Fill.solid("#FF0000"), line=Line(width=2.0))
    assert red.fill.color == "#FF0000" and red.line.width == 2.0


def test_picture_shows_behind_a_new_text_box(qapp) -> None:
    pres, slide = _blank()
    pic = picture_shape_from_bytes(pres, slide, _png())
    text = Shape(id="t", type="text", x=pic.x, y=pic.y, w=pic.w, h=pic.h,
                 text=TextBody.from_plain_text("Hi"))  # fmt: skip
    slide.shapes += [pic, text]
    img = _render(SlideScene(slide, pres))
    spot = img.pixelColor(int(pic.x + pic.w - 10), int(pic.y + pic.h - 10))
    assert spot == QColor("#FF0000")


# ------------------------------------------------------------------ #822 dragging


def _five_shapes() -> list[Shape]:
    return [
        _table(x=100.0, y=60.0),
        Shape(id="pic", type="image", x=500.0, y=60.0, w=120.0, h=90.0, line=Line.none()),
        Shape(id="txt", type="text", x=100.0, y=300.0, w=150.0, h=60.0,
              text=TextBody.from_plain_text("Text")),
        Shape(id="rect", x=400.0, y=300.0, w=100.0, h=80.0),
        Shape(id="ph", type="text", x=600.0, y=300.0, w=200.0, h=80.0,
              placeholder=PlaceholderInfo("body", 1), text=TextBody.from_plain_text("Body")),
    ]  # fmt: skip


@pytest.mark.parametrize("sid", ["tbl", "pic", "txt", "rect", "ph"])
def test_alt_drag_moves_by_exactly_the_pointer(canvas, sid) -> None:
    view, scene = canvas(*_five_shapes())
    item = scene.get_shape_item(sid)
    x, y = item.model.x, item.model.y
    _drag(view, QPointF(x + 30, y + 20), 5, 5, ALT)
    assert (item.model.x - x, item.model.y - y) == pytest.approx((5.0, 5.0))
    assert not scene.guide_controller.active_guidelines


def test_small_nudge_leaves_an_edge_it_was_aligned_to(canvas) -> None:
    view, scene = canvas(
        Shape(id="a", x=100.0, y=100.0, w=100.0, h=80.0),
        Shape(id="b", x=100.0, y=300.0, w=100.0, h=80.0),
    )
    item = scene.get_shape_item("b")
    _drag(view, QPointF(150, 340), 5, 0)
    assert item.model.x == pytest.approx(105.0)
    _drag(view, QPointF(155, 340), -4, 0)
    assert item.model.x == pytest.approx(100.0), "a drag towards the edge still snaps to it"


def test_guide_start_point_only_frees_the_edge_it_was_on() -> None:
    guides = SmartGuideController()
    other = [QRectF(100, 300, 50, 50)]
    moved = QRectF(104, 100, 70, 40)
    assert guides.calculate_snap(moved, other, 960, 540)[0] == -4.0
    dx, _dy, _lines = guides.calculate_snap(moved, other, 960, 540, start=QPointF(100, 100))
    assert dx != -4.0
    assert guides.calculate_snap(moved, other, 960, 540, start=QPointF(60, 100))[0] == -4.0


# ------------------------------------------------------------------ #823 handles


def _back_picture() -> tuple[Shape, Shape]:
    pic = Shape(id="pic", type="image", x=300.0, y=150.0, w=200.0, h=100.0, line=Line.none())
    text = Shape(id="txt", type="text", x=250.0, y=100.0, w=500.0, h=300.0,
                 text=TextBody.from_plain_text("Over"))  # fmt: skip
    return pic, text


def test_resize_handle_of_a_picture_behind_text(canvas) -> None:
    view, scene = canvas(*_back_picture())
    item = scene.get_shape_item("pic")
    item.setSelected(True)
    hit = scene.itemAt(QPointF(500, 250), view.transform())
    assert isinstance(hit, TransformHandleItem) and hit.handle_type == HandleType.SE
    _drag(view, QPointF(500, 250), 100, 50)
    assert (item.model.w, item.model.h) == pytest.approx((300.0, 150.0), abs=1.0)
    assert item.zValue() == 0.0 and [s.id for s in scene.slide.shapes] == ["pic", "txt"]


def test_handle_layer_follows_the_shape_and_goes_with_the_selection(canvas) -> None:
    _view, scene = canvas(*_back_picture())
    item = scene.get_shape_item("pic")
    item.setSelected(True)
    item.setPos(330.0, 170.0)
    item.setRotation(90.0)
    for hd in item._handles:
        want = item.mapToScene(hd.pos())
        assert (hd.scenePos().x(), hd.scenePos().y()) == pytest.approx((want.x(), want.y()))
    count = len(scene.items())
    item.setSelected(False)
    assert len(scene.items()) == count - 1
    assert all(hd.parentItem() is item for hd in item._handles)
    item.setSelected(True)
    scene.removeItem(item)
    assert not [
        it for it in scene.items() if isinstance(it, TransformHandleItem) and it.isVisible()
    ]
    scene.load_slide(scene.slide)
    assert {type(it) for it in scene.items() if it.parentItem() is None} == {ShapeGraphicsItem}


# ------------------------------------------------------------------ #825 pictures, prompts


def test_picture_is_centred_on_an_empty_slide(qapp) -> None:
    pres, slide = _blank()
    pic = picture_shape_from_bytes(pres, slide, _png())
    assert (pic.x + pic.w / 2, pic.y + pic.h / 2) == pytest.approx((480.0, 270.0))


def test_picture_goes_beside_text(qapp) -> None:
    lines = "\n".join(f"Body line {i}" for i in range(8))
    title = Shape(
        id="t",
        type="text",
        x=48,
        y=22,
        w=864,
        h=90,
        placeholder=PlaceholderInfo("title"),
        text=TextBody.from_plain_text("Title"),
    )
    body = Shape(
        id="b",
        type="text",
        x=48,
        y=126,
        w=864,
        h=356,
        placeholder=PlaceholderInfo("body", 1),
        text=TextBody.from_plain_text(lines),
    )
    for run in (r for p in body.text.paragraphs for r in p.runs):
        run.size = 28.0
    pres, slide = _blank(title, body)
    pic = picture_shape_from_bytes(pres, slide, _png(700, 400))
    box = placement.shape_box(pic)
    for shape in (title, body):
        assert not placement._overlap(box, placement.text_box(shape))
    assert box[0] >= 0 and box[1] >= 0 and box[0] + box[2] <= 960 and box[1] + box[3] <= 540
    assert pic.w / pic.h == pytest.approx(700 / 400)


def test_picture_on_a_full_slide_falls_back_to_the_middle(qapp) -> None:
    full = [
        Shape(id=f"r{i}{j}", x=i * 96.0, y=j * 54.0, w=90.0, h=50.0)
        for i in range(10)
        for j in range(10)
    ]
    pres, slide = _blank(*full)
    pic = picture_shape_from_bytes(pres, slide, _png())
    assert pic.x == pytest.approx((960 - pic.w) / 2)


def test_free_boxes_stay_few_and_clear() -> None:
    taken = [(i * 90.0, (i * 37) % 400, 40.0, 30.0) for i in range(10)]
    free = placement.free_boxes((0.0, 0.0, 960.0, 540.0), taken)
    assert 0 < len(free) < 200
    assert not any(placement._overlap(f, t) for f in free for t in taken)


def test_prompt_hides_only_while_an_object_covers_it(canvas) -> None:
    holder = Shape(
        id="ph",
        type="text",
        x=50.0,
        y=100.0,
        w=800.0,
        h=350.0,
        placeholder=PlaceholderInfo("body", 1),
        text=TextBody.create_empty(),
    )
    box = Shape(id="r", x=60.0, y=90.0, w=120.0, h=60.0)
    _view, scene = canvas(holder, box)
    prompt = scene.get_shape_item("ph")
    assert not prompt._shows_placeholder_prompts()
    scene.get_shape_item("r").setPos(700.0, 380.0)
    assert prompt._shows_placeholder_prompts()


# ------------------------------------------------------------------ #826 table dragging


def test_table_drag_from_a_cell_leaves_no_cell_selected(canvas) -> None:
    view, scene = canvas(_table())
    item = scene.get_shape_item("tbl")
    QTest.mouseClick(view.viewport(), LEFT, NONE, view.mapFromScene(QPointF(250, 170)))
    assert item.table_sel == (0, 0, 0, 0)
    _drag(view, QPointF(250, 170), 40, 33, ALT)
    assert (item.model.x, item.model.y) == pytest.approx((240.0, 183.0))
    assert item.table_sel is None


def test_table_frame_shows_a_move_cursor_and_drags(canvas) -> None:
    view, scene = canvas(_table())
    item = scene.get_shape_item("tbl")
    for point in (QPointF(199, 175), QPointF(202, 175)):
        _move(view.viewport(), view.mapFromScene(point), NONE, Qt.MouseButton.NoButton)
        assert item.cursor().shape() == Qt.CursorShape.SizeAllCursor
    _move(view.viewport(), view.mapFromScene(QPointF(250, 170)), NONE, Qt.MouseButton.NoButton)
    assert item.cursor().shape() != Qt.CursorShape.SizeAllCursor
    _drag(view, QPointF(199, 175), 31, 17, ALT)
    assert (item.model.x, item.model.y) == pytest.approx((231.0, 167.0))
    assert item.isSelected() and item.table_sel is None
