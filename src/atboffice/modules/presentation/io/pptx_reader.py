# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 PresentationML reader for PPTX, PPSX, and POTX files."""

from __future__ import annotations

import copy
import io
from pathlib import Path
from typing import Any

from atboffice.modules.presentation.io import alternate_content as mce
from atboffice.modules.presentation.io import pptx_table_styles as tstyles
from atboffice.modules.presentation.io.deck_lists_xml import read_deck_lists
from atboffice.modules.presentation.io.layout_parts import (
    custom_layout_key,
    footer_kinds,
    is_custom_layout_part,
)
from atboffice.modules.presentation.io.pptx_common import (  # noqa: F401  re-exported
    _OFFICE_DIAGRAM_URN,
    EMUS_PER_PT,
    NS_A,
    NS_P,
    NS_P188,
    NS_R,
    REL_AUDIO,
    REL_AUTHORS_MODERN,
    REL_COMMENT_AUTHORS,
    REL_COMMENTS,
    REL_COMMENTS_MODERN,
    REL_HANDOUT_MASTER,
    REL_IMAGE,
    REL_MEDIA,
    REL_NOTES_MASTER,
    REL_NOTES_SLIDE,
    REL_OFFICE_DOCUMENT,
    REL_SLIDE,
    REL_SLIDE_LAYOUT,
    REL_SLIDE_MASTER,
    REL_THEME,
    REL_VIDEO,
    LayoutInfo,
    MasterInfo,
    PlaceholderTemplate,
    _diagram_color_style,
    _eval_guides,
    _get_attr,
    _get_child,
    _get_children,
    _guide_env,
    _local_tag,
    _mirror_in_group,
    _resolve_path,
    _resolve_theme_typefaces,
    _theme_typeface,
    clamp_alpha,
    emu_to_pt,
    safe_float,
    safe_int,
)
from atboffice.modules.presentation.io.pptx_links import resolve_slide_jumps
from atboffice.modules.presentation.io.pptx_shape_parser import PptxShapeParserMixin
from atboffice.modules.presentation.io.pptx_slide_extras import PptxSlideExtrasMixin
from atboffice.modules.presentation.io.pptx_text_parser import PptxTextParserMixin
from atboffice.modules.presentation.io.pptx_theme_parser import PptxThemeParserMixin
from atboffice.modules.presentation.io.source_controls import SourceControl, SourceControls
from atboffice.modules.presentation.io.source_text import settle_source_texts
from atboffice.modules.presentation.io.writer_timing import timing_key
from atboffice.modules.presentation.models.custom_layouts import CustomLayout
from atboffice.modules.presentation.models.designs import (
    ColorScheme,
    DesignTemplate,
)
from atboffice.modules.presentation.models.presentation import (
    VALID_HANDOUT_COUNTS,
    VALID_HANDOUT_ORIENTATIONS,
    HandoutMasterSettings,
    LoadWarning,
    NotesMasterSettings,
    Presentation,
)
from atboffice.modules.presentation.models.shape import (
    Fill,
    PlaceholderInfo,
    Shape,
    ensure_unique_shape_ids,
    iter_shapes,
)
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody
from atboffice.utils.embedded_fonts import EmbeddedFonts, FontSource
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import SourcePackage
from atboffice.vfs.strict_ooxml import is_strict_part, transitional_view


class PptxReader(
    PptxThemeParserMixin, PptxShapeParserMixin, PptxTextParserMixin, PptxSlideExtrasMixin
):
    """Parser for ECMA-376 PresentationML packages (.pptx, .ppsx, .potx)."""

    def __init__(self, package: SourcePackage) -> None:
        self.package = package
        self.rels_map: dict[str, dict[str, Any]] = {}
        self.themes: dict[str, ColorScheme] = {}
        self.theme_fmt: dict[str, dict[str, list[ET.Element]]] = {}
        self.media_map: dict[str, bytes] = {}
        self.default_text_style: dict[int, dict[str, Any]] = {}
        self._layouts: dict[str, LayoutInfo] = {}
        self._masters: dict[str, MasterInfo] = {}
        self._warnings: list[LoadWarning] = []
        self._theme_fonts: dict[str, tuple[str | None, str | None]] = {}
        self._table_styles = tstyles.TableStyleCatalog()
        self._table_style_cache: dict[tuple[str, int], dict[str, Any] | None] = {}

    @classmethod
    def open(cls, file_path: Path | str) -> Presentation:
        """Open a PPTX/PPSX/POTX file from disk."""
        pkg = SourcePackage.open(file_path)
        reader = cls(pkg)
        pres = reader.read()
        pres.props["file_path"] = str(file_path)
        return pres

    @classmethod
    def from_bytes(cls, data: bytes) -> Presentation:
        """Read a presentation from raw package bytes."""
        pkg = SourcePackage.from_bytes(data)
        reader = cls(pkg)
        return reader.read()

    def read(self) -> Presentation:
        """Parse presentation document and return populated Presentation model."""
        self._warnings = []
        for corrupt_part in sorted(getattr(self.package, "_corrupt_parts", ())):
            self._warnings.append(
                LoadWarning(
                    scope="package",
                    location=corrupt_part,
                    message="ZIP member could not be decompressed",
                )
            )

        # 1. Locate presentation part via root relationships
        pres_part = self._locate_presentation_part()
        if is_strict_part(self.package, pres_part):
            # The model and the writer use Transitional names; saving restores Strict.
            self.package = transitional_view(self.package, percentages=True)
        pres_bytes = self.package.read_part(pres_part)
        pres_xml = ET.fromstring(pres_bytes)

        # 2. Presentation Dimensions & Settings
        sz_elem = _get_child(pres_xml, "sldSz")
        width_pt = emu_to_pt(_get_attr(sz_elem, "cx"), default=960.0)
        height_pt = emu_to_pt(_get_attr(sz_elem, "cy"), default=540.0)

        fn_val = _get_attr(pres_xml, "firstSlideNum")
        first_num = safe_int(fn_val, 1) if fn_val else 1

        pres = Presentation.create_new(
            title="",
            design_key="default",
            w=width_pt,
            h=height_pt,
            empty=True,
        )
        pres.first_num = first_num

        # Attach source package and tracking dictionaries for lossless preservation
        pres.props["_source_package"] = self.package
        pres.props["_media_map"] = self.media_map
        slide_part_map: dict[str, str] = {}
        pres.props["_slide_part_map"] = slide_part_map

        # 2.1 Presentation Default Text Style
        dft_elem = _get_child(pres_xml, "defaultTextStyle")
        self.default_text_style = self._parse_style_levels(dft_elem) if dft_elem is not None else {}
        pres.props["default_text_style"] = self.default_text_style

        # 2.2 Header/Footer extension (<atb:hf>) if saved on presentation.xml
        pres.hf = self._parse_atb_hf(pres_xml) or pres.hf

        # 3. Resolve presentation relationships
        pres_rels = self.package.get_relationships(pres_part)
        rel_by_id = {r.id: r for r in pres_rels}

        # 3.1 Fonts the deck brings along
        self._register_embedded_fonts(pres_part, pres_xml, rel_by_id, pres)

        # 4. Parse Themes
        self._parse_themes(pres_part, pres_rels, pres)

        # 4.0 Table style catalog (ppt/tableStyles.xml)
        self._load_table_styles(pres_part, pres_rels)

        # 4.1 Parse Comment Authors
        self._parse_comment_authors(pres_part, pres_rels, pres)

        # 4.2 Parse Handout Master & Notes Master
        self._parse_handout_and_notes_masters(pres_part, pres_xml, pres_rels, pres)

        # 5. Parse Slide ID List
        slide_by_rid: dict[str, str] = {}
        sld_id_lst = _get_child(pres_xml, "sldIdLst")
        if sld_id_lst is not None:
            for sld_id_elem in _get_children(sld_id_lst, "sldId"):
                r_id = _get_attr(sld_id_elem, "id") or ""
                # Could be r:id attribute
                for k, v in sld_id_elem.attrib.items():
                    if _local_tag(k) == "id" and "relationships" in k:
                        r_id = v
                        break
                    if k.endswith(":id") or k == "id":
                        r_id = v

                rel = rel_by_id.get(r_id)
                if not rel:
                    # Look by ID case-insensitively
                    for rid, r in rel_by_id.items():
                        if rid.lower() == r_id.lower():
                            rel = r
                            break

                if rel and (rel.type == REL_SLIDE or rel.type.endswith("/slide")):
                    slide_path = _resolve_path(pres_part, rel.target)
                    if self.package.has_part(slide_path):
                        try:
                            slide = self._parse_slide(slide_path, pres)
                        except Exception as exc:
                            self._warnings.append(
                                LoadWarning(
                                    scope="slide",
                                    location=slide_path,
                                    message=str(exc),
                                )
                            )
                            fallback_design = pres.get_design_for_slide(None)
                            slide = Slide(
                                id=f"degraded_{len(pres.slides) + 1}",
                                layout="blank",
                                design_id=fallback_design.id,
                            )
                        ensure_unique_shape_ids(slide.shapes)
                        for sh in slide.shapes:
                            if sh.alt_content is not None:
                                sh.alt_content.fingerprint = mce.shape_fingerprint(sh)
                        for sh in iter_shapes(slide.shapes):
                            if sh.source_frame is not None:
                                # A group has scaled its members by now.
                                sh.source_frame = sh.source_frame.sized(sh)
                            if sh.source_control is not None:
                                sh.source_control.note(sh)
                        num_id = sld_id_elem.get("id")
                        if num_id and num_id.isdigit():
                            slide.pres_slide_id = int(num_id)
                        pres.slides.append(slide)
                        slide_part_map[slide.id] = slide_path
                        slide_by_rid[r_id] = slide.id

        part_to_id = {part: sid for sid, part in slide_part_map.items()}
        resolve_slide_jumps(pres.slides, part_to_id)
        for slide in pres.slides:
            for sh in iter_shapes(slide.shapes):
                if sh.source_object is not None:
                    sh.source_object.note(sh)  # its link and place are settled now
            slide._original_state = slide.to_dict()

        read_deck_lists(pres_xml, pres, slide_by_rid)

        # If presentation had zero slides, create default slide
        if not pres.slides:
            pres.add_slide(layout="title")

        pres.props["_original_designs"] = {
            d_id: _design_snapshot(pres.designs[d_id])
            for d_id in pres.props.get("_design_parts", {})
            if d_id in pres.designs
        }
        self._parse_show_settings(pres_part, pres_rels, pres)

        pres.load_warnings = list(self._warnings)
        return pres

    def _register_embedded_fonts(
        self, pres_part: str, pres_xml: ET.Element, rel_by_id: dict[str, Any], pres: Presentation
    ) -> None:
        """Make the fonts of ``<p:embeddedFontLst>`` available while the deck is open (#976)."""
        styles = {
            "regular": "Regular",
            "bold": "Bold",
            "italic": "Italic",
            "boldItalic": "Bold Italic",
        }
        font_list = _get_child(pres_xml, "embeddedFontLst")
        sources: list[FontSource] = []
        for entry in _get_children(font_list, "embeddedFont") if font_list is not None else []:
            family = _get_attr(_get_child(entry, "font"), "typeface") or ""
            for child in entry:
                style = styles.get(_local_tag(child.tag))
                rel = rel_by_id.get(_get_attr(child, "id") or "") if style else None
                if not family or style is None or rel is None or rel.is_external:
                    continue
                part = _resolve_path(pres_part, rel.target)
                if self.package.has_part(part):
                    data = self.package.read_part(part)
                    sources.append(FontSource(family, style, data, part))
        if sources:
            fonts = EmbeddedFonts()
            fonts.load(sources)
            pres.props["_embedded_fonts"] = fonts

    def _load_custom_layouts(self, pres: Presentation, m_info: MasterInfo) -> None:
        """Give the master's design the layouts a person added to it (#812)."""
        design = m_info.design
        if design is None:
            return
        for rel in self.package.get_relationships(m_info.master_path):
            if not rel.type.endswith("/slideLayout"):
                continue
            path = _resolve_path(m_info.master_path, rel.target)
            if not self.package.has_part(path) or not is_custom_layout_part(
                self.package.read_part(path)
            ):
                continue
            info = self._load_layout(path)
            if info is None or any(p.type == "ctrTitle" for p in info.placeholders):
                continue
            frames = []
            prompts: dict[tuple[str, int], TextBody] = {}
            for ph in info.placeholders:
                if ph.type in ("dt", "ftr", "sldNum"):
                    continue
                home = "title" if ph.type == "title" else "body"
                box = ph.xfrm or design.placeholder_frames.get(ph.type)
                box = box or design.placeholder_frames.get(home)
                if box is None:
                    continue
                frame = {"type": ph.type, "idx": ph.idx}
                frame.update((k, round(float(v), 2)) for k, v in zip("xywh", box))
                if ph.text_body is not None and ph.text_body.vert not in (None, "horz"):
                    frame["vert"] = ph.text_body.vert
                frames.append(frame)
                prompts[(ph.type, ph.idx)] = self._empty_body(ph, info)
            layout = CustomLayout(
                key=custom_layout_key(path),
                name=info.name or Path(path).stem,
                frames=frames,
                decorations=copy.deepcopy(info.decorations),
                hides_master=not info.show_master,
                bg=copy.deepcopy(info.bg),
                prompts=prompts,
            )
            design.layouts.append(layout)
            pres.props.setdefault("_layout_parts", {})[layout.key] = {
                "part": path,
                "master": m_info.master_path,
                "design": design.id,
                "original": layout.to_dict(),
            }

    def _empty_body(self, ph: PlaceholderTemplate, info: LayoutInfo) -> TextBody:
        """The body of an empty placeholder as a slide of this layout would be read (#1033)."""
        body = TextBody(paragraphs=[Paragraph(level=0)])
        masters = info.master.placeholders if info.master else []
        self._apply_placeholder_text_inheritance(
            body,
            PlaceholderInfo(type=ph.type, idx=ph.idx),
            info,
            ph,
            self._match_master_ph(masters, ph.type),
        )
        run = body.prompt_run
        if run is not None and info.master is not None:
            fonts = (info.master.major_font, info.master.minor_font)
            run.font = _theme_typeface(run.font, *fonts)
            run.font_inherited = _theme_typeface(run.font_inherited, *fonts)
            run.font_ea = _theme_typeface(run.font_ea, *fonts)
        return body

    def _parse_show_settings(
        self, pres_part: str, pres_rels: list[Any], pres: Presentation
    ) -> None:
        """Load Set Up Show options from ``ppt/presProps.xml``."""
        from atboffice.modules.presentation.io.writer_patch import read_show_settings

        for rel in pres_rels:
            if rel.type.endswith("/presProps"):
                part = _resolve_path(pres_part, rel.target)
                if self.package.has_part(part):
                    pres.props["_pres_props_part"] = part
                    try:
                        pres.show = read_show_settings(
                            self.package.read_part(part), {c.id: c.name for c in pres.custom_shows}
                        )
                    except Exception as exc:
                        self._warnings.append(
                            LoadWarning(scope="presProps", location=part, message=str(exc))
                        )
                break
        pres.props["_original_show"] = pres.show.to_dict()

    @staticmethod
    def _extract_sp_plain_text(sp: ET.Element) -> str:
        tx_body = _get_child(sp, "txBody")
        if tx_body is None:
            return ""
        lines: list[str] = []
        for p_el in _get_children(tx_body, "p"):
            chunks = [el.text for el in p_el.iter() if _local_tag(el.tag) == "t" and el.text]
            lines.append("".join(chunks))
        return "\n".join(lines).strip("\n")

    @staticmethod
    def _has_visible_ln(sp: ET.Element) -> bool | None:
        sp_pr = _get_child(sp, "spPr")
        if sp_pr is None:
            return None
        ln = _get_child(sp_pr, "ln")
        if ln is None:
            return None
        return _get_child(ln, "noFill") is None

    def _locate_master_part(
        self,
        pres_part: str,
        pres_xml: ET.Element,
        rel_by_id: dict[str, Any],
        lst_tag: str,
        id_tag: str,
        rel_type: str,
        fallback_part: str,
    ) -> str | None:
        lst = _get_child(pres_xml, lst_tag)
        if lst is not None:
            for item in _get_children(lst, id_tag):
                rid = _get_attr(item, "id") or ""
                rel = rel_by_id.get(rid)
                if rel is not None:
                    cand = _resolve_path(pres_part, rel.target)
                    if self.package.has_part(cand):
                        return cand
        for rel in rel_by_id.values():
            if rel.type == rel_type or rel.type.endswith(f"/{rel_type.rsplit('/', 1)[-1]}"):
                cand = _resolve_path(pres_part, rel.target)
                if self.package.has_part(cand):
                    return cand
        if self.package.has_part(fallback_part):
            return fallback_part
        return None

    def _parse_handout_and_notes_masters(
        self,
        pres_part: str,
        pres_xml: ET.Element,
        pres_rels: list[Any],
        pres: Presentation,
    ) -> None:
        """Read ``handoutMaster1.xml`` and ``notesMaster1.xml`` into presentation settings."""
        rel_by_id = {r.id: r for r in pres_rels}

        hm_part = self._locate_master_part(
            pres_part,
            pres_xml,
            rel_by_id,
            "handoutMasterIdLst",
            "handoutMasterId",
            REL_HANDOUT_MASTER,
            "ppt/handoutMasters/handoutMaster1.xml",
        )
        if hm_part:
            pres.props["_handout_master_part"] = hm_part
            try:
                hm_xml = ET.fromstring(self.package.read_part(hm_part))
                hm = HandoutMasterSettings(
                    show_header=False,
                    show_date=False,
                    show_footer=False,
                    show_page_number=False,
                )
                c_sld = _get_child(hm_xml, "cSld")
                sp_tree = _get_child(c_sld, "spTree") if c_sld is not None else None
                if sp_tree is not None:
                    for sp in _get_children(sp_tree, "sp"):
                        nv_sp = _get_child(sp, "nvSpPr")
                        nv_pr = _get_child(nv_sp, "nvPr") if nv_sp is not None else None
                        ph = _get_child(nv_pr, "ph") if nv_pr is not None else None
                        ph_type = _get_attr(ph, "type") if ph is not None else None
                        if ph_type == "hdr":
                            hm.show_header = True
                            hm.header_text = self._extract_sp_plain_text(sp)
                        elif ph_type == "dt":
                            hm.show_date = True
                            hm.date_text = self._extract_sp_plain_text(sp)
                        elif ph_type == "ftr":
                            hm.show_footer = True
                            hm.footer_text = self._extract_sp_plain_text(sp)
                        elif ph_type == "sldNum":
                            hm.show_page_number = True

                for node in hm_xml.iter():
                    if _local_tag(node.tag) == "handoutPr":
                        per = safe_int(_get_attr(node, "slidesPerPage"), 6)
                        if per in VALID_HANDOUT_COUNTS:
                            hm.slides_per_page = per
                        orient = (_get_attr(node, "orientation") or "portrait").lower().strip()
                        if orient in VALID_HANDOUT_ORIENTATIONS:
                            hm.orientation = orient
                pres.handout_master = hm
            except Exception as exc:
                self._warnings.append(
                    LoadWarning(scope="handoutMaster", location=hm_part, message=str(exc))
                )

        nm_part = self._locate_master_part(
            pres_part,
            pres_xml,
            rel_by_id,
            "notesMasterIdLst",
            "notesMasterId",
            REL_NOTES_MASTER,
            "ppt/notesMasters/notesMaster1.xml",
        )
        if nm_part:
            pres.props["_notes_master_part"] = nm_part
            try:
                nm_xml = ET.fromstring(self.package.read_part(nm_part))
                nm = NotesMasterSettings(
                    show_header=False,
                    show_date=False,
                    show_footer=False,
                    show_page_number=False,
                )
                c_sld = _get_child(nm_xml, "cSld")
                sp_tree = _get_child(c_sld, "spTree") if c_sld is not None else None
                if sp_tree is not None:
                    for sp in _get_children(sp_tree, "sp"):
                        nv_sp = _get_child(sp, "nvSpPr")
                        nv_pr = _get_child(nv_sp, "nvPr") if nv_sp is not None else None
                        ph = _get_child(nv_pr, "ph") if nv_pr is not None else None
                        ph_type = _get_attr(ph, "type") if ph is not None else None
                        if ph_type == "hdr":
                            nm.show_header = True
                            nm.header_text = self._extract_sp_plain_text(sp)
                        elif ph_type == "dt":
                            nm.show_date = True
                            nm.date_text = self._extract_sp_plain_text(sp)
                        elif ph_type == "ftr":
                            nm.show_footer = True
                            nm.footer_text = self._extract_sp_plain_text(sp)
                        elif ph_type == "sldNum":
                            nm.show_page_number = True
                        elif ph_type == "sldImg":
                            vis = self._has_visible_ln(sp)
                            if vis is not None:
                                nm.show_slide_border = vis
                        elif ph_type == "body":
                            vis = self._has_visible_ln(sp)
                            if vis is not None:
                                nm.show_notes_border = vis

                notes_style = _get_child(nm_xml, "notesStyle")
                lvl1 = _get_child(notes_style, "lvl1pPr") if notes_style is not None else None
                def_rpr = _get_child(lvl1, "defRPr") if lvl1 is not None else None
                if def_rpr is not None:
                    sz_raw = safe_float(_get_attr(def_rpr, "sz"), 0.0)
                    if sz_raw > 0:
                        nm.notes_font_size = round(sz_raw / 100.0, 2)
                    latin = _get_child(def_rpr, "latin")
                    tf = _get_attr(latin, "typeface") if latin is not None else None
                    if tf and not tf.startswith("+"):
                        nm.notes_font_family = tf

                pres.notes_master = nm
            except Exception as exc:
                self._warnings.append(
                    LoadWarning(scope="notesMaster", location=nm_part, message=str(exc))
                )

        pres.props["_original_handout_master"] = pres.handout_master.to_dict()
        pres.props["_original_notes_master"] = pres.notes_master.to_dict()

    def _locate_presentation_part(self) -> str:
        """Find the main presentation part name from root relationships."""
        root_rels = self.package.get_relationships("")
        for rel in root_rels:
            if rel.type == REL_OFFICE_DOCUMENT or rel.type.endswith("/officeDocument"):
                return _resolve_path("", rel.target)
        if self.package.has_part("ppt/presentation.xml"):
            return "ppt/presentation.xml"
        raise ValueError("Package does not contain an officeDocument presentation part.")

    def _parse_slide(self, slide_path: str, pres: Presentation) -> Slide:
        """Parse individual slide part XML."""
        slide_bytes = self.package.read_part(slide_path)
        slide_xml = ET.fromstring(slide_bytes)
        part_namespaces: dict[str, str] | None = None

        # Slide relationships (for images, notes, etc.)
        slide_rels = self.package.get_relationships(slide_path)
        rel_map = {r.id: r for r in slide_rels}

        slide_id = Path(slide_path).stem
        slide = Slide(id=slide_id, layout="text", is_imported=True)

        # Parse slide colour map override
        slide_clr_map_ovr: dict[str, str] = {}
        s_clr_map_ovr_elem = _get_child(slide_xml, "clrMapOvr")
        if s_clr_map_ovr_elem is not None:
            s_ovr_el = _get_child(s_clr_map_ovr_elem, "overrideClrMapping")
            if s_ovr_el is not None:
                for k in (
                    "bg1",
                    "tx1",
                    "bg2",
                    "tx2",
                    "accent1",
                    "accent2",
                    "accent3",
                    "accent4",
                    "accent5",
                    "accent6",
                    "hlink",
                    "folHlink",
                ):
                    v = _get_attr(s_ovr_el, k)
                    if v:
                        slide_clr_map_ovr[k] = v

        # Parse media timing from <p:timing>
        timing_elem = _get_child(slide_xml, "timing")
        if timing_elem is not None:
            slide.has_timing = True
            slide.raw_timing_xml = ET.tostring(timing_elem, encoding="unicode")
        timing_map = self._parse_slide_media_timing(timing_elem)

        # Resolve layout for this slide
        layout_info: LayoutInfo | None = None
        for r in slide_rels:
            if r.type == REL_SLIDE_LAYOUT or r.type.endswith("/slideLayout"):
                layout_path = _resolve_path(slide_path, r.target)
                layout_info = self._load_layout(layout_path)
                break

        if not slide_clr_map_ovr and layout_info and layout_info.clr_map_ovr:
            slide_clr_map_ovr = dict(layout_info.clr_map_ovr)
            slide._inherited_clr_map_ovr = dict(slide_clr_map_ovr)  # the layout's: not written back
        slide.clr_map_ovr = slide_clr_map_ovr

        if layout_info and layout_info.master:
            m_info = layout_info.master
            if layout_info.layout_type:
                from atboffice.modules.presentation.models.layouts import LAYOUTS

                ox_to_key = {lyt.ox: lyt.key for lyt in LAYOUTS}
                slide.layout = ox_to_key.get(layout_info.layout_type, "text")
            else:
                ph_types = [p.type for p in layout_info.placeholders]
                if "ctrTitle" in ph_types:
                    slide.layout = "title"
                elif "title" in ph_types:
                    slide.layout = "text" if len(ph_types) > 1 else "titleOnly"
                elif not ph_types:
                    slide.layout = "blank"
                else:
                    slide.layout = "content"

            if m_info.design is None:
                d_stem = Path(m_info.master_path).stem
                d_colors = self._get_theme_colors(m_info.theme_path) or next(
                    iter(self.themes.values()), ColorScheme()
                )
                d_fonts = {
                    "major": m_info.major_font or "Arial",
                    "minor": m_info.minor_font or "Arial",
                }
                d_bg = m_info.bg or Fill.solid("bg1")
                # The design carries the master's graphics; each slide carries its own
                # layout's (see below), so one layout's graphics never reach another.
                all_decos = list(m_info.decorations)

                concrete_ph: dict[str, tuple[float, float, float, float]] = {}
                for p in m_info.placeholders:
                    if p.xfrm:
                        concrete_ph[p.type] = (p.xfrm[0], p.xfrm[1], p.xfrm[2], p.xfrm[3])
                if layout_info:
                    for p in layout_info.placeholders:
                        if p.xfrm and p.type not in concrete_ph:
                            concrete_ph[p.type] = (p.xfrm[0], p.xfrm[1], p.xfrm[2], p.xfrm[3])

                m_info.design = DesignTemplate(
                    id=f"dsn_{d_stem}",
                    key=d_stem,
                    name=self._theme_name(m_info.theme_path) or "默认设计模板",
                    colors=d_colors,
                    fonts=d_fonts,
                    bg=d_bg,
                    clr_map=dict(m_info.clr_map),
                    decorations=all_decos,
                    placeholder_frames=concrete_ph,
                    effects=list(
                        self._get_theme_fmt(m_info.theme_path).get("effects") or [None, None, None]
                    ),
                    text_styles={
                        "title": m_info.title_style,
                        "body": m_info.body_style,
                        "other": m_info.other_style,
                    },
                )
                pres.designs[m_info.design.id] = m_info.design
                self._load_custom_layouts(pres, m_info)
                pres.props.setdefault("_design_parts", {})[m_info.design.id] = {
                    "master": m_info.master_path,
                    "theme": m_info.theme_path,
                }
            slide.design_id = m_info.design.id
            custom_key = custom_layout_key(layout_info.layout_path)
            if m_info.design.custom_layout(custom_key) is not None:
                slide.layout = custom_key
            slide.layout_decos = list(layout_info.decorations)
            slide.layout_hides_master = not layout_info.show_master

        # 1. Slide Shapes
        c_sld = _get_child(slide_xml, "cSld")
        if _get_attr(slide_xml, "show") in ("0", "false"):
            slide.hidden = True
        if _get_attr(slide_xml, "showMasterSp") == "0" or (
            c_sld is not None and _get_attr(c_sld, "showMasterSp") == "0"
        ):
            slide.hide_master = True
        if c_sld is not None:
            slide.bg = self._parse_background(
                _get_child(c_sld, "bg"),
                slide_path,
                rel_map,
                layout_info.master.theme_path if layout_info and layout_info.master else "",
                clr_map=layout_info.master.clr_map if layout_info and layout_info.master else None,
                clr_map_ovr=slide_clr_map_ovr,
            )

        if slide.bg is None:
            slide.bg = self._inherited_background(layout_info, slide_clr_map_ovr)
            if slide.bg is not None:
                # Shown for rendering, but owned by the layout/master: not written back.
                slide._inherited_bg = slide.bg.to_dict()

        if c_sld is not None:
            sp_tree = _get_child(c_sld, "spTree")
            if sp_tree is not None:
                for sp_idx, child in enumerate(sp_tree):
                    try:
                        shape = self._parse_shape(
                            child,
                            slide_path,
                            rel_map,
                            timing_map=timing_map,
                            layout_info=layout_info,
                            slide_clr_map_ovr=slide_clr_map_ovr,
                        )
                        if shape:
                            if mce.is_alternate_content(child):
                                if part_namespaces is None:
                                    part_namespaces = mce.collect_namespaces(slide_bytes)
                                shape.alt_content = mce.capture(
                                    child,
                                    slide_path,
                                    rel_map,
                                    part_namespaces,
                                    self._read_media_part,
                                    self.package,
                                )
                            slide.shapes.append(shape)
                    except Exception as exc:
                        self._warnings.append(
                            LoadWarning(
                                scope="shape",
                                location=f"{slide_path}#{sp_idx}",
                                message=str(exc),
                            )
                        )

            # ActiveX controls (<p:controls>) sit beside the shape tree. Show the
            # preview picture PowerPoint stores for each one; the control itself is
            # not modelled, so a save puts its markup back (#950).
            previews, entries = self._parse_controls(
                _get_child(c_sld, "controls"), slide_path, rel_map
            )
            slide.shapes.extend(previews)
            if entries:
                slide.source_controls = SourceControls(self.package, slide_path, entries)

        # 1.0 Theme typefaces (+mj-lt / +mn-lt) still on runs become the master's fonts
        m_fonts = layout_info.master if layout_info else None
        _resolve_theme_typefaces(
            slide.shapes,
            m_fonts.major_font if m_fonts else None,
            m_fonts.minor_font if m_fonts else None,
        )
        settle_source_texts(slide.shapes)

        # 1.1 Animation Timings
        try:
            slide.animations = self._parse_slide_animations(timing_elem, slide.shapes)
        except Exception as exc:
            self._warnings.append(
                LoadWarning(scope="animation", location=slide_path, message=str(exc))
            )
        else:
            slide.raw_timing_key = timing_key(slide)

        # 2. Slide Transition
        try:
            slide.transition = (
                self._read_transition(slide_xml, slide_path, rel_map) or slide.transition
            )
        except Exception as exc:
            self._warnings.append(
                LoadWarning(scope="transition", location=slide_path, message=str(exc))
            )

        # 3. Slide Speaker Notes
        try:
            notes_text = self._extract_notes(slide_path, rel_map)
            if notes_text:
                slide.notes = notes_text
        except Exception as exc:
            self._warnings.append(LoadWarning(scope="notes", location=slide_path, message=str(exc)))

        # 4. Slide Comments
        self._parse_slide_comments(slide_path, rel_map, slide, pres)

        # 5. Per-slide Header/Footer extension (<atb:hf>)
        slide_hf = self._parse_atb_hf(slide_xml)
        if slide_hf is not None:
            slide.hf = slide_hf

        return slide

    def _parse_controls(
        self, controls: ET.Element | None, part_path: str, rel_map: dict[str, Any]
    ) -> tuple[list[Shape], list[SourceControl]]:
        """The preview pictures of the ActiveX controls in ``<p:controls>``, and its entries."""
        if controls is None:
            return [], []
        found: list[tuple[ET.Element, SourceControl]] = []
        entries: list[SourceControl] = []
        for child in controls:
            inner: list[ET.Element] = []
            if mce.is_alternate_content(child):
                branch = mce.select_branch(child)
                if branch is not None:
                    inner = [c for c in branch if _local_tag(c.tag) == "control"]
            elif _local_tag(child.tag) == "control":
                inner = [child]
            entry = SourceControl(ET.tostring(child, encoding="unicode", with_tail=False))
            entries.append(entry)
            found.extend((ctrl, entry) for ctrl in inner)
        shapes: list[Shape] = []
        for idx, (ctrl, entry) in enumerate(found):
            pic = _get_child(ctrl, "pic")
            if pic is None:
                continue
            try:
                shape = self._parse_shape(pic, part_path, rel_map)
            except Exception as exc:
                self._warnings.append(
                    LoadWarning(
                        scope="shape", location=f"{part_path}#control{idx}", message=str(exc)
                    )
                )
                continue
            if shape is None:
                continue
            name = _get_attr(ctrl, "name")
            if name:
                shape.name = name
            if not entry.has_preview:
                shape.source_control = entry
                entry.has_preview = True
            shapes.append(shape)
        return shapes, entries

    @staticmethod
    def _parse_atb_hf(root: ET.Element) -> Any | None:
        from atboffice.modules.presentation.io.xml_utils import ATB_HF_EXT_URI
        from atboffice.modules.presentation.models.presentation import HeaderFooterSettings

        ext_lst = _get_child(root, "extLst")
        if ext_lst is None:
            return None
        for ext in _get_children(ext_lst, "ext"):
            if _get_attr(ext, "uri") != ATB_HF_EXT_URI:
                continue
            hf_el = _get_child(ext, "hf")
            if hf_el is None:
                continue
            return HeaderFooterSettings(
                dt=_get_attr(hf_el, "dt") == "1",
                dt_auto=_get_attr(hf_el, "dtAuto", "1") != "0",
                dt_fmt=_get_attr(hf_el, "dtFmt", "datetime1") or "datetime1",
                dt_text=_get_attr(hf_el, "dtText", "") or "",
                num=_get_attr(hf_el, "num") == "1",
                ftr=_get_attr(hf_el, "ftr") == "1",
                ftr_text=_get_attr(hf_el, "ftrText", "") or "",
                not_on_title=_get_attr(hf_el, "notOnTitle") == "1",
            )
        return None


def read_pptx(source: Path | str | bytes | io.BytesIO) -> Presentation:
    """Read presentation from file path or bytes."""
    if isinstance(source, (str, Path)):
        return PptxReader.open(source)
    if isinstance(source, io.BytesIO):
        source = source.getvalue()
    return PptxReader.from_bytes(source)


def _design_snapshot(design: Any) -> dict[str, Any]:
    """The design fields the lossless writer patches back into theme/master parts."""
    return {
        "colors": design.colors.to_dict(),
        "fonts": dict(design.fonts),
        "bg": design.bg.to_dict() if design.bg is not None else None,
        "effects": copy.deepcopy(design.effects),
        "footers": footer_kinds(design),
    }
