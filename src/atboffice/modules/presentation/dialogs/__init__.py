# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Presentation dialogs package for Lectern."""

from atboffice.modules.presentation.dialogs.action_settings_dialog import (
    ActionSettingsDialog,
)
from atboffice.modules.presentation.dialogs.background_dlg import (
    BackgroundDialog,
)
from atboffice.modules.presentation.dialogs.datasheet_dialog import (
    DatasheetDialog,
)
from atboffice.modules.presentation.dialogs.fill_effects_dialog import (
    FillEffectsDialog,
)
from atboffice.modules.presentation.dialogs.format_shape import (
    ColorButton,
    ColorsLinesTab,
    FormatShapeDialog,
    PictureTab,
    PositionTab,
    SizeTab,
    TextBoxTab,
    WebTab,
)
from atboffice.modules.presentation.dialogs.header_footer import (
    HeaderFooterDialog,
)
from atboffice.modules.presentation.dialogs.options_dialog import (
    LecternOptionsDialog,
)
from atboffice.modules.presentation.dialogs.photo_album_dialog import (
    PhotoAlbumDialog,
)
from atboffice.modules.presentation.dialogs.set_up_show_dialog import (
    SetUpShowDialog,
    SetupShowDialog,
)
from atboffice.modules.presentation.dialogs.slide_layout import (
    SlideLayoutDialog,
)
from atboffice.modules.presentation.dialogs.slide_page_setup import (
    SlidePageSetupDialog,
)
from atboffice.modules.presentation.dialogs.wordart_gallery_dialog import (
    EditWordArtTextDialog,
    WordArtGalleryDialog,
)

__all__ = [
    "ActionSettingsDialog",
    "BackgroundDialog",
    "FillEffectsDialog",
    "DatasheetDialog",
    "FormatShapeDialog",
    "SetupShowDialog",
    "SetUpShowDialog",
    "HeaderFooterDialog",
    "SlideLayoutDialog",
    "SlidePageSetupDialog",
    "PhotoAlbumDialog",
    "WordArtGalleryDialog",
    "EditWordArtTextDialog",
    "LecternOptionsDialog",
    "ColorButton",
    "ColorsLinesTab",
    "SizeTab",
    "PositionTab",
    "PictureTab",
    "TextBoxTab",
    "WebTab",
]
