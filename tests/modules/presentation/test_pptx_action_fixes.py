# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Lectern commands, dialogs, and PPTX round-trip fixes."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QDialog, QInputDialog

from atboffice.modules.presentation.dialogs.slide_page_setup import SlidePageSetupDialog
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.smartart.io import data_xml
from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.ui.shell.lectern_window import LecternWindow


def test_smartart_data_xml_accepts_smartart_item_and_dict() -> None:
    sa = {
        "layout": "process",
        "style": "moderate",
        "colors": "ocean",
        "items": [
            SmartArtItem(
                id="n1",
                text="Stage 1",
                kids=[SmartArtItem(id="n1_1", text="Detail")],
            ),
            {"id": "n2", "text": "Stage 2", "kids": []},
        ],
    }
    xml = data_xml(sa, key="diag_test")
    assert "Stage 1" in xml
    assert "Detail" in xml
    assert "Stage 2" in xml


def test_hidden_slide_flag_round_trip() -> None:
    pres = Presentation.create_new()
    s2 = pres.add_slide()
    s2.hidden = True

    pres2 = read_pptx(write_pptx(pres))
    assert len(pres2.slides) == 2
    assert pres2.slides[0].hidden is False
    assert pres2.slides[1].hidden is True


def test_lectern_set_language_handles_raw_and_translated(
    qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from atboffice.core.i18n import get_i18n_manager
    from atboffice.modules.presentation.models.shape import Shape
    from atboffice.modules.presentation.models.text import TextBody

    win = LecternWindow()
    mgr = get_i18n_manager()
    ws = win.presentation_view.workspace
    ws.current_slide.shapes[:] = [
        Shape(id="t", type="text", x=10, y=10, w=200, h=50, text=TextBody.from_text("Hi"))
    ]
    ws.scene.load_slide(ws.current_slide)

    def _langs() -> set[str | None]:
        ws.scene.get_shape_item("t").setSelected(True)
        win.lectern_commands.set_language()
        body = ws.current_slide.shapes[0].text
        return {r.lang for p in body.paragraphs for r in p.runs}

    try:
        for label, expected in (
            ("中文(中国)", "zh-CN"),
            ("English (United States)", "en-US"),
            ("日本語", "ja-JP"),
        ):
            monkeypatch.setattr(
                QInputDialog,
                "getItem",
                staticmethod(lambda *a, _lbl=label, **kw: (_lbl, True)),
            )
            assert _langs() == {expected}

        mgr.set_locale("en")
        monkeypatch.setattr(
            QInputDialog,
            "getItem",
            staticmethod(lambda *a, **kw: ("English (United States)", True)),
        )
        assert _langs() == {"en-US"}
    finally:
        if mgr.current_locale != "zh-CN":
            mgr.set_locale("zh-CN")
        win.set_modified(False)
        win.close()


def test_lectern_insert_comment_undo_and_roundtrip(qapp, monkeypatch: pytest.MonkeyPatch) -> None:
    win = LecternWindow()
    try:
        qapp.processEvents()
        monkeypatch.setattr(
            QInputDialog,
            "getMultiLineText",
            staticmethod(lambda *a, **kw: ("Review feedback", True)),
        )
        assert win.action_registry.trigger_action("insertComment")
        assert len(win.presentation.slides[0].comments) == 1
        assert win.presentation.slides[0].comments[0].text == "Review feedback"

        win.history.flush()
        win.undo_service().undo()
        assert len(win.presentation.slides[0].comments) == 0
        win.undo_service().redo()
        assert len(win.presentation.slides[0].comments) == 1

        pres2 = read_pptx(write_pptx(win.presentation))
        assert len(pres2.slides[0].comments) == 1
        assert pres2.slides[0].comments[0].text == "Review feedback"
    finally:
        win.set_modified(False)
        win.close()


def test_lectern_page_setup_undo_and_roundtrip(qapp, monkeypatch: pytest.MonkeyPatch) -> None:
    win = LecternWindow()
    try:
        qapp.processEvents()

        def _fake_exec(dlg: SlidePageSetupDialog) -> int:
            dlg.combo_preset.setCurrentIndex(1)  # 4:3 Standard (720 x 540)
            return int(QDialog.DialogCode.Accepted)

        monkeypatch.setattr(SlidePageSetupDialog, "exec", _fake_exec)
        assert win.action_registry.trigger_action("pageSetup")
        assert abs(win.presentation.w - 720.0) < 1.0
        assert abs(win.presentation.h - 540.0) < 1.0

        win.history.flush()
        win.undo_service().undo()
        assert abs(win.presentation.w - 960.0) < 1.0
        win.undo_service().redo()
        assert abs(win.presentation.w - 720.0) < 1.0

        pres2 = read_pptx(write_pptx(win.presentation))
        assert abs(pres2.w - 720.0) < 1.0
        assert abs(pres2.h - 540.0) < 1.0
    finally:
        win.set_modified(False)
        win.close()


def test_lectern_new_slide_undo_redo_and_wordart_toolbar_state(qapp) -> None:
    win = LecternWindow()
    try:
        qapp.processEvents()
        init_count = len(win.presentation.slides)
        assert win.action_registry.trigger_action("newSlide")
        assert len(win.presentation.slides) == init_count + 1
        win.history.flush()
        win.undo_service().undo()
        assert len(win.presentation.slides) == init_count
        win.undo_service().redo()
        assert len(win.presentation.slides) == init_count + 1

        # Generic shape enables formatObject; WordArt enables wa_align_center too.
        ws = win.presentation_view.workspace
        from atboffice.modules.presentation.models.shape import Shape

        rect = Shape(id="rect_test", type="shape", geom="rect", x=10, y=10, w=80, h=40)
        ws.current_slide.shapes.append(rect)
        wa = Shape(
            id="wa_test",
            type="pic",
            name="WordArt 1",
            x=100,
            y=10,
            w=120,
            h=40,
            media="image_wa.png",
            wordart={"text": "Hi", "style": {"warp": "textArchUp"}},
        )
        ws.current_slide.shapes.append(wa)
        ws.scene.load_slide(ws.current_slide)

        ws.scene.clearSelection()
        ws.scene.get_shape_item("rect_test").setSelected(True)
        win._sync_toolbar_states()
        assert win.action_registry.get_action("formatObject").isEnabled() is True

        ws.scene.clearSelection()
        ws.scene.get_shape_item("wa_test").setSelected(True)
        win._sync_toolbar_states()
        assert win.action_registry.get_action("wa_align_center").isEnabled() is True
    finally:
        win.set_modified(False)
        win.close()
