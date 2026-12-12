# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Main view for the presentation module (Lectern)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView, SlideScene
from atboffice.modules.presentation.views.workspace import LecternWorkspace


class PresentationView(QWidget):
    """Interactive PowerPoint 2003 presentation view for Lectern."""

    #: A different Presentation object was loaded (open, new, template, undo).
    presentation_loaded = Signal(object)

    def __init__(
        self,
        presentation: Presentation | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.presentation = presentation or Presentation.create_new()
        self.current_slide_index = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.workspace = LecternWorkspace(presentation=self.presentation, parent=self)
        self.scene: SlideScene = self.workspace.scene
        self.canvas_view: SlideCanvasView = self.workspace.canvas_view

        layout.addWidget(self.workspace)
        self.retranslate_ui()

    def load_presentation(self, pres: Presentation) -> None:
        """Load presentation document and refresh slide canvas."""
        self.presentation = pres
        self.current_slide_index = 0
        self.workspace.load_presentation(pres)
        self.scene = self.workspace.scene
        self.canvas_view = self.workspace.canvas_view
        self.presentation_loaded.emit(pres)

    def load_slide(self, slide: Slide) -> None:
        """Switch active slide shown on the canvas."""
        self.workspace.load_slide(slide)

    def start_slideshow(
        self,
        from_current: bool = False,
        fullscreen: bool = False,
    ) -> Any | None:
        """Launch presentation in slide show mode."""
        return self.workspace.start_slideshow(from_current=from_current, fullscreen=fullscreen)

    def navigate_comment(self, direction: int = 1) -> Any | None:
        """Navigate to next or previous comment across presentation slides."""
        return self.workspace.navigate_comment(direction=direction)

    @property
    def view_mode(self) -> str:
        """Current workspace view mode ('normal', 'sorter', 'notes', 'master')."""
        return self.workspace.view_mode

    def set_view_mode(self, mode: str) -> None:
        """Switch view mode ('normal', 'sorter', 'notes', 'master')."""
        self.workspace.set_view_mode(mode)

    @property
    def sorter_view(self) -> Any:
        """Access the SlideSorterView instance."""
        return getattr(self.workspace, "sorter_view", None)

    @property
    def notes_view(self) -> Any:
        """Access the NotesPageView instance."""
        return getattr(self.workspace, "notes_view", None)

    @property
    def master_view(self) -> Any:
        """Access the SlideMasterView instance."""
        return getattr(self.workspace, "master_view", None)

    @property
    def handout_master_view(self) -> Any:
        """Access the HandoutMasterView instance."""
        return getattr(self.workspace, "handout_master_view", None)

    @property
    def notes_master_view(self) -> Any:
        """Access the NotesMasterView instance."""
        return getattr(self.workspace, "notes_master_view", None)

    def _clipboard_target(self) -> str:
        """Where Cut/Copy/Paste act: slides in Slide Sorter or the Slides pane, else shapes."""
        ws = self.workspace
        if ws.view_mode == "sorter":
            return "sorter"
        if ws.view_mode == "normal" and ws.thumbnail_list.hasFocus():
            return "slides_pane"
        return "canvas"

    def _clipboard(self, op: str) -> None:
        target = self._clipboard_target()
        if target == "sorter":
            sorter = self.workspace.sorter_view
            {
                "cut": sorter.cut_selected_slides,
                "copy": sorter.copy_selected_slides,
                "paste": sorter.paste_slides,
            }[op]()
        elif target == "slides_pane":
            self.workspace.slides_pane_clipboard(op)
        else:
            getattr(self.canvas_view, op)()

    def cut(self) -> None:
        """Cut the selected slides (Slide Sorter, Slides pane) or shapes (slide canvas)."""
        self._clipboard("cut")

    def copy(self) -> None:
        """Copy the selected slides (Slide Sorter, Slides pane) or shapes (slide canvas)."""
        self._clipboard("copy")

    def paste(self) -> None:
        """Paste slides (Slide Sorter, Slides pane) or shapes (slide canvas)."""
        self._clipboard("paste")

    def zoom_in(self) -> None:
        """View > Zoom In for the active view."""
        mode = self.workspace.view_mode
        if mode == "sorter":
            self.workspace.sorter_view.set_zoom(self.workspace.sorter_view.zoom * 1.25)
        elif mode == "notes":
            self.workspace.notes_view.zoom_in()
        else:
            self.workspace.zoom_in()

    def zoom_out(self) -> None:
        """View > Zoom Out for the active view."""
        mode = self.workspace.view_mode
        if mode == "sorter":
            self.workspace.sorter_view.set_zoom(self.workspace.sorter_view.zoom * 0.8)
        elif mode == "notes":
            self.workspace.notes_view.zoom_out()
        else:
            self.workspace.zoom_out()

    def zoom_reset(self) -> None:
        """View > Actual Size (100%) for the active view."""
        mode = self.workspace.view_mode
        if mode == "sorter":
            self.workspace.sorter_view.set_zoom(self.workspace.sorter_view.DEFAULT_ZOOM)
        elif mode == "notes":
            self.workspace.notes_view.set_zoom(1.0)
        else:
            self.workspace.set_zoom(1.0)

    def retranslate_ui(self) -> None:
        """Retranslate presentation UI controls."""
        self.setWindowTitle(safe_tr("演示文稿"))
        self.workspace.retranslate_ui()
