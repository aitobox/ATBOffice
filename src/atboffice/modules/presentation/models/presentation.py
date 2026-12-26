# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Presentation container, slide sizing, layout and aspect ratio adaptation for Lectern."""

from __future__ import annotations

import copy
import datetime
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.presentation.models.comment import Comment, CommentAuthor
from atboffice.modules.presentation.models.custom_layouts import (
    CustomLayout,
    new_layout_key,
    same_box,
)
from atboffice.modules.presentation.models.deck_lists import CustomShow, Section
from atboffice.modules.presentation.models.designs import DesignTemplate, build_design
from atboffice.modules.presentation.models.layouts import layout_frames, make_layout_placeholder
from atboffice.modules.presentation.models.shape import PlaceholderInfo, Shape
from atboffice.modules.presentation.models.slide import Slide, adopt_layout, create_slide


@dataclass(frozen=True)
class SlideSize:
    """Pre-configured slide size option."""

    key: str
    name: str
    w: float
    h: float


STANDARD_SLIDE_SIZES: list[SlideSize] = [
    SlideSize(key="screen", name="On-screen Show (4:3)", w=720.0, h=540.0),
    SlideSize(key="widescreen", name="Widescreen (16:9), 13.33 x 7.5 in", w=960.0, h=540.0),
    SlideSize(key="wide", name="On-screen Show (16:9), 10 x 5.63 in", w=720.0, h=405.0),
    SlideSize(key="wide10", name="On-screen Show (16:10)", w=720.0, h=450.0),
    SlideSize(key="letter", name="Letter Paper (8.5x11 in)", w=720.0, h=540.0),
    SlideSize(key="a4", name="A4 Paper (210x297 mm)", w=780.0, h=540.0),
    SlideSize(key="custom", name="Custom", w=720.0, h=540.0),
]


@dataclass
class HeaderFooterSettings:
    """Master header and footer display settings."""

    dt: bool = False
    dt_auto: bool = True
    dt_fmt: str = "datetime1"
    dt_text: str = ""
    num: bool = False
    ftr: bool = False
    ftr_text: str = ""
    not_on_title: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "dt": self.dt,
            "dtAuto": self.dt_auto,
            "dtFmt": self.dt_fmt,
            "dtText": self.dt_text,
            "num": self.num,
            "ftr": self.ftr,
            "ftrText": self.ftr_text,
            "notOnTitle": self.not_on_title,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> HeaderFooterSettings:
        if not data:
            return cls()
        return cls(
            dt=bool(data.get("dt", False)),
            dt_auto=bool(data.get("dtAuto", True)),
            dt_fmt=str(data.get("dtFmt", "datetime1")),
            dt_text=str(data.get("dtText", "")),
            num=bool(data.get("num", False)),
            ftr=bool(data.get("ftr", False)),
            ftr_text=str(data.get("ftrText", "")),
            not_on_title=bool(data.get("notOnTitle", False)),
        )


@dataclass
class SlideShowSettings:
    """Slide show presentation options."""

    loop: bool = False
    no_anim: bool = False
    use_timings: bool = True
    from_slide: int = 0
    to_slide: int = 0
    pen_color: str = "#FF0000"
    kiosk: bool = False
    window_mode: bool = False
    no_narration: bool = False
    # Slide Show > Monitors > Use Presenter View: open the presenter console with
    # the show. A per-machine viewing choice, so it is not written to the file.
    presenter_view: bool = False
    # Show Media Controls: a play bar appears over sound and video during the show.
    show_media_controls: bool = True
    # Name of the custom show to run, "" for the whole deck or the slide range.
    custom_show: str = ""
    # Slide Show > Monitors, per machine like presenter_view: the screen to show on
    # ("" = automatic) and the size to draw at ("" = the screen's own).
    monitor: str = ""
    resolution: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "loop": self.loop,
            "noAnim": self.no_anim,
            "useTimings": self.use_timings,
            "from": self.from_slide,
            "to": self.to_slide,
            "penColor": self.pen_color,
            "kiosk": self.kiosk,
            "windowMode": self.window_mode,
            "noNarration": self.no_narration,
            "presenterView": self.presenter_view,
            "showMediaControls": self.show_media_controls,
            "customShow": self.custom_show,
            "monitor": self.monitor,
            "resolution": self.resolution,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> SlideShowSettings:
        if not data:
            return cls()
        return cls(
            loop=bool(data.get("loop", False)),
            no_anim=bool(data.get("noAnim", False)),
            use_timings=bool(data.get("useTimings", True)),
            from_slide=int(data.get("from", 0)),
            to_slide=int(data.get("to", 0)),
            pen_color=str(data.get("penColor", "#FF0000")),
            kiosk=bool(data.get("kiosk", False)),
            window_mode=bool(data.get("windowMode", False)),
            no_narration=bool(data.get("noNarration", False)),
            presenter_view=bool(data.get("presenterView", False)),
            show_media_controls=bool(data.get("showMediaControls", True)),
            custom_show=str(data.get("customShow") or ""),
            monitor=str(data.get("monitor") or ""),
            resolution=str(data.get("resolution") or ""),
        )


VALID_HANDOUT_COUNTS: tuple[int, ...] = (1, 2, 3, 4, 6, 9)
VALID_HANDOUT_ORIENTATIONS: tuple[str, ...] = ("portrait", "landscape")


@dataclass
class HandoutMasterSettings:
    """Handout Master page layout, placeholder and orientation settings."""

    slides_per_page: int = 6
    show_header: bool = True
    header_text: str = ""
    show_date: bool = True
    date_text: str = ""
    show_footer: bool = True
    footer_text: str = ""
    show_page_number: bool = True
    orientation: str = "portrait"

    def to_dict(self) -> dict[str, Any]:
        return {
            "slidesPerPage": self.slides_per_page,
            "showHeader": self.show_header,
            "headerText": self.header_text,
            "showDate": self.show_date,
            "dateText": self.date_text,
            "showFooter": self.show_footer,
            "footerText": self.footer_text,
            "showPageNumber": self.show_page_number,
            "orientation": self.orientation,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> HandoutMasterSettings:
        if not data:
            return cls()
        try:
            per = int(data.get("slidesPerPage", data.get("slides_per_page", 6)))
        except (TypeError, ValueError):
            per = 6
        if per not in VALID_HANDOUT_COUNTS:
            per = 6
        raw_orient = str(data.get("orientation", "portrait")).lower().strip()
        orientation = raw_orient if raw_orient in VALID_HANDOUT_ORIENTATIONS else "portrait"
        return cls(
            slides_per_page=per,
            show_header=bool(data.get("showHeader", data.get("show_header", True))),
            header_text=str(data.get("headerText", data.get("header_text", ""))),
            show_date=bool(data.get("showDate", data.get("show_date", True))),
            date_text=str(data.get("dateText", data.get("date_text", ""))),
            show_footer=bool(data.get("showFooter", data.get("show_footer", True))),
            footer_text=str(data.get("footerText", data.get("footer_text", ""))),
            show_page_number=bool(data.get("showPageNumber", data.get("show_page_number", True))),
            orientation=orientation,
        )


@dataclass
class NotesMasterSettings:
    """Notes Master placeholder, notes typography and border settings."""

    show_header: bool = True
    header_text: str = ""
    show_date: bool = True
    date_text: str = ""
    show_footer: bool = True
    footer_text: str = ""
    show_page_number: bool = True
    notes_font_family: str = "Arial"
    notes_font_size: float = 12.0
    show_slide_border: bool = True
    show_notes_border: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "showHeader": self.show_header,
            "headerText": self.header_text,
            "showDate": self.show_date,
            "dateText": self.date_text,
            "showFooter": self.show_footer,
            "footerText": self.footer_text,
            "showPageNumber": self.show_page_number,
            "notesFontFamily": self.notes_font_family,
            "notesFontSize": float(self.notes_font_size),
            "showSlideBorder": self.show_slide_border,
            "showNotesBorder": self.show_notes_border,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> NotesMasterSettings:
        if not data:
            return cls()
        try:
            fsize = float(data.get("notesFontSize", data.get("notes_font_size", 12.0)))
        except (TypeError, ValueError):
            fsize = 12.0
        if fsize <= 0:
            fsize = 12.0
        family = str(data.get("notesFontFamily", data.get("notes_font_family", "Arial"))) or "Arial"
        return cls(
            show_header=bool(data.get("showHeader", data.get("show_header", True))),
            header_text=str(data.get("headerText", data.get("header_text", ""))),
            show_date=bool(data.get("showDate", data.get("show_date", True))),
            date_text=str(data.get("dateText", data.get("date_text", ""))),
            show_footer=bool(data.get("showFooter", data.get("show_footer", True))),
            footer_text=str(data.get("footerText", data.get("footer_text", ""))),
            show_page_number=bool(data.get("showPageNumber", data.get("show_page_number", True))),
            notes_font_family=family,
            notes_font_size=fsize,
            show_slide_border=bool(
                data.get("showSlideBorder", data.get("show_slide_border", True))
            ),
            show_notes_border=bool(
                data.get("showNotesBorder", data.get("show_notes_border", False))
            ),
        )


@dataclass(frozen=True)
class LoadWarning:
    """Non-fatal warning recorded when opening a partially malformed presentation."""

    scope: str
    location: str
    message: str


@dataclass
class Presentation:
    """Root container representing an entire presentation document."""

    w: float = 960.0
    h: float = 540.0
    title: str = ""
    first_num: int = 1
    designs: dict[str, DesignTemplate] = field(default_factory=dict)
    slides: list[Slide] = field(default_factory=list)
    show: SlideShowSettings = field(default_factory=SlideShowSettings)
    hf: HeaderFooterSettings = field(default_factory=HeaderFooterSettings)
    handout_master: HandoutMasterSettings = field(default_factory=HandoutMasterSettings)
    notes_master: NotesMasterSettings = field(default_factory=NotesMasterSettings)
    props: dict[str, Any] = field(default_factory=dict)
    comment_authors: list[CommentAuthor] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    custom_shows: list[CustomShow] = field(default_factory=list)
    load_warnings: list[LoadWarning] = field(default_factory=list, repr=False, compare=False)

    @classmethod
    def create_new(
        cls,
        title: str = "",
        design_key: str = "default",
        w: float = 960.0,
        h: float = 540.0,
        empty: bool = False,
    ) -> Presentation:
        """Create a fresh presentation initialized with a design and first title slide."""
        d = build_design(design_key, w, h)
        pres = cls(
            w=w,
            h=h,
            title=title,
            designs={d.id: d},
            props={
                "author": "",
                "created": datetime.datetime.now(datetime.UTC).isoformat(),
            },
        )
        if not empty:
            slide = create_slide(layout="title", design=d)
            pres.slides.append(slide)
        return pres

    def get_design_for_slide(self, slide: Slide | None) -> DesignTemplate:
        """Retrieve the design assigned to a slide, falling back to the primary design."""
        if slide and slide.design_id in self.designs:
            return self.designs[slide.design_id]
        if self.designs:
            return next(iter(self.designs.values()))
        # Fallback default
        d = build_design("default", self.w, self.h)
        self.designs[d.id] = d
        return d

    def add_slide(self, layout: str = "text", design_id: str | None = None) -> Slide:
        """Append a new slide to the presentation."""
        target_design = (
            self.designs.get(design_id) if design_id else self.get_design_for_slide(None)
        )
        slide = create_slide(layout=layout, design=target_design)
        self.slides.append(slide)
        return slide

    def insert_slide(self, index: int, slide: Slide) -> None:
        """Insert a slide at the specified index."""
        self.slides.insert(index, slide)

    def remove_slide(self, slide_or_id: Slide | str) -> bool:
        """Remove a slide by reference or id."""
        sid = slide_or_id.id if isinstance(slide_or_id, Slide) else slide_or_id
        for i, s in enumerate(self.slides):
            if s.id == sid:
                del self.slides[i]
                return True
        return False

    def move_slide(self, from_idx: int, to_idx: int) -> None:
        """Reorder slides."""
        if 0 <= from_idx < len(self.slides) and 0 <= to_idx < len(self.slides):
            s = self.slides.pop(from_idx)
            self.slides.insert(to_idx, s)

    def get_or_create_author(self, name: str, initials: str = "") -> CommentAuthor:
        """Retrieve an existing author by name or create a newly indexed author."""
        name_clean = name.strip() or "Author"
        for auth in self.comment_authors:
            if auth.name.strip().lower() == name_clean.lower():
                return auth
        max_id = -1
        for auth in self.comment_authors:
            if auth.id.isdigit():
                max_id = max(max_id, int(auth.id))
        next_id = str(max_id + 1)
        new_author = CommentAuthor(
            id=next_id,
            name=name_clean,
            initials=initials,
            color_idx=len(self.comment_authors) % 32,
        )
        self.comment_authors.append(new_author)
        return new_author

    def find_author(self, author_id: str) -> CommentAuthor | None:
        """Look up comment author by unique id."""
        for auth in self.comment_authors:
            if auth.id == author_id:
                return auth
        return None

    def all_comments(self) -> list[tuple[int, Comment]]:
        """Return all comments across slides with their 0-based slide indices."""
        res: list[tuple[int, Comment]] = []
        for s_idx, slide in enumerate(self.slides):
            for cm in slide.comments:
                res.append((s_idx, cm))
        return res

    def apply_layout(self, slide: Slide, key: str) -> None:
        """Re-apply a layout to an existing slide, preserving existing text and content."""
        design = self.get_design_for_slide(slide)
        frames = layout_frames(key, design)
        old_shapes = slide.shapes
        used_shapes: set[str] = set()

        def take_matching(pred: Any) -> Shape | None:
            for s in old_shapes:
                if s.id not in used_shapes and pred(s):
                    used_shapes.add(s.id)
                    return s
            return None

        new_shapes: list[Shape] = []
        for fr in frames:
            is_title = fr["type"] in ("title", "ctrTitle")
            matched = (
                take_matching(
                    lambda s: s.placeholder and s.placeholder.type in ("title", "ctrTitle")
                )
                if is_title
                else take_matching(
                    lambda s: (
                        s.placeholder
                        and s.type != "image"  # a frame would stretch a loaded picture
                        and s.placeholder.type not in ("title", "ctrTitle", "dt", "ftr", "sldNum")
                    )
                )
            )

            if matched and matched.type == "text":
                fresh = make_layout_placeholder(key, fr, design)
                # Keep text paragraphs
                if matched.text:
                    fresh.text.paragraphs = copy.deepcopy(matched.text.paragraphs)
                new_shapes.append(fresh)
            elif matched:
                matched.placeholder = copy.deepcopy(
                    PlaceholderInfo(type=fr["type"], idx=fr.get("idx", 0))
                )
                matched.x = float(fr["x"])
                matched.y = float(fr["y"])
                matched.w = float(fr["w"])
                if matched.type != "table":
                    matched.h = float(fr["h"])
                new_shapes.append(matched)
            else:
                new_shapes.append(make_layout_placeholder(key, fr, design))

        # Preserve unmapped user shapes (non-empty text, images, drawings)
        for s in old_shapes:
            if s.id in used_shapes:
                continue
            # Drop empty placeholders
            if (
                s.placeholder
                and s.text
                and s.text.is_empty()
                and s.placeholder.type not in ("dt", "ftr", "sldNum")
            ):
                continue
            # Strip placeholder designation for orphaned text so it becomes a free text box
            if s.placeholder and s.placeholder.type not in ("dt", "ftr", "sldNum"):
                s.placeholder = None
            new_shapes.append(s)

        adopt_layout(slide, key, design)
        slide.shapes = new_shapes

    def layout_in_use(self, design_id: str, key: str) -> bool:
        """Whether a slide of design ``design_id`` is laid out with ``key``."""
        return any(
            s.layout == key and self.get_design_for_slide(s).id == design_id for s in self.slides
        )

    def update_layout(
        self, design: DesignTemplate, layout: CustomLayout, frames: list[dict[str, Any]]
    ) -> None:
        """Give ``layout`` new ``frames``; its slides follow where they still matched it."""
        old_frames, layout.frames = layout.frames, frames
        for slide in self.slides:
            if slide.layout != layout.key or self.get_design_for_slide(slide) is not design:
                continue
            adopt_layout(slide, layout.key, design)
            for sh in slide.shapes:
                if sh.placeholder is None:
                    continue
                at = (sh.placeholder.type, sh.placeholder.idx)
                old = next((f for f in old_frames if (f["type"], f["idx"]) == at), None)
                new = layout.frame(*at)
                if old is None or new is None or same_box(old, new, 0.01):
                    continue
                if same_box(old, {"x": sh.x, "y": sh.y, "w": sh.w, "h": sh.h}):
                    sh.x, sh.y, sh.w = float(new["x"]), float(new["y"]), float(new["w"])
                    if sh.type != "table":
                        sh.h = float(new["h"])

    def apply_design(
        self,
        design_key: str,
        slides: list[Slide] | None = None,
        keep_colors: Any | None = None,
    ) -> str:
        """Apply a new design template to target slides (or all). Returns new design id."""
        d = build_design(design_key, self.w, self.h)
        if keep_colors:
            d.colors = copy.deepcopy(keep_colors)
        self.designs[d.id] = d

        target_slides = slides if slides is not None else self.slides
        moved: dict[str, str] = {}
        for s in target_slides:
            old_design = self.designs.get(s.design_id)
            s.design_id = d.id
            custom = old_design.custom_layout(s.layout) if old_design is not None else None
            if custom is not None:
                # The slides' custom layouts come along, as copies the new design owns.
                if custom.key not in moved:
                    clone = copy.deepcopy(custom)
                    clone.key = moved[custom.key] = new_layout_key()
                    d.layouts.append(clone)
                adopt_layout(s, moved[custom.key], d)
                continue

            # Move untouched placeholders to new design frames
            new_frames = layout_frames(s.layout, d)
            old_frames = layout_frames(s.layout, old_design) if old_design else []

            for sh in s.shapes:
                if not sh.placeholder or sh.type == "image":
                    continue
                of = next(
                    (
                        f
                        for f in old_frames
                        if f["type"] == sh.placeholder.type
                        and f.get("idx", 0) == sh.placeholder.idx
                    ),
                    None,
                )
                nf = next(
                    (
                        f
                        for f in new_frames
                        if f["type"] == sh.placeholder.type
                        and f.get("idx", 0) == sh.placeholder.idx
                    ),
                    None,
                )
                if nf and (
                    not of
                    or (
                        abs(of["x"] - sh.x) < 2
                        and abs(of["y"] - sh.y) < 2
                        and abs(of["w"] - sh.w) < 2
                    )
                ):
                    sh.x = float(nf["x"])
                    sh.y = float(nf["y"])
                    sh.w = float(nf["w"])
                    if sh.type != "table":
                        sh.h = float(nf["h"])

        # Garbage collect unused designs
        used_ids = {s.design_id for s in self.slides}
        for did in list(self.designs.keys()):
            if did not in used_ids and len(self.designs) > 1:
                del self.designs[did]

        return d.id

    def change_size(self, new_w: float, new_h: float, scale_content: bool = True) -> None:
        """Change slide aspect ratio / dimensions and adapt layouts and shapes."""
        old_w, old_h = self.w, self.h
        if abs(old_w - new_w) < 0.1 and abs(old_h - new_h) < 0.1:
            return

        self.w = new_w
        self.h = new_h
        sx = new_w / old_w if old_w else 1.0
        sy = new_h / old_h if old_h else 1.0

        # Rebuild all design templates for the new dimensions
        for d_id, d in list(self.designs.items()):
            rebuilt = build_design(d.key, new_w, new_h)
            rebuilt.id = d_id
            rebuilt.layouts = d.layouts
            for custom in rebuilt.layouts:
                custom.scale(sx, sy)
            self.designs[d_id] = rebuilt

        if scale_content:
            for s in self.slides:
                d = self.get_design_for_slide(s)
                frames = layout_frames(s.layout, d)

                for sh in s.shapes:
                    if sh.placeholder and sh.type != "image":
                        # Find matching frame in newly calculated frames
                        nf = next(
                            (
                                f
                                for f in frames
                                if f["type"] == sh.placeholder.type
                                and f.get("idx", 0) == sh.placeholder.idx
                            ),
                            None,
                        )
                        if nf:
                            sh.x = float(nf["x"])
                            sh.y = float(nf["y"])
                            sh.w = float(nf["w"])
                            sh.h = float(nf["h"])
                        else:
                            sh.scale(sx, sy)
                    else:
                        sh.scale(sx, sy)

    def to_dict(self) -> dict[str, Any]:
        return {
            "W": round(self.w, 2),
            "H": round(self.h, 2),
            "title": self.title,
            "firstNum": self.first_num,
            "designs": {did: d.to_dict() for did, d in self.designs.items()},
            "slides": [s.to_dict() for s in self.slides],
            "show": self.show.to_dict(),
            "hf": self.hf.to_dict(),
            "handoutMaster": self.handout_master.to_dict(),
            "notesMaster": self.notes_master.to_dict(),
            "props": copy.deepcopy(self.props),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Presentation:
        w = float(data.get("W", data.get("w", 960.0)))
        h = float(data.get("H", data.get("h", 540.0)))
        designs = {
            did: DesignTemplate.from_dict(d_data) for did, d_data in data.get("designs", {}).items()
        }
        slides = [Slide.from_dict(s) for s in data.get("slides", [])]
        return cls(
            w=w,
            h=h,
            title=str(data.get("title", "")),
            first_num=int(data.get("firstNum", 1)),
            designs=designs,
            slides=slides,
            show=SlideShowSettings.from_dict(data.get("show")),
            hf=HeaderFooterSettings.from_dict(data.get("hf")),
            handout_master=HandoutMasterSettings.from_dict(data.get("handoutMaster")),
            notes_master=NotesMasterSettings.from_dict(data.get("notesMaster")),
            props=dict(data.get("props", {})),
        )
