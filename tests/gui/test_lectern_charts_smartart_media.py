# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Lectern Chart refresh, Datasheet, SmartArt, Polygons & Media (#537)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QDialog

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.dialogs.datasheet_dialog import DatasheetDialog
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.io.xml_utils import geometry_to_xml
from atboffice.modules.presentation.models.media_item import MediaItem, PlaybackSettings
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.slideshow.slideshow_view import SlideShowView
from atboffice.modules.presentation.views.chart_item import ChartGraphicsItem
from atboffice.modules.presentation.views.geometry_helper import create_shape_path
from atboffice.modules.presentation.views.media_playback import MediaPlayback
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.ui.shell.lectern_window import LecternWindow


def test_datasheet_editable_categories_and_selected_delete(qtbot) -> None:
    c = ChartData.create_sample("col")
    dlg = DatasheetDialog(c)
    qtbot.addWidget(dlg)

    # Row 0 holds editable categories; editing updates chart.cats
    dlg.table.item(0, 1).setText("Q1-Rev")
    assert dlg.chart.cats[0] == "Q1-Rev"

    # Deleting selected middle column removes Q1-Rev rather than last column
    dlg.chart.cats = ["Alpha", "Beta", "Gamma"]
    for s in dlg.chart.series:
        s.vals = [1.0, 2.0, 3.0]
    dlg._populate_table()
    dlg.table.setCurrentCell(1, 2)  # Col 2 == "Beta"
    dlg._delete_column()
    assert dlg.chart.cats == ["Alpha", "Gamma"]
    assert dlg.chart.series[0].vals == [1.0, 3.0]

    # Deleting selected first series row removes first series
    if len(dlg.chart.series) >= 2:
        second_name = dlg.chart.series[1].name
        dlg.table.setCurrentCell(1, 0)
        dlg._delete_row()
        assert dlg.chart.series[0].name == second_name


def test_chart_live_refresh_and_undo_signal(qtbot, monkeypatch) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    win.insert_chart(edit_data=False)
    ch_shape = ws.current_slide.shapes[-1]
    item = ws.scene.get_shape_item(ch_shape.id)
    assert isinstance(item, ChartGraphicsItem)

    edited_events: list[str] = []
    ws.content_edited.connect(edited_events.append)

    updated = ChartData.create_sample("pie")
    updated.title = "Refreshed Pie"

    from atboffice.modules.presentation.dialogs import datasheet_dialog

    class _FakeDatasheet:
        def __init__(self, *args, **kwargs):
            pass

        def exec(self):
            return QDialog.DialogCode.Accepted

        def get_chart_data(self):
            return updated

    monkeypatch.setattr(datasheet_dialog, "DatasheetDialog", _FakeDatasheet)
    assert win.edit_chart_data(ch_shape) is True
    assert item.chart_data.kind == "pie"
    assert item.chart_data.title == "Refreshed Pie"
    assert "chart" in edited_events

    # Direct double-click DatasheetDialog on ChartGraphicsItem emits contentEdited
    scene_edits = 0

    def _on_sc():
        nonlocal scene_edits
        scene_edits += 1

    ws.scene.contentEdited.connect(_on_sc)
    monkeypatch.setattr(
        "atboffice.modules.presentation.views.chart_item.DatasheetDialog",
        _FakeDatasheet,
    )
    item.open_datasheet_dialog()
    assert scene_edits == 1


def test_smartart_active_node_dict_serialization_and_polygons(qtbot, tmp_path: Path) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace

    diag = Shape(
        id="sa1",
        type="group",
        x=40.0,
        y=40.0,
        w=400.0,
        h=240.0,
        sa={
            "layout": "orgChart",
            "items": [
                {"id": "n1", "text": "Root", "level": 0},
                {"id": "n2", "text": "ChildA", "level": 1, "parent_id": "n1"},
                {"id": "n3", "text": "ChildB", "level": 1, "parent_id": "n1"},
            ],
        },
    )
    ws.current_slide.shapes.append(diag)
    ws.scene.load_slide(ws.current_slide)
    ws.scene.get_shape_item("sa1").setSelected(True)
    if hasattr(win, "smartart_pane") and win.smartart_pane is not None:
        win.smartart_pane.set_diagram(diag)
        win.smartart_pane.active_item_id = "n2"

    win._on_diagram_add_shape("after")
    assert all(isinstance(it, dict) for it in diag.sa["items"])
    ids = [it["id"] for it in diag.sa["items"]]
    assert ids.index("n2") == 1
    assert len(ids) == 4 and ids[2] != "n3"  # inserted right after n2, not n3!

    # Polygon rendering and custGeom round-trip
    poly_sh = Shape(
        id="poly1",
        type="shape",
        geom="poly",
        x=100.0,
        y=100.0,
        w=80.0,
        h=60.0,
        poly=[[100.0, 100.0], [180.0, 120.0], [120.0, 160.0], [100.0, 100.0]],
        line=Line(color="#112233", width=2.0),
        fill=Fill.solid("#AABBCC"),
    )
    path = create_shape_path(
        "poly",
        poly_sh.w,
        poly_sh.h,
        poly=[[pt[0] - poly_sh.x, pt[1] - poly_sh.y] for pt in poly_sh.poly],
    )
    assert not path.isEmpty() and path.boundingRect().width() >= 79.0
    g_xml = geometry_to_xml(poly_sh)
    assert "<a:custGeom>" in g_xml and 'prst="poly"' not in g_xml

    slide = Slide(id="s1", shapes=[poly_sh])
    pres = Presentation(slides=[slide])
    out_path = tmp_path / "poly_roundtrip_537.pptx"
    write_pptx(pres, out_path)
    loaded = read_pptx(out_path)
    l_poly = loaded.slides[0].shapes[0]
    assert l_poly.geom == "custom" and l_poly.custom_path is not None


def test_audio_video_insertion_media_map_fallback_and_slideshow(qtbot, tmp_path: Path) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    pres = win.presentation_view.presentation

    assert win.action_registry.has_action("insertAudio")
    assert win.action_registry.has_action("insertVideo")

    aud_file = tmp_path / "clip.mp3"
    aud_file.write_bytes(b"ID3fake-mp3-data")
    aud_item = win.insert_audio_from_file(aud_file)
    assert aud_item is not None
    sh = aud_item.model
    assert sh.media in pres.props.get("_media_map", {})
    assert sh.media_item is not None and sh.media_item.is_audio

    # MediaPlayback falls back to _media_map when media_bytes is cleared
    mi = MediaItem(
        media_type="video",
        media_path=sh.media,
        media_bytes=None,
        playback=PlaybackSettings(auto_play=True, loop=True, volume=0.5),
    )
    mp = MediaPlayback(mi, lambda: None, presentation=pres)
    src = mp._source()
    assert src is not None and src.isLocalFile()
    mp.release()

    # SlideShowView safely initializes auto-play media and releases on end_show
    med_sh = Shape(
        id="m1",
        type="image",
        x=50.0,
        y=50.0,
        w=120.0,
        h=90.0,
        media=sh.media,
        media_item=mi,
    )
    ws.current_slide.shapes.append(med_sh)
    sc = SlideScene(slide=ws.current_slide, presentation=pres)
    assert sc.get_shape_item("m1") is not None

    show = SlideShowView(pres, fullscreen=False)
    qtbot.addWidget(show)
    show.end_show(prompt_ink=False)
    assert show._media_players == {}
