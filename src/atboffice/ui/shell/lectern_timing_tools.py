# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Transitions > Timing and Animations > Timing controls of PowerPoint 2010 (#862).

Every control changes the deck through ``lectern.transition.set`` or
``lectern.animation.update``, so it is one undo step and an agent can do the same. They
follow the current slide and the selected object.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QComboBox, QDialog, QDoubleSpinBox, QWidget

from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.animation_directions import EFFECT_DIRECTIONS
from atboffice.modules.presentation.models.slide import Transition
from atboffice.modules.presentation.tools.transition_sounds import TRANSITION_SOUNDS
from atboffice.ui.shell.lectern_deck_tools import current_slide, register, workspace
from atboffice.ui.shell.lectern_format_tools import _update, active_animation
from atboffice.ui.styles.luna_2003 import ui_font_style

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

WidgetFactory = Callable[[QWidget], QWidget]

STARTS = (("单击时", "click"), ("与上一动画同时", "with"), ("上一动画之后", "after"))


# -- the commands ----------------------------------------------------------------------


def _transition(window: LecternWindow) -> Transition | None:
    slides = window.presentation.slides
    index = current_slide(window)
    return slides[index].transition if index < len(slides) else None


def change_transition(window: LecternWindow, **changes: Any) -> Any:
    """Set the current slide's transition again with ``changes``; its effect stays."""
    old = _transition(window)
    if old is None:
        return None
    params: dict[str, Any] = {
        "slides": [current_slide(window)],
        "type": old.type,
        "speed": old.speed,
        "dir": old.dir,
        "click": old.click,
        "after": old.after,
        "duration_ms": old.dur,
        "sound": old.sound,
        "thru_black": old.thruBlk,
        "spokes": old.spokes,
        "orient": old.orient,
        **changes,
    }
    result = window.run_command("lectern.transition.set", params, refresh=False)
    ws = workspace(window)
    ws.transition_pane.set_slide(ws.current_slide)
    if hasattr(ws, "_refresh_thumbnails"):
        ws._refresh_thumbnails()  # the star that marks a slide with a transition
    window._sync_toolbar_states()
    sync_timing(window)
    return result


def change_animation(window: LecternWindow, **values: Any) -> Any:
    """Change the selected object's effect."""
    result = _update(window, values)
    sync_timing(window)
    return result


def cycle_direction(window: LecternWindow) -> Any:
    """Effect Options: the next direction of the selected object's effect."""
    anim = active_animation(window)
    choices = [key for key, _n, _c in EFFECT_DIRECTIONS.get(anim.eff if anim else "", ())]
    if anim is not None and not choices:
        window.show_status_message(safe_tr("此动画效果没有方向选项"))
        return None
    at = choices.index(anim.dir) + 1 if anim is not None and anim.dir in choices else 0
    return change_animation(window, dir=choices[at % len(choices)] if choices else None)


def open_effect_options(window: LecternWindow) -> Any:
    """More options: direction, amount and timing of the selected object's effect."""
    from atboffice.modules.presentation.dialogs.effect_options_dialog import EffectOptionsDialog

    anim = active_animation(window)
    if anim is None:
        window.show_status_message(safe_tr("请先选择带有动画的对象"))
        return None
    dialog = EffectOptionsDialog(anim, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    changes = dialog.changes()
    return change_animation(window, **changes) if changes else None


# -- the controls ----------------------------------------------------------------------


def _follow(window: LecternWindow, widget: QWidget, sync: Callable[[], None]) -> None:
    """Call ``sync`` now and whenever the slide, the selection or a timing changes."""

    def guarded(*_args: Any) -> None:
        if is_alive(widget) and is_alive(window) and is_alive(workspace(window).scene):
            widget.blockSignals(True)
            try:
                sync()
            finally:
                widget.blockSignals(False)

    ws = workspace(window)
    for signal in (
        ws.slide_changed,
        ws.content_edited,
        ws.scene.selectionChanged,
        ws.transition_pane.transitionChanged,
        window.presentation_view.presentation_loaded,
    ):
        signal.connect(guarded)
    window._timing_syncs = [
        (w, fn) for w, fn in getattr(window, "_timing_syncs", []) if is_alive(w)
    ] + [(widget, guarded)]
    guarded()


def sync_timing(window: LecternWindow) -> None:
    """Show the deck's current timings in every control."""
    for _widget, sync in getattr(window, "_timing_syncs", []):
        sync()


def _name(widget: QWidget, name: str) -> None:
    widget.setToolTip(name)
    widget.setAccessibleName(name)
    widget.setFont(ui_font_style("subheadline"))
    widget.setFixedHeight(26)


def _seconds_box(
    window: LecternWindow,
    object_name: str,
    name: str,
    prefix: str,
    read: Callable[[], float | None],
    apply: Callable[[float], Any],
) -> WidgetFactory:
    """A box in seconds; ``read`` returns None when there is nothing to change."""

    def build(parent: QWidget) -> QWidget:
        spin = QDoubleSpinBox(parent)
        spin.setObjectName(object_name)
        spin.setRange(0.0, 3600.0)
        spin.setSingleStep(0.25)
        spin.setDecimals(2)
        spin.setKeyboardTracking(False)
        spin.setPrefix(safe_tr(prefix) + " ")
        spin.setSuffix(" " + safe_tr("秒"))
        _name(spin, safe_tr(name))

        def sync() -> None:
            value = read()
            spin.setEnabled(value is not None)
            spin.setValue(value or 0.0)

        spin.valueChanged.connect(lambda seconds: apply(float(seconds)))
        _follow(window, spin, sync)
        return spin

    return build


def _ms(seconds: float) -> int:
    return int(round(seconds * 1000))


def transition_duration_box(window: LecternWindow) -> WidgetFactory:
    def read() -> float | None:
        trans = _transition(window)
        return None if trans is None else trans.length_ms / 1000.0

    return _seconds_box(
        window,
        "Lectern_TransitionDurSpin",
        "持续时间",
        "持续时间",
        read,
        lambda s: change_transition(window, duration_ms=_ms(s)),
    )


def advance_after_box(window: LecternWindow) -> WidgetFactory:
    """After: move on by itself so many seconds after the slide's effects."""

    def read() -> float | None:
        trans = _transition(window)
        return None if trans is None else float(trans.after or 0.0)

    return _seconds_box(
        window,
        "Lectern_TransitionAfterSpin",
        "之后：",
        "之后：",
        read,
        lambda s: change_transition(window, after=s),
    )


def animation_duration_box(window: LecternWindow) -> WidgetFactory:
    def read() -> float | None:
        anim = active_animation(window)
        return None if anim is None else anim.dur / 1000.0

    return _seconds_box(
        window,
        "Lectern_AnimDurSpin",
        "动画持续时间",
        "持续时间",
        read,
        lambda s: change_animation(window, dur=_ms(s)),
    )


def animation_delay_box(window: LecternWindow) -> WidgetFactory:
    def read() -> float | None:
        anim = active_animation(window)
        return None if anim is None else anim.delay / 1000.0

    return _seconds_box(
        window,
        "Lectern_AnimDelaySpin",
        "动画延迟",
        "延迟",
        read,
        lambda s: change_animation(window, delay=_ms(s)),
    )


def animation_start_combo(window: LecternWindow) -> WidgetFactory:
    def build(parent: QWidget) -> QWidget:
        combo = QComboBox(parent)
        combo.setObjectName("Lectern_AnimStartCombo")
        _name(combo, safe_tr("开始"))
        for label, code in STARTS:
            combo.addItem(safe_tr(label), code)

        def sync() -> None:
            anim = active_animation(window)
            combo.setEnabled(anim is not None)
            combo.setCurrentIndex(max(0, combo.findData(anim.start)) if anim else 0)

        combo.currentIndexChanged.connect(
            lambda i: change_animation(window, start=str(combo.itemData(i)))
        )
        _follow(window, combo, sync)
        return combo

    return build


def transition_sound_combo(window: LecternWindow) -> WidgetFactory:
    """Sound: played while the slide comes in."""

    def build(parent: QWidget) -> QWidget:
        combo = QComboBox(parent)
        combo.setObjectName("Lectern_TransitionSoundCombo")
        _name(combo, safe_tr("声音:"))
        for code, label in TRANSITION_SOUNDS.items():
            combo.addItem(safe_tr(label), code)

        def sync() -> None:
            trans = _transition(window)
            combo.setEnabled(trans is not None)
            sound = trans.sound if trans is not None else ""
            while combo.count() > len(TRANSITION_SOUNDS):
                combo.removeItem(combo.count() - 1)
            if combo.findData(sound) < 0:
                combo.addItem(sound, sound)  # a sound of the deck's own
            combo.setCurrentIndex(combo.findData(sound))

        combo.currentIndexChanged.connect(
            lambda i: change_transition(window, sound=str(combo.itemData(i) or ""))
        )
        _follow(window, combo, sync)
        return combo

    return build


def install_timing_tools(window: LecternWindow) -> None:
    """Register the commands above on ``window``."""
    register(
        window,
        "animMoreOptions",
        "其他选项...",
        lambda: open_effect_options(window),
        tip="设置所选对象动画效果的方向、数量和计时",
    )


__all__ = [
    "advance_after_box",
    "animation_delay_box",
    "animation_duration_box",
    "animation_start_combo",
    "change_animation",
    "change_transition",
    "cycle_direction",
    "install_timing_tools",
    "open_effect_options",
    "sync_timing",
    "transition_duration_box",
    "transition_sound_combo",
]
