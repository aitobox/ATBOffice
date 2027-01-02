# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 PresentationML writer for PPTX, PPSX, and POTX files."""

from __future__ import annotations

import hashlib
import io
import logging
import os
import posixpath
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from atboffice.modules.presentation.io.alternate_content import PART_KEY
from atboffice.modules.presentation.io.data_uri import decode_data_uri, image_content_type
from atboffice.modules.presentation.io.deck_lists_xml import write_deck_lists
from atboffice.modules.presentation.io.layout_parts import (
    LayoutPartWriter,
    footer_kinds,
    sync_master_footers,
)
from atboffice.modules.presentation.io.pptx_common import COMMENT_UNITS_PER_PT
from atboffice.modules.presentation.io.source_controls import ControlWriter
from atboffice.modules.presentation.io.source_frames import SourceFrameWriter
from atboffice.modules.presentation.io.source_objects import ObjectFrameWriter
from atboffice.modules.presentation.io.writer_patch import (
    patch_master_bg_xml,
    patch_pres_props_xml,
    patch_theme_xml,
)
from atboffice.modules.presentation.io.writer_shapes import OLE_KEY
from atboffice.modules.presentation.io.writer_slide import notes_slide_to_xml, slide_to_xml
from atboffice.modules.presentation.io.writer_templates import (
    build_app_properties_xml,
    build_core_properties_xml,
    build_handout_master_xml,
    build_notes_master_xml,
    build_slide_layout_xml,
    build_slide_master_xml,
    build_table_styles_xml,
    build_theme_xml,
    build_view_props_xml,
    patch_handout_master_xml,
    patch_notes_master_xml,
)
from atboffice.modules.presentation.io.writer_transition import SOUND_KEY
from atboffice.modules.presentation.io.xml_utils import (
    ATB_HF_EXT_URI,
    CT_APP,
    CT_COMMENT_AUTHORS,
    CT_COMMENTS,
    CT_CORE,
    CT_DIAGRAM_COLORS,
    CT_DIAGRAM_DATA,
    CT_DIAGRAM_LAYOUT,
    CT_DIAGRAM_STYLE,
    CT_HANDOUT_MASTER,
    CT_NOTES_MASTER,
    CT_NOTES_SLIDE,
    CT_PRES_PROPS,
    CT_PRESENTATION,
    CT_PRESENTATION_MACRO,
    CT_SLIDE,
    CT_SLIDE_LAYOUT,
    CT_SLIDE_MASTER,
    CT_SLIDESHOW,
    CT_SLIDESHOW_MACRO,
    CT_TABLE_STYLES,
    CT_TEMPLATE,
    CT_TEMPLATE_MACRO,
    CT_THEME,
    CT_VIEW_PROPS,
    NS_A,
    NS_P,
    NS_R,
    REL_AUDIO,
    REL_COMMENT_AUTHORS,
    REL_COMMENTS,
    REL_DIAGRAM_COLORS,
    REL_DIAGRAM_DATA,
    REL_DIAGRAM_LAYOUT,
    REL_DIAGRAM_STYLE,
    REL_HANDOUT_MASTER,
    REL_HYPERLINK,
    REL_IMAGE,
    REL_MEDIA,
    REL_NOTES_MASTER,
    REL_NOTES_SLIDE,
    REL_OFFICE_DOCUMENT,
    REL_OLE,
    REL_PACKAGE,
    REL_PRES_PROPS,
    REL_SLIDE,
    REL_SLIDE_LAYOUT,
    REL_SLIDE_MASTER,
    REL_THEME,
    REL_VIDEO,
    XML_DECL,
    RelationshipBuilder,
    fill_to_xml,
    hf_ext_to_xml,
    pt_to_emu,
)
from atboffice.modules.presentation.models.media_item import guess_media_content_type
from atboffice.modules.presentation.models.presentation import (
    HandoutMasterSettings,
    HeaderFooterSettings,
    NotesMasterSettings,
    Presentation,
)
from atboffice.modules.presentation.models.shape import iter_shapes
from atboffice.modules.presentation.models.slide import Slide, Transition
from atboffice.modules.presentation.smartart.io import (
    colors_xml,
    data_xml,
    layout_xml,
    style_xml,
)
from atboffice.modules.presentation.smartart.pictures import picture_fill
from atboffice.modules.presentation.tools.embedded_objects import OBJECT_TYPES, PACKAGE_TYPES
from atboffice.modules.presentation.tools.transition_sounds import builtin_sound
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import PackageWriter, SourcePackage
from atboffice.vfs.order import enforce_schema_order
from atboffice.vfs.strict_ooxml import restore_strict

logger = logging.getLogger(__name__)


#: ppt/presentation.xml content type for each package flavour (issue #725).
_MAIN_CONTENT_TYPES: dict[str, str] = {
    "pptx": CT_PRESENTATION,
    "pptm": CT_PRESENTATION_MACRO,
    "ppsx": CT_SLIDESHOW,
    "ppsm": CT_SLIDESHOW_MACRO,
    "potx": CT_TEMPLATE,
    "potm": CT_TEMPLATE_MACRO,
}


class PptxWriter:
    """Serializer and OPC packager for PresentationML documents."""

    def __init__(self, presentation: Presentation, format: str = "pptx") -> None:
        self.pres = presentation
        self.format = format.lower().strip()
        if self.format not in _MAIN_CONTENT_TYPES:
            self.format = "pptx"

        self.source_pkg: SourcePackage | None = presentation.props.get("_source_package")
        self.pkg_writer = PackageWriter(source_package=self.source_pkg)
        self.primary_design = (
            list(presentation.designs.values())[0]
            if presentation.designs
            else presentation.get_design_for_slide(None)
        )
        self._media_counter = 1
        self._written_images: dict[tuple[str, str], str] = {}
        self._sound_files: dict[str, str] = {}
        self._object_counter = 0
        self._chart_counter = 1
        self._diagram_counter = 0
        self._created_notes_master = False
        self._written_theme_parts: set[str] = set()
        self._slide_parts: dict[str, str] = {}
        self._source_frames = SourceFrameWriter(self.pkg_writer, self.source_pkg)
        self._layouts = LayoutPartWriter(
            presentation, self.pkg_writer, self.source_pkg, self._make_media_resolver
        )

    def _resolve_main_content_type(self) -> str:
        return _MAIN_CONTENT_TYPES.get(self.format, CT_PRESENTATION)

    def write(self) -> bytes:
        """Serialize presentation to byte buffer."""
        if self.source_pkg:
            self._write_lossless_roundtrip()
            original = self.source_pkg.strict_original
            if original is not None:
                restore_strict(self.pkg_writer, original, self.source_pkg, percentages=True)
        else:
            self._write_from_scratch()

        return self.pkg_writer.to_bytes()

    def write_to(self, target: Path | str) -> None:
        """Write presentation bytes directly to disk."""
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = self.write()
        path.write_bytes(data)

    def _write_from_scratch(self) -> None:
        """Synthesize a complete valid PresentationML container from scratch."""
        main_ct = self._resolve_main_content_type()
        pres_part = "ppt/presentation.xml"
        self.pkg_writer.replace_part(pres_part, b"", content_type=main_ct)

        # 1. Package root rels (_rels/.rels)
        root_rels = RelationshipBuilder()
        root_rels.add(REL_OFFICE_DOCUMENT, pres_part)
        self.pkg_writer.replace_part(
            "_rels/.rels",
            root_rels.to_xml(),
            content_type="application/vnd.openxmlformats-package.relationships+xml",
        )

        # 2. Themes (ppt/theme/theme1.xml)
        theme_part = "ppt/theme/theme1.xml"
        theme_xml = build_theme_xml(self.primary_design, name=self.primary_design.name)
        self.pkg_writer.replace_part(theme_part, theme_xml.encode("utf-8"), content_type=CT_THEME)
        self._written_theme_parts.add(theme_part)

        # 3. Slide Layouts (ppt/slideLayouts/slideLayout{1..3}.xml)
        layout_parts = [
            ("ppt/slideLayouts/slideLayout1.xml", "title"),
            ("ppt/slideLayouts/slideLayout2.xml", "content"),
            ("ppt/slideLayouts/slideLayout3.xml", "blank"),
        ]
        for l_part, l_type in layout_parts:
            l_xml = build_slide_layout_xml(l_type)
            self.pkg_writer.replace_part(
                l_part, l_xml.encode("utf-8"), content_type=CT_SLIDE_LAYOUT
            )
            # Layout rel to master
            l_rels = RelationshipBuilder()
            l_rels.add(REL_SLIDE_MASTER, "../slideMasters/slideMaster1.xml")
            l_rels_path = f"ppt/slideLayouts/_rels/{posixpath.basename(l_part)}.rels"
            self.pkg_writer.replace_part(
                l_rels_path,
                l_rels.to_xml(),
                content_type="application/vnd.openxmlformats-package.relationships+xml",
            )

        # Layouts a person added
        master_part = "ppt/slideMasters/slideMaster1.xml"
        self._layouts.write_new(lambda _design: master_part, len(layout_parts) + 1)
        layout_parts += [(part, "custom") for part in self._layouts.added]

        # 4. Slide Master (ppt/slideMasters/slideMaster1.xml)
        master_rels = RelationshipBuilder()
        layout_entries: list[tuple[int, str]] = []
        for idx, (l_part, _) in enumerate(layout_parts, start=1):
            r_id = master_rels.add(
                REL_SLIDE_LAYOUT, f"../slideLayouts/{posixpath.basename(l_part)}"
            )
            layout_entries.append((2147483648 + idx, r_id))
        master_rels.add(REL_THEME, "../theme/theme1.xml")

        master_xml = build_slide_master_xml(self.primary_design, layout_entries)
        self.pkg_writer.replace_part(
            master_part,
            sync_master_footers(master_xml.encode("utf-8"), self.primary_design),
            content_type=CT_SLIDE_MASTER,
        )
        master_rels_path = "ppt/slideMasters/_rels/slideMaster1.xml.rels"
        self.pkg_writer.replace_part(
            master_rels_path,
            master_rels.to_xml(),
            content_type="application/vnd.openxmlformats-package.relationships+xml",
        )

        # 5. Slides serialization & relationships
        pres_rels = RelationshipBuilder()
        pres_rels.add(REL_SLIDE_MASTER, "slideMasters/slideMaster1.xml")

        slide_id_entries: list[tuple[int, str]] = []
        slide_ids = assign_slide_ids(self.pres.slides)
        has_any_notes = any(bool(s.notes and s.notes.strip()) for s in self.pres.slides)
        notes_master_rid: str | None = None
        if has_any_notes or self.pres.notes_master != NotesMasterSettings():
            notes_master_part = "ppt/notesMasters/notesMaster1.xml"
            nm_xml = build_notes_master_xml(self.pres.notes_master)
            self.pkg_writer.replace_part(
                notes_master_part, nm_xml.encode("utf-8"), content_type=CT_NOTES_MASTER
            )
            nm_rels = RelationshipBuilder()
            nm_rels.add(REL_THEME, self._write_own_theme(theme_xml.encode("utf-8")))
            self.pkg_writer.replace_part(
                "ppt/notesMasters/_rels/notesMaster1.xml.rels",
                nm_rels.to_xml(),
                content_type="application/vnd.openxmlformats-package.relationships+xml",
            )
            notes_master_rid = pres_rels.add(REL_NOTES_MASTER, "notesMasters/notesMaster1.xml")

        handout_master_rid: str | None = None
        if self.pres.handout_master != HandoutMasterSettings():
            handout_master_part = "ppt/handoutMasters/handoutMaster1.xml"
            hm_xml = build_handout_master_xml(self.pres.handout_master)
            self.pkg_writer.replace_part(
                handout_master_part, hm_xml.encode("utf-8"), content_type=CT_HANDOUT_MASTER
            )
            hm_rels = RelationshipBuilder()
            hm_rels.add(REL_THEME, self._write_own_theme(theme_xml.encode("utf-8")))
            self.pkg_writer.replace_part(
                "ppt/handoutMasters/_rels/handoutMaster1.xml.rels",
                hm_rels.to_xml(),
                content_type="application/vnd.openxmlformats-package.relationships+xml",
            )
            handout_master_rid = pres_rels.add(
                REL_HANDOUT_MASTER, "handoutMasters/handoutMaster1.xml"
            )

        self._slide_parts = {
            s.id: f"ppt/slides/slide{i}.xml" for i, s in enumerate(self.pres.slides, start=1)
        }
        for i, slide in enumerate(self.pres.slides, start=1):
            slide_part = f"ppt/slides/slide{i}.xml"
            s_rels = RelationshipBuilder()
            # Default rel to slideLayout1 or slideLayout2
            layout_target = (
                "../slideLayouts/slideLayout1.xml"
                if slide.layout == "title"
                else "../slideLayouts/slideLayout2.xml"
            )
            s_rels.add(REL_SLIDE_LAYOUT, layout_target)
            self._layouts.link_slide(slide, slide_part, s_rels)

            resolver = self._make_media_resolver(slide, slide_part, s_rels)
            s_xml = slide_to_xml(slide, design=self.primary_design, media_resolver=resolver)
            self._source_frames.finish_slide(slide_part, s_rels)
            self.pkg_writer.replace_part(slide_part, s_xml.encode("utf-8"), content_type=CT_SLIDE)

            # Speaker Notes
            if slide.notes and slide.notes.strip():
                notes_part = f"ppt/notesSlides/notesSlide{i}.xml"
                n_xml = notes_slide_to_xml(slide.notes)
                self.pkg_writer.replace_part(
                    notes_part, n_xml.encode("utf-8"), content_type=CT_NOTES_SLIDE
                )

                n_rels = RelationshipBuilder()
                n_rels.add(REL_NOTES_MASTER, "../notesMasters/notesMaster1.xml")
                n_rels.add(REL_SLIDE, f"../slides/slide{i}.xml")
                n_rels_path = f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"
                self.pkg_writer.replace_part(
                    n_rels_path,
                    n_rels.to_xml(),
                    content_type="application/vnd.openxmlformats-package.relationships+xml",
                )

                s_rels.add(REL_NOTES_SLIDE, f"../notesSlides/notesSlide{i}.xml")

            # Comments on this slide
            if slide.comments:
                cm_lst_elem = ET.Element(f"{{{NS_P}}}cmLst")
                for cm in slide.comments:
                    cm_elem = ET.SubElement(cm_lst_elem, f"{{{NS_P}}}cm")
                    cm_elem.attrib["authorId"] = str(cm.author_id)
                    if cm.created:
                        cm_elem.attrib["dt"] = cm.created
                    cm_elem.attrib["idx"] = str(cm.idx)

                    pos_elem = ET.SubElement(cm_elem, f"{{{NS_P}}}pos")
                    pos_elem.attrib["x"] = str(round(cm.x * COMMENT_UNITS_PER_PT))
                    pos_elem.attrib["y"] = str(round(cm.y * COMMENT_UNITS_PER_PT))

                    text_elem = ET.SubElement(cm_elem, f"{{{NS_P}}}text")
                    text_elem.text = cm.text

                c_part = f"ppt/comments/comment{i}.xml"
                c_xml = f"{XML_DECL}{ET.tostring(cm_lst_elem, encoding='unicode')}"
                self.pkg_writer.replace_part(
                    c_part,
                    c_xml.encode("utf-8"),
                    content_type=CT_COMMENTS,
                )
                s_rels.add(REL_COMMENTS, f"../comments/comment{i}.xml")

            s_rels_path = f"ppt/slides/_rels/slide{i}.xml.rels"
            self.pkg_writer.replace_part(
                s_rels_path,
                s_rels.to_xml(),
                content_type="application/vnd.openxmlformats-package.relationships+xml",
            )

            r_id = pres_rels.add(REL_SLIDE, f"slides/slide{i}.xml")
            slide_id_entries.append((slide_ids[i - 1], r_id))

        # Auxiliary Parts
        self.pkg_writer.replace_part(
            "ppt/presProps.xml",
            patch_pres_props_xml(None, self.pres.show, self._custom_show_id()),
            content_type=CT_PRES_PROPS,
        )
        pres_rels.add(REL_PRES_PROPS, "presProps.xml")
        self.pkg_writer.replace_part(
            "ppt/viewProps.xml", build_view_props_xml().encode("utf-8"), content_type=CT_VIEW_PROPS
        )
        table_styles = build_table_styles_xml().encode("utf-8")
        if self.source_pkg is not None and self.source_pkg.has_part("ppt/tableStyles.xml"):
            # Keep custom table styles referenced by tableStyleId (issue #370)
            table_styles = self.source_pkg.read_part("ppt/tableStyles.xml")
        self.pkg_writer.replace_part(
            "ppt/tableStyles.xml",
            table_styles,
            content_type=CT_TABLE_STYLES,
        )
        self.pkg_writer.replace_part(
            "docProps/core.xml",
            build_core_properties_xml(self.pres.title, self.pres.props.get("author", "")).encode(
                "utf-8"
            ),
            content_type=CT_CORE,
        )
        self.pkg_writer.replace_part(
            "docProps/app.xml",
            build_app_properties_xml(len(self.pres.slides)).encode("utf-8"),
            content_type=CT_APP,
        )

        # Comment Authors
        all_comments = [c for s in self.pres.slides for c in s.comments]
        if all_comments or self.pres.comment_authors:
            for cm in all_comments:
                if not self.pres.find_author(cm.author_id):
                    self.pres.get_or_create_author(name=f"Author {cm.author_id}")

            author_last_idx: dict[str, int] = {a.id: a.last_idx for a in self.pres.comment_authors}
            for cm in all_comments:
                author_last_idx[cm.author_id] = max(author_last_idx.get(cm.author_id, 0), cm.idx)

            ca_elem = ET.Element(f"{{{NS_P}}}cmAuthorLst")
            for auth in self.pres.comment_authors:
                last_idx = author_last_idx.get(auth.id, auth.last_idx)
                sub = ET.SubElement(ca_elem, f"{{{NS_P}}}cmAuthor")
                sub.attrib["id"] = str(auth.id)
                sub.attrib["name"] = auth.name
                sub.attrib["initials"] = auth.initials or auth.name[:2].upper()
                sub.attrib["lastIdx"] = str(last_idx)
                sub.attrib["clrIdx"] = str(auth.color_idx)

            ca_xml = f"{XML_DECL}{ET.tostring(ca_elem, encoding='unicode')}"
            self.pkg_writer.replace_part(
                "ppt/commentAuthors.xml",
                ca_xml.encode("utf-8"),
                content_type=CT_COMMENT_AUTHORS,
            )
            pres_rels.add(REL_COMMENT_AUTHORS, "commentAuthors.xml")

        # 6. ppt/presentation.xml and its rels
        pres_rels_path = "ppt/_rels/presentation.xml.rels"
        self.pkg_writer.replace_part(
            pres_rels_path,
            pres_rels.to_xml(),
            content_type="application/vnd.openxmlformats-package.relationships+xml",
        )

        w_emu = pt_to_emu(self.pres.w, default=12192000)
        h_emu = pt_to_emu(self.pres.h, default=6858000)
        sld_id_items = "".join(
            f'<p:sldId id="{sid}" r:id="{rid}"/>' for sid, rid in slide_id_entries
        )

        notes_master_lst = (
            f'<p:notesMasterIdLst><p:notesMasterId r:id="{notes_master_rid}"/></p:notesMasterIdLst>'
            if notes_master_rid
            else ""
        )
        handout_master_lst = (
            f'<p:handoutMasterIdLst><p:handoutMasterId r:id="{handout_master_rid}"/>'
            "</p:handoutMasterIdLst>"
            if handout_master_rid
            else ""
        )
        pres_hf_ext = hf_ext_to_xml(self.pres.hf) if self.pres.hf != HeaderFooterSettings() else ""
        pres_xml_str = (
            f'<p:presentation xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}">'
            '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            f"{notes_master_lst}"
            f"{handout_master_lst}"
            f"<p:sldIdLst>{sld_id_items}</p:sldIdLst>"
            f'<p:sldSz cx="{w_emu}" cy="{h_emu}"/>'
            '<p:notesSz cx="6858000" cy="9144000"/>'
            '<p:defaultTextStyle><a:defPPr><a:defRPr lang="en-US"/></a:defPPr></p:defaultTextStyle>'
            f"{pres_hf_ext}"
            "</p:presentation>"
        )
        elem = ET.fromstring(pres_xml_str)
        write_deck_lists(elem, self.pres, slide_id_entries)
        enforce_schema_order(elem, "presentation")
        final_pres_xml = f"{XML_DECL}{ET.tostring(elem, encoding='unicode')}"
        self.pkg_writer.replace_part(
            pres_part, final_pres_xml.encode("utf-8"), content_type=main_ct
        )

    def _write_own_theme(self, theme_xml: bytes) -> str:
        """Write a theme part for a notes or handout master and return its rels target.

        PowerPoint 2010 rejects a deck (COM error -2134208493) whose notes master
        shares ``theme1.xml`` with the slide master, so each synthesized master
        gets the next unused ``ppt/theme/themeN.xml``, as PowerPoint itself does.
        """
        n = 1
        while True:
            part = f"ppt/theme/theme{n}.xml"
            in_source = self.source_pkg is not None and self.source_pkg.has_part(part)
            if not in_source and part not in self._written_theme_parts:
                break
            n += 1
        self._written_theme_parts.add(part)
        self.pkg_writer.replace_part(part, theme_xml, content_type=CT_THEME)
        return f"../theme/theme{n}.xml"

    def _lossless_theme_bytes(self) -> bytes | None:
        """The source deck's first theme, copied for a newly created master."""
        assert self.source_pkg is not None
        if self.source_pkg.has_part("ppt/theme/theme1.xml"):
            return self.source_pkg.read_part("ppt/theme/theme1.xml")
        return None

    def _make_media_resolver(
        self, slide: Slide, slide_part: str, slide_rels: RelationshipBuilder
    ) -> Callable[[str], str]:
        """Resolver that writes media, chart, diagram and hyperlink parts for one slide."""
        link_cache: dict[str, str] = {}
        media_cache: dict[str, dict[str, str]] = {}

        def media_resolver(media_key: str) -> str:
            if media_key.startswith(("hlink:", "sldjump:")):
                if media_key not in link_cache:
                    link_cache[media_key] = self._link_rel(media_key, slide_rels)
                return link_cache[media_key]
            if media_key.startswith(("media_poster:", "media_p14:", "media_file:")):
                prefix, shape_id = media_key.split(":", 1)
                if shape_id not in media_cache:
                    target_shape = next(
                        (sh for sh in iter_shapes(slide.shapes) if sh.id == shape_id), None
                    )
                    m_item = target_shape.media_item if target_shape else None
                    media_map = self.pres.props.get("_media_map", {})

                    # 1. Media binary Part
                    raw_media = m_item.media_bytes if m_item else None
                    if raw_media is None and m_item and m_item.media_path:
                        raw_media = media_map.get(m_item.media_path)
                        if raw_media is None and os.path.exists(m_item.media_path):
                            try:
                                raw_media = Path(m_item.media_path).read_bytes()
                            except OSError:
                                logger.warning(
                                    "Could not read media %s; it is left out of the saved file",
                                    m_item.media_path,
                                    exc_info=True,
                                )
                    if raw_media is None:
                        raw_media = b""

                    if m_item and self._is_source_media(m_item.media_path, raw_media):
                        m_part = str(m_item.media_path)
                    else:
                        m_ext = m_item.extension if m_item else "mp4"
                        m_filename = f"media{self._media_counter}.{m_ext}"
                        self._media_counter += 1
                        m_part = f"ppt/media/{m_filename}"
                        ct = (m_item.content_type if m_item else None) or guess_media_content_type(
                            m_filename
                        )
                        self.pkg_writer.replace_part(m_part, raw_media, content_type=ct)

                    file_type = REL_AUDIO if m_item and m_item.is_audio else REL_VIDEO
                    if m_item and m_item.is_embedded_wav:  # a:wavAudioFile has no p14:media
                        file_rid = self._media_rel(slide_rels, slide_part, file_type, m_part)
                        p14_rid = file_rid
                    else:
                        p14_rid = self._media_rel(slide_rels, slide_part, REL_MEDIA, m_part)
                        file_rid = self._media_rel(slide_rels, slide_part, file_type, m_part)

                    # 2. Poster image Part
                    raw_poster = m_item.poster_bytes if m_item else None
                    if raw_poster is None and m_item and m_item.poster_path:
                        raw_poster = media_map.get(m_item.poster_path)
                    if raw_poster is None and target_shape and target_shape.media:
                        raw_poster = media_map.get(target_shape.media)
                        if raw_poster is None and os.path.exists(target_shape.media):
                            try:
                                raw_poster = Path(target_shape.media).read_bytes()
                            except OSError:
                                logger.warning(
                                    "Could not read poster image %s; it is left out of the file",
                                    target_shape.media,
                                    exc_info=True,
                                )
                    if raw_poster is None:
                        # Default minimal 1x1 transparent PNG
                        raw_poster = (
                            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06"
                            b"\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
                            b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
                        )

                    p_ext = "png"
                    if m_item and m_item.poster_path and "." in m_item.poster_path:
                        cand = m_item.poster_path.rsplit(".", 1)[-1].lower()
                        if cand in ("png", "jpg", "jpeg", "gif", "bmp", "webp"):
                            p_ext = cand
                    elif target_shape and target_shape.media and "." in target_shape.media:
                        cand = target_shape.media.rsplit(".", 1)[-1].lower()
                        if cand in ("png", "jpg", "jpeg", "gif", "bmp", "webp"):
                            p_ext = cand

                    p_key = (m_item.poster_path if m_item else None) or (
                        target_shape.media if target_shape else None
                    )
                    if self._is_source_media(p_key, raw_poster):
                        p_part = str(p_key)
                    else:
                        p_part = self._write_image(raw_poster, p_ext, f"image/{p_ext}")
                    poster_rid = self._media_rel(slide_rels, slide_part, REL_IMAGE, p_part)

                    media_cache[shape_id] = {
                        "poster": poster_rid,
                        "p14": p14_rid,
                        "file": file_rid,
                    }

                info = media_cache[shape_id]
                if prefix == "media_poster":
                    return info["poster"]
                elif prefix == "media_p14":
                    return info["p14"]
                else:
                    return info["file"]

            if media_key.startswith("diagram_"):
                prefix, shape_id = media_key.split(":", 1)
                diag_kind = prefix.split("_", 1)[1]
                if shape_id not in media_cache:
                    target_shape = next(
                        (sh for sh in iter_shapes(slide.shapes) if sh.id == shape_id), None
                    )
                    kept = self._source_frames.relationships(target_shape, slide_part, slide_rels)
                    if kept is not None:
                        media_cache[shape_id] = kept
                    elif target_shape and getattr(target_shape, "sa", None):
                        self._diagram_counter += 1
                        slide_num = "".join(ch for ch in slide_part if ch.isdigit()) or "1"
                        diag_tag = f"diag_s{slide_num}_{self._diagram_counter}"
                        sa_data = target_shape.sa
                        l_name = sa_data.get("layout", "process")
                        c_name = sa_data.get("colors", "ocean")
                        s_name = sa_data.get("style", "moderate")
                        d_part = f"ppt/diagrams/data_{diag_tag}.xml"
                        pictures = self._diagram_pictures(sa_data, d_part)
                        d_xml = data_xml(sa_data, key=diag_tag, pictures=pictures).encode("utf-8")
                        l_xml = layout_xml(l_name).encode("utf-8")
                        c_xml = colors_xml(c_name).encode("utf-8")
                        q_xml = style_xml(s_name).encode("utf-8")

                        l_part = f"ppt/diagrams/layout_{diag_tag}.xml"
                        c_part = f"ppt/diagrams/colors_{diag_tag}.xml"
                        q_part = f"ppt/diagrams/quickStyle_{diag_tag}.xml"

                        pw = self.pkg_writer
                        pw.replace_part(d_part, d_xml, content_type=CT_DIAGRAM_DATA)
                        pw.replace_part(l_part, l_xml, content_type=CT_DIAGRAM_LAYOUT)
                        pw.replace_part(c_part, c_xml, content_type=CT_DIAGRAM_COLORS)
                        pw.replace_part(q_part, q_xml, content_type=CT_DIAGRAM_STYLE)

                        dm_target = f"../diagrams/data_{diag_tag}.xml"
                        lo_target = f"../diagrams/layout_{diag_tag}.xml"
                        cs_target = f"../diagrams/colors_{diag_tag}.xml"
                        qs_target = f"../diagrams/quickStyle_{diag_tag}.xml"

                        dm_rid = slide_rels.add(REL_DIAGRAM_DATA, dm_target)
                        lo_rid = slide_rels.add(REL_DIAGRAM_LAYOUT, lo_target)
                        cs_rid = slide_rels.add(REL_DIAGRAM_COLORS, cs_target)
                        qs_rid = slide_rels.add(REL_DIAGRAM_STYLE, qs_target)

                        media_cache[shape_id] = {
                            "dm": dm_rid,
                            "lo": lo_rid,
                            "cs": cs_rid,
                            "qs": qs_rid,
                        }
                if shape_id in media_cache:
                    return media_cache[shape_id].get(diag_kind, "")

            if media_key.startswith("chart:"):
                chart_id = media_key.split(":", 1)[1]
                chart_shape = next(
                    (sh for sh in iter_shapes(slide.shapes) if sh.id == chart_id), None
                )
                kept = self._source_frames.relationships(chart_shape, slide_part, slide_rels)
                if kept is not None:
                    return kept["chart"]
                c_idx = self._free_chart_number()
                c_data = chart_shape.chart if chart_shape and chart_shape.chart else {}
                from atboffice.modules.presentation.chart.io import (
                    chart_to_xml,
                    create_embedded_workbook,
                )
                from atboffice.modules.presentation.chart.model import ChartData
                from atboffice.modules.presentation.chart.user_shapes import (
                    CT_USER_SHAPES,
                    REL_USER_SHAPES,
                    user_shapes_part,
                )

                chart_part = f"ppt/charts/chart{c_idx}.xml"
                c_rels = RelationshipBuilder()
                picture_rid = ""
                chart_dict = c_data.to_dict() if isinstance(c_data, ChartData) else c_data
                behind = decode_data_uri(str((chart_dict.get("bg") or {}).get("src") or ""))
                if behind is not None:
                    picture = self._write_image(*behind, image_content_type(behind[1]))
                    picture_rid = self._media_rel(c_rels, chart_part, REL_IMAGE, picture)
                shapes_rid = ""
                drawn = user_shapes_part(chart_dict.get("userShapes"))
                if drawn is not None:
                    self.pkg_writer.replace_part(
                        f"ppt/drawings/chartShapes{c_idx}.xml", drawn, content_type=CT_USER_SHAPES
                    )
                    shapes_rid = c_rels.add(REL_USER_SHAPES, f"../drawings/chartShapes{c_idx}.xml")
                c_xml = chart_to_xml(
                    c_data, picture_rid=picture_rid, user_shapes_rid=shapes_rid
                ).encode("utf-8")
                self.pkg_writer.replace_part(
                    chart_part,
                    c_xml,
                    content_type="application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
                )

                chart_data_obj = (
                    c_data if isinstance(c_data, ChartData) else ChartData.from_dict(c_data)
                )
                wb_bytes = (
                    chart_data_obj.embedded_workbook
                    if chart_data_obj.embedded_workbook
                    else create_embedded_workbook(chart_data_obj)
                )
                if wb_bytes:
                    wb_part = f"ppt/embeddings/Microsoft_Excel_Worksheet{c_idx}.xlsx"
                    self.pkg_writer.replace_part(
                        wb_part,
                        wb_bytes,
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                    c_rels.add(
                        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/package",
                        f"../embeddings/Microsoft_Excel_Worksheet{c_idx}.xlsx",
                    )
                if wb_bytes or picture_rid or shapes_rid:
                    self.pkg_writer.replace_part(
                        f"ppt/charts/_rels/chart{c_idx}.xml.rels",
                        c_rels.to_xml(),
                        content_type="application/vnd.openxmlformats-package.relationships+xml",
                    )

                return slide_rels.add(
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart",
                    f"../charts/chart{c_idx}.xml",
                )

            if media_key.startswith(PART_KEY):
                old_rid, shape_id = media_key[len(PART_KEY) :].split(":", 1)
                if media_key not in media_cache:
                    owner = next((sh for sh in slide.shapes if sh.id == shape_id), None)
                    source = owner.alt_content if owner is not None else None
                    if source is None or source.parts is None:
                        return ""
                    kept = self._source_frames.link_parts(source.parts, slide_part, slide_rels)
                    for rid in kept:
                        media_cache[f"{PART_KEY}{rid}:{shape_id}"] = kept
                return media_cache[media_key].get(old_rid, "")

            if media_key.startswith(OLE_KEY):
                shape = next(
                    (s for s in iter_shapes(slide.shapes) if s.id == media_key[len(OLE_KEY) :]),
                    None,
                )
                return self._object_rel(shape.ole or {}, slide_rels) if shape else ""

            if media_key == SOUND_KEY:
                return self._transition_sound_rel(slide.transition, slide_rels)

            decoded = decode_data_uri(media_key)
            if decoded is not None:
                uri_bytes, uri_ext = decoded
                part = self._write_image(uri_bytes, uri_ext, image_content_type(uri_ext))
                return self._media_rel(slide_rels, slide_part, REL_IMAGE, part)

            media_map = self.pres.props.get("_media_map", {})
            raw_bytes = media_map.get(media_key)
            if self._is_source_media(media_key, raw_bytes):
                return self._media_rel(slide_rels, slide_part, REL_IMAGE, media_key)
            if raw_bytes is None and os.path.exists(media_key):
                try:
                    raw_bytes = Path(media_key).read_bytes()
                except OSError:
                    logger.warning(
                        "Could not read media %s; it is left out of the saved file",
                        media_key,
                        exc_info=True,
                    )
            if raw_bytes is None:
                raw_bytes = b""

            ext = "png"
            if "." in media_key:
                ext = media_key.rsplit(".", 1)[-1].lower()

            part = self._write_image(raw_bytes, ext, f"image/{ext}")
            return self._media_rel(slide_rels, slide_part, REL_IMAGE, part)

        return media_resolver

    def _is_source_media(self, key: str | None, data: bytes | None) -> bool:
        """True when ``key`` names media of the loaded file that still has its bytes (#951)."""
        return (
            self.source_pkg is not None
            and key is not None
            and key.startswith("ppt/media/")
            and self.source_pkg.has_part(key)
            and (data is None or data == self.source_pkg.read_part(key))
        )

    def _write_image(self, data: bytes, ext: str, content_type: str) -> str:
        """Write a new picture, once per save however often the deck shows it; its part name."""
        key = (ext, hashlib.sha256(data).hexdigest())
        part = self._written_images.get(key)
        if part is None:
            part = f"ppt/media/image{self._media_counter}.{ext}"
            self._media_counter += 1
            self.pkg_writer.replace_part(part, data, content_type=content_type)
            self._written_images[key] = part
        return part

    def _diagram_pictures(self, sa: dict[str, Any], data_part: str) -> dict[str, str]:
        """The pictures of a diagram that is written anew, for its ``data_part`` (#1362)."""
        rels = RelationshipBuilder()
        out: dict[str, str] = {}
        for item_id, kept in (sa.get("pictures") or {}).items():
            fill = picture_fill(kept)
            if not fill.image_bytes:
                continue
            part = fill.image_path
            if not self._is_source_media(part, fill.image_bytes):
                ext = posixpath.splitext(part)[1].lstrip(".").lower() or "png"
                part = self._write_image(fill.image_bytes, ext, image_content_type(ext))
            rid = self._media_rel(rels, data_part, REL_IMAGE, part)
            out[item_id] = fill_to_xml(fill, embed_rid=rid)
        if out:
            self.pkg_writer.replace_part(
                f"ppt/diagrams/_rels/{posixpath.basename(data_part)}.rels",
                rels.to_xml(),
                content_type="application/vnd.openxmlformats-package.relationships+xml",
            )
        return out

    @staticmethod
    def _media_rel(rels: RelationshipBuilder, owner: str, rel_type: str, part: str) -> str:
        """The id of the relationship from ``owner`` to the media ``part``, added if missing."""
        for rid, target in rels.parts(owner, rel_type).items():
            if target == part:
                return rid
        return rels.add(rel_type, posixpath.relpath(part, posixpath.dirname(owner)))

    def _free_chart_number(self) -> int:
        """A number no chart and no chart's workbook uses, kept charts' included."""
        taken = {name.lower() for name in self.pkg_writer.part_names()}
        while (
            f"ppt/charts/chart{self._chart_counter}.xml" in taken
            or f"ppt/embeddings/microsoft_excel_worksheet{self._chart_counter}.xlsx" in taken
        ):
            self._chart_counter += 1
        self._chart_counter += 1
        return self._chart_counter - 1

    def _object_rel(self, ole: dict[str, Any], slide_rels: RelationshipBuilder) -> str:
        """Relationship to an object's file: linked, already in the deck, or added now."""
        if ole.get("link"):
            return slide_rels.add(REL_OLE, str(ole["link"]), target_mode="External")
        key = str(ole.get("key") or "")
        if self.source_pkg is not None and self.source_pkg.has_part(key):
            target = posixpath.relpath(key, "ppt/slides")
            return slide_rels.add(str(ole.get("rel") or REL_OLE), target)
        data = self.pres.props.get("_media_map", {}).get(key)
        if data is None:
            logger.warning("Object %s has no file; its picture is saved alone", ole.get("name"))
            return ""
        ext = posixpath.splitext(key)[1].lstrip(".").lower() or "bin"
        self._object_counter += 1
        while self.source_pkg is not None and self.source_pkg.has_part(
            f"ppt/embeddings/oleObject{self._object_counter}.{ext}"
        ):
            self._object_counter += 1
        part = f"ppt/embeddings/oleObject{self._object_counter}.{ext}"
        _prog_id, content_type = OBJECT_TYPES.get(
            ext, ("", "application/vnd.openxmlformats-officedocument.oleObject")
        )
        self.pkg_writer.replace_part(part, data, content_type=content_type)
        rel = ole.get("rel") or (REL_PACKAGE if ext in PACKAGE_TYPES else REL_OLE)
        return slide_rels.add(str(rel), posixpath.relpath(part, "ppt/slides"))

    def _transition_sound_rel(
        self, trans: Transition | None, slide_rels: RelationshipBuilder
    ) -> str:
        """Embed the transition's sound once per deck; its relationship id, "" without one."""
        if trans is None or not trans.sound:
            return ""
        key = trans.sound_key or trans.sound
        if self.source_pkg is not None and self.source_pkg.has_part(key):
            return slide_rels.add(REL_AUDIO, posixpath.relpath(key, "ppt/slides"))
        if key not in self._sound_files:
            data = self.pres.props.get("_media_map", {}).get(trans.sound_key)
            if data is None and not trans.sound_key:
                data = builtin_sound(trans.sound)
            if data is None:
                return ""
            name = f"audio{self._media_counter}.wav"
            self._media_counter += 1
            self.pkg_writer.replace_part(f"ppt/media/{name}", data, content_type="audio/x-wav")
            self._sound_files[key] = name
        return slide_rels.add(REL_AUDIO, f"../media/{self._sound_files[key]}")

    def _link_rel(self, key: str, slide_rels: RelationshipBuilder) -> str:
        """Relationship for an ``hlink:<url>`` or ``sldjump:<slide id|part:name>`` key."""
        if key.startswith("hlink:"):
            return slide_rels.add(REL_HYPERLINK, key[6:], target_mode="External")
        ref = key[len("sldjump:") :]
        part = ref[5:] if ref.startswith("part:") else self._slide_parts.get(ref, "")
        if not part:
            return ""
        return slide_rels.add(REL_SLIDE, f"../slides/{posixpath.basename(part)}")

    def _seed_part_counters(self) -> None:
        """Start new media/chart/diagram part numbers above those already in the package.

        Without this a re-serialized slide would write ``ppt/media/image1.png`` over
        a picture another, untouched slide still points at.
        """
        assert self.source_pkg is not None
        media_max = chart_max = 0
        diagrams = 0
        for part in self.source_pkg.parts():
            if part.startswith("ppt/media/"):
                m = re.search(r"(\d+)\.[^./]+$", part)
                if m:
                    media_max = max(media_max, int(m.group(1)))
            elif part.startswith("ppt/charts/chart") and part.endswith(".xml"):
                m = re.search(r"chart(\d+)\.xml$", part)
                if m:
                    chart_max = max(chart_max, int(m.group(1)))
            elif part.startswith("ppt/diagrams/data"):
                diagrams += 1
        self._media_counter = media_max + 1
        self._chart_counter = chart_max + 1
        self._diagram_counter = diagrams

    def _write_lossless_notes(
        self, slide: Slide, slide_part: str, s_rels: RelationshipBuilder
    ) -> None:
        """Write, rewrite or drop the speaker notes part of a re-serialized slide."""
        assert self.source_pkg is not None
        orig = getattr(slide, "_original_state", None) or {}
        text = slide.notes or ""
        targets = s_rels.targets_of(REL_NOTES_SLIDE)
        if targets and orig.get("notes", "") == text:
            return  # untouched notes keep their original part byte-for-byte
        if not text.strip():
            for target in s_rels.remove_type(REL_NOTES_SLIDE):
                notes_part = posixpath.normpath(posixpath.join("ppt/slides", target))
                self.pkg_writer.delete_part(notes_part)
                self.pkg_writer.delete_part(
                    f"ppt/notesSlides/_rels/{posixpath.basename(notes_part)}.rels"
                )
            return
        if targets:
            notes_part = posixpath.normpath(posixpath.join("ppt/slides", targets[0]))
        else:
            num = "".join(ch for ch in posixpath.basename(slide_part) if ch.isdigit()) or "1"
            notes_part = f"ppt/notesSlides/notesSlide{num}.xml"
            while self.source_pkg.has_part(notes_part):
                num += "0"
                notes_part = f"ppt/notesSlides/notesSlide{num}.xml"
            s_rels.add(REL_NOTES_SLIDE, f"../notesSlides/{posixpath.basename(notes_part)}")
        self.pkg_writer.replace_part(
            notes_part,
            notes_slide_to_xml(text).encode("utf-8"),
            content_type=CT_NOTES_SLIDE,
        )
        nm_part = self._ensure_lossless_notes_master()
        n_rels = RelationshipBuilder()
        n_rels.add(REL_NOTES_MASTER, f"../notesMasters/{posixpath.basename(nm_part)}")
        n_rels.add(REL_SLIDE, f"../slides/{posixpath.basename(slide_part)}")
        self.pkg_writer.replace_part(
            f"ppt/notesSlides/_rels/{posixpath.basename(notes_part)}.rels",
            n_rels.to_xml(),
            content_type="application/vnd.openxmlformats-package.relationships+xml",
        )

    def _ensure_lossless_notes_master(self) -> str:
        """Return the notes master part, creating one when the source had none."""
        assert self.source_pkg is not None
        nm_part = self.pres.props.get("_notes_master_part") or "ppt/notesMasters/notesMaster1.xml"
        if not self.source_pkg.has_part(nm_part) and not self._created_notes_master:
            self._created_notes_master = True
            self.pkg_writer.replace_part(
                nm_part,
                build_notes_master_xml(self.pres.notes_master).encode("utf-8"),
                content_type=CT_NOTES_MASTER,
            )
            theme_bytes = self._lossless_theme_bytes()
            if theme_bytes is not None:
                nm_rels = RelationshipBuilder()
                nm_rels.add(REL_THEME, self._write_own_theme(theme_bytes))
                self.pkg_writer.replace_part(
                    f"ppt/notesMasters/_rels/{posixpath.basename(nm_part)}.rels",
                    nm_rels.to_xml(),
                    content_type="application/vnd.openxmlformats-package.relationships+xml",
                )
        return nm_part

    def _custom_show_id(self) -> int | None:
        """The id of the custom show Set Up Show runs, or None for the deck or a range."""
        name = self.pres.show.custom_show
        return next((c.id for c in self.pres.custom_shows if name and c.name == name), None)

    def _patch_lossless_designs(self) -> None:
        """Patch theme colours/fonts and master backgrounds of edited designs."""
        assert self.source_pkg is not None
        parts: dict[str, dict[str, str]] = self.pres.props.get("_design_parts", {})
        originals: dict[str, dict[str, Any]] = self.pres.props.get("_original_designs", {})
        for d_id, loc in parts.items():
            design = self.pres.designs.get(d_id)
            orig = originals.get(d_id)
            if design is None or orig is None:
                continue
            theme = loc.get("theme") or ""
            effects_changed = design.effects != orig["effects"]
            if (
                effects_changed
                or design.colors.to_dict() != orig["colors"]
                or dict(design.fonts) != orig["fonts"]
            ) and self.source_pkg.has_part(theme):
                self.pkg_writer.replace_part(
                    theme,
                    patch_theme_xml(self.source_pkg.read_part(theme), design, effects_changed),
                    content_type=CT_THEME,
                )
            master = loc.get("master") or ""
            bg = design.bg.to_dict() if design.bg is not None else None
            if bg != orig["bg"] and self.source_pkg.has_part(master):
                self.pkg_writer.replace_part(
                    master,
                    patch_master_bg_xml(self.source_pkg.read_part(master), design),
                    content_type=CT_SLIDE_MASTER,
                )
            if footer_kinds(design) != orig["footers"] and self.source_pkg.has_part(master):
                self.pkg_writer.replace_part(
                    master,
                    sync_master_footers(self.pkg_writer.read_part(master), design),
                    content_type=CT_SLIDE_MASTER,
                )

    def _write_lossless_roundtrip(self) -> None:
        """Preserve unmodified slides, masters, themes, and media byte-for-byte."""
        assert self.source_pkg is not None
        main_ct = self._resolve_main_content_type()
        slide_part_map: dict[str, str] = self.pres.props.get("_slide_part_map", {})

        self._seed_part_counters()

        # Track existing slide parts
        existing_parts_set = set(slide_part_map.values())
        live_slides_parts: list[tuple[Slide, str]] = []

        max_slide_num = 0
        for p in self.source_pkg.parts():
            if p.startswith("ppt/slides/slide") and p.endswith(".xml"):
                num_str = p[len("ppt/slides/slide") : -4]
                if num_str.isdigit():
                    max_slide_num = max(max_slide_num, int(num_str))

        # Name every slide part first so links can jump to slides written later.
        for slide in self.pres.slides:
            if not slide_part_map.get(slide.id):
                max_slide_num += 1
                slide_part_map[slide.id] = f"ppt/slides/slide{max_slide_num}.xml"
        self._slide_parts = dict(slide_part_map)
        self._layouts.write_lossless()

        # Check each slide in presentation
        for slide in self.pres.slides:
            part_name = slide_part_map.get(slide.id)
            if not part_name:
                max_slide_num += 1
                part_name = f"ppt/slides/slide{max_slide_num}.xml"
                slide_part_map[slide.id] = part_name

            live_slides_parts.append((slide, part_name))

            # Check if slide is unmodified
            orig_state = getattr(slide, "_original_state", None)
            is_dirty = getattr(slide, "is_dirty", False)

            if (
                not is_dirty
                and orig_state is not None
                and slide.to_dict() == orig_state
                and self.source_pkg.has_part(part_name)
            ):
                # Unmodified: Keep byte-for-byte!
                continue

            # Modified or newly added slide: Re-serialize
            s_rels_path = f"ppt/slides/_rels/{posixpath.basename(part_name)}.rels"
            s_rels = RelationshipBuilder()
            if self.source_pkg.has_part(s_rels_path):
                # Copy existing relationships
                for r in self.source_pkg.get_relationships(part_name):
                    s_rels.add(r.type, r.target, target_mode=r.target_mode, rel_id=r.id)
            else:
                s_rels.add(REL_SLIDE_LAYOUT, "../slideLayouts/slideLayout1.xml")
            self._layouts.link_slide(slide, part_name, s_rels)

            slide_part = part_name

            resolver = self._make_media_resolver(slide, slide_part, s_rels)
            s_xml = slide_to_xml(
                slide,
                design=self.primary_design,
                media_resolver=resolver,
                controls=ControlWriter(slide, slide_part, s_rels, self.pkg_writer, self.source_pkg),
                objects=ObjectFrameWriter(slide_part, s_rels, self.pkg_writer, self.source_pkg),
                follow_theme_fonts=orig_state is not None
                and self.source_pkg.has_part(part_name)
                and (orig_state["design"], orig_state["layout"]) == (slide.design_id, slide.layout),
            )
            self._source_frames.finish_slide(slide_part, s_rels)
            self.pkg_writer.replace_part(part_name, s_xml.encode("utf-8"), content_type=CT_SLIDE)

            self._write_lossless_notes(slide, part_name, s_rels)

            # Comments on this modified slide
            if not slide.comments:
                for target in s_rels.remove_type(REL_COMMENTS):
                    self.pkg_writer.delete_part(
                        posixpath.normpath(posixpath.join("ppt/slides", target))
                    )
            if slide.comments:
                cm_lst_elem = ET.Element(f"{{{NS_P}}}cmLst")
                for cm in slide.comments:
                    cm_elem = ET.SubElement(cm_lst_elem, f"{{{NS_P}}}cm")
                    cm_elem.attrib["authorId"] = str(cm.author_id)
                    if cm.created:
                        cm_elem.attrib["dt"] = cm.created
                    cm_elem.attrib["idx"] = str(cm.idx)

                    pos_elem = ET.SubElement(cm_elem, f"{{{NS_P}}}pos")
                    pos_elem.attrib["x"] = str(round(cm.x * COMMENT_UNITS_PER_PT))
                    pos_elem.attrib["y"] = str(round(cm.y * COMMENT_UNITS_PER_PT))

                    text_elem = ET.SubElement(cm_elem, f"{{{NS_P}}}text")
                    text_elem.text = cm.text

                stem = Path(part_name).stem
                num_str = "".join(ch for ch in stem if ch.isdigit()) or "1"
                c_part = f"ppt/comments/comment{num_str}.xml"
                c_xml = f"{XML_DECL}{ET.tostring(cm_lst_elem, encoding='unicode')}"
                self.pkg_writer.replace_part(
                    c_part,
                    c_xml.encode("utf-8"),
                    content_type=CT_COMMENTS,
                )
                if not s_rels.has_type(REL_COMMENTS):
                    s_rels.add(REL_COMMENTS, f"../comments/comment{num_str}.xml")

            self.pkg_writer.replace_part(
                s_rels_path,
                s_rels.to_xml(),
                content_type="application/vnd.openxmlformats-package.relationships+xml",
            )

        # Delete any removed slides
        live_parts_set = {p for _, p in live_slides_parts}
        for dead_part in existing_parts_set - live_parts_set:
            self.pkg_writer.delete_part(dead_part)
            dead_rels = f"ppt/slides/_rels/{posixpath.basename(dead_part)}.rels"
            self.pkg_writer.delete_part(dead_rels)

        # Update ppt/presentation.xml and its rels
        pres_part = "ppt/presentation.xml"
        pres_rels_path = "ppt/_rels/presentation.xml.rels"

        pres_rels = RelationshipBuilder()
        rel_map_by_target: dict[str, str] = {}
        for r in self.source_pkg.get_relationships(pres_part):
            target_norm = posixpath.normpath(posixpath.join("ppt", r.target)).replace("\\", "/")
            if (r.type == REL_SLIDE or r.type.endswith("/slide")) and (
                target_norm not in live_parts_set
            ):
                continue  # slide was deleted: drop its relationship too
            if target_norm.startswith("ppt/"):
                target_rel = target_norm[4:]
            else:
                target_rel = r.target
            rel_map_by_target[target_rel] = r.id
            pres_rels.add(r.type, r.target, target_mode=r.target_mode, rel_id=r.id)

        slide_id_entries: list[tuple[int, str]] = []
        slide_ids = assign_slide_ids([s for s, _ in live_slides_parts])
        for i, (_, p_name) in enumerate(live_slides_parts, start=1):
            p_rel = f"slides/{posixpath.basename(p_name)}"
            rid = rel_map_by_target.get(p_rel)
            if not rid:
                rid = pres_rels.add(REL_SLIDE, p_rel)
                rel_map_by_target[p_rel] = rid
            slide_id_entries.append((slide_ids[i - 1], rid))

        # Comment Authors
        all_comments = [c for s in self.pres.slides for c in s.comments]
        if all_comments or self.pres.comment_authors:
            for cm in all_comments:
                if not self.pres.find_author(cm.author_id):
                    self.pres.get_or_create_author(name=f"Author {cm.author_id}")

            author_last_idx: dict[str, int] = {a.id: a.last_idx for a in self.pres.comment_authors}
            for cm in all_comments:
                author_last_idx[cm.author_id] = max(author_last_idx.get(cm.author_id, 0), cm.idx)

            ca_elem = ET.Element(f"{{{NS_P}}}cmAuthorLst")
            for auth in self.pres.comment_authors:
                last_idx = author_last_idx.get(auth.id, auth.last_idx)
                sub = ET.SubElement(ca_elem, f"{{{NS_P}}}cmAuthor")
                sub.attrib["id"] = str(auth.id)
                sub.attrib["name"] = auth.name
                sub.attrib["initials"] = auth.initials or auth.name[:2].upper()
                sub.attrib["lastIdx"] = str(last_idx)
                sub.attrib["clrIdx"] = str(auth.color_idx)

            ca_xml = f"{XML_DECL}{ET.tostring(ca_elem, encoding='unicode')}"
            self.pkg_writer.replace_part(
                "ppt/commentAuthors.xml",
                ca_xml.encode("utf-8"),
                content_type=CT_COMMENT_AUTHORS,
            )
            if not pres_rels.has_type(REL_COMMENT_AUTHORS):
                pres_rels.add(REL_COMMENT_AUTHORS, "commentAuthors.xml")

        # Handout Master & Notes Master (only modify/create if changed from loaded state)
        hm_dirty = self.pres.handout_master.to_dict() != self.pres.props.get(
            "_original_handout_master"
        )
        nm_dirty = self.pres.notes_master.to_dict() != self.pres.props.get("_original_notes_master")
        new_hm_rid: str | None = None
        new_nm_rid: str | None = None

        if hm_dirty:
            hm_part = self.pres.props.get("_handout_master_part") or (
                "ppt/handoutMasters/handoutMaster1.xml"
            )
            if self.source_pkg.has_part(hm_part):
                patched_hm = patch_handout_master_xml(
                    self.source_pkg.read_part(hm_part), self.pres.handout_master
                )
                self.pkg_writer.replace_part(hm_part, patched_hm, content_type=CT_HANDOUT_MASTER)
            else:
                hm_xml = build_handout_master_xml(self.pres.handout_master)
                self.pkg_writer.replace_part(
                    hm_part, hm_xml.encode("utf-8"), content_type=CT_HANDOUT_MASTER
                )
                theme_bytes = self._lossless_theme_bytes()
                if theme_bytes is not None:
                    hm_rels = RelationshipBuilder()
                    hm_rels.add(REL_THEME, self._write_own_theme(theme_bytes))
                    self.pkg_writer.replace_part(
                        f"ppt/handoutMasters/_rels/{posixpath.basename(hm_part)}.rels",
                        hm_rels.to_xml(),
                        content_type="application/vnd.openxmlformats-package.relationships+xml",
                    )
                if not pres_rels.has_type(REL_HANDOUT_MASTER):
                    hm_rel_target = hm_part[4:] if hm_part.startswith("ppt/") else hm_part
                    new_hm_rid = pres_rels.add(REL_HANDOUT_MASTER, hm_rel_target)

        if self._created_notes_master and not pres_rels.has_type(REL_NOTES_MASTER):
            nm_part = self.pres.props.get("_notes_master_part") or (
                "ppt/notesMasters/notesMaster1.xml"
            )
            new_nm_rid = pres_rels.add(REL_NOTES_MASTER, nm_part[4:])
        if nm_dirty and not self._created_notes_master:
            nm_part = self.pres.props.get("_notes_master_part") or (
                "ppt/notesMasters/notesMaster1.xml"
            )
            if self.source_pkg.has_part(nm_part):
                patched_nm = patch_notes_master_xml(
                    self.source_pkg.read_part(nm_part), self.pres.notes_master
                )
                self.pkg_writer.replace_part(nm_part, patched_nm, content_type=CT_NOTES_MASTER)
            else:
                nm_xml = build_notes_master_xml(self.pres.notes_master)
                self.pkg_writer.replace_part(
                    nm_part, nm_xml.encode("utf-8"), content_type=CT_NOTES_MASTER
                )
                theme_bytes = self._lossless_theme_bytes()
                if theme_bytes is not None:
                    nm_rels = RelationshipBuilder()
                    nm_rels.add(REL_THEME, self._write_own_theme(theme_bytes))
                    self.pkg_writer.replace_part(
                        f"ppt/notesMasters/_rels/{posixpath.basename(nm_part)}.rels",
                        nm_rels.to_xml(),
                        content_type="application/vnd.openxmlformats-package.relationships+xml",
                    )
                if not pres_rels.has_type(REL_NOTES_MASTER):
                    nm_rel_target = nm_part[4:] if nm_part.startswith("ppt/") else nm_part
                    new_nm_rid = pres_rels.add(REL_NOTES_MASTER, nm_rel_target)

        self._patch_lossless_designs()
        self._layouts.patch_masters()
        if self.pres.show.to_dict() != self.pres.props.get("_original_show"):
            pp_part = self.pres.props.get("_pres_props_part") or "ppt/presProps.xml"
            src = self.source_pkg.read_part(pp_part) if self.source_pkg.has_part(pp_part) else None
            self.pkg_writer.replace_part(
                pp_part,
                patch_pres_props_xml(src, self.pres.show, self._custom_show_id()),
                content_type=CT_PRES_PROPS,
            )
            if src is None and not pres_rels.has_type(REL_PRES_PROPS):
                pres_rels.add(REL_PRES_PROPS, pp_part[4:])

        self.pkg_writer.replace_part(
            pres_rels_path,
            pres_rels.to_xml(),
            content_type="application/vnd.openxmlformats-package.relationships+xml",
        )

        # Update ppt/presentation.xml content
        pres_bytes = self.source_pkg.read_part(pres_part)
        pres_elem = ET.fromstring(pres_bytes)

        if new_hm_rid is not None and pres_elem.find(f"{{{NS_P}}}handoutMasterIdLst") is None:
            hm_lst = ET.SubElement(pres_elem, f"{{{NS_P}}}handoutMasterIdLst")
            ET.SubElement(hm_lst, f"{{{NS_P}}}handoutMasterId", **{f"{{{NS_R}}}id": new_hm_rid})
        if new_nm_rid is not None and pres_elem.find(f"{{{NS_P}}}notesMasterIdLst") is None:
            nm_lst = ET.SubElement(pres_elem, f"{{{NS_P}}}notesMasterIdLst")
            ET.SubElement(nm_lst, f"{{{NS_P}}}notesMasterId", **{f"{{{NS_R}}}id": new_nm_rid})

        # Update dimensions
        sz_elem = pres_elem.find(f"{{{NS_P}}}sldSz")
        if sz_elem is None:
            sz_elem = pres_elem.find("sldSz")
        if sz_elem is not None:
            sz_elem.set("cx", str(pt_to_emu(self.pres.w)))
            sz_elem.set("cy", str(pt_to_emu(self.pres.h)))

        # Update slide ID list
        sld_id_lst = pres_elem.find(f"{{{NS_P}}}sldIdLst")
        if sld_id_lst is None:
            sld_id_lst = pres_elem.find("sldIdLst")
        if sld_id_lst is None:
            sld_id_lst = ET.SubElement(pres_elem, f"{{{NS_P}}}sldIdLst")
        else:
            sld_id_lst.clear()

        for sid, rid in slide_id_entries:
            ET.SubElement(sld_id_lst, f"{{{NS_P}}}sldId", id=str(sid), **{f"{{{NS_R}}}id": rid})

        ext_lst = pres_elem.find(f"{{{NS_P}}}extLst")
        if ext_lst is not None:
            for ext in list(ext_lst.findall(f"{{{NS_P}}}ext")):
                if ext.get("uri") == ATB_HF_EXT_URI:
                    ext_lst.remove(ext)
        if self.pres.hf != HeaderFooterSettings():
            if ext_lst is None:
                ext_lst = ET.SubElement(pres_elem, f"{{{NS_P}}}extLst")
            hf_frag = ET.fromstring(hf_ext_to_xml(self.pres.hf))[0]
            ext_lst.append(hf_frag)

        write_deck_lists(pres_elem, self.pres, slide_id_entries)
        enforce_schema_order(pres_elem, "presentation")
        final_pres_xml = f"{XML_DECL}{ET.tostring(pres_elem, encoding='unicode')}"
        self.pkg_writer.replace_part(
            pres_part, final_pres_xml.encode("utf-8"), content_type=main_ct
        )


_MIN_SLIDE_ID = 256
_MAX_SLIDE_ID = 2**31 - 1


def assign_slide_ids(slides: list[Slide]) -> list[int]:
    """Return the ``<p:sldId id>`` for each slide.

    Slides loaded from a file keep their id, because ``p14:sectionLst`` and custom
    shows refer to slides by it. New or duplicated slides get the next unused id.
    """
    used: set[int] = set()
    ids: list[int | None] = []
    for slide in slides:
        sid = getattr(slide, "pres_slide_id", None)
        if sid is not None and _MIN_SLIDE_ID <= sid <= _MAX_SLIDE_ID and sid not in used:
            used.add(sid)
            ids.append(sid)
        else:
            ids.append(None)
    next_id = max(used, default=_MIN_SLIDE_ID - 1) + 1
    out: list[int] = []
    for sid in ids:
        if sid is None:
            while next_id in used:
                next_id += 1
            if next_id > _MAX_SLIDE_ID:  # pathological: fall back to the lowest free id
                next_id = next(i for i in range(_MIN_SLIDE_ID, _MAX_SLIDE_ID) if i not in used)
            sid = next_id
            used.add(sid)
        out.append(sid)
    return out


def write_pptx(
    presentation: Presentation,
    target: Path | str | io.BytesIO | None = None,
    format: str = "pptx",
) -> bytes:
    """Serialize presentation to PPTX/PPSX/POTX package bytes or write to target."""
    writer = PptxWriter(presentation, format=format)
    data = writer.write()
    if isinstance(target, (str, Path)):
        Path(target).write_bytes(data)
    elif isinstance(target, io.BytesIO):
        target.write(data)
        target.seek(0)
    return data
