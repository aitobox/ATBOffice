# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Transitions, Animations and Insert controls added for PowerPoint parity (#862)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox

from atboffice.modules.presentation.dialogs.effect_options_dialog import EffectOptionsDialog
from atboffice.modules.presentation.dialogs.insert_object_dialog import InsertObjectDialog
from atboffice.modules.presentation.models.slide import Animation
from atboffice.modules.writer.dialogs.equation_dialog import EquationDialog
from atboffice.ui.shell.lectern_ribbon import build_lectern_ribbon_spec
from atboffice.ui.shell.lectern_window import LecternWindow

DOCX = Path(__file__).parents[1] / "fixtures" / "docs" / "linecases.docx"


@pytest.fixture
def win(qtbot):
    window = LecternWindow()
    qtbot.addWidget(window)
    window.set_theme(window.current_theme, "ribbon")
    yield window
    window.set_modified(False)
    window.close()


def _slide(win):
    return win.presentation.slides[0]


def _box(win, kind, name):
    widget = win.ribbon_bar.findChild(kind, name)
    assert widget is not None, name
    return widget


@pytest.fixture
def animated(win) -> str:
    """The id of a selected shape that flies in from the bottom."""
    sid = win.run_command("lectern.shape.insert", {"slide": 0}).data["shape_id"]
    win.run_command("lectern.animation.add", {"slide": 0, "shape_id": sid, "eff": "flyIn"})
    win.run_command(
        "lectern.animation.update",
        {"slide": 0, "animation_id": _slide(win).animations[0].id, "values": {"dir": "b"}},
    )
    win.presentation_view.workspace.scene.get_shape_item(sid).setSelected(True)
    return sid


def test_the_six_controls_are_on_the_ribbon(win) -> None:
    where = {
        "insertObject": ("insert", "文本"),
        "insertEquation": ("insert", "符号"),
        "animMoreOptions": ("animations", "动画"),
    }
    groups = {
        (tab.tab_id, group.label): {
            item if isinstance(item, str) else item.cmd for item in group.items
        }
        for tab in build_lectern_ribbon_spec(win).tabs
        for group in tab.groups
    }
    for cmd in ("insertObject", "insertEquation", "animMoreOptions"):
        assert cmd in groups[where[cmd]]
        action = win.action_registry.get_action(cmd)
        assert action.isVisible() and action.toolTip()
    win.ribbon_bar.select_tab("transitions")
    assert _box(win, QComboBox, "Lectern_TransitionSoundCombo").toolTip() == "声音:"
    assert _box(win, QDoubleSpinBox, "Lectern_TransitionAfterSpin").toolTip() == "之后："
    win.ribbon_bar.select_tab("animations")
    assert _box(win, QDoubleSpinBox, "Lectern_AnimDelaySpin").toolTip() == "动画延迟"


def test_transition_controls_change_the_slide_and_follow_undo(win) -> None:
    win.run_command("lectern.transition.set", {"type": "push", "dir": "r"})
    win.ribbon_bar.select_tab("transitions")
    sound = _box(win, QComboBox, "Lectern_TransitionSoundCombo")
    after = _box(win, QDoubleSpinBox, "Lectern_TransitionAfterSpin")
    length = _box(win, QDoubleSpinBox, "Lectern_TransitionDurSpin")
    sound.setCurrentIndex(sound.findData("laser"))
    after.setValue(3.0)
    length.setValue(1.2)
    trans = _slide(win).transition
    assert (trans.sound, trans.after, trans.dur) == ("laser", 3.0, 1200)
    assert (trans.type, trans.dir) == ("push", "r")
    assert win.action_registry.get_action("transitionAutoAfter").isChecked()

    win.history.service.undo()
    assert _slide(win).transition.dur is None
    win.history.service.undo()
    assert _slide(win).transition.after is None
    assert _slide(win).transition.sound == "laser"
    assert after.value() == 0.0 and sound.currentData() == "laser"


def test_animation_controls_follow_the_selection(win, animated) -> None:
    win.ribbon_bar.select_tab("animations")
    start = _box(win, QComboBox, "Lectern_AnimStartCombo")
    length = _box(win, QDoubleSpinBox, "Lectern_AnimDurSpin")
    delay = _box(win, QDoubleSpinBox, "Lectern_AnimDelaySpin")
    assert delay.isEnabled() and length.value() == 0.5
    delay.setValue(0.75)
    length.setValue(1.5)
    start.setCurrentIndex(start.findData("after"))
    anim = _slide(win).animations[0]
    assert (anim.delay, anim.dur, anim.start) == (750, 1500, "after")
    win.presentation_view.workspace.scene.clearSelection()
    assert not delay.isEnabled() and delay.value() == 0.0


def test_effect_options_steps_through_the_effects_directions(win, animated) -> None:
    win.action_registry.trigger_action("animEffectOptions")
    assert _slide(win).animations[0].dir == "l"  # the direction after "from bottom"


def test_more_options_change_direction_and_delay_in_one_step(win, animated, monkeypatch) -> None:
    def fill(dialog: EffectOptionsDialog) -> int:
        assert not dialog.spin_amount.isEnabled()  # Fly In has no amount
        dialog.combo_dir.setCurrentIndex(dialog.combo_dir.findData("t"))
        dialog.spin_delay.setValue(2.0)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EffectOptionsDialog, "exec", fill)
    win.action_registry.trigger_action("animMoreOptions")
    anim = _slide(win).animations[0]
    assert (anim.dir, anim.delay, anim.dur) == ("t", 2000, 500)
    win.history.service.undo()
    anim = _slide(win).animations[0]
    assert (anim.dir, anim.delay) == ("b", 0)


def test_more_options_offer_the_amount_of_an_emphasis(qtbot) -> None:
    dialog = EffectOptionsDialog(Animation(id="a", sid="s", cls="emph", eff="growShrink"))
    qtbot.addWidget(dialog)
    assert dialog.spin_amount.isEnabled() and dialog.spin_amount.value() == 150.0
    assert not dialog.combo_dir.isEnabled() and dialog.changes() == {}
    dialog.spin_amount.setValue(200.0)
    assert dialog.changes() == {"amount": 200.0}


def test_insert_object_from_its_dialog(win, monkeypatch) -> None:
    def fill(dialog: InsertObjectDialog) -> int:
        ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
        assert not ok.isEnabled()
        dialog.edit.setText(str(DOCX))
        assert ok.isEnabled()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(InsertObjectDialog, "exec", fill)
    win.action_registry.trigger_action("insertObject")
    shape = _slide(win).shapes[-1]
    assert shape.ole["name"] == DOCX.name and "key" in shape.ole
    assert [s.id for s in win.lectern_commands.selected_shapes()] == [shape.id]


def test_insert_equation_from_its_dialog(win, monkeypatch) -> None:
    def fill(dialog: EquationDialog) -> int:
        dialog.edit.setText("a/b")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EquationDialog, "exec", fill)
    win.action_registry.trigger_action("insertEquation")
    assert _slide(win).shapes[-1].text.paragraphs[0].runs[0].equation is not None
    win.history.service.undo()
    assert not any(s.id.startswith("eq") for s in _slide(win).shapes)


@pytest.mark.parametrize("dialog", [InsertObjectDialog, EquationDialog, EffectOptionsDialog])
def test_a_cancelled_dialog_changes_nothing(win, animated, monkeypatch, dialog) -> None:
    before = _slide(win).to_dict()
    monkeypatch.setattr(dialog, "exec", lambda _self: QDialog.DialogCode.Rejected)
    for action in ("insertObject", "insertEquation", "animMoreOptions"):
        if (
            dialog
            is {
                "insertObject": InsertObjectDialog,
                "insertEquation": EquationDialog,
                "animMoreOptions": EffectOptionsDialog,
            }[action]
        ):
            win.action_registry.trigger_action(action)
    assert _slide(win).to_dict() == before
