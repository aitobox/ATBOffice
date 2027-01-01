# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""An embedded editor leaves the host's application, window and settings alone (#1351)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QIcon, QKeyEvent, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QMainWindow, QStatusBar, QVBoxLayout, QWidget

from atboffice.core.settings import get_app_settings
from atboffice.embed import (
    EmbedConfig,
    EmbedMode,
    create_embed_widget,
    init_embedded_runtime,
    set_embed_translator,
)
from atboffice.embed.writer_embed import WriterEmbedWidget
from atboffice.modules.writer import spell
from atboffice.ui.styles.luna_2003 import active_theme_and_style

KINDS = ("docx", "xlsx", "pptx")


class HostWindow(QMainWindow):
    """Another application's window, with methods named like those of an editor window."""

    def __init__(self) -> None:
        super().__init__()
        self.called: list[str] = []
        self.action_registry = self

    def __getattr__(self, name: str) -> Any:
        if name in ("set_modified", "undo_service", "run_ledger_command", "insert_image_bytes"):
            return lambda *_args, **_kwargs: self.called.append(name)
        raise AttributeError(name)


@pytest.fixture
def host(qtbot) -> HostWindow:
    window = HostWindow()
    qtbot.addWidget(window)
    window.setCentralWidget(QWidget())
    QVBoxLayout(window.centralWidget())
    window.resize(1000, 700)
    window.show()
    return window


@pytest.fixture(autouse=True)
def _spellcheck_on_again():
    yield
    spell.set_spellcheck_disabled(False)


def _settings_file() -> tuple[bytes, dict[str, Any]]:
    store = get_app_settings()._qsettings
    store.sync()
    path = Path(store.fileName())
    return path.read_bytes() if path.is_file() else b"", {
        key: store.value(key) for key in store.allKeys()
    }


def _application() -> tuple[Any, ...]:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    return (
        app.styleSheet(),
        QPalette(app.palette()),
        app.windowIcon().cacheKey(),
        app.font().toString(),
        app.style().objectName(),
        app.applicationName(),
        app.organizationName(),
        app.quitOnLastWindowClosed(),
    )


@pytest.mark.parametrize("mode", list(EmbedMode))
def test_host_application_and_settings_stay_the_same(host, sample, mode, qtbot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    sheet, icon = app.styleSheet(), app.windowIcon()
    pixmap = QPixmap(8, 8)
    pixmap.fill(Qt.GlobalColor.red)
    app.setWindowIcon(QIcon(pixmap))
    app.setStyleSheet("QLabel#host { color: red; }")
    try:
        before, saved = _application(), _settings_file()
        palette = QPalette(host.palette())
        init_embedded_runtime()
        init_embedded_runtime()
        for kind in KINDS:
            widget = create_embed_widget(
                sample(kind), config=EmbedConfig(mode=mode), parent=host.centralWidget()
            )
            host.centralWidget().layout().addWidget(widget)
            widget.load_file(sample(kind))
            widget.show()
            qtbot.wait(20)
            widget.grab()
            widget.find("needle")
            for key, text in ((Qt.Key.Key_X, "x"), (Qt.Key.Key_Delete, "")):
                event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text)
                QApplication.sendEvent(widget.focusProxy(), event)
            widget.set_bold(True)
            widget.cleanup()
        assert _application() == before
        assert _settings_file() == saved
        assert host.palette() == palette and host.styleSheet() == ""
        assert not hasattr(host, "current_theme")
        assert host.called == []
        assert host.findChildren(QStatusBar) == []  # asking for one would create it
    finally:
        app.setStyleSheet(sheet)
        app.setWindowIcon(icon)


def test_edits_of_objects_and_tabs_stay_inside(host, sample) -> None:
    from atboffice.modules.spreadsheet.models.floating_object import FloatingObject

    widget = create_embed_widget(
        sample("xlsx"), config=EmbedConfig(mode=EmbedMode.BASIC_EDIT), parent=host
    )
    widget.load_file(sample("xlsx"))
    layer = widget._view.object_layer
    layer.model.drawings.append(FloatingObject(id=1, kind="rect", name="Box"))
    layer.select_object(layer.objects[0])
    assert layer.delete_selected()
    widget._view.sheet_tab_bar.insert_sheet()
    widget._view.grid.toggle_auto_filter()
    assert widget.is_dirty() and widget.can_undo()
    assert host.called == [] and host.findChildren(QStatusBar) == []


def test_theme_reaches_the_children_only(host, sample) -> None:
    widget = create_embed_widget(sample("xlsx"), parent=host.centralWidget())
    ruler = widget._view.page_ruler
    assert ruler.window() is host
    assert active_theme_and_style(ruler) == ("blue", "classic")
    assert active_theme_and_style(host) == ("apple", "classic")
    assert widget.styleSheet()
    silver = create_embed_widget(
        sample("docx"), config=EmbedConfig(theme="silver"), parent=host.centralWidget()
    )
    assert active_theme_and_style(silver._view.h_ruler) == ("silver", "classic")


def test_runtime_switches(qapp) -> None:
    from atboffice.core.i18n import safe_tr

    init_embedded_runtime(load_bundled_fonts=False, disable_spellcheck=False)
    assert not spell.is_spellcheck_disabled()
    init_embedded_runtime()
    assert spell.is_spellcheck_disabled()
    unknown = "宿主才知道的文字"
    try:
        set_embed_translator(lambda text: "known" if text == unknown else text)
        assert safe_tr(unknown) == "known"
    finally:
        set_embed_translator(None)
    assert safe_tr(unknown) == unknown


def test_config_is_respected(sample, qtbot) -> None:
    for shown in (False, True):
        config = EmbedConfig(show_rulers=shown, show_formula_bar=shown, disable_spellcheck=shown)
        writer = create_embed_widget(sample("docx"), config=config)
        ledger = create_embed_widget(sample("xlsx"), config=config)
        qtbot.addWidget(writer)
        qtbot.addWidget(ledger)
        assert writer._view.h_ruler.isHidden() is writer._view.v_ruler.isHidden() is not shown
        assert ledger._view.formula_bar.isHidden() is not shown
        assert writer._view.canvas_view._spellcheck_disabled is shown
    assert EmbedConfig() == EmbedConfig(EmbedMode.READ_ONLY, "blue", "classic", False, True, True)


def test_views_take_the_theme_of_the_widget_they_are_in(qtbot) -> None:
    for config in (None, EmbedConfig(theme="silver", style="classic")):
        widget = WriterEmbedWidget(config)
        qtbot.addWidget(widget)
        expected = config or EmbedConfig()
        assert (widget.current_theme, widget.current_style) == (expected.theme, expected.style)
        assert active_theme_and_style(widget._view) == (expected.theme, expected.style)
