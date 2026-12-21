# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #726: Lectern's font box and new text boxes start like PowerPoint 2010."""

from __future__ import annotations

from atboffice.utils.font_registry import default_toolbar_font


def test_default_toolbar_font_skips_bitmap_fonts() -> None:
    families = ["8514oem", "Arial", "Courier", "Tahoma"]
    assert default_toolbar_font(families) == "Arial"
    assert default_toolbar_font(["8514oem", "Fixedsys", "Zapf"]) == "Fixedsys"
    assert default_toolbar_font(["8514oem"]) == "8514oem"
    assert default_toolbar_font([]) == "Arial"
    assert default_toolbar_font(["arial", "8514oem"]) == "arial"


def test_lectern_font_combo_does_not_start_on_a_bitmap_font(qapp) -> None:
    from PySide6.QtWidgets import QComboBox

    from atboffice.ui.shell.lectern_window import LecternWindow

    win = LecternWindow()
    try:
        combo = win.findChild(QComboBox, "Lectern_FontCombo")
        assert combo is not None
        text = combo.currentText()
        assert text and text[0].isalpha(), text
        assert text != "8514oem"
    finally:
        win.setWindowModified(False)
        win.close()


def test_photo_album_text_boxes_have_no_fill_or_border(qapp, tmp_path) -> None:
    from PySide6.QtGui import QColor, QImage

    from atboffice.ui.shell.lectern_window import LecternWindow

    pic = tmp_path / "a.png"
    img = QImage(8, 8, QImage.Format.Format_ARGB32)
    img.fill(QColor("#3366CC"))
    img.save(str(pic))

    win = LecternWindow()
    try:
        win._create_photo_album_slides({"pictures": [str(pic)], "layout": "1t", "captions": True})
        slide = win.presentation_view.presentation.slides[-1]
        texts = [sh for sh in slide.shapes if sh.type == "text"]
        assert len(texts) == 2  # the album title and one caption
        for sh in texts:
            assert sh.fill.type == "none", sh.name
            assert sh.line.type == "none", sh.name
    finally:
        win.setWindowModified(False)
        win.close()
