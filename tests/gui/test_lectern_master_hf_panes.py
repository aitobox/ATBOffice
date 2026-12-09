# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Slide Master propagation, per-slide Header/Footer & Task Panes (#538)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt

from atboffice.modules.presentation.dialogs.header_footer import HeaderFooterDialog
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.designs import ColorScheme
from atboffice.modules.presentation.models.placeholder_resolver import (
    resolve_unoverridden_placeholders,
)
from atboffice.modules.presentation.models.presentation import HeaderFooterSettings, Presentation
from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.views.workspace import build_master_slide, sync_master_slide
from atboffice.ui.shell.lectern_window import LecternWindow


def test_master_text_style_bg_propagation_and_multimaster(qtbot, tmp_path: Path) -> None:
    pres = Presentation.create_new(empty=True)
    slide = pres.add_slide(layout="title")
    design = pres.get_design_for_slide(slide)

    ms = build_master_slide(pres, design, master_kind="slide")
    title_ph = next(s for s in ms.shapes if s.id == "mph-title")
    title_ph.text.paragraphs[0].runs[0].font = "Georgia"
    title_ph.text.paragraphs[0].runs[0].size = 42.0
    title_ph.text.paragraphs[0].runs[0].color = "#AA2200"
    ms.bg = Fill.solid("#F4F8FB")
    ms.shapes.append(
        Shape(id="deco_new", type="shape", geom="rect", x=10.0, y=10.0, w=50.0, h=20.0)
    )

    sync_master_slide(pres, ms)
    assert design.bg.color == "#F4F8FB"
    t0 = design.text_styles["title"][0]
    assert (t0["font"] if isinstance(t0, dict) else t0.r_pr["font"]) == "Georgia"
    assert (t0["size"] if isinstance(t0, dict) else t0.r_pr["sz"]) == 42.0
    assert any(d.id == "deco_new" for d in design.decorations)

    # Reopening master carries saved styles; slides pick up cascaded styles
    ms2 = build_master_slide(pres, design, master_kind="slide")
    t2 = next(s for s in ms2.shapes if s.id == "mph-title")
    assert t2.text.paragraphs[0].runs[0].font == "Georgia"

    # PPTX write/read round-trips decorations, bg and text styles
    out_path = tmp_path / "master_props_538.pptx"
    write_pptx(pres, out_path)
    loaded = read_pptx(out_path)
    l_design = loaded.get_design_for_slide(loaded.slides[0])
    assert l_design.bg.color == "#F4F8FB"
    assert any(d.geom == "rect" and d.w == 50.0 for d in l_design.decorations)

    # Multi-master support in Master View
    win = LecternWindow()
    qtbot.addWidget(win)
    win.presentation_view.load_presentation(pres)
    win.lectern_commands.insert_slide_master()
    mv = win.presentation_view.workspace.master_view
    assert len(pres.designs) == 2
    ids = {
        mv.master_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(mv.master_list.count())
    }
    assert any(isinstance(entry, tuple) and entry[1] == "slide" for entry in ids)


def test_per_slide_header_footer_and_pptx_roundtrip(qapp, tmp_path: Path) -> None:
    pres = Presentation.create_new(empty=True)
    s1 = pres.add_slide(layout="text")
    s2 = pres.add_slide(layout="text")

    dlg = HeaderFooterDialog(pres, 0)
    dlg.ftr_chk.setChecked(True)
    dlg.ftr_edit.setText("Only Slide 1 Footer")
    dlg.num_chk.setChecked(True)
    dlg.apply_current()

    assert s1.hf is not None and s1.hf.ftr_text == "Only Slide 1 Footer"
    assert s2.hf is None
    ph1 = resolve_unoverridden_placeholders(s1, pres)
    ph2 = resolve_unoverridden_placeholders(s2, pres)
    assert any(sh.placeholder.type == "ftr" for sh in ph1)
    assert not any(sh.placeholder.type == "ftr" for sh in ph2)

    pres.hf = HeaderFooterSettings(num=True, ftr=True, ftr_text="Deck Footer")
    out_path = tmp_path / "hf_roundtrip_538.pptx"
    write_pptx(pres, out_path)
    loaded = read_pptx(out_path)
    assert loaded.hf.ftr is True and loaded.hf.ftr_text == "Deck Footer"
    assert loaded.slides[0].hf is not None
    assert loaded.slides[0].hf.ftr_text == "Only Slide 1 Footer"
    assert loaded.slides[1].hf is None


def test_task_panes_wiring_used_designs_and_single_slide_scheme_clone(qtbot) -> None:
    win = LecternWindow()
    qtbot.addWidget(win)
    pres = Presentation.create_new(empty=True)
    s1 = pres.add_slide(layout="text")
    s2 = pres.add_slide(layout="text")
    pres.apply_design("ocean", [s1, s2])
    win.presentation_view.load_presentation(pres)

    # Task panes updated to loaded presentation and UUID resolved to key 'ocean'
    assert win.slide_design_pane.presentation is pres
    assert win.slide_design_pane.used_layout.count() >= 1

    # Single-slide color scheme clones shared design instead of mutating s2
    ws = win.presentation_view.workspace
    ws.set_current_slide_index(0)
    custom_scheme = ColorScheme(accent1="#123456")
    win._on_apply_color_scheme(custom_scheme, apply_to_all=False)
    assert s1.design_id != s2.design_id
    assert pres.get_design_for_slide(s1).colors.accent1 == "#123456"
    assert pres.get_design_for_slide(s2).colors.accent1 != "#123456"

    # Reapply / insert slide pane signals are wired and work
    before_count = len(pres.slides)
    win.slide_layout_pane.insert_slide_requested.emit("title")
    assert len(pres.slides) == before_count + 1
    win.slide_layout_pane.reapply_master_requested.emit("text")
    assert ws.current_slide.layout == "text"
