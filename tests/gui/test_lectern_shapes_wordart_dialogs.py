# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Lectern shapes, groups, WordArt, picture tools and dialogs (#535)."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtWidgets import QDialog, QGraphicsSceneMouseEvent

from atboffice.modules.common.wordart_gallery import WordArtStyle, render_wordart_png
from atboffice.modules.presentation.dialogs.format_shape import FormatShapeDialog
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.tools.pictures import picture_shape_from_bytes
from atboffice.modules.presentation.views.geometry_helper import create_shape_path
from atboffice.modules.presentation.views.shape_item import HandleType
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView, SlideScene
from atboffice.ui.shell.lectern_ribbon import _lectern_selected_kind
from atboffice.ui.shell.lectern_window import LecternWindow


def _png_bytes(w: int = 40, h: int = 20) -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice

    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.red)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def test_geometry_helper_additional_presets() -> None:
    presets = (
        "leftArrow",
        "upArrow",
        "downArrow",
        "leftRightArrow",
        "flowChartProcess",
        "flowChartDecision",
        "flowChartTerminator",
        "flowChartData",
        "wedgeRectCallout",
        "wedgeRoundRectCallout",
        "cloudCallout",
    )
    for geom in presets:
        path = create_shape_path(geom, 120.0, 80.0)
        assert not path.isEmpty(), f"Empty path for {geom}"
        br = path.boundingRect()
        assert br.width() > 20.0 and br.height() > 20.0


def test_group_move_resize_and_ungroup_transform(qapp) -> None:
    kid1 = Shape(id="k1", type="shape", geom="rect", x=100.0, y=100.0, w=40.0, h=20.0)
    kid2 = Shape(
        id="k2",
        type="shape",
        geom="rect",
        x=160.0,
        y=100.0,
        w=40.0,
        h=20.0,
        sa={"layout": "hierarchy", "items": []},
    )
    grp = Shape(id="g1", type="group", x=100.0, y=100.0, w=100.0, h=20.0, kids=[kid1, kid2])
    slide = Slide(id="s1", shapes=[grp])
    scene = SlideScene(slide=slide)
    g_item = scene.get_shape_item("g1")
    assert g_item is not None

    # Move group -> children follow immediately
    g_item.setPos(150.0, 140.0)
    assert grp.x == 150.0 and grp.y == 140.0
    assert kid1.x == 150.0 and kid1.y == 140.0
    assert kid2.x == 210.0 and kid2.y == 140.0

    # Resize group 2x -> children scale proportionally
    g_item.begin_handle_drag(HandleType.SE, QPointF(250.0, 160.0))
    g_item._do_resize(HandleType.SE, QPointF(350.0, 180.0), Qt.KeyboardModifier.NoModifier)
    assert grp.w == 200.0 and grp.h == 40.0
    assert kid1.w == 80.0 and kid1.h == 40.0
    assert kid2.x == 270.0 and kid2.w == 80.0

    # Ungroup applies parent rot and clears kid.sa
    grp.rot = 90.0
    g_item.setSelected(True)
    scene.ungroup_selected()
    assert len(slide.shapes) == 2
    for child in slide.shapes:
        assert child.rot == 90.0
        assert child.sa is None


def test_canvas_connector_preview_and_copy_paste(qapp) -> None:
    b1 = Shape(id="b1", type="shape", geom="rect", x=100.0, y=100.0, w=80.0, h=40.0)
    b2 = Shape(id="b2", type="shape", geom="rect", x=300.0, y=220.0, w=80.0, h=40.0)
    slide = Slide(id="s1", shapes=[b1, b2])
    scene = SlideScene(slide=slide)
    view = SlideCanvasView(scene)

    scene.set_drawing_tool({"kind": "line", "geom": "bentConnector"})
    scene._is_drawing_shape = True
    scene._draw_start_pos = QPointF(180.0, 120.0)
    scene._start_draw_preview(QPointF(180.0, 120.0))
    assert scene._draw_preview_item is not None
    scene._update_draw_preview(QPointF(300.0, 240.0))
    assert not scene._draw_preview_item.path().isEmpty()

    # Release finishes preview & creates routed bentConnector2
    rel = QGraphicsSceneMouseEvent(QGraphicsSceneMouseEvent.Type.GraphicsSceneMouseRelease)
    rel.setButton(Qt.MouseButton.LeftButton)
    rel.setScenePos(QPointF(300.0, 240.0))
    scene.mouseReleaseEvent(rel)
    assert scene._draw_preview_item is None
    conn = slide.shapes[-1]
    assert conn.geom == "bentConnector2"
    assert "route" in conn.adj and len(conn.adj["route"]) >= 3
    assert conn.flip_h is False and conn.flip_v is False

    # Copy group with internal connector -> paste assigns fresh kid IDs + remaps connector
    kid_a = Shape(id="ka", type="shape", geom="rect", x=10.0, y=10.0, w=40.0, h=20.0)
    kid_b = Shape(id="kb", type="shape", geom="rect", x=10.0, y=60.0, w=40.0, h=20.0)
    kid_c = Shape(
        id="kc",
        type="line",
        geom="straightConnector1",
        x=30.0,
        y=30.0,
        w=1.0,
        h=30.0,
        cxn_start={"id": "ka", "idx": 2},
        cxn_end={"id": "kb", "idx": 0},
        adj={"p1": [30.0, 30.0], "p2": [30.0, 60.0]},
    )
    grp = Shape(
        id="grp_cp", type="group", x=10.0, y=10.0, w=40.0, h=70.0, kids=[kid_a, kid_b, kid_c]
    )
    slide.add_shape(grp)
    scene.load_slide(slide)
    scene.get_shape_item("grp_cp").setSelected(True)
    view.copy()
    view.paste()
    pasted = slide.shapes[-1]
    assert pasted.id != "grp_cp"
    assert pasted.kids[0].id != "ka"
    assert pasted.kids[2].cxn_start["id"] == pasted.kids[0].id
    assert pasted.kids[2].cxn_end["id"] == pasted.kids[1].id

    # Newer external clipboard text takes precedence on paste
    QGuiApplication.clipboard().setText("External Copied Text")
    before = len(slide.shapes)
    view.paste()
    assert len(slide.shapes) == before + 1
    assert slide.shapes[-1].type == "text"
    assert slide.shapes[-1].text.plain_text == "External Copied Text"


def test_lectern_toolbar_draw_weight_dash_wordart_and_picture_tools(qtbot, monkeypatch) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    pres = win.presentation_view.presentation
    slide = ws.current_slide

    rect = Shape(
        id="r1",
        type="shape",
        geom="rect",
        x=50.0,
        y=50.0,
        w=120.0,
        h=80.0,
        line=Line(color="#000000", width=1.0, dash="dash"),
    )
    slide.add_shape(rect)
    ws.scene.load_slide(slide)
    ws.scene.get_shape_item("r1").setSelected(True)

    # Distinct drawing line weight & solid dash IDs work cleanly
    win.action_registry.trigger_action("draw_weight_30")
    assert rect.line.width == 3.0
    win.action_registry.trigger_action("draw_dash_solid")
    assert rect.line.dash == "solid"
    assert win.action_registry.has_action("ashape_arrow_left")
    win.action_registry.trigger_action("ashape_connectors")
    assert ws.scene.current_tool["geom"] == "bentConnector2"

    # Picture crop, brightness, contrast, color mode, reset
    pic = picture_shape_from_bytes(pres, slide, _png_bytes(160, 80), ext="png", name="pic")
    pic.w = 50.0
    pic.h = 50.0
    slide.add_shape(pic)
    ws.scene.load_slide(slide)
    ws.scene.clearSelection()
    pic_item = ws.scene.get_shape_item(pic.id)
    pic_item.setSelected(True)

    win.adjust_picture_brightness(0.2)
    win.adjust_picture_contrast(-0.3)
    win.set_picture_color_mode("gray")
    assert pic.brightness == 0.2
    assert pic.contrast == -0.3
    assert pic.color_mode == "gray"

    win.toggle_picture_crop()
    assert pic_item.crop_mode is True
    win.reset_picture()
    assert pic.brightness == 0.0 and pic.contrast == 0.0 and pic.color_mode == "auto"
    assert pic.crop is None and pic.w == 120.0 and pic.h == 60.0

    # WordArt: context detection, toolbar mutations, EditWordArtTextDialog
    spec = {
        "style": asdict(WordArtStyle(id=1, name="Classic")),
        "text": "Hello",
        "font": "Arial Black",
        "size": 36,
        "bold": True,
        "italic": False,
    }
    png = render_wordart_png(spec)
    assert win.insert_wordart(png, spec)
    wa_shape = slide.shapes[-1]
    assert wa_shape.wordart is not None
    ws.scene.clearSelection()
    ws.scene.get_shape_item(wa_shape.id).setSelected(True)
    assert _lectern_selected_kind(win) == "wordart"
    assert win.action_registry.get_action("wordartEdit").isEnabled()

    old_bytes = pres.props["_media_map"][wa_shape.media]
    win.toggle_wordart_vertical()
    win.set_wordart_align("right")
    win.set_wordart_shape("textWave1")
    assert wa_shape.wordart["vertical"] is True
    assert wa_shape.wordart["align"] == "right"
    assert wa_shape.wordart["style"]["warp"] == "textWave1"
    assert pres.props["_media_map"][wa_shape.media] != old_bytes

    from atboffice.modules.presentation.dialogs import wordart_gallery_dialog

    class _FakeEditDlg:
        def __init__(self, *args, **kwargs):
            pass

        def exec(self):
            return QDialog.DialogCode.Accepted

        def get_wordart_data(self):
            return {"text": "Updated", "font": "Arial", "size": 40, "bold": False, "italic": True}

    monkeypatch.setattr(wordart_gallery_dialog, "EditWordArtTextDialog", _FakeEditDlg)
    win.edit_selected_wordart()
    assert wa_shape.wordart["text"] == "Updated"
    assert "Updated" in wa_shape.name


def test_format_shape_dialog_preserves_fill_and_syncs_props(qapp) -> None:
    grad_sh = Shape(
        id="g1",
        type="shape",
        geom="rect",
        x=10.0,
        y=20.0,
        w=100.0,
        h=60.0,
        fill=Fill.gradient(["#FF0000", "#0000FF"], angle=45.0),
        line=Line(color="#112233", width=2.0, cmpd="dbl"),
    )
    dlg = FormatShapeDialog([grad_sh])
    assert dlg.color_lines_tab.line_cmpd_combo.currentData() == "dbl"
    dlg.apply_changes()
    assert grad_sh.fill.type == "grad"
    assert grad_sh.text is None  # no phantom TextBody attached
    assert grad_sh.line.cmpd == "dbl"

    dlg.color_lines_tab.line_weight_spin.setValue(0.0)
    dlg.apply_changes()
    assert grad_sh.line.type == "none"

    pic_sh = Shape(
        id="p1",
        type="image",
        x=10.0,
        y=20.0,
        w=100.0,
        h=80.0,
        brightness=0.25,
        contrast=-0.1,
        color_mode="washout",
        crop={"l": 0.1, "t": 0.0, "r": 0.0, "b": 0.0},
    )
    pdlg = FormatShapeDialog([pic_sh])
    assert pdlg.pic_tab.brightness_spin.value() == 25
    assert pdlg.pic_tab.contrast_spin.value() == -10
    assert pdlg.pic_tab.color_mode_combo.currentData() == "washout"
    pdlg.pic_tab.crop_left_spin.setValue(0.0)
    pdlg.apply_changes()
    assert pic_sh.crop is None


def test_pptx_roundtrip_picture_adjustments_wordart_and_cmpd(tmp_path: Path) -> None:
    slide = Slide(id="s1")
    pres = Presentation(slides=[slide])

    pic = picture_shape_from_bytes(pres, slide, _png_bytes(), ext="png", name="AdjustedPic")
    pic.brightness = 0.25
    pic.contrast = -0.15
    pic.color_mode = "gray"
    pic.line = Line(color="#123456", width=2.0, cmpd="dbl")
    pic.wordart = {
        "style": asdict(WordArtStyle(id=2, name="Wave", warp="textWave1")),
        "text": "RoundTrip",
        "font": "Arial",
        "size": 32,
        "bold": True,
        "italic": False,
        "align": "center",
    }
    slide.add_shape(pic)

    # Picture-filled shape using _media_map key
    img_key = "ppt/media/fill_test.png"
    pres.props.setdefault("_media_map", {})[img_key] = _png_bytes(16, 16)
    fill_sh = Shape(
        id="fsh1",
        type="shape",
        geom="ellipse",
        x=200.0,
        y=100.0,
        w=80.0,
        h=60.0,
        fill=Fill(type="img", image_path=img_key),
        line=Line(color="#000000", width=1.5, cmpd="thickThin"),
    )
    slide.add_shape(fill_sh)

    out_path = tmp_path / "roundtrip_535.pptx"
    write_pptx(pres, out_path)
    loaded = read_pptx(out_path)
    loaded_slide = loaded.slides[0]

    l_pic = next(s for s in loaded_slide.shapes if s.media_item is not None)
    assert abs(l_pic.brightness - 0.25) < 0.02
    assert abs(l_pic.contrast - (-0.15)) < 0.02
    assert l_pic.color_mode == "gray"
    assert l_pic.line.cmpd == "dbl"
    assert l_pic.wordart is not None and l_pic.wordart["text"] == "RoundTrip"
    assert not l_pic.media_item.is_audio and not l_pic.media_item.is_video

    l_fill = next(s for s in loaded_slide.shapes if s.fill.type == "img")
    assert l_fill.fill.image_path in loaded.props.get("_media_map", {})
    assert l_fill.line.cmpd == "thickThin"
