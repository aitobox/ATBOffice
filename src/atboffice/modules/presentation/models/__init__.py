# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Presentation models package."""

from atboffice.modules.presentation.models.comment import (
    Comment,
    CommentAuthor,
    CommentReply,
)
from atboffice.modules.presentation.models.designs import (
    DESIGNS,
    ColorScheme,
    DesignDefinition,
    DesignTemplate,
    build_design,
    color_mix,
    resolve_color,
)
from atboffice.modules.presentation.models.layouts import (
    LAYOUTS,
    LayoutInfo,
    get_layout_info,
    layout_frames,
    make_placeholder,
)
from atboffice.modules.presentation.models.media_item import (
    MediaItem,
    PlaybackSettings,
    guess_media_content_type,
)
from atboffice.modules.presentation.models.presentation import (
    STANDARD_SLIDE_SIZES,
    HandoutMasterSettings,
    HeaderFooterSettings,
    NotesMasterSettings,
    Presentation,
    SlideShowSettings,
    SlideSize,
)
from atboffice.modules.presentation.models.shape import (
    Fill,
    Line,
    PlaceholderInfo,
    Shadow,
    Shape,
)
from atboffice.modules.presentation.models.slide import (
    Animation,
    Slide,
    Transition,
    create_slide,
    dup_slide,
)
from atboffice.modules.presentation.models.text import (
    BODY_BULLETS,
    BODY_INDENT,
    BODY_MARL,
    BODY_SIZES,
    BulletInfo,
    Paragraph,
    TextBody,
    TextRun,
    TextStyleLevel,
    get_default_body_styles,
    get_default_other_styles,
    get_default_title_style,
)

__all__ = [
    "Animation",
    "BODY_BULLETS",
    "BODY_INDENT",
    "BODY_MARL",
    "BODY_SIZES",
    "BulletInfo",
    "ColorScheme",
    "Comment",
    "CommentAuthor",
    "CommentReply",
    "DESIGNS",
    "DesignDefinition",
    "DesignTemplate",
    "Fill",
    "HandoutMasterSettings",
    "HeaderFooterSettings",
    "LAYOUTS",
    "LayoutInfo",
    "Line",
    "MediaItem",
    "NotesMasterSettings",
    "Paragraph",
    "PlaybackSettings",
    "PlaceholderInfo",
    "Presentation",
    "STANDARD_SLIDE_SIZES",
    "Shadow",
    "Shape",
    "Slide",
    "SlideShowSettings",
    "SlideSize",
    "TextBody",
    "TextRun",
    "TextStyleLevel",
    "Transition",
    "build_design",
    "color_mix",
    "create_slide",
    "dup_slide",
    "get_default_body_styles",
    "get_default_other_styles",
    "get_default_title_style",
    "get_layout_info",
    "guess_media_content_type",
    "layout_frames",
    "make_placeholder",
    "resolve_color",
]
