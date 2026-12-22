# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Fullscreen interactive presentation slideshow viewport for Lectern."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QMenu,
    QMessageBox,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.deck_lists import custom_show_order
from atboffice.modules.presentation.models.slide import Slide, Transition
from atboffice.modules.presentation.slideshow.animations import (
    AnimationStep,
    AnimationStepPlayer,
    FrameState,
    apply_initial_state,
    apply_step_state,
    compile_steps,
)
from atboffice.modules.presentation.slideshow.annotation_layer import SlideAnnotationOverlay
from atboffice.modules.presentation.slideshow.slide_hud import SlideShowHud
from atboffice.modules.presentation.slideshow.transitions import (
    SlideTransitionPlayer,
    get_transition_duration,
    render_slide_to_image,
    render_transition_frame,
)

if TYPE_CHECKING:
    from atboffice.modules.presentation.models.presentation import Presentation


class SlideInkStroke:
    """Freehand ink stroke drawn during slide show."""

    def __init__(
        self,
        points: list[tuple[float, float]] | None = None,
        color: str = "#FF0000",
        alpha: float = 1.0,
        width: float = 3.0,
    ) -> None:
        self.points = points or []
        self.color = color
        self.alpha = alpha
        self.width = width


#: Step number the player reports for an effect started by clicking its trigger.
TRIGGER_STEP = -2


class SlideShowView(QWidget):
    """High-performance double-buffered slide show presentation viewport."""

    slideChanged = Signal(int)
    showEnded = Signal()
    timerTicked = Signal(int)
    inkSaved = Signal()
    slideImageUpdated = Signal(object)

    def __init__(
        self,
        presentation: Presentation,
        start_slide_index: int = 0,
        fullscreen: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        from atboffice.modules.presentation.options import lectern_options

        opts = lectern_options()
        #: Tools > Options > View: slide show behaviour.
        self.end_with_black_slide = bool(opts["end_black_slide"])
        self.popup_menu_on_right_click = bool(opts["popup_menu_click"])
        self.show_popup_menu_button = bool(opts["popup_menu_button"])
        self.presentation = presentation
        self.is_active = True
        self.is_ended = False
        self.blank_color: QColor | str | None = None
        self.goto_buf: str = ""
        self._mouse_down = False
        self._cursor_visible = True
        self.annotation_overlay = SlideAnnotationOverlay(
            slide_w=self.presentation.w,
            slide_h=self.presentation.h,
            parent=self,
        )
        self.annotation_overlay.hide()
        self.ink_strokes: dict[int, list[Any]] = self.annotation_overlay.strokes_map
        self.laser_pos: tuple[float, float] | None = None
        self.pen_tool: str = "arrow"
        show_cfg = getattr(presentation, "show", None)
        self.pen_color: str = getattr(show_cfg, "pen_color", "#FF0000") or "#FF0000"
        self._active_stroke: Any | None = None
        self._last_slide_index: int = max(0, start_slide_index)
        self._hovered_link_shape_id: str | None = None

        # Build slide display order honoring Setup Show range
        total_slides = len(presentation.slides)
        from_s = int(getattr(show_cfg, "from_slide", 0) or 0) if show_cfg else 0
        to_s = int(getattr(show_cfg, "to_slide", 0) or 0) if show_cfg else 0
        custom = custom_show_order(presentation, getattr(show_cfg, "custom_show", "") or "")
        if custom:
            self.order: list[int] = custom
            if start_slide_index not in custom:
                start_slide_index = custom[0]
        elif total_slides > 0 and from_s > 0 and to_s >= from_s:
            lo = max(0, from_s - 1)
            hi = min(total_slides, to_s)
            self.order = list(range(lo, hi)) or list(range(total_slides))
        else:
            self.order = list(range(total_slides))
        if not self.order:
            self.order = [0]

        # Starting position in order
        if start_slide_index in self.order:
            self.slide_pos = self.order.index(start_slide_index)
        elif 0 <= start_slide_index < len(self.order):
            self.slide_pos = start_slide_index
        else:
            self.slide_pos = 0

        # Pre-render cache
        self._cache: dict[int, QImage] = {}

        # 60 FPS Transition Player
        self.transition_player = SlideTransitionPlayer(self)
        self.transition_player.frameChanged.connect(self._on_transition_frame)
        self.transition_player.finished.connect(self._on_transition_finished)
        self._img_prev: QImage | None = None
        self._img_curr: QImage | None = None
        self._active_transition: Transition | None = None

        # Presentation clock & live elapsed timer
        self.elapsed_seconds: int = 0
        self.is_timer_running: bool = True
        self._presentation_timer = QTimer(self)
        self._presentation_timer.setInterval(1000)
        self._presentation_timer.timeout.connect(self._on_presentation_timer_tick)
        self._presentation_timer.start()

        self._presenter_console: Any | None = None

        # Auto-advance timing
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.timeout.connect(self._on_auto_advance)

        # Custom animation stepping engine
        self._anim_player = AnimationStepPlayer(
            slide_w=self.presentation.w,
            slide_h=self.presentation.h,
            parent=self,
        )
        self._anim_player.frameChanged.connect(self._on_custom_anim_frame)
        self._anim_player.stepFinished.connect(self._on_custom_anim_step_finished)
        self._anim_steps: list[AnimationStep] = []
        self._anim_step_idx: int = 0
        self._frame_states: dict[str, FrameState] = {}

        # Idle cursor timer (auto-hide cursor after 3s)
        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(3000)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.timeout.connect(self._on_cursor_idle)

        # Window properties
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

        use_fullscreen = bool(fullscreen and not getattr(show_cfg, "window_mode", False))
        if use_fullscreen:
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            self._move_to_monitor(getattr(show_cfg, "monitor", "") or "")
            self.showFullScreen()
        else:
            self.setWindowFlags(Qt.WindowType.Window)
            self.resize(960, 540)

        # Initialize slide animations and render first slide immediately
        self._media_players: dict[str, Any] = {}
        self._init_current_slide_animations()
        self._load_current_slide_image()
        self._start_slide_media()
        self._start_auto_animations_if_ready()
        self._schedule_auto_advance()
        self._idle_timer.start()

        # Floating interactive HUD at bottom-left
        self.hud = SlideShowHud(presentation=self.presentation, parent=self)
        self.hud.prev_clicked.connect(self.prev_slide)
        self.hud.next_clicked.connect(self.next_slide)
        self.hud.goto_slide_requested.connect(self.goto_slide)
        self.hud.blank_screen_requested.connect(self.toggle_blank)
        self.hud.end_clicked.connect(self.end_show)
        self.hud.pen_mode_changed.connect(self._on_hud_pen_mode_changed)
        self.hud.btn_menu.setVisible(self.show_popup_menu_button)
        self._reposition_hud()
        self.hud.fade_in()

    @property
    def current_slide_index(self) -> int:
        if 0 <= self.slide_pos < len(self.order):
            return self.order[self.slide_pos]
        return 0

    @property
    def current_slide(self) -> Slide | None:
        idx = self.current_slide_index
        if 0 <= idx < len(self.presentation.slides):
            return self.presentation.slides[idx]
        return None

    @property
    def in_transition(self) -> bool:
        return self.transition_player.is_playing

    @in_transition.setter
    def in_transition(self, val: bool) -> None:
        if not val and self.transition_player.is_playing:
            self.transition_player.finish_now()

    def _on_presentation_timer_tick(self) -> None:
        if self.is_active and self.is_timer_running:
            self.elapsed_seconds += 1
            self.timerTicked.emit(self.elapsed_seconds)

    def pause_timer(self) -> None:
        self.is_timer_running = False

    def resume_timer(self) -> None:
        self.is_timer_running = True

    def _move_to_monitor(self, name: str) -> None:
        """Open the show on the screen Set Up > Show On names (this one when it is gone)."""
        screen = next((s for s in QGuiApplication.screens() if s.name() == name), None)
        if screen is not None:
            self.setScreen(screen)
            self.setGeometry(screen.geometry())

    @property
    def render_size(self) -> tuple[int, int]:
        """Pixels a slide is drawn at: the chosen resolution, in the slide's own shape."""
        w, h = max(1.0, float(self.presentation.w)), max(1.0, float(self.presentation.h))
        chosen = getattr(getattr(self.presentation, "show", None), "resolution", "") or ""
        width, _x, height = chosen.partition("x")
        if not (width.isdigit() and height.isdigit()):
            return int(w), int(h)
        scale = min(int(width) / w, int(height) / h)
        return max(1, round(w * scale)), max(1, round(h * scale))

    def reset_timer(self) -> None:
        self.elapsed_seconds = 0
        self.timerTicked.emit(0)

    def get_next_slide_index(self) -> int | None:
        """Return index of next slide in sequence, respecting hidden and loop settings."""
        next_pos = self.slide_pos + 1
        while next_pos < len(self.order):
            s_idx = self.order[next_pos]
            if 0 <= s_idx < len(self.presentation.slides):
                if not self.presentation.slides[s_idx].hidden:
                    return s_idx
            next_pos += 1

        show_cfg = getattr(self.presentation, "show", None)
        if (getattr(show_cfg, "loop", False) or getattr(show_cfg, "kiosk", False)) and len(
            self.order
        ) > 0:
            loop_pos = 0
            while loop_pos < len(self.order):
                s_idx = self.order[loop_pos]
                if 0 <= s_idx < len(self.presentation.slides):
                    if not self.presentation.slides[s_idx].hidden:
                        return s_idx
                loop_pos += 1

        return None

    # --------------------------------------------------------------------------
    # Image Caching & Slide Loading
    # --------------------------------------------------------------------------

    def _get_slide_image(self, slide_idx: int) -> QImage:
        if slide_idx in self._cache:
            return self._cache[slide_idx]
        if 0 <= slide_idx < len(self.presentation.slides):
            slide = self.presentation.slides[slide_idx]
            img = render_slide_to_image(
                slide,
                self.presentation,
                *self.render_size,
            )
            self._cache[slide_idx] = img
            return img

        # Fallback empty image
        img = QImage(
            *self.render_size,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        img.fill(QColor("#FFFFFF"))
        return img

    def _load_current_slide_image(self) -> None:
        slide = self.current_slide
        if slide:
            self._img_curr = render_slide_to_image(
                slide,
                self.presentation,
                *self.render_size,
                frame_states=self._frame_states or None,
            )
        else:
            self._img_curr = self._get_slide_image(self.current_slide_index)

        if hasattr(self, "hud"):
            self.hud.update_slide_context(
                self.current_slide_index, len(self.order), self.presentation
            )
        if self._img_curr is not None:
            self.slideImageUpdated.emit(self._img_curr)

    def _init_current_slide_animations(self) -> None:
        """Compile and set initial state for current slide animations."""
        self._anim_player.stop()
        #: Effects waiting for a click on a shape, and how many of its steps have played.
        self._trigger_steps: dict[str, list[AnimationStep]] = {}
        self._trigger_done: dict[str, int] = {}
        slide = self.current_slide
        no_anim = bool(getattr(getattr(self.presentation, "show", None), "no_anim", False))
        if slide and slide.animations and not no_anim:
            self._anim_steps = compile_steps(
                slide, self.presentation.w, self.presentation.h, no_anim=no_anim
            )
            self._anim_step_idx = 0
            self._frame_states = apply_initial_state(self._anim_steps)
            size = (self.presentation.w, self.presentation.h)
            for sid in dict.fromkeys(a.trigger_sid for a in slide.animations if a.trigger_sid):
                steps = compile_steps(slide, *size, trigger_sid=sid)
                self._trigger_steps[sid] = steps
                for key, state in apply_initial_state(steps).items():
                    self._frame_states.setdefault(key, state)
        else:
            self._anim_steps = []
            self._anim_step_idx = 0
            self._frame_states = {}

    def _start_auto_animations_if_ready(self) -> None:
        """Auto-start step-0 animations configured With/After Previous when ready."""
        if (
            not self.in_transition
            and self._anim_steps
            and self._anim_step_idx == 0
            and self._anim_steps[0].is_auto
            and not self._anim_player.is_playing
        ):
            self._play_current_anim_step()

    def _play_current_anim_step(self) -> None:
        """Play the current build animation step."""
        if not self._anim_steps or self._anim_step_idx >= len(self._anim_steps):
            return
        step = self._anim_steps[self._anim_step_idx]
        slide = self.current_slide
        bounds_map: dict[str, QRectF] = {}
        if slide:
            for s in slide.shapes:
                bounds_map[s.id] = QRectF(s.x, s.y, s.w, s.h)
        self._anim_player.play(step, self._anim_step_idx, self._frame_states, bounds_map)

    def _on_custom_anim_frame(self, states: dict) -> None:
        """Receive updated frame states from 60 FPS animation player."""
        self._frame_states.update(states)
        self._load_current_slide_image()
        self.update()

    def _play_trigger_at(self, pt: tuple[float, float]) -> bool:
        """Play the next step of the shape under ``pt`` when it starts effects."""
        slide = self.current_slide
        if slide is None or not self._trigger_steps:
            return False
        px, py = pt
        for sh in reversed(slide.shapes):
            steps = self._trigger_steps.get(sh.id)
            if not steps or not (sh.x <= px <= sh.x + sh.w and sh.y <= py <= sh.y + sh.h):
                continue
            if self._anim_player.is_playing:
                self._anim_player.finish_now()
            done = self._trigger_done.get(sh.id, 0)
            if done >= len(steps):  # played through: a click starts over
                done = 0
                self._frame_states.update(apply_initial_state(steps))
            self._trigger_done[sh.id] = done + 1
            bounds = {s.id: QRectF(s.x, s.y, s.w, s.h) for s in slide.shapes}
            self._anim_player.play(steps[done], TRIGGER_STEP, self._frame_states, bounds)
            return True
        return False

    def _on_custom_anim_step_finished(self, step_idx: int) -> None:
        """Handle completion of an animation step and auto-chain subsequent steps."""
        if step_idx == TRIGGER_STEP:
            return
        self._anim_step_idx = step_idx + 1
        if self._anim_step_idx < len(self._anim_steps):
            next_step = self._anim_steps[self._anim_step_idx]
            if next_step.is_auto:
                self._play_current_anim_step()

    # --------------------------------------------------------------------------
    # Navigation Methods
    # --------------------------------------------------------------------------

    def next_slide(self) -> None:
        """Advance to next slide, complete transition, trigger animation step, or unblank."""
        if not self.is_active:
            return

        # 1. If screen is blanked, restore it
        if self.blank_color is not None:
            self.blank_color = None
            self.update()
            return

        # 2. If already at end-screen, exit show
        if self.is_ended:
            self.end_show()
            return

        # 3. If transition currently playing, finish it immediately
        if self.in_transition:
            self.finish_transition_now()
            return

        # 4. If an animation is currently actively playing, finish it immediately
        if self._anim_player.is_playing:
            self._anim_player.finish_now()
            return

        # 5. If there are animation steps remaining on this slide, play next step!
        if self._anim_steps and self._anim_step_idx < len(self._anim_steps):
            self._play_current_anim_step()
            return

        # 6. Find next non-hidden slide
        next_pos = self.slide_pos + 1
        while next_pos < len(self.order):
            s_idx = self.order[next_pos]
            if 0 <= s_idx < len(self.presentation.slides):
                if not self.presentation.slides[s_idx].hidden:
                    break
            next_pos += 1

        # 7. Check if past end
        if next_pos >= len(self.order):
            show_cfg = getattr(self.presentation, "show", None)
            if getattr(show_cfg, "loop", False) or getattr(show_cfg, "kiosk", False):
                # Wrap to beginning
                loop_pos = 0
                while loop_pos < len(self.order) - 1:
                    s_idx = self.order[loop_pos]
                    if (
                        0 <= s_idx < len(self.presentation.slides)
                        and not self.presentation.slides[s_idx].hidden
                    ):
                        break
                    loop_pos += 1
                self._transition_to_pos(loop_pos)
            elif not self.end_with_black_slide:
                self.end_show()
            else:
                self.is_ended = True
                self._auto_timer.stop()
                self.update()
            return

        self._transition_to_pos(next_pos)

    def prev_slide(self) -> None:
        """Return to previous slide, rewind animation step, or unblank."""
        if not self.is_active:
            return

        if self.blank_color is not None:
            self.blank_color = None
            self.update()
            return

        if self.is_ended:
            self.is_ended = False
            self.update()
            return

        # A press during a transition only completes it, as Next does.
        if self.in_transition:
            self.finish_transition_now()
            return

        # Rewind animation step if any step has been played
        if self._anim_steps and self._anim_step_idx > 0:
            self._anim_player.stop()
            self._anim_step_idx -= 1
            slide = self.current_slide
            bounds_map = {s.id: QRectF(s.x, s.y, s.w, s.h) for s in slide.shapes} if slide else {}
            self._frame_states = apply_step_state(
                self._anim_steps,
                self._anim_step_idx,
                bounds_map,
                self.presentation.w,
                self.presentation.h,
            )
            self._load_current_slide_image()
            self.update()
            return

        prev_pos = self.slide_pos - 1
        while prev_pos >= 0:
            s_idx = self.order[prev_pos]
            if 0 <= s_idx < len(self.presentation.slides):
                if not self.presentation.slides[s_idx].hidden:
                    break
            prev_pos -= 1

        if prev_pos < 0:
            return

        self._transition_to_pos(prev_pos)

    def goto_slide(self, slide_index: int) -> None:
        """Directly jump to a specified slide index."""
        if not self.is_active:
            return
        if slide_index in self.order:
            pos = self.order.index(slide_index)
            self._transition_to_pos(pos)

    def _is_shown_pos(self, pos: int) -> bool:
        s_idx = self.order[pos]
        slides = self.presentation.slides
        return 0 <= s_idx < len(slides) and not slides[s_idx].hidden

    def first_slide(self) -> None:
        """Jump to the first slide that is not hidden (Home)."""
        if not self.order:
            return
        pos = next((p for p in range(len(self.order)) if self._is_shown_pos(p)), 0)
        self._transition_to_pos(pos)

    def last_slide(self) -> None:
        """Jump to the last slide that is not hidden (End)."""
        if not self.order:
            return
        last = len(self.order) - 1
        pos = next((p for p in range(last, -1, -1) if self._is_shown_pos(p)), last)
        self._transition_to_pos(pos)

    def _stop_slide_media(self, release_all: bool = False) -> None:
        """Stop or release active media players on slide exit / show end."""
        slide = self.current_slide
        for sid, player in list(self._media_players.items()):
            pb = getattr(getattr(player, "media_item", None), "playback", None)
            if not release_all and pb and getattr(pb, "play_across_slides", False):
                continue
            player.release()
            self._media_players.pop(sid, None)
        if release_all and slide is not None:
            for player in list(self._media_players.values()):
                player.release()
            self._media_players.clear()

    def _start_slide_media(self) -> None:
        """Start any audio/video shapes configured for auto-play on the active slide."""
        from atboffice.modules.presentation.views.media_playback import MediaPlayback

        slide = self.current_slide
        if slide is None:
            return
        for sh in slide.shapes:
            mi = getattr(sh, "media_item", None)
            if mi is None or not (getattr(mi, "is_audio", False) or getattr(mi, "is_video", False)):
                continue
            pb = getattr(mi, "playback", None)
            if pb and getattr(pb, "auto_play", False):
                player = self._media_players.get(sh.id)
                if player is None:
                    player = MediaPlayback(mi, self.update, self, presentation=self.presentation)
                    self._media_players[sh.id] = player
                player.play()

    def _toggle_media_at(self, pt: tuple[float, float]) -> bool:
        """Toggle play/pause if click hits a media shape on the current slide."""
        from atboffice.modules.presentation.views.media_playback import MediaPlayback

        slide = self.current_slide
        if slide is None:
            return False
        px, py = pt
        for sh in reversed(slide.shapes):
            mi = getattr(sh, "media_item", None)
            if mi is None or not (getattr(mi, "is_audio", False) or getattr(mi, "is_video", False)):
                continue
            if sh.x <= px <= sh.x + sh.w and sh.y <= py <= sh.y + sh.h:
                player = self._media_players.get(sh.id)
                if player is None:
                    player = MediaPlayback(mi, self.update, self, presentation=self.presentation)
                    self._media_players[sh.id] = player
                    player.play()
                else:
                    q_player = getattr(player, "player", None)
                    q_state = getattr(q_player, "playbackState", lambda: None)()
                    playing_enum = getattr(
                        getattr(q_player, "PlaybackState", None),
                        "PlayingState",
                        None,
                    )
                    if playing_enum is not None and q_state == playing_enum:
                        player.pause()
                    else:
                        player.play()
                self.update()
                return True
        return False

    def _transition_to_pos(self, new_pos: int) -> None:
        """Transition from current slide to new_pos."""
        self._stop_slide_media(release_all=False)
        self._auto_timer.stop()
        self._anim_player.stop()
        old_idx = self.current_slide_index
        if old_idx != new_pos:
            self._last_slide_index = old_idx
        self.slide_pos = new_pos
        new_idx = self.current_slide_index
        self.is_ended = False
        self._hovered_link_shape_id = None
        if hasattr(self, "annotation_overlay"):
            self.annotation_overlay.set_slide_index(new_idx)

        self._img_prev = self._img_curr or self._get_slide_image(old_idx)
        self._init_current_slide_animations()
        self._load_current_slide_image()
        self._start_slide_media()

        # Get transition definition
        slide = self.current_slide
        trans = slide.transition if slide else Transition()
        dur = get_transition_duration(trans)

        if trans.type != "none" and dur > 0:
            self._active_transition = trans
            self.transition_player.play(trans, dur)
        else:
            self._active_transition = None
            self._img_prev = None
            self.update()
            self._start_auto_animations_if_ready()
            self._schedule_auto_advance()

        self.slideChanged.emit(new_idx)

    def finish_transition_now(self) -> None:
        """Instantly complete the active transition animation."""
        if self.transition_player.is_playing:
            self.transition_player.finish_now()
        else:
            self._img_prev = None
            self.update()
            self._start_auto_animations_if_ready()
            self._schedule_auto_advance()

    def _on_transition_frame(self, progress: float) -> None:
        """Advance transition animation frame from 60 FPS player."""
        self.update()

    def _on_transition_finished(self) -> None:
        """Invoked when slide transition finishes."""
        self._img_prev = None
        self.update()
        self._start_auto_animations_if_ready()
        self._schedule_auto_advance()

    def _schedule_auto_advance(self) -> None:
        """Schedule automatic slide transition if configured and timings enabled."""
        show_cfg = getattr(self.presentation, "show", None)
        if show_cfg is not None and not getattr(show_cfg, "use_timings", True):
            return
        slide = self.current_slide
        if slide and slide.transition and slide.transition.after is not None:
            if slide.transition.after > 0:
                self._auto_timer.start(int(slide.transition.after * 1000.0))

    def _on_auto_advance(self) -> None:
        """Triggered when auto advance timer expires."""
        if self.is_active and not self.is_ended and not self.in_transition:
            self.next_slide()

    def toggle_blank(self, color: str | QColor) -> None:
        """Toggle blank screen (e.g. '#000000', '#FFFFFF', or QColor)."""
        target = QColor(color) if isinstance(color, str) else color
        bc = self.blank_color
        current = QColor(bc) if isinstance(bc, str) else bc
        if current is not None and current == target:
            self.blank_color = None
        else:
            self.blank_color = target
        self.update()

    def show_presenter_view(self) -> Any:
        """Open or activate the Presenter View console synchronized with this slideshow."""
        from atboffice.modules.presentation.slideshow.presenter_view import PresenterConsole

        if self._presenter_console is not None:
            self._presenter_console.show()
            self._presenter_console.raise_()
            self._presenter_console.activateWindow()
            return self._presenter_console

        self._presenter_console = PresenterConsole(
            presentation=self.presentation,
            start_slide_index=self.current_slide_index,
            audience_view=self,
        )
        self._presenter_console.show()
        return self._presenter_console

    def end_show(self, prompt_ink: bool = True, keep_ink: bool = False) -> None:
        """Close slide show view and exit presentation mode."""
        if not self.is_active:
            return
        self.is_active = False

        has_ink = any(len(strokes) > 0 for strokes in self.ink_strokes.values())
        if prompt_ink and has_ink:
            res = QMessageBox.question(
                self,
                safe_tr("保留墨迹批注"),
                safe_tr("是否保留墨迹批注？"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            keep_ink = res == QMessageBox.StandardButton.Yes

        saved_any = False
        if keep_ink and has_ink:
            from atboffice.modules.presentation.views.slide_renderer import build_ink_shape

            for s_idx, strokes in list(self.ink_strokes.items()):
                if 0 <= s_idx < len(self.presentation.slides):
                    slide = self.presentation.slides[s_idx]
                    for stroke in strokes:
                        ink_shape = build_ink_shape(stroke, s_idx, len(slide.shapes))
                        if ink_shape is not None:
                            slide.shapes.append(ink_shape)
                            saved_any = True
            self.ink_strokes.clear()

        self._stop_slide_media(release_all=True)
        self.transition_player.stop()
        self._anim_player.stop()
        self._auto_timer.stop()
        self._idle_timer.stop()
        self._presentation_timer.stop()
        if saved_any:
            self.inkSaved.emit()
        self.showEnded.emit()
        if self._presenter_console is not None:
            console = self._presenter_console
            self._presenter_console = None
            console.close()
        self.close()

    # --------------------------------------------------------------------------
    # Mouse & Keyboard Event Handlers
    # --------------------------------------------------------------------------

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        text = event.text()

        # Direct number navigation
        if text.isdigit():
            self.goto_buf += text
            self.update()
            event.accept()
            return

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.goto_buf:
                target_slide_1based = int(self.goto_buf)
                self.goto_buf = ""
                # Convert 1-based slide number to 0-based index
                self.goto_slide(target_slide_1based - 1)
                event.accept()
                return

        if self.goto_buf and key not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.goto_buf = ""
            self.update()

        # Navigation shortcuts
        mod = event.modifiers()
        if mod & Qt.KeyboardModifier.ControlModifier:
            if key in (Qt.Key.Key_A,):
                event.accept()
                self._on_hud_pen_mode_changed("arrow", self.pen_color)
                return
            elif key in (Qt.Key.Key_P,):
                event.accept()
                self._on_hud_pen_mode_changed("pen", self.pen_color)
                return
            elif key in (Qt.Key.Key_L,):
                event.accept()
                self._on_hud_pen_mode_changed("laser", self.pen_color)
                return
            elif key in (Qt.Key.Key_E,):
                event.accept()
                self._on_hud_pen_mode_changed("eraser", self.pen_color)
                return
            elif key in (Qt.Key.Key_H,):
                event.accept()
                self.setCursor(Qt.CursorShape.BlankCursor)
                self._cursor_visible = False
                return

        if key in (Qt.Key.Key_E,) and not (mod & Qt.KeyboardModifier.ControlModifier):
            event.accept()
            self.ink_strokes[self.current_slide_index] = []
            if hasattr(self, "annotation_overlay"):
                self.annotation_overlay.clear_slide_ink(self.current_slide_index)
            self.update()
            return

        if key in (
            Qt.Key.Key_Right,
            Qt.Key.Key_Down,
            Qt.Key.Key_PageDown,
            Qt.Key.Key_Space,
            Qt.Key.Key_N,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            event.accept()
            self.next_slide()
            return

        if key in (
            Qt.Key.Key_Left,
            Qt.Key.Key_Up,
            Qt.Key.Key_PageUp,
            Qt.Key.Key_Backspace,
            Qt.Key.Key_P,
        ):
            event.accept()
            self.prev_slide()
            return

        if key == Qt.Key.Key_Home:
            event.accept()
            self.first_slide()
            return

        if key == Qt.Key.Key_End:
            event.accept()
            self.last_slide()
            return

        if key in (Qt.Key.Key_B, Qt.Key.Key_Period):
            event.accept()
            self.toggle_blank("#000000")
            return

        if key in (Qt.Key.Key_W, Qt.Key.Key_Comma):
            event.accept()
            self.toggle_blank("#FFFFFF")
            return

        if key == Qt.Key.Key_Escape:
            event.accept()
            self.end_show()
            return

        super().keyPressEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._reposition_hud()

    def _reposition_hud(self) -> None:
        if hasattr(self, "hud"):
            self.hud.move(24, max(10, self.height() - self.hud.height() - 24))

    def _on_hud_pen_mode_changed(self, tool: str, color: str) -> None:
        self.pen_tool = tool
        self.pen_color = color
        if hasattr(self, "annotation_overlay"):
            self.annotation_overlay.set_mode(tool, color=color)
        if tool == "clear":
            self.ink_strokes[self.current_slide_index] = []
            self.pen_tool = "arrow"
            self.laser_pos = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        elif tool in ("pen", "highlighter"):
            self.laser_pos = None
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif tool == "laser":
            self.setCursor(Qt.CursorShape.BlankCursor)
        elif tool == "eraser":
            self.laser_pos = None
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:  # "arrow"
            self.laser_pos = None
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def _map_to_slide_coords(self, pos: Any) -> tuple[float, float] | None:
        vw, vh = float(self.width()), float(self.height())
        pw = max(100.0, float(self.presentation.w))
        ph = max(100.0, float(self.presentation.h))
        scale = min(vw / pw, vh / ph)
        if scale <= 0:
            return None
        sw, sh = pw * scale, ph * scale
        ox = (vw - sw) / 2.0
        oy = (vh - sh) / 2.0
        x = (pos.x() - ox) / scale
        y = (pos.y() - oy) / scale
        if 0 <= x <= pw and 0 <= y <= ph:
            return (x, y)
        return None

    def _erase_stroke_at(self, pt: tuple[float, float]) -> None:
        strokes = self.ink_strokes.get(self.current_slide_index, [])
        px, py = pt
        for stroke in list(strokes):
            for sx, sy in getattr(stroke, "points", []):
                if (sx - px) ** 2 + (sy - py) ** 2 < 400:
                    strokes.remove(stroke)
                    self.update()
                    return

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._reset_cursor_idle()
        if event.button() == Qt.MouseButton.LeftButton:
            if self.pen_tool in ("pen", "highlighter"):
                pt = self._map_to_slide_coords(event.position())
                if pt:
                    alpha = 0.5 if self.pen_tool == "highlighter" else 1.0
                    width = 16.0 if self.pen_tool == "highlighter" else 3.0
                    stroke = SlideInkStroke(
                        points=[pt], color=self.pen_color, alpha=alpha, width=width
                    )
                    if self.current_slide_index not in self.ink_strokes:
                        self.ink_strokes[self.current_slide_index] = []
                    self.ink_strokes[self.current_slide_index].append(stroke)
                    self._active_stroke = stroke
                    self._mouse_down = True
                    self.update()
                    event.accept()
                    return
            elif self.pen_tool == "laser":
                pt = self._map_to_slide_coords(event.position())
                if pt:
                    self.laser_pos = pt
                    if hasattr(self, "annotation_overlay"):
                        self.annotation_overlay.laser_pos = pt
                    self.setCursor(Qt.CursorShape.BlankCursor)
                    self.update()
                    event.accept()
                    return
            elif self.pen_tool == "eraser":
                pt = self._map_to_slide_coords(event.position())
                if pt:
                    self._erase_stroke_at(pt)
                    event.accept()
                    return
            self._mouse_down = True
            event.accept()
        else:
            super().mousePressEvent(event)

    def _find_interactive_shape_at(
        self, pt: tuple[float, float], event_kind: str = "click"
    ) -> Any | None:
        slide = self.current_slide
        if slide is None:
            return None
        px, py = pt
        for sh in reversed(slide.shapes):
            if not (sh.x <= px <= sh.x + sh.w and sh.y <= py <= sh.y + sh.h):
                continue
            link = getattr(sh, "link", None)
            if not isinstance(link, dict) or not link:
                continue
            actions = link.get("actions")
            if isinstance(actions, dict):
                act = actions.get(event_kind)
                if isinstance(act, dict) and not act.get("none", True) and act.get("action"):
                    return sh
            if event_kind == "click" and link.get("url"):
                return sh
        return None

    def _run_action_entry(self, entry: dict[str, Any]) -> bool:
        act = str(entry.get("action", "") or "")
        if act == "next":
            if self.slide_pos + 1 < len(self.order):
                self._transition_to_pos(self.slide_pos + 1)
            else:
                self.next_slide()
            return True
        if act == "prev":
            self.prev_slide()
            return True
        if act == "first" and self.order:
            self.goto_slide(self.order[0])
            return True
        if act == "last" and self.order:
            self.goto_slide(self.order[-1])
            return True
        if act == "lastViewed":
            self.goto_slide(self._last_slide_index)
            return True
        if act == "end":
            self.end_show()
            return True
        if act == "slide":
            target_id = entry.get("slide")
            for idx, s in enumerate(self.presentation.slides):
                if s.id == target_id or str(idx + 1) == str(target_id):
                    self.goto_slide(idx)
                    return True
            if isinstance(target_id, int) and 0 <= target_id < len(self.presentation.slides):
                self.goto_slide(target_id)
                return True
        if act == "url":
            url = str(entry.get("url", "") or "").strip()
            if url:
                QDesktopServices.openUrl(QUrl(url))
                return True
        return False

    def _execute_shape_action(self, pt: tuple[float, float], event_kind: str = "click") -> bool:
        sh = self._find_interactive_shape_at(pt, event_kind)
        if sh is None:
            return False
        link = sh.link or {}
        actions = link.get("actions")
        if isinstance(actions, dict):
            entry = actions.get(event_kind)
            if isinstance(entry, dict) and not entry.get("none", True):
                if self._run_action_entry(entry):
                    return True
        if event_kind == "click" and link.get("url"):
            raw = str(link["url"]).strip()
            if raw.startswith("#slide:") or raw.startswith("slide:"):
                raw_num = raw.split(":", 1)[1].strip()
                if raw_num.isdigit():
                    self.goto_slide(max(0, int(raw_num) - 1))
                    return True
            QDesktopServices.openUrl(QUrl(raw))
            return True
        return False

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._active_stroke is not None:
            self._active_stroke = None
            self._mouse_down = False
            event.accept()
            return
        if self._mouse_down and event.button() == Qt.MouseButton.LeftButton:
            self._mouse_down = False
            event.accept()
            if self.pen_tool == "arrow":
                pt = self._map_to_slide_coords(event.position())
                if pt is not None:
                    if self._play_trigger_at(pt) or self._toggle_media_at(pt):
                        return
                    if self._execute_shape_action(pt, "click"):
                        return
                show_cfg = getattr(self.presentation, "show", None)
                if show_cfg is not None and getattr(show_cfg, "kiosk", False):
                    return
                self.next_slide()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        self._reset_cursor_idle()
        delta = event.angleDelta().y()
        if delta < 0:
            self.next_slide()
        elif delta > 0:
            self.prev_slide()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._reset_cursor_idle()
        pos = event.position().toPoint()
        if pos.x() < 300 and pos.y() > self.height() - 140:
            if hasattr(self, "hud"):
                self.hud.fade_in()

        if self.pen_tool == "laser":
            pt = self._map_to_slide_coords(event.position())
            if pt:
                self.laser_pos = pt
                if hasattr(self, "annotation_overlay"):
                    self.annotation_overlay.laser_pos = pt
                self.setCursor(Qt.CursorShape.BlankCursor)
                self.update()
                event.accept()
                return

        if self.pen_tool == "eraser" and (event.buttons() & Qt.MouseButton.LeftButton):
            pt = self._map_to_slide_coords(event.position())
            if pt:
                self._erase_stroke_at(pt)
                event.accept()
                return

        if self._mouse_down and self._active_stroke is not None:
            pt = self._map_to_slide_coords(event.position())
            if pt:
                self._active_stroke.points.append(pt)
                self.update()
                event.accept()
                return

        if self.pen_tool == "arrow":
            pt = self._map_to_slide_coords(event.position())
            if pt is not None:
                hover_sh = self._find_interactive_shape_at(pt, "hover")
                click_sh = hover_sh or self._find_interactive_shape_at(pt, "click")
                self.setCursor(
                    Qt.CursorShape.PointingHandCursor if click_sh else Qt.CursorShape.ArrowCursor
                )
                hid = hover_sh.id if hover_sh is not None else None
                if hid != self._hovered_link_shape_id:
                    self._hovered_link_shape_id = hid
                    if hover_sh is not None:
                        self._execute_shape_action(pt, "hover")
            else:
                self._hovered_link_shape_id = None
                self.setCursor(Qt.CursorShape.ArrowCursor)

        super().mouseMoveEvent(event)

    def _reset_cursor_idle(self) -> None:
        if self.pen_tool == "laser":
            self.setCursor(Qt.CursorShape.BlankCursor)
            self._cursor_visible = True
        else:
            if not self._cursor_visible:
                if self.pen_tool in ("pen", "highlighter"):
                    self.setCursor(Qt.CursorShape.CrossCursor)
                elif self.pen_tool == "eraser":
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    self.setCursor(Qt.CursorShape.ArrowCursor)
                self._cursor_visible = True
                self.update()
        self._idle_timer.start()

    def _on_cursor_idle(self) -> None:
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._cursor_visible = False
        self.update()

    # --------------------------------------------------------------------------
    # Right-Click Context Menu
    # --------------------------------------------------------------------------

    def create_context_menu(self) -> QMenu:
        """Construct the standard PowerPoint slide show context menu."""
        menu = QMenu(self)

        act_next = menu.addAction(safe_tr("下一页 (&N)"))
        act_next.triggered.connect(self.next_slide)

        act_prev = menu.addAction(safe_tr("上一页 (&P)"))
        act_prev.triggered.connect(self.prev_slide)

        menu.addSeparator()

        # Pointer options submenu
        menu_pointer = menu.addMenu(safe_tr("指针选项 (&O)"))
        act_arr = menu_pointer.addAction(safe_tr("箭头 (&A)"))
        act_arr.triggered.connect(lambda: self._on_hud_pen_mode_changed("arrow", self.pen_color))
        act_pen = menu_pointer.addAction(safe_tr("圆珠笔 (&P)"))
        act_pen.triggered.connect(lambda: self._on_hud_pen_mode_changed("pen", self.pen_color))
        act_hl = menu_pointer.addAction(safe_tr("荧光笔 (&H)"))
        act_hl.triggered.connect(
            lambda: self._on_hud_pen_mode_changed("highlighter", self.pen_color)
        )
        act_laser = menu_pointer.addAction(safe_tr("激光笔 (&L)"))
        act_laser.triggered.connect(lambda: self._on_hud_pen_mode_changed("laser", self.pen_color))
        act_er = menu_pointer.addAction(safe_tr("橡皮擦 (&E)"))
        act_er.triggered.connect(lambda: self._on_hud_pen_mode_changed("eraser", self.pen_color))
        act_clr = menu_pointer.addAction(safe_tr("清除所有墨迹 (&K)"))
        act_clr.triggered.connect(lambda: self._on_hud_pen_mode_changed("clear", self.pen_color))

        menu.addSeparator()

        # Go to slide submenu
        menu_goto = menu.addMenu(safe_tr("定位到幻灯片 (&G)"))
        for idx in self.order:
            if idx < len(self.presentation.slides):
                s = self.presentation.slides[idx]
                title = f"{idx + 1}. {safe_tr('幻灯片')} {idx + 1}"
                if s.shapes and s.shapes[0].text and not s.shapes[0].text.is_empty():
                    first_line = s.shapes[0].text.plain_text.splitlines()[0][:30]
                    title = f"{idx + 1}. {first_line}"
                act_s = menu_goto.addAction(title)
                act_s.triggered.connect(lambda checked=False, target=idx: self.goto_slide(target))

        # Screen submenu
        menu_screen = menu.addMenu(safe_tr("屏幕 (&S)"))
        act_black = menu_screen.addAction(safe_tr("黑屏 (&B)"))
        act_black.triggered.connect(lambda: self.toggle_blank("#000000"))

        act_white = menu_screen.addAction(safe_tr("白屏 (&W)"))
        act_white.triggered.connect(lambda: self.toggle_blank("#FFFFFF"))

        menu.addSeparator()

        act_presenter = menu.addAction(safe_tr("显示演讲者视图 (&V)"))
        act_presenter.triggered.connect(self.show_presenter_view)

        act_end = menu.addAction(safe_tr("结束放映 (&E)"))
        act_end.triggered.connect(self.end_show)

        return menu

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if not self.popup_menu_on_right_click:
            # As in PowerPoint, a right-click then goes back one step.
            self.prev_slide()
            event.accept()
            return
        menu = self.create_context_menu()
        menu.exec_(event.globalPos())
        event.accept()

    # --------------------------------------------------------------------------
    # Painting & Double-Buffered Blit
    # --------------------------------------------------------------------------

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

            vw, vh = float(self.width()), float(self.height())
            pw = max(100.0, float(self.presentation.w))
            ph = max(100.0, float(self.presentation.h))

            # 1. Fill entire window background with black letterbox
            painter.fillRect(QRectF(0, 0, vw, vh), QColor("#000000"))

            # 2. Aspect-ratio letterbox calculation
            scale = min(vw / pw, vh / ph)
            sw, sh = pw * scale, ph * scale
            ox = (vw - sw) / 2.0
            oy = (vh - sh) / 2.0
            stage_rect = QRectF(ox, oy, sw, sh)

            # 3. Check special display states
            if self.is_ended:
                painter.fillRect(stage_rect, QColor("#111111"))
                painter.setPen(QColor("#FFFFFF"))
                font = QFont("Arial", max(12, int(20 * scale)))
                painter.setFont(font)
                painter.drawText(
                    stage_rect,
                    Qt.AlignmentFlag.AlignCenter,
                    safe_tr("放映结束，单击鼠标退出。"),
                )
                return

            if self.blank_color is not None:
                bc = (
                    QColor(self.blank_color)
                    if isinstance(self.blank_color, str)
                    else self.blank_color
                )
                painter.fillRect(stage_rect, bc)
                return

            # 4. Render transition frame or current slide
            if self.in_transition and self._img_prev and self._img_curr:
                progress = self.transition_player.progress

                # Render transition onto an offscreen buffer at stage size
                frame_img = QImage(int(sw), int(sh), QImage.Format.Format_ARGB32_Premultiplied)
                frame_img.fill(QColor("#000000"))
                p_trans = QPainter(frame_img)
                try:
                    p_trans.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    p_trans.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                    render_transition_frame(
                        p_trans,
                        self._img_prev,
                        self._img_curr,
                        self._active_transition,
                        progress,
                        int(sw),
                        int(sh),
                    )
                finally:
                    p_trans.end()

                painter.drawImage(stage_rect, frame_img)
            elif self._img_curr:
                painter.drawImage(stage_rect, self._img_curr)

            # Draw active live video frames over their shape bounds
            slide = self.current_slide
            if slide is not None and getattr(self, "_media_players", None):
                sx_s = sw / pw
                sy_s = sh / ph
                for sh_m in slide.shapes:
                    mp = self._media_players.get(sh_m.id)
                    frame = getattr(mp, "current_frame", None) if mp is not None else None
                    if frame is not None and not frame.isNull():
                        v_rect = QRectF(
                            ox + sh_m.x * sx_s, oy + sh_m.y * sy_s, sh_m.w * sx_s, sh_m.h * sy_s
                        )
                        painter.drawImage(v_rect, frame)

            # Draw ink annotation strokes for current slide
            strokes = self.ink_strokes.get(self.current_slide_index, [])
            if strokes:
                scale_x = sw / pw
                scale_y = sh / ph
                for stroke in strokes:
                    pts = getattr(stroke, "points", [])
                    if len(pts) < 2:
                        continue
                    color_str = getattr(stroke, "color", "#FF0000")
                    alpha = float(getattr(stroke, "alpha", 1.0))
                    width = float(getattr(stroke, "width", 3.0)) * scale
                    qcolor = QColor(color_str)
                    qcolor.setAlphaF(min(1.0, max(0.0, alpha)))
                    pen = QPen(qcolor, max(1.0, width))
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(pen)
                    path = QPainterPath()
                    first = True
                    for px, py in pts:
                        sx = ox + px * scale_x
                        sy = oy + py * scale_y
                        if first:
                            path.moveTo(sx, sy)
                            first = False
                        else:
                            path.lineTo(sx, sy)
                    painter.drawPath(path)

            # Draw laser pointer if active
            if self.laser_pos is not None:
                lx, ly = self.laser_pos
                scale_x = sw / pw
                scale_y = sh / ph
                sx = ox + lx * scale_x
                sy = oy + ly * scale_y
                halo_rad = 16.0 * scale
                gradient = QRadialGradient(sx, sy, halo_rad)
                gradient.setColorAt(0.0, QColor(255, 30, 30, 220))
                gradient.setColorAt(0.4, QColor(255, 50, 50, 140))
                gradient.setColorAt(1.0, QColor(255, 50, 50, 0))
                painter.setBrush(gradient)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(sx, sy), halo_rad, halo_rad)

                core_rad = 4.0 * scale
                painter.setBrush(QColor(255, 255, 255, 240))
                painter.drawEllipse(QPointF(sx, sy), core_rad, core_rad)

            # 5. On-screen Goto Overlay ("定位到幻灯片: 2")
            if self.goto_buf:
                overlay_text = f"{safe_tr('定位到幻灯片:')} {self.goto_buf}"
                box_w = max(200.0, 150.0 * scale)
                box_h = max(40.0, 36.0 * scale)
                overlay_rect = QRectF((vw - box_w) / 2.0, vh - box_h - 40.0, box_w, box_h)
                painter.fillRect(overlay_rect, QColor(0, 0, 0, 180))
                painter.setPen(QPen(QColor("#FFFFFF"), 1.0))
                painter.drawRect(overlay_rect)
                font = QFont("Arial", max(10, int(14 * scale)))
                painter.setFont(font)
                painter.drawText(overlay_rect, Qt.AlignmentFlag.AlignCenter, overlay_text)

        finally:
            painter.end()

    def retranslate_ui(self) -> None:
        """Update window title and UI strings."""
        self.setWindowTitle(safe_tr("幻灯片放映"))
        if hasattr(self, "hud"):
            self.hud.retranslate_ui()
        self.update()
