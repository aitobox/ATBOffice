# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Presentation task panes package for Lectern."""

from atboffice.modules.presentation.panes.animation_schemes_pane import AnimationSchemesPane
from atboffice.modules.presentation.panes.color_schemes_pane import ColorSchemesPane
from atboffice.modules.presentation.panes.slide_design_pane import SlideDesignPane
from atboffice.modules.presentation.panes.slide_layout_pane import SlideLayoutPane
from atboffice.modules.presentation.panes.smartart_pane import SmartArtPane, SmartArtTextPane

__all__ = [
    "SlideLayoutPane",
    "SlideDesignPane",
    "ColorSchemesPane",
    "AnimationSchemesPane",
    "SmartArtPane",
    "SmartArtTextPane",
]
