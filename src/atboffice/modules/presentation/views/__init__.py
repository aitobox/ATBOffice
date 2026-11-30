# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Presentation views package."""

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.views.chart_item import ChartGraphicsItem
from atboffice.modules.presentation.views.geometry_helper import (
    create_shape_path,
    get_adjustment_handles,
)
from atboffice.modules.presentation.views.shape_item import (
    HandleType,
    ShapeGraphicsItem,
    TransformHandleItem,
)
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView, SlideScene
from atboffice.modules.presentation.views.smart_guides import (
    GuideLine,
    SmartGuideController,
)
from atboffice.modules.presentation.views.text_editor import (
    ShapeTextEditorItem,
    calculate_autofit_scale,
    calculate_shape_autofit_size,
    clamp_outline_level,
    measure_text_body_height,
    solve_norm_autofit_scale,
)

__all__ = [
    "create_shape_path",
    "get_adjustment_handles",
    "HandleType",
    "TransformHandleItem",
    "ShapeGraphicsItem",
    "ChartGraphicsItem",
    "GuideLine",
    "SmartGuideController",
    "SlideScene",
    "SlideCanvasView",
    "safe_tr",
    "ShapeTextEditorItem",
    "calculate_autofit_scale",
    "calculate_shape_autofit_size",
    "clamp_outline_level",
    "measure_text_body_height",
    "solve_norm_autofit_scale",
]
