# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unit and integration tests for Quire 10 toolbars cluster and ActionRegistry integration."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QComboBox

from atboffice.core.action_registry import ActionRegistry
from atboffice.ui.components.color_picker import ColorPickerButton
from atboffice.ui.components.toolbar import OfficeToolBar
from atboffice.ui.shell.quire_window import QuireWindow


def test_quire_10_toolbars_exist(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)

    expected_keys = {
        "standard",
        "formatting",
        "tables",
        "reviewing",
        "outlining",
        "headerFooter",
        "drawing",
        "mailMerge",
        "picture",
        "wordart",
    }

    assert hasattr(win, "toolbars")
    assert isinstance(win.toolbars, dict)
    assert set(win.toolbars.keys()) == expected_keys

    for key, tb in win.toolbars.items():
        assert isinstance(tb, OfficeToolBar), f"Toolbar {key} must be an OfficeToolBar instance"
        assert tb.windowTitle(), f"Toolbar {key} must have a non-empty window title"


def test_drawing_toolbar_docked_at_top(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)

    drawing_tb = win.toolbars["drawing"]
    assert win.toolBarArea(drawing_tb) == Qt.ToolBarArea.TopToolBarArea
    assert win.toolBarArea(drawing_tb) != Qt.ToolBarArea.BottomToolBarArea


def test_action_registry_binding(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)

    assert hasattr(win, "action_registry")
    assert isinstance(win.action_registry, ActionRegistry)

    # Core actions must be registered in action_registry
    core_actions = [
        "new",
        "open",
        "save",
        "cut",
        "copy",
        "paste",
        "undo",
        "redo",
        "bold",
        "italic",
        "underline",
    ]
    for aid in core_actions:
        assert win.action_registry.has_action(aid), (
            f"Action {aid} should be registered in action_registry"
        )

    # Test triggering an action through the registry
    triggered_actions = []
    win.action_registry.action_triggered.connect(triggered_actions.append)

    win.action_registry.trigger_action("save")
    assert "save" in triggered_actions


def test_special_widgets_and_combos(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)

    # Formatting toolbar: font combos and color pickers
    fmt_tb = win.toolbars["formatting"]
    combos = [w for w in fmt_tb.findChildren(QComboBox)]
    assert len(combos) >= 3  # style, font, size

    color_pickers = [w for w in fmt_tb.findChildren(ColorPickerButton)]
    assert len(color_pickers) >= 2  # font color and highlight

    # Standard toolbar: zoom combo
    std_tb = win.toolbars["standard"]
    std_combos = [w for w in std_tb.findChildren(QComboBox)]
    assert len(std_combos) >= 1  # zoom


def test_contextual_toolbar_visibility(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)
    win.set_ui_style("classic")
    win.show()

    # By default, standard, formatting and drawing are visible; contextual toolbars are hidden
    assert win.toolbars["standard"].isVisible()
    assert win.toolbars["formatting"].isVisible()
    assert win.toolbars["drawing"].isVisible()
    assert not win.toolbars["tables"].isVisible()
    assert not win.toolbars["picture"].isVisible()
    assert not win.toolbars["wordart"].isVisible()
    assert not win.toolbars["outlining"].isVisible()
    assert not win.toolbars["headerFooter"].isVisible()
    assert not win.toolbars["reviewing"].isVisible()

    # 1. Enter table context
    win.update_context_toolbars({"in_table": True})
    assert win.toolbars["tables"].isVisible()

    # Leave table context
    win.update_context_toolbars({"in_table": False})
    assert not win.toolbars["tables"].isVisible()

    # 2. Select image
    win.update_context_toolbars({"is_picture": True})
    assert win.toolbars["picture"].isVisible()

    win.update_context_toolbars({"is_picture": False})
    assert not win.toolbars["picture"].isVisible()

    # 3. Select wordart
    win.update_context_toolbars({"is_wordart": True})
    assert win.toolbars["wordart"].isVisible()

    win.update_context_toolbars({"is_wordart": False})
    assert not win.toolbars["wordart"].isVisible()

    # 4. Outline view
    win.update_context_toolbars({"view": "outline"})
    assert win.toolbars["outlining"].isVisible()

    win.update_context_toolbars({"view": "normal"})
    assert not win.toolbars["outlining"].isVisible()

    # 5. Header/Footer edit
    win.update_context_toolbars({"hf_edit": True})
    assert win.toolbars["headerFooter"].isVisible()

    win.update_context_toolbars({"hf_edit": False})
    assert not win.toolbars["headerFooter"].isVisible()

    # 6. Manual override: force tables to False
    win.set_toolbar_mode("tables", False)
    win.update_context_toolbars({"in_table": True})
    assert not win.toolbars["tables"].isVisible()


def test_retranslate_ui(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)

    # Calling retranslate_ui should execute cleanly and refresh titles
    win.retranslate_ui()
    assert win.toolbars["standard"].windowTitle()
    assert win.toolbars["formatting"].windowTitle()


def test_context_menu_toggle_persists_across_blink_and_context_updates(qtbot) -> None:
    """Unchecking toolbars from Qt's toolbar context menu must stay hidden."""
    win = QuireWindow()
    qtbot.addWidget(win)
    win.set_ui_style("classic")
    win.show()

    draw_tb = win.toolbars["drawing"]
    std_tb = win.toolbars["standard"]
    fmt_tb = win.toolbars["formatting"]
    tables_tb = win.toolbars["tables"]

    assert draw_tb.isVisible()
    assert std_tb.isVisible()
    assert fmt_tb.isVisible()

    # Right-click popup menu exposes each toolbar's toggleViewAction()
    popup = win.createPopupMenu()
    assert popup is not None
    popup_actions = set(popup.actions())
    assert draw_tb.toggleViewAction() in popup_actions
    assert std_tb.toggleViewAction() in popup_actions

    # Uncheck Drawing and Standard from the toolbar context menu
    draw_tb.toggleViewAction().trigger()
    std_tb.toggleViewAction().trigger()
    assert not draw_tb.isVisible()
    assert not std_tb.isVisible()
    assert win.toolbar_modes["drawing"] is False
    assert win.toolbar_modes["standard"] is False

    # Caret blink (500ms timer) and context updates must not re-show them
    win.writer_view.canvas_view.controller._toggle_blink()
    win.update_context_toolbars({})
    qtbot.wait(600)
    assert not draw_tb.isVisible()
    assert not std_tb.isVisible()

    # Re-checking Drawing via context menu shows it and keeps it visible
    draw_tb.toggleViewAction().trigger()
    assert win.toolbar_modes["drawing"] is True
    win.writer_view.canvas_view.controller._toggle_blink()
    win.update_context_toolbars({})
    assert draw_tb.isVisible()

    # Checking an "auto" toolbar pins it visible across context updates
    tables_tb.toggleViewAction().trigger()
    assert win.toolbar_modes["tables"] is True
    win.update_context_toolbars({"in_table": False})
    assert tables_tb.isVisible()

    # Unchecking it again keeps it hidden even inside a table
    tables_tb.toggleViewAction().trigger()
    assert win.toolbar_modes["tables"] is False
    win.update_context_toolbars({"in_table": True})
    assert not tables_tb.isVisible()

    # Closing a toolbar directly (e.g. floating close button) also persists
    fmt_tb.close()
    assert win.toolbar_modes["formatting"] is False
    win.writer_view.canvas_view.controller._toggle_blink()
    win.update_context_toolbars({})
    assert not fmt_tb.isVisible()


def test_dragging_from_dotted_grip_floats_toolbar_and_stays_floating(qtbot) -> None:
    """Clicking and dragging on the visible DottedGrip floats the toolbar cleanly."""
    win = QuireWindow()
    qtbot.addWidget(win)
    win.set_ui_style("classic")
    win.show()
    QApplication.processEvents()

    draw_tb = win.toolbars["drawing"]
    assert not draw_tb.isFloating()

    grip_center = draw_tb.grip_handle.geometry().center()
    assert draw_tb.drag_handle_rect().contains(grip_center)

    p_start = QPointF(grip_center)
    g_start = QPointF(draw_tb.mapToGlobal(grip_center))
    QApplication.sendEvent(
        draw_tb,
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            p_start,
            g_start,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    p_end = QPointF(p_start.x() + 40, p_start.y() + 80)
    g_end = QPointF(g_start.x() + 40, g_start.y() + 80)
    QApplication.sendEvent(
        draw_tb,
        QMouseEvent(
            QEvent.Type.MouseMove,
            p_end,
            g_end,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    QApplication.processEvents()
    assert draw_tb.isFloating()

    QApplication.sendEvent(
        draw_tb,
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            p_end,
            g_end,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    QApplication.processEvents()

    # Subsequent caret blinks and context refreshes must keep it floating and visible
    win.writer_view.canvas_view.controller._toggle_blink()
    win.update_context_toolbars({})
    assert draw_tb.isFloating()
    assert draw_tb.isVisible()
