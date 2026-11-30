# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide show presentation and transition animation engine for Lectern."""

from __future__ import annotations

from atboffice.modules.presentation.slideshow.annotation_layer import (
    AnnotationStroke,
    SlideAnnotationOverlay,
)
from atboffice.modules.presentation.slideshow.presenter_view import (
    InkPoint,
    InkStroke,
    InteractiveSlideCanvas,
    PresenterConsole,
    PresenterView,
)
from atboffice.modules.presentation.slideshow.slideshow_view import SlideShowView
from atboffice.modules.presentation.slideshow.transitions import (
    TRANSITION_CATALOGUE,
    SlideTransitionPlayer,
    TransitionEffect,
    get_transition_duration,
    get_transition_name,
    list_transitions,
    render_slide_to_image,
    render_transition_frame,
)

__all__ = [
    "AnnotationStroke",
    "InkPoint",
    "InkStroke",
    "InteractiveSlideCanvas",
    "PresenterConsole",
    "PresenterView",
    "SlideAnnotationOverlay",
    "SlideShowView",
    "SlideTransitionPlayer",
    "TRANSITION_CATALOGUE",
    "TransitionEffect",
    "get_transition_duration",
    "get_transition_name",
    "list_transitions",
    "render_slide_to_image",
    "render_transition_frame",
]
