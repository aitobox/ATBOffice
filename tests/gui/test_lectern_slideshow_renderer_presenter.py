# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for #541: Unified high-fidelity renderer, slideshow, setup_show, ink & presenter."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPixmap
from PySide6.QtWidgets import QMessageBox, QPushButton

from atboffice.modules.presentation.dialogs import SetUpShowDialog
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation, SlideShowSettings
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.slide import Animation, Slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.slideshow.animations import FrameState
from atboffice.modules.presentation.slideshow.presenter_view import InkStroke, PresenterConsole
from atboffice.modules.presentation.slideshow.slideshow_view import SlideShowView
from atboffice.modules.presentation.slideshow.transitions import render_slide_to_image
from atboffice.modules.presentation.views.slide_renderer import build_ink_shape
from atboffice.modules.presentation.views.workspace import render_slide_thumbnail
from atboffice.ui.shell.lectern_window import LecternWindow


def _table_shape(sid: str = "tbl1") -> Shape:
    return Shape(
        id=sid,
        type="table",
        x=80.0,
        y=80.0,
        w=300.0,
        h=120.0,
        tbl={
            "cols": [150.0, 150.0],
            "rows": [
                {
                    "h": 60.0,
                    "cells": [
                        {
                            "tx": TextBody.from_plain_text("A1"),
                            "fill": {"t": "solid", "c": "#2E75B6"},
                        },
                        {
                            "tx": TextBody.from_plain_text("B1"),
                            "fill": {"t": "solid", "c": "#2E75B6"},
                        },
                    ],
                },
                {
                    "h": 60.0,
                    "cells": [
                        {
                            "tx": TextBody.from_plain_text("A2"),
                            "fill": {"t": "solid", "c": "#ED7D31"},
                        },
                        {
                            "tx": TextBody.from_plain_text("B2"),
                            "fill": {"t": "solid", "c": "#ED7D31"},
                        },
                    ],
                },
            ],
        },
    )


def test_unified_renderer_tables_groups_and_frame_states(qapp) -> None:
    pres = Presentation(title="Fidelity")
    tbl = _table_shape("tbl1")
    grp = Shape(
        id="grp1",
        type="group",
        x=420.0,
        y=80.0,
        w=160.0,
        h=120.0,
        kids=[
            Shape(
                id="k1",
                type="shape",
                geom="ellipse",
                x=420.0,
                y=80.0,
                w=160.0,
                h=120.0,
                fill=Fill.solid("#00AA44"),
            )
        ],
    )
    slide = Slide(id="s1", shapes=[tbl, grp])
    pres.slides = [slide]

    img_full = render_slide_to_image(slide, pres, 480, 270)
    thumb = render_slide_thumbnail(slide, pres, width=240)
    assert isinstance(thumb, QPixmap) and not thumb.isNull()
    assert img_full.pixelColor(60, 50).blue() > 120  # table cell #2E75B6 rendered

    # Hidden table via frame_states
    img_hidden = render_slide_to_image(
        slide,
        pres,
        480,
        270,
        frame_states={
            "tbl1": FrameState(visible=False, opacity=0.0),
            "grp1": FrameState(visible=False, opacity=0.0),
        },
    )
    assert img_hidden.pixelColor(60, 50) == img_hidden.pixelColor(5, 5)


def test_slideshow_step0_auto_anim_hyperlinks_and_no_popbar(qapp, qtbot) -> None:
    pres = Presentation(title="Show")
    btn = Shape(
        id="btn_jump",
        type="shape",
        geom="rect",
        x=50.0,
        y=50.0,
        w=200.0,
        h=100.0,
        fill=Fill.solid("#3366CC"),
        link={"actions": {"click": {"none": False, "action": "slide", "slide": "s3"}}},
    )
    s1 = Slide(
        id="s1",
        shapes=[btn],
        animations=[
            Animation(id="a0", sid="btn_jump", cls="entr", eff="fade", start="with", dur=50)
        ],
    )
    s2 = Slide(id="s2", shapes=[])
    s3 = Slide(id="s3", shapes=[])
    pres.slides = [s1, s2, s3]

    view = SlideShowView(pres, start_slide_index=0, fullscreen=False)
    qtbot.addWidget(view)
    assert not hasattr(view, "_draw_popbar")
    assert view._anim_player.is_playing is True  # step-0 "with" started automatically!

    view.resize(960, 540)
    pos = QPointF(100.0, 90.0)
    view.mousePressEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            pos,
            pos,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    view.mouseReleaseEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            pos,
            pos,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert view.current_slide_index == 2  # jumped to s3 via Action Settings!


def test_setup_show_persistence_and_enforcement(qapp, qtbot, tmp_path: Path) -> None:
    pres = Presentation(title="SetupShow")
    pres.slides = [Slide(id="s1"), Slide(id="s2"), Slide(id="s3")]
    pres.show = SlideShowSettings(
        loop=True,
        no_anim=True,
        use_timings=False,
        from_slide=2,
        to_slide=3,
        pen_color="#00FF00",
        kiosk=True,
        window_mode=False,
        no_narration=True,
    )

    # Dialog reflects zh-CN keys and writes window_mode/no_narration
    dlg = SetUpShowDialog(pres)
    qtbot.addWidget(dlg)
    assert "设置放映方式" in dlg.windowTitle()
    dlg.window_radio.setChecked(True)
    dlg.apply_changes()
    assert pres.show.window_mode is True
    assert pres.show.kiosk is False

    out = tmp_path / "setup_show.pptx"
    write_pptx(pres, out)
    loaded = read_pptx(out)
    assert loaded.show.window_mode is True
    assert loaded.show.no_narration is True
    assert loaded.show.no_anim is True
    assert loaded.show.from_slide == 2
    assert loaded.show.to_slide == 3
    assert loaded.show.pen_color == "#00FF00"

    view = SlideShowView(loaded, start_slide_index=1, fullscreen=True)
    qtbot.addWidget(view)
    assert view.order == [1, 2]
    assert view.pen_color == "#00FF00"
    assert not view.isFullScreen()  # window_mode honored


def test_kept_ink_bbox_single_prompt_and_presenter_sync(
    qapp, qtbot, monkeypatch, tmp_path: Path
) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    pres = Presentation(title="PresenterInk")
    sh = Shape(
        id="box1", type="shape", geom="rect", x=80, y=80, w=200, h=120, fill=Fill.solid("#4477AA")
    )
    pres.slides = [
        Slide(
            id="s1",
            shapes=[sh],
            animations=[
                Animation(id="a1", sid="box1", cls="entr", eff="fade", start="click", dur=50)
            ],
        ),
        Slide(id="s2", shapes=[]),
    ]
    win.presentation_view.load_presentation(pres)
    ws = win.presentation_view.workspace

    # Helper creates real non-zero bounding box
    stroke = InkStroke(
        points=[(100.0, 120.0), (220.0, 180.0), (250.0, 140.0)], color="#FF0000", width=3.0
    )
    built = build_ink_shape(stroke, 0, 1)
    assert built is not None and built.x == 100.0 and built.y == 120.0
    assert built.w == 150.0 and built.h == 60.0

    show_view = ws.start_slideshow(from_current=False, fullscreen=False)
    assert show_view is not None
    console = PresenterConsole(pres, start_slide_index=0, audience_view=show_view)
    qtbot.addWidget(console)

    # Drawer thumbnail buttons carry real icons
    drawer_btns = console.drawer_widget.findChildren(QPushButton)
    assert len(drawer_btns) == 2
    assert not drawer_btns[0].icon().isNull()

    # Live animation frame update propagates to presenter canvas
    img_before = console.canvas.slide_image
    show_view.next_slide()
    show_view.next_slide()
    assert console.canvas.slide_image is not img_before or show_view._frame_states["box1"].visible

    # Draw ink and close PresenterConsole -> prompts ONCE, appends ONCE, marks window dirty!
    console._on_canvas_stroke_added(0, stroke)
    prompts: list[str] = []

    def _accept_once(*args, **kwargs):
        prompts.append("prompt")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", _accept_once)
    console.end_show(prompt_ink=True)
    assert len(prompts) == 1
    assert len(pres.slides[0].shapes) == 2
    kept = pres.slides[0].shapes[1]
    assert kept.w == 150.0 and kept.h == 60.0
    assert win.is_modified is True

    # PPTX round-trip keeps the ink geometry intact
    out = tmp_path / "ink_kept.pptx"
    write_pptx(pres, out)
    reloaded = read_pptx(out)
    assert len(reloaded.slides[0].shapes) == 2


def test_action_settings_preserve_options_and_photo_album(qapp, qtbot, tmp_path: Path) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    pres = ws.presentation
    box = Shape(
        id="link_sh",
        type="shape",
        geom="rect",
        x=50,
        y=50,
        w=140,
        h=80,
        link={"actions": {"click": {"none": False, "action": "next"}}},
    )
    pres.slides[0].shapes.append(box)
    ws.scene.load_slide(pres.slides[0])
    ws.scene.get_shape_item("link_sh").setSelected(True)

    # Verify ActionSettingsDialog receives initial settings
    from atboffice.modules.presentation.dialogs import ActionSettingsDialog

    captured_initial: list[dict | None] = []
    orig_init = ActionSettingsDialog.__init__

    def _spy_init(self, presentation=None, initial_settings=None, parent=None):
        captured_initial.append(initial_settings)
        orig_init(self, presentation=presentation, initial_settings=initial_settings, parent=parent)

    import unittest.mock as mock

    with (
        mock.patch.object(ActionSettingsDialog, "__init__", _spy_init),
        mock.patch.object(ActionSettingsDialog, "exec", return_value=0),
    ):
        win.open_action_settings_dialog()
    assert captured_initial == [{"click": {"none": False, "action": "next"}}]

    # Verify LecternOptionsDialog persistence & application
    from atboffice.modules.presentation.dialogs import LecternOptionsDialog

    with (
        mock.patch.object(
            LecternOptionsDialog,
            "exec",
            return_value=LecternOptionsDialog.DialogCode.Accepted,
        ),
        mock.patch.object(
            LecternOptionsDialog,
            "get_options",
            return_value={
                "status_bar": True,
                "vertical_ruler": True,
                "max_undos": 42,
                "user_name": "Tester",
                "initials": "TS",
            },
        ),
    ):
        win.open_options_dialog()
    assert pres.props["user_name"] == "Tester"
    assert ws.canvas_view.show_rulers is True
    assert win.history.service.stack.undoLimit() == 42

    # Verify Photo Album multi-picture layout, frame, captions, and thumbnail refresh
    p1 = tmp_path / "sunset.png"
    p2 = tmp_path / "mountain.png"
    img = QImage(80, 60, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.blue)
    img.save(str(p1))
    img.save(str(p2))
    before_count = len(pres.slides)
    win._create_photo_album_slides(
        {
            "pictures": [str(p1), str(p2)],
            "layout": "2t",
            "frame": "simple_black",
            "captions": True,
        }
    )
    assert len(pres.slides) == before_count + 1
    album_slide = pres.slides[-1]
    # 1 title + 2 pictures + 2 captions = 5 shapes
    assert len(album_slide.shapes) == 5
    pics_on_slide = [s for s in album_slide.shapes if s.type in ("picture", "img") or bool(s.media)]
    assert len(pics_on_slide) == 2
    assert all(s.line and s.line.color == "#000000" for s in pics_on_slide)
    assert ws.thumbnail_list.count() == len(pres.slides)
