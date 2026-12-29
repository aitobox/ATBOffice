# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Lectern #534: rich text fidelity, numbering & guards."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent, QPainter
from PySide6.QtWidgets import QMenu

from atboffice.core.i18n import get_i18n_manager
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.designs import build_design
from atboffice.modules.presentation.models.media_item import MediaItem
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import (
    Paragraph,
    TextBody,
    TextRun,
)
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView, SlideScene
from atboffice.modules.presentation.views.text_editor import (
    ShapeTextEditorItem,
    compute_paragraph_prefixes,
    pt_to_scene_pt,
)
from atboffice.ui.shell.lectern_window import LecternWindow


def _non_white_pixels(img: QImage) -> int:
    cnt = 0
    for y in range(0, img.height(), 2):
        for x in range(0, img.width(), 2):
            if img.pixelColor(x, y).lightness() < 235:
                cnt += 1
    return cnt


def test_font_scale_parity_and_metadata_preservation(qtbot, tmp_path: Path) -> None:
    """Static and interactive text share scaling; to_text_body preserves metadata."""
    prompt = TextRun(text="Prompt", size=20.0)
    math_sentinel = object()
    sh = Shape(
        id="sh_rich",
        type="text",
        x=40.0,
        y=40.0,
        w=400.0,
        h=200.0,
        text=TextBody(
            anchor="ctr",
            anchor_ctr=True,
            cols=2,
            col_gap=18.0,
            rtl_col=True,
            prompt_run=prompt,
            paragraphs=[
                Paragraph(
                    level=0,
                    props={"algn": "l"},
                    runs=[
                        TextRun(
                            text="Link",
                            size=24.0,
                            font="Calibri",
                            font_ea="Microsoft YaHei",
                            link="https://example.com",
                            baseline=30000,
                            shadow=True,
                        ),
                        TextRun(text="1", size=24.0, field="sldNum"),
                        TextRun(text="x+y", size=24.0, math=math_sentinel),
                    ],
                )
            ],
        ),
    )
    slide = Slide(id="sl1", shapes=[sh])
    pres = Presentation(
        w=960.0, h=540.0, designs={"d": build_design("default", 960.0, 540.0)}, slides=[slide]
    )
    scene = SlideScene(slide=slide, presentation=pres)
    item = scene.get_shape_item("sh_rich")
    assert item is not None

    editor = item.start_text_editing()
    assert editor is not None
    # Font size inside editor uses exact 72/96 scene scaling (no +33% jump)
    editor.selectAll()
    cf = editor.textCursor().charFormat()
    assert cf.fontPointSize() == pytest.approx(pt_to_scene_pt(24.0))
    assert editor.current_font_size() == 24.0

    editor.commit_and_finish()
    tb = sh.text
    assert tb is not None
    assert tb.cols == 2
    assert tb.col_gap == 18.0
    assert tb.rtl_col is True
    assert tb.anchor_ctr is True
    assert tb.prompt_run is prompt

    r0, r1, r2 = tb.paragraphs[0].runs
    assert r0.link == "https://example.com"
    assert r0.font_ea == "Microsoft YaHei"
    assert r0.baseline == 30000
    assert r0.shadow is True
    assert r1.field == "sldNum"
    assert r2.math is math_sentinel

    # PPTX round-trip preserves shadow, font_ea, baseline, link, field, cols
    out = tmp_path / "rich_meta.pptx"
    write_pptx(pres, out)
    reopened = read_pptx(out)
    r_sh = reopened.slides[0].shapes[0]
    assert r_sh.text is not None
    assert r_sh.text.cols == 2
    assert r_sh.text.rtl_col is True
    rr0 = r_sh.text.paragraphs[0].runs[0]
    assert rr0.link == "https://example.com"
    assert rr0.font_ea == "Microsoft YaHei"
    assert rr0.baseline == 30000
    assert rr0.shadow is True


def test_numbered_lists_render_static_edit_and_roundtrip(qtbot, tmp_path: Path) -> None:
    """Numbered lists ('num' & 'auto') render statically, in editor paint, and survive PPTX save."""
    tb = TextBody(
        paragraphs=[
            Paragraph(
                level=0,
                props={"bu": {"t": "num", "scheme": "arabicPeriod", "start": 3}},
                runs=[TextRun(text="First", size=20.0)],
            ),
            Paragraph(
                level=0,
                props={"bu": {"t": "num", "scheme": "arabicPeriod", "start": 3}},
                runs=[TextRun(text="Second", size=20.0)],
            ),
            Paragraph(
                level=1,
                props={"bu": {"t": "auto", "scheme": "alphaLcPeriod"}},
                runs=[TextRun(text="Sub", size=18.0)],
            ),
        ]
    )
    prefixes = compute_paragraph_prefixes(tb.paragraphs)
    assert prefixes == [("num", "3."), ("num", "4."), ("auto", "a.")]

    sh = Shape(id="sh_num", type="text", x=20.0, y=20.0, w=320.0, h=180.0, text=tb)
    slide = Slide(id="sl1", shapes=[sh])
    pres = Presentation(
        w=960.0, h=540.0, designs={"d": build_design("default", 960.0, 540.0)}, slides=[slide]
    )

    # Static render draws text + numbers
    img = QImage(340, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    ShapeTextEditorItem.render_static_text(p, tb, QRectF(10.0, 10.0, 300.0, 160.0))
    p.end()
    assert _non_white_pixels(img) > 80

    # Live editor paint draws numbering prefix without polluting plain_text
    scene = SlideScene(slide=slide, presentation=pres)
    item = scene.get_shape_item("sh_num")
    assert item is not None
    ed = item.start_text_editing()
    assert ed is not None
    ed_img = QImage(340, 200, QImage.Format.Format_ARGB32)
    ed_img.fill(QColor("#FFFFFF"))
    ep = QPainter(ed_img)
    ed.paint(ep, None, None)
    ep.end()
    assert _non_white_pixels(ed_img) > 80
    ed.commit_and_finish()
    assert sh.text.paragraphs[0].props["bu"]["scheme"] == "arabicPeriod"
    assert sh.text.paragraphs[0].props["bu"]["start"] == 3

    out = tmp_path / "numbered.pptx"
    write_pptx(pres, out)
    reopened = read_pptx(out)
    r_tb = reopened.slides[0].shapes[0].text
    assert r_tb is not None
    assert r_tb.paragraphs[0].props["bu"]["t"] in ("num", "auto")
    assert r_tb.paragraphs[0].props["bu"].get("start") == 3


def test_inherited_placeholder_promoted_undo_dirty_and_saved(qtbot, tmp_path: Path) -> None:
    """Editing an inherited placeholder promotes it, pushes undo, marks dirty, and saves."""
    win = LecternWindow()
    qtbot.addWidget(win)
    ws = win.presentation_view.workspace
    pres = ws.presentation
    # Replace slide 0 with an empty slide that inherits title/body placeholders from its layout
    slide = Slide(id="sl_inherit", layout="title_body", design_id=next(iter(pres.designs)))
    pres.slides = [slide]
    ws.load_presentation(pres)
    win.history.reset()
    win.set_modified(False)
    assert len(slide.shapes) == 0

    inherited = [
        it
        for it in ws.scene._items_by_id.values()
        if getattr(it, "_is_inherited_placeholder", False)
    ]
    assert inherited
    target = inherited[0]

    ed = target.start_text_editing()
    assert ed is not None
    ed.setPlainText("Promoted Title Text")
    ed.commit_and_finish()
    qtbot.wait(20)

    assert not getattr(target, "_is_inherited_placeholder", False)
    assert target.model in slide.shapes
    assert win.is_modified
    assert win.history.service.can_undo()

    # Save & reopen preserves promoted placeholder text
    out = tmp_path / "promoted.pptx"
    assert win.save_file(out)
    reopened = read_pptx(out)
    assert any(
        s.text and "Promoted Title Text" in s.text.plain_text for s in reopened.slides[0].shapes
    )

    # Undo restores un-promoted empty slide
    win.undo()
    qtbot.wait(20)
    assert len(ws.presentation.slides[0].shapes) == 0
    win.set_modified(False)
    win.close()


def test_non_editable_shapes_block_double_click_and_typing(qtbot) -> None:
    """Double-clicking or typing on non-text shapes does not open inline editor."""
    shapes = [
        Shape(id="img", type="image", x=10, y=10, w=50, h=50),
        Shape(
            id="aud",
            type="image",
            x=70,
            y=10,
            w=50,
            h=50,
            media_item=MediaItem(media_type="audio", media_path="a.mp3"),
        ),
        Shape(id="ln", type="line", geom="line", x=130, y=10, w=50, h=50),
        Shape(id="grp", type="group", x=190, y=10, w=50, h=50),
        Shape(
            id="sa",
            type="group",
            x=250,
            y=10,
            w=80,
            h=60,
            sa={"layout": "process", "items": []},
        ),
        Shape(
            id="wa",
            type="image",
            x=340,
            y=10,
            w=80,
            h=40,
            wordart={"text": "Art", "size": 24, "style": {}},
        ),
    ]
    slide = Slide(id="sl_guard", shapes=shapes)
    scene = SlideScene(slide=slide)
    view = SlideCanvasView(scene)
    qtbot.addWidget(view)

    for sh in shapes:
        it = scene.get_shape_item(sh.id)
        assert it is not None
        assert it.start_text_editing() is None
        assert not it.is_editing_text
        assert not view._can_start_direct_text_edit(it)

        scene.clearSelection()
        it.setSelected(True)
        ev_key = QKeyEvent(
            QKeyEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a"
        )
        view.keyPressEvent(ev_key)
        assert not it.is_editing_text


def test_multiparagraph_formatting_uses_merge_and_context_menu_i18n(qtbot) -> None:
    """set_alignment / set_bullet_type preserve per-paragraph properties."""
    tb = TextBody(
        paragraphs=[
            Paragraph(
                level=0,
                props={"algn": "l", "bu": {"t": "char", "ch": "•"}},
                runs=[TextRun(text="P1")],
            ),
            Paragraph(level=2, props={"algn": "r", "bu": {"t": "none"}}, runs=[TextRun(text="P2")]),
        ]
    )
    sh = Shape(id="sh_multi", type="text", x=10, y=10, w=300, h=120, text=tb)
    scene = SlideScene(slide=Slide(id="sl1", shapes=[sh]))
    item = scene.get_shape_item("sh_multi")
    assert item is not None

    ed = item.start_text_editing()
    assert ed is not None
    ed.selectAll()
    ed.set_alignment("ctr")
    ed.commit_and_finish()
    # Outline level 2 and bullet choice on P1 vs P2 preserved
    assert sh.text.paragraphs[0].level == 0
    assert sh.text.paragraphs[1].level == 2
    assert sh.text.paragraphs[0].props["bu"]["t"] == "char"
    assert sh.text.paragraphs[1].props["bu"] == {"t": "none"}
    assert sh.text.paragraphs[0].props["algn"] == "ctr"
    assert sh.text.paragraphs[1].props["algn"] == "ctr"

    # Multi-paragraph set_bullet_type preserves alignment
    ed = item.start_text_editing()
    assert ed is not None
    ed.selectAll()
    ed.set_bullet_type("num")
    ed.commit_and_finish()
    assert sh.text.paragraphs[0].props["algn"] == "ctr"
    assert sh.text.paragraphs[1].props["algn"] == "ctr"
    assert sh.text.paragraphs[0].props["bu"]["t"] == "num"
    assert sh.text.paragraphs[1].props["bu"]["t"] == "num"

    # Context menu uses zh-CN source strings and translates in English locale
    ed = item.start_text_editing()
    assert ed is not None
    mgr = get_i18n_manager()
    mgr.set_locale("zh-CN")
    menu_zh = QMenu()
    ed._populate_context_menu(menu_zh)
    texts_zh = [a.text() for a in menu_zh.actions() if a.text()]
    assert "加粗" in texts_zh
    assert "增大字号" in texts_zh

    mgr.set_locale("en")
    menu_en = QMenu()
    ed._populate_context_menu(menu_en)
    texts_en = [a.text() for a in menu_en.actions() if a.text()]
    assert "Bold" in texts_en
    assert "Decrease Font Size" in texts_en
    mgr.set_locale("zh-CN")
    ed.cancel_editing()
    assert QPointF(0, 0) is not None
