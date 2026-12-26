# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1035: the status bar names the theme, and Home keeps its groups open on wide windows."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from atboffice.core.i18n import load_locale
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.ui.shell.lectern_window import LecternWindow

DOCS = Path(__file__).parents[1] / "docs/powerpoint"
DECK = DOCS / "craft/openxml-sdk__58d2a602d089__AutoShapes_3D_Bevel_Reflection.pptx"
THEME = "ppt/theme/theme1.xml"


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LecternWindow]:
    w = LecternWindow()
    w.set_theme("blue", style="ribbon")
    w.show()
    yield w
    load_locale("zh-CN")
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _themes(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist() if "/theme/" in n}


def _named(name: bytes | None) -> bytes:
    """The deck with its theme called ``name``, or without a name."""
    out = io.BytesIO()
    with zipfile.ZipFile(DECK) as src, zipfile.ZipFile(out, "w") as dst:
        for part in src.namelist():
            data = src.read(part)
            if part == THEME:
                assert b' name="Office Theme"' in data
                data = data.replace(
                    b' name="Office Theme"', b"" if name is None else b' name="%s"' % name, 1
                )
            dst.writestr(part, data)
    return out.getvalue()


def test_status_bar_names_the_theme(win, tmp_path) -> None:
    assert win.open_file(DECK)
    assert win.lbl_status_design.text() == "Office Theme"
    unnamed = tmp_path / "unnamed.pptx"
    unnamed.write_bytes(_named(None))
    assert win.open_file(unnamed)
    assert win.lbl_status_design.text() == "默认设计模板"


@pytest.mark.parametrize(
    ("name", "shown"),
    [(b"Mid-Autumn &amp; Co", "Mid-Autumn & Co"), (b"  ", "默认设计模板"), (None, "默认设计模板")],
)
def test_design_is_called_as_its_theme(name: bytes | None, shown: str) -> None:
    pres = read_pptx(_named(name))
    assert pres.get_design_for_slide(pres.slides[0]).name == shown


def test_a_long_theme_name_does_not_widen_the_window(win, tmp_path) -> None:
    deck = tmp_path / "long.pptx"
    deck.write_bytes(_named(b"Harvest Moon " * 20))
    before = win.minimumSizeHint().width()
    assert win.open_file(deck)
    label = win.lbl_status_design
    assert label.text().startswith("Harvest Moon") and label.text().endswith("…")
    assert label.toolTip() == ("Harvest Moon " * 20).strip()
    assert label.sizeHint().width() < 300
    assert win.minimumSizeHint().width() <= max(before, 1280)


def test_every_deck_keeps_its_themes_on_save() -> None:
    pres = read_pptx(DECK)
    pres.slides[0].shapes[0].x += 5
    before, after = _themes(DECK.read_bytes()), _themes(write_pptx(pres))
    assert after == before


@pytest.mark.parametrize("locale", ["zh-CN", "en"])
@pytest.mark.parametrize("width", [1600, 1920, 2713])
def test_home_folds_no_group_on_wide_windows(win, width: int, locale: str) -> None:
    load_locale(locale)
    win.ribbon_bar.retranslate_ui()
    win.resize(width, 860)
    for _ in range(5):
        QApplication.processEvents()
    groups = {g.group_spec.label: g for g in win.ribbon_bar.groups_for_tab("home")}
    assert {"绘图", "编辑"} <= groups.keys()
    assert not any(g.is_folded for g in groups.values())
