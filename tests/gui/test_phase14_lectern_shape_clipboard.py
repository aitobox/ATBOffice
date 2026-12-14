# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#621: shape clipboard through the system clipboard, paste offsets, image and text paste."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QByteArray, QMimeData
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtWidgets import QApplication

from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.views.shape_clipboard import SHAPES_MIME
from atboffice.ui.shell.lectern_window import LecternWindow


def _png_bytes() -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice

    img = QImage(8, 6, QImage.Format.Format_ARGB32)
    img.fill(QColor("#336699"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data().data())


def _make_window() -> LecternWindow:
    window = LecternWindow()
    window.resize(1200, 800)
    window.show()
    ws = window.presentation_view.workspace
    pres = window.presentation_view.presentation
    first = ws.current_slide
    first.shapes[:] = []
    if len(pres.slides) < 2:
        pres.slides.append(Slide(id="second", layout="blank"))
    ws.set_current_slide_index(0)
    window.history.reset()
    window.set_modified(False)
    return window


@pytest.fixture
def win(qapp):
    window = _make_window()
    yield window
    window.set_modified(False)
    window.close()


@pytest.fixture
def other(qapp):
    window = _make_window()
    yield window
    window.set_modified(False)
    window.close()


def _settle(window: LecternWindow) -> None:
    QApplication.processEvents()
    QApplication.processEvents()
    window.history.flush()


def _ws(window):
    return window.presentation_view.workspace


def _canvas(window):
    return _ws(window).canvas_view


def _add(window, shape: Shape) -> None:
    ws = _ws(window)
    ws.current_slide.shapes.append(shape)
    ws.scene.load_slide(ws.current_slide)


def _select(window, *ids: str) -> None:
    scene = _ws(window).scene
    scene.clearSelection()
    for sid in ids:
        scene.get_shape_item(sid).setSelected(True)


def _pasted(window, before: set[str]) -> list[Shape]:
    return [s for s in _ws(window).current_slide.shapes if s.id not in before]


def test_copied_shapes_reach_another_window(win, other):
    _add(win, Shape(id="r", type="shape", geom="ellipse", x=100, y=120, w=90, h=40))
    _select(win, "r")
    _canvas(win).copy()

    assert QGuiApplication.clipboard().mimeData().hasFormat(SHAPES_MIME)

    _canvas(other).paste()
    _settle(other)
    pasted = _ws(other).current_slide.shapes
    assert len(pasted) == 1
    sh = pasted[0]
    assert sh.geom == "ellipse"
    assert sh.id != "r"
    # Another deck's slide: the copy lands where the original sits.
    assert (sh.x, sh.y, sh.w, sh.h) == (100, 120, 90, 40)
    assert other.is_modified is True


def test_picture_bytes_travel_with_the_copied_shape(win, other):
    data = _png_bytes()
    pres = win.presentation_view.presentation
    pres.props.setdefault("_media_map", {})["ppt/media/image1.png"] = data
    # The target deck already uses that part name for a different picture.
    other_pres = other.presentation_view.presentation
    other_pres.props.setdefault("_media_map", {})["ppt/media/image1.png"] = b"other"
    _add(win, Shape(id="p", type="image", x=10, y=10, w=60, h=45, media="ppt/media/image1.png"))
    _select(win, "p")
    _canvas(win).copy()

    _canvas(other).paste()
    sh = _ws(other).current_slide.shapes[0]
    media = other_pres.props["_media_map"]
    assert sh.media != "ppt/media/image1.png"
    assert media[sh.media] == data
    assert media["ppt/media/image1.png"] == b"other"


def test_picture_fill_bytes_travel_with_the_copied_shape(win, other):
    data = _png_bytes()
    fill = Fill.image_fill("fill.png", image_bytes=data)
    _add(win, Shape(id="f", type="shape", x=10, y=10, w=60, h=45, fill=fill))
    _select(win, "f")
    _canvas(win).copy()
    _canvas(other).paste()
    sh = _ws(other).current_slide.shapes[0]
    assert sh.fill.type == "img"
    assert sh.fill.image_bytes == data


def test_paste_offsets_only_on_the_same_slide(win):
    _add(win, Shape(id="r", type="shape", x=100, y=100, w=50, h=50))
    _select(win, "r")
    canvas = _canvas(win)
    canvas.copy()

    before = {s.id for s in _ws(win).current_slide.shapes}
    canvas.paste()
    first = _pasted(win, before)[0]
    assert (first.x, first.y) == (112, 112)

    before = {s.id for s in _ws(win).current_slide.shapes}
    canvas.paste()
    second = _pasted(win, before)[0]
    assert (second.x, second.y) == (124, 124)

    _ws(win).set_current_slide_index(1)
    canvas.paste()
    on_second = _ws(win).current_slide.shapes
    assert [(s.x, s.y) for s in on_second] == [(100, 100)]


def test_cut_shapes_paste_back_in_place(win):
    _add(win, Shape(id="r", type="shape", x=100, y=100, w=50, h=50))
    _select(win, "r")
    _canvas(win).cut()
    assert _ws(win).current_slide.shapes == []
    _canvas(win).paste()
    (sh,) = _ws(win).current_slide.shapes
    assert (sh.x, sh.y) == (100, 100)


def test_shape_paste_is_undoable(win):
    _add(win, Shape(id="r", type="shape", x=100, y=100, w=50, h=50))
    win.history.reset()
    _select(win, "r")
    _canvas(win).copy()
    _canvas(win).paste()
    _settle(win)
    assert len(_ws(win).current_slide.shapes) == 2
    win.undo()
    _settle(win)
    assert [s.id for s in _ws(win).current_slide.shapes] == ["r"]


def test_clipboard_image_pastes_as_picture(win):
    img = QImage(40, 30, QImage.Format.Format_ARGB32)
    img.fill(QColor("#cc3300"))
    QGuiApplication.clipboard().setImage(img)

    _canvas(win).paste()
    shapes = _ws(win).current_slide.shapes
    assert len(shapes) == 1
    pic = shapes[0]
    assert pic.type == "image"
    data = win.presentation_view.presentation.props["_media_map"][pic.media]
    decoded = QImage.fromData(data)
    assert (decoded.width(), decoded.height()) == (40, 30)
    # Natural size: 96 dpi pixels shown at 72 dpi points.
    assert (pic.w, pic.h) == (30, 22.5)


def test_pasted_text_box_sizes_to_its_content(win):
    QGuiApplication.clipboard().setText("Hi")
    _canvas(win).paste()
    short = _ws(win).current_slide.shapes[-1]
    assert short.type == "text"
    assert short.text.to_plain_text() == "Hi"
    assert short.w < 120

    QGuiApplication.clipboard().setText("one\ntwo\nthree\nfour")
    _canvas(win).paste()
    tall = _ws(win).current_slide.shapes[-1]
    assert tall.text.to_plain_text() == "one\ntwo\nthree\nfour"
    assert tall.h > 90
    assert tall.text.autofit == "shape"

    long_line = "word " * 200
    QGuiApplication.clipboard().setText(long_line.strip())
    _canvas(win).paste()
    wide = _ws(win).current_slide.shapes[-1]
    slide_w = win.presentation_view.presentation.w
    assert wide.w <= slide_w * 0.8 + 0.5
    assert wide.x >= 0 and wide.x + wide.w <= slide_w


def test_malformed_shape_data_falls_back_to_text(win):
    mime = QMimeData()
    mime.setData(SHAPES_MIME, QByteArray(b"{not json"))
    mime.setText("plain")
    QGuiApplication.clipboard().setMimeData(mime)
    _canvas(win).paste()
    (sh,) = _ws(win).current_slide.shapes
    assert sh.type == "text"
    assert sh.text.to_plain_text() == "plain"


def test_rejected_shape_data_adds_no_media_to_the_deck(qapp):
    """Media from a payload whose shapes cannot be read must not land in the deck."""
    import base64
    import json
    import types

    from atboffice.modules.presentation.views.shape_clipboard import shapes_from_mime

    payload = {
        "version": 1,
        "nonce": "n",
        "source_slide": "",
        "cut": False,
        "shapes": [{"x": "not a number"}],
        "media": {"media/image1.png": base64.b64encode(b"png").decode("ascii")},
    }
    mime = QMimeData()
    mime.setData(SHAPES_MIME, QByteArray(json.dumps(payload).encode("utf-8")))
    deck = types.SimpleNamespace(props={})

    assert shapes_from_mime(mime, deck) is None
    assert deck.props.get("_media_map", {}) == {}
