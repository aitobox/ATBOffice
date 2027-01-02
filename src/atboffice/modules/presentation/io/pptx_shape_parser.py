# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PPTX reader: shapes, pictures, graphic frames, tables, groups, geometry, fills and lines."""

from __future__ import annotations

import copy
import hashlib
import logging
import math
import posixpath
import re
from collections.abc import Callable, Collection
from typing import Any

from PySide6.QtCore import QRectF

from atboffice.drawing.diagram_text import diagram_text_frame, is_half_turn, is_turned_level
from atboffice.drawing.effect_list import read_effects
from atboffice.drawing.gradient_markup import gradient_markup
from atboffice.drawing.picture_effects import kept_effects, picture_effects
from atboffice.drawing.picture_tile import DEFAULT_TILE, clean_tile, percentage
from atboffice.drawing.preset_geometries.text_rect import preset_text_rect, upright_text_rect
from atboffice.drawing.scene3d_xml import parse_scene3d
from atboffice.modules.presentation.io import alternate_content as mce
from atboffice.modules.presentation.io import pptx_table_styles as tstyles
from atboffice.modules.presentation.io.group_space import Stretch, note_file_box, place_member
from atboffice.modules.presentation.io.pptx_common import (
    EMUS_PER_PT,
    NS_R,
    REL_AUDIO,
    REL_MEDIA,
    REL_VIDEO,
    LayoutInfo,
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
    emu_to_pt,
    has_geometry,
    safe_float,
    safe_int,
)
from atboffice.modules.presentation.io.pptx_links import parse_cnvpr_links
from atboffice.modules.presentation.io.pptx_text_parser import _settle_bullet_color
from atboffice.modules.presentation.io.pptx_theme_parser import theme_color_token
from atboffice.modules.presentation.io.source_cells import (
    CELL_DIRECTIONS,
    frame_extensions,
    note_cell,
    table_property_extras,
)
from atboffice.modules.presentation.io.source_controls import REL_VML
from atboffice.modules.presentation.io.source_frames import source_frame
from atboffice.modules.presentation.io.source_objects import (
    SourceObject,
    object_elements,
    vml_picture_rid,
)
from atboffice.modules.presentation.io.source_shadow import shadow_source
from atboffice.modules.presentation.io.source_text import note_source_text
from atboffice.modules.presentation.io.table_row_heights import (
    grow_frame_to_fit_rows,
    grow_rows_to_fit_text,
)
from atboffice.modules.presentation.models.designs import (
    COLOR_SLOT_MAP,
    ColorScheme,
    apply_color_mods,
    resolve_color,
)
from atboffice.modules.presentation.models.media_item import (
    MediaItem,
    PlaybackSettings,
    guess_media_content_type,
    is_audio_extension,
    is_video_extension,
)
from atboffice.modules.presentation.models.presentation import (
    LoadWarning,
)
from atboffice.modules.presentation.models.shape import (
    TILE_FLIPS,
    Fill,
    Line,
    PlaceholderInfo,
    Shadow,
    Shape,
)
from atboffice.modules.presentation.models.text import (
    TextBody,
)
from atboffice.modules.presentation.smartart.pictures import kept_picture, picture_slots
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)


def _p14_media_rid(owner: ET.Element | None) -> str:
    """The relationship id ``p14:media`` names in the extensions of ``owner``, or ""."""
    # cNvPr may have two lists: DrawingML's own and the one files before #1039 have.
    for ext_lst in _get_children(owner, "extLst"):
        for el in ext_lst.iter():
            if isinstance(el.tag, str) and _local_tag(el.tag) == "media":
                rid = _get_attr(el, "embed")
                if rid:
                    return rid
    return ""


#: The effects of shapes with a model of their own; the others are kept as they were read.
SHAPE_EFFECTS = frozenset({"glow", "outerShdw"})

_OFFICE_SMARTART_LAYOUT_ALIASES: dict[str, str] = {
    "default": "blockList",  # Office's Basic Block List
    "chevron1": "chevron",
    "chevron2": "chevron",
    "bprocess": "process",
    "hprocess": "process",
    "hprocess9": "hProcess9",
    "process1": "process",
    "process2": "process",
    "process3": "process3",
    "process4": "process",
    "vprocess1": "vProcess",
    "vprocess2": "vProcess",
    "vprocess3": "vProcess",
    "stepupprocess": "stepUp",
    "arrow1": "continuousArrow",
    "arrow2": "continuousArrow",
    "arrow3": "continuousArrow",
    "arrow4": "continuousArrow",
    "timeline1": "timeline",
    "timeline2": "timeline",
    "hlist1": "blockList",
    "hlist2": "blockList",
    "hlist3": "hList3",
    "picturestrips": "PictureStrips",
    "bracketlist": "BracketList+Icon",
    "bracketlist+icon": "BracketList+Icon",
    "plist2": "pList2",
    "blist1": "blockList",
    "blist2": "bList2",
    "vlist1": "verticalBullet",
    "vlist2": "verticalBullet",
    "vlist3": "verticalBullet",
    "vlist5": "verticalBullet",
    "vlist6": "verticalBullet",
    "cycle1": "cycle",
    "cycle2": "cycle",
    "cycle3": "cycle",
    "cycle4": "cycleMatrix",
    "cycle5": "cycle",
    "cycle6": "cycle",
    "cycle8": "cycle",
    "radial1": "radial",
    "radial2": "radial",
    "radial3": "radial3",
    "radial4": "radial",
    "radial6": "radial",
    "orgchart1": "orgChart",
    "orgchart2": "orgChart",
    "hierarchy1": "hierarchy",
    "hierarchy2": "hierarchy",
    "hierarchy3": "hierarchy",
    "hierarchy4": "hierarchy",
    "hierarchy5": "hierarchy",
    "venn1": "venn",
    "venn2": "venn",
    "venn3": "venn",
    "target1": "target",
    "target2": "target",
    "target3": "target",
    "funnel1": "funnel",
    "matrix1": "matrix",
    "matrix2": "matrix",
    "matrix3": "matrix",
    "pyramid1": "pyramid",
    "pyramid2": "pyramid",
    "pyramid3": "pyramid",
    "pyramid4": "pyramid",
}


def _normalize_smartart_layout(raw_id: str, get_layout_fn: Any) -> str:
    """Map an Office SmartArt layout uniqueId suffix to a supported engine layout ID."""
    if not raw_id:
        return "process"
    if get_layout_fn(raw_id) is not None:
        return raw_id
    low = raw_id.lower()
    if low in _OFFICE_SMARTART_LAYOUT_ALIASES:
        return _OFFICE_SMARTART_LAYOUT_ALIASES[low]
    stripped = re.sub(r"\d+$", "", raw_id)
    if stripped and get_layout_fn(stripped) is not None:
        return stripped
    return raw_id


#: Elements of ``p:nvPr`` that make a shape or picture a sound, and all that make it media.
AUDIO_TAGS = ("audioFile", "audioCd", "wavAudioFile")
MEDIA_TAGS = (*AUDIO_TAGS, "videoFile", "quickTimeFile")


class PptxShapeParserMixin:
    """Reads shapes, pictures, frames, tables, groups, geometry, fills, lines and shadows."""

    def _parse_shape(
        self,
        elem: ET.Element,
        slide_path: str,
        rel_map: dict[str, Any],
        timing_map: dict[str, PlaybackSettings] | None = None,
        layout_info: LayoutInfo | None = None,
        slide_clr_map_ovr: dict[str, str] | None = None,
        group_fill: Fill | None = None,
    ) -> Shape | None:
        """Parse shape, picture, table, or group element."""
        shape = self._parse_shape_element(
            elem,
            slide_path,
            rel_map,
            timing_map=timing_map,
            layout_info=layout_info,
            slide_clr_map_ovr=slide_clr_map_ovr,
            group_fill=group_fill,
        )
        if shape is not None and _local_tag(elem.tag) != "AlternateContent":
            nv = next((c for c in elem if _local_tag(c.tag).startswith("nv")), None)
            c_nv_pr = _get_child(nv, "cNvPr") if nv is not None else None
            if shape.src_box is None:
                note_file_box(shape, _file_box(elem))
            if c_nv_pr is not None:
                alt, link = parse_cnvpr_links(c_nv_pr, rel_map, slide_path)
                if alt:
                    shape.alt = alt
                if link and not shape.link:
                    shape.link = link
                shape.hidden = c_nv_pr.get("hidden") in ("1", "true")
        return shape

    def _parse_shape_element(
        self,
        elem: ET.Element,
        slide_path: str,
        rel_map: dict[str, Any],
        timing_map: dict[str, PlaybackSettings] | None = None,
        layout_info: LayoutInfo | None = None,
        slide_clr_map_ovr: dict[str, str] | None = None,
        group_fill: Fill | None = None,
    ) -> Shape | None:
        tag = _local_tag(elem.tag)

        if tag in ("sp", "cxnSp"):
            return self._parse_sp_element(
                elem,
                slide_path=slide_path,
                rel_map=rel_map,
                timing_map=timing_map,
                layout_info=layout_info,
                slide_clr_map_ovr=slide_clr_map_ovr,
                group_fill=group_fill,
            )
        elif tag == "pic":
            return self._parse_pic_element(
                elem,
                slide_path,
                rel_map,
                timing_map=timing_map,
                layout_info=layout_info,
                slide_clr_map_ovr=slide_clr_map_ovr,
            )
        elif tag == "graphicFrame":
            return self._parse_graphic_frame(
                elem,
                slide_path=slide_path,
                rel_map=rel_map,
                layout_info=layout_info,
                slide_clr_map_ovr=slide_clr_map_ovr,
            )
        elif tag == "grpSp":
            return self._parse_group_element(
                elem,
                slide_path=slide_path,
                rel_map=rel_map,
                layout_info=layout_info,
                slide_clr_map_ovr=slide_clr_map_ovr,
                group_fill=group_fill,
            )
        elif tag == "AlternateContent":
            return self._parse_alternate_content(
                elem,
                slide_path=slide_path,
                rel_map=rel_map,
                timing_map=timing_map,
                layout_info=layout_info,
                slide_clr_map_ovr=slide_clr_map_ovr,
                group_fill=group_fill,
            )
        return None

    def _parse_alternate_content(
        self,
        elem: ET.Element,
        slide_path: str,
        rel_map: dict[str, Any],
        timing_map: dict[str, PlaybackSettings] | None = None,
        layout_info: LayoutInfo | None = None,
        slide_clr_map_ovr: dict[str, str] | None = None,
        group_fill: Fill | None = None,
    ) -> Shape | None:
        """Parse the readable branch of an <mc:AlternateContent> in a shape tree."""
        branch = mce.select_branch(elem)
        if branch is None:
            return None
        shapes: list[Shape] = []
        for child in branch:
            sh = self._parse_shape(
                child,
                slide_path,
                rel_map,
                timing_map=timing_map,
                layout_info=layout_info,
                slide_clr_map_ovr=slide_clr_map_ovr,
                group_fill=group_fill,
            )
            if sh is not None:
                if _local_tag(child.tag) == "sp" and sh.type != "image":
                    self._apply_picture_fill(child, sh, slide_path, rel_map)
                shapes.append(sh)
        if not shapes:
            return None
        if len(shapes) == 1:
            return shapes[0]
        # Several objects in one branch: keep them together as a group (absolute coords).
        x0 = min(sh.x for sh in shapes)
        y0 = min(sh.y for sh in shapes)
        x1 = max(sh.x + sh.w for sh in shapes)
        y1 = max(sh.y + sh.h for sh in shapes)
        return Shape(
            id=f"{shapes[0].id}_ac",
            type="group",
            name="Group",
            x=x0,
            y=y0,
            w=x1 - x0,
            h=y1 - y0,
            kids=shapes,
        )

    def _apply_picture_fill(
        self, sp: ET.Element, shape: Shape, slide_path: str, rel_map: dict[str, Any]
    ) -> None:
        """Show an <p:sp> filled with a picture (typical mc:Fallback rendering) as an image."""
        sp_pr = _get_child(sp, "spPr")
        blip = _get_child(_get_child(sp_pr, "blipFill"), "blip")
        r_id = _get_attr(blip, "embed") if blip is not None else None
        rel = rel_map.get(r_id) if r_id else None
        if rel is None or rel.is_external:
            return
        media_path = _resolve_path(slide_path, rel.target)
        data = self._read_media_part(media_path)
        if not data:
            return
        shape.type = "image"
        shape.media = media_path
        shape.media_item = MediaItem(
            media_type="image",
            media_path=media_path,
            poster_path=media_path,
            poster_bytes=data,
        )
        if shape.text is not None and not shape.text.plain_text.strip():
            shape.text = None

    def _parse_sp_element(
        self,
        elem: ET.Element,
        slide_path: str = "",
        rel_map: dict[str, Any] | None = None,
        timing_map: dict[str, PlaybackSettings] | None = None,
        layout_info: LayoutInfo | None = None,
        slide_clr_map_ovr: dict[str, str] | None = None,
        group_fill: Fill | None = None,
    ) -> Shape:
        """Parse standard <p:sp> shape or text box."""
        nv_sp_pr = _get_child(elem, "nvSpPr")
        if nv_sp_pr is None:
            nv_sp_pr = _get_child(elem, "nvCxnSpPr")
        c_nv_pr = _get_child(nv_sp_pr, "cNvPr") if nv_sp_pr is not None else None
        nv_pr = _get_child(nv_sp_pr, "nvPr") if nv_sp_pr is not None else None

        # Parse connector start/end points if present (<a:stCxn>, <a:endCxn>)
        cxn_start = None
        cxn_end = None
        c_nv_cxn_pr = _get_child(nv_sp_pr, "cNvCxnSpPr") if nv_sp_pr is not None else None
        if c_nv_cxn_pr is not None:
            st_cxn = _get_child(c_nv_cxn_pr, "stCxn")
            if st_cxn is not None:
                cxn_start = {
                    "id": _get_attr(st_cxn, "id", ""),
                    "idx": safe_int(_get_attr(st_cxn, "idx", "0"), 0),
                }
            end_cxn = _get_child(c_nv_cxn_pr, "endCxn")
            if end_cxn is not None:
                cxn_end = {
                    "id": _get_attr(end_cxn, "id", ""),
                    "idx": safe_int(_get_attr(end_cxn, "idx", "0"), 0),
                }

        shape_id = _get_attr(c_nv_pr, "id", f"sp_{id(elem)}")
        shape_name = _get_attr(c_nv_pr, "name", "Shape")

        # Placeholder info
        placeholder: PlaceholderInfo | None = None
        ph_elem = _get_child(nv_pr, "ph") if nv_pr is not None else None
        if ph_elem is not None:
            ph_type = _get_attr(ph_elem, "type", "body") or "body"
            ph_idx = safe_int(_get_attr(ph_elem, "idx", "0"), 0)
            placeholder = PlaceholderInfo(type=ph_type, idx=ph_idx)

        # Resolve theme context for colors & formatting
        theme_colors, theme_fmt, clr_map, clr_map_ovr = self._resolve_theme_context(
            layout_info, slide_clr_map_ovr
        )

        style_elem = _get_child(elem, "style")
        style_fill, style_line, style_font_color, style_font = self._parse_style_refs(
            style_elem,
            theme_colors=theme_colors,
            theme_fmt=theme_fmt,
            clr_map=clr_map,
            clr_map_ovr=clr_map_ovr,
        )

        # Shape Properties (transform, geometry, fill, line)
        sp_pr = _get_child(elem, "spPr")
        has_xfrm = sp_pr is not None and _get_child(sp_pr, "xfrm") is not None
        x, y, w, h, rot = self._parse_transform(sp_pr)
        flip_h, flip_v = self._parse_flip(sp_pr)
        geom, shape_adj, custom_path = self._parse_geometry_with_adj(sp_pr)

        # Match placeholder in layout / master if this shape is a placeholder
        lp = None
        mp = None
        if placeholder is not None and layout_info is not None:
            lp = self._match_layout_ph(layout_info.placeholders, placeholder)
            master_phs = layout_info.master.placeholders if layout_info.master else []
            mp = self._match_master_ph(master_phs, placeholder.type)

            # Inherit missing transform
            if not has_xfrm:
                if lp and lp.xfrm is not None:
                    x, y, w, h, rot = lp.xfrm
                elif mp and mp.xfrm is not None:
                    x, y, w, h, rot = mp.xfrm

        # Fill precedence: own spPr > useBgFill > style > layout placeholder > master placeholder
        fill: Fill | None = None
        has_sp_fill = sp_pr is not None and (
            _get_child(sp_pr, "solidFill") is not None
            or _get_child(sp_pr, "gradFill") is not None
            or _get_child(sp_pr, "pattFill") is not None
            or _get_child(sp_pr, "blipFill") is not None
            or _get_child(sp_pr, "noFill") is not None
            or _get_child(sp_pr, "grpFill") is not None
        )
        if has_sp_fill:
            fill = self._parse_fill(
                sp_pr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
                group_fill=group_fill,
                part_path=slide_path,
                rel_map=rel_map,
            )
        elif _get_attr(elem, "useBgFill") in ("1", "true", "True"):
            fill = Fill(type="bg")
        elif style_fill is not None:
            fill = copy.deepcopy(style_fill)
        elif lp and lp.fill and lp.fill.type != "none":
            fill = copy.deepcopy(lp.fill)
        elif mp and mp.fill and mp.fill.type != "none":
            fill = copy.deepcopy(mp.fill)
        else:
            fill = Fill.none()

        # Line precedence: style > layout placeholder > master placeholder, then overlaid by spPr/ln
        ln_base = Line.none()
        if style_line is not None:
            ln_base = copy.deepcopy(style_line)
        elif lp and lp.line and lp.line.type != "none":
            ln_base = copy.deepcopy(lp.line)
        elif mp and mp.line and mp.line.type != "none":
            ln_base = copy.deepcopy(mp.line)

        line = self._parse_line(
            sp_pr,
            base_line=ln_base,
            theme_colors=theme_colors,
            clr_map=clr_map,
            clr_map_ovr=clr_map_ovr,
        )

        shadow = self._parse_shadow(
            sp_pr, theme_colors=theme_colors, clr_map=clr_map, clr_map_ovr=clr_map_ovr
        )
        glow = self._parse_glow(
            sp_pr, theme_colors=theme_colors, clr_map=clr_map, clr_map_ovr=clr_map_ovr
        )
        scene3d = self._parse_scene3d(
            sp_pr,
            theme_colors=theme_colors,
            clr_map=clr_map,
            clr_map_ovr=clr_map_ovr,
        )

        # Resolve default font from style_font (+mj / +mn)
        resolved_font = None
        m_info = layout_info.master if layout_info else None
        if style_font == "+mj" and m_info and m_info.major_font:
            resolved_font = m_info.major_font
        elif style_font == "+mn" and m_info and m_info.minor_font:
            resolved_font = m_info.minor_font
        elif style_font:
            resolved_font = style_font

        # Text Body
        tx_body_elem = _get_child(elem, "txBody")
        text_body = (
            self._parse_text_body(
                tx_body_elem,
                default_color=style_font_color,
                default_font=resolved_font,
                rel_map=rel_map,
            )
            if tx_body_elem is not None
            else None
        )

        if placeholder is not None and text_body is not None and layout_info is not None:
            self._apply_placeholder_text_inheritance(text_body, placeholder, layout_info, lp, mp)
        elif placeholder is None and text_body is not None:
            self._apply_shape_text_inheritance(
                text_body, layout_info, shape_elem=elem, rel_map=rel_map
            )
            if text_body.vert == "horz":
                text_body.vert = None  # the default

        shape_type = (
            "text"
            if (geom == "rect" and text_body and not fill.type != "none" and line.type == "none")
            else "shape"
        )
        if placeholder and placeholder.type in ("title", "ctrTitle", "subTitle"):
            shape_type = "text"

        # Check for media in nvPr (e.g. standalone audio icon/shape)
        media_item = None
        media_key = None
        if nv_pr is not None and rel_map is not None:
            for child in nv_pr:
                ltag = _local_tag(child.tag)
                # A shape with an a:wavAudioFile stays a shape: as a picture it would lose its text.
                if ltag in MEDIA_TAGS and ltag != "wavAudioFile":
                    m_rid = ""
                    for k, v in child.attrib.items():
                        if _local_tag(k) in ("link", "embed"):
                            m_rid = v
                            break
                    if m_rid and m_rid in rel_map:
                        rel = rel_map[m_rid]
                        media_path = _resolve_path(slide_path, rel.target)
                        media_bytes = (
                            self.package.read_part(media_path)
                            if self.package.has_part(media_path)
                            else None
                        )
                        if media_bytes:
                            self.media_map[media_path] = media_bytes
                        c_type = (
                            self.package.get_content_type(media_path)
                            if self.package.has_part(media_path)
                            else guess_media_content_type(media_path)
                        )
                        is_aud = ltag in AUDIO_TAGS or is_audio_extension(media_path)
                        pb = (timing_map or {}).get(shape_id, PlaybackSettings())
                        media_item = MediaItem(
                            media_type="audio" if is_aud else "video",
                            media_path=media_path,
                            content_type=c_type,
                            media_bytes=media_bytes,
                            playback=pb,
                            original_element=ltag,
                        )
                        media_key = media_path
                        shape_type = "image"
                        break

        if (
            media_item is None
            and fill is not None
            and fill.type == "img"
            and fill.image_bytes
            # A picture object is neither tiled nor see-through; those stay picture fills,
            # and so do recoloured and cropped ones, which it cannot describe in full.
            and not fill.tile
            and not fill.alters_picture
            and fill.alpha >= 1.0
            and (text_body is None or text_body.is_empty())
            and geom == "rect"
            and not custom_path
        ):
            media_key = fill.image_path
            media_item = MediaItem(
                media_type="image",
                media_path=fill.image_path,
                poster_path=fill.image_path,
                poster_bytes=fill.image_bytes,
            )
            shape_type = "image"
            fill = Fill.none()

        if shape_type == "shape" and (
            geom
            in (
                "line",
                "straightConnector1",
                "bentConnector2",
                "bentConnector3",
                "bentConnector4",
                "bentConnector5",
                "curvedConnector2",
                "curvedConnector3",
                "curvedConnector4",
                "curvedConnector5",
            )
            or bool(cxn_start or cxn_end)
        ):
            shape_type = "line"

        sh = Shape(
            id=shape_id or "sp_1",
            type=shape_type,
            name=shape_name or "Shape",
            geom=geom,
            x=x,
            y=y,
            w=w,
            h=h,
            rot=rot,
            flip_h=flip_h,
            flip_v=flip_v,
            fill=fill,
            line=line,
            shadow=shadow,
            glow=glow,
            effects=read_effects(sp_pr, SHAPE_EFFECTS),
            placeholder=placeholder,
            text=text_body,
            adj=shape_adj,
            media=media_key,
            media_item=media_item,
            custom_path=custom_path,
            cxn_start=cxn_start,
            cxn_end=cxn_end,
            cxn=_local_tag(elem.tag) == "cxnSp",
        )
        effect_ref = _get_child(style_elem, "effectRef") if style_elem is not None else None
        if effect_ref is not None and (
            sp_pr is None or _get_child(sp_pr, "effectLst") is None  # its own effects win
        ):
            ref = safe_int(_get_attr(effect_ref, "idx", "0"), 0)
            sh.effect_ref = ref if 0 <= ref <= 3 else 0
        if scene3d is not None:
            setattr(sh, "scene3d", scene3d)
        if placeholder is not None and style_line is None:
            # Lets the writer leave out an outline the slide never set itself.
            setattr(sh, "_inherited_line", ln_base.to_dict())
        note_source_text(sh.text, _get_child(elem, "txBody"))
        return sh

    def _parse_pic_element(
        self,
        elem: ET.Element,
        slide_path: str,
        rel_map: dict[str, Any],
        timing_map: dict[str, PlaybackSettings] | None = None,
        layout_info: LayoutInfo | None = None,
        slide_clr_map_ovr: dict[str, str] | None = None,
    ) -> Shape:
        """Parse <p:pic> image or multimedia element."""
        nv_pic_pr = _get_child(elem, "nvPicPr")
        c_nv_pr = _get_child(nv_pic_pr, "cNvPr") if nv_pic_pr is not None else None
        nv_pr = _get_child(nv_pic_pr, "nvPr") if nv_pic_pr is not None else None
        pic_id = _get_attr(c_nv_pr, "id", f"pic_{id(elem)}")
        pic_name = _get_attr(c_nv_pr, "name", "Picture")

        sp_pr = _get_child(elem, "spPr")
        x, y, w, h, rot = self._parse_transform(sp_pr)
        flip_h, flip_v = self._parse_flip(sp_pr)

        # A picture in a placeholder takes what its spPr leaves out from the layout, or from
        # the master where the layout has no such placeholder of its own.
        placeholder, templates = self._picture_placeholder(nv_pr, layout_info)
        if placeholder is not None and (sp_pr is None or _get_child(sp_pr, "xfrm") is None):
            x, y, w, h, rot = next((t.xfrm for t in templates if t.xfrm), (x, y, w, h, rot))

        # 1. Poster image embed relationship from <p:blipFill>/<a:blip>
        blip_fill = _get_child(elem, "blipFill")
        blip = _get_child(blip_fill, "blip") if blip_fill is not None else None
        crop = self._parse_src_rect(blip_fill)
        recolored = picture_effects(blip)
        embed_id = ""
        if blip is not None:
            for k, v in blip.attrib.items():
                if _local_tag(k) == "embed":
                    embed_id = v
                    break

        poster_path: str | None = None
        poster_bytes: bytes | None = None
        p_rel = rel_map.get(embed_id)
        if p_rel:
            resolved_p = _resolve_path(slide_path, p_rel.target)
            if self.package.has_part(resolved_p):
                poster_bytes = self.package.read_part(resolved_p)
                self.media_map[resolved_p] = poster_bytes
                poster_path = resolved_p
            else:
                poster_path = resolved_p

        # 2. Check for media references in nvPr (MEDIA_TAGS)
        media_rel_id = ""
        media_tag_name = ""
        embed_name = ""
        if nv_pr is not None:
            for child in nv_pr:
                ltag = _local_tag(child.tag)
                if ltag in MEDIA_TAGS:
                    media_tag_name = ltag
                    embed_name = _get_attr(child, "name", "") or ""
                    for k, v in child.attrib.items():
                        if _local_tag(k) in ("link", "embed"):
                            media_rel_id = v
                            break
                    if media_rel_id:
                        break

        # Then p14:media: an extension of nvPr, or of cNvPr in files saved before #1039
        if not media_rel_id:
            media_rel_id = _p14_media_rid(nv_pr) or _p14_media_rid(c_nv_pr)
            if media_rel_id:
                media_tag_name = "p14:media"

        # Fallback: What if embed_id itself targets a video/audio file?
        if not media_rel_id and p_rel:
            t_lower = p_rel.target.lower()
            is_target_media = (
                is_audio_extension(t_lower)
                or is_video_extension(t_lower)
                or p_rel.type in (REL_VIDEO, REL_AUDIO, REL_MEDIA)
            )
            if is_target_media:
                media_rel_id = embed_id
                media_tag_name = "audioFile" if is_audio_extension(t_lower) else "videoFile"
                # Poster is not a separate image
                poster_path = None
                poster_bytes = None

        media_item: MediaItem | None = None
        if media_rel_id and media_rel_id in rel_map:
            m_rel = rel_map[media_rel_id]
            resolved_m = _resolve_path(slide_path, m_rel.target)
            media_bytes = (
                self.package.read_part(resolved_m) if self.package.has_part(resolved_m) else None
            )
            if media_bytes:
                self.media_map[resolved_m] = media_bytes
            c_type = (
                self.package.get_content_type(resolved_m)
                if self.package.has_part(resolved_m)
                else guess_media_content_type(resolved_m)
            )
            is_aud = (
                media_tag_name in AUDIO_TAGS
                or is_audio_extension(resolved_m)
                or m_rel.type == REL_AUDIO
            )
            pb = (timing_map or {}).get(pic_id, PlaybackSettings())
            media_item = MediaItem(
                media_type="audio" if is_aud else "video",
                media_path=resolved_m,
                content_type=c_type,
                media_bytes=media_bytes,
                poster_path=poster_path,
                poster_bytes=poster_bytes,
                playback=pb,
                original_element=media_tag_name or "videoFile",
                embed_name=embed_name,
            )
        elif poster_bytes:
            media_item = MediaItem(
                media_type="image",
                media_path=poster_path or "",
                poster_path=poster_path,
                poster_bytes=poster_bytes,
            )

        media_key = poster_path or (media_item.media_path if media_item else None)
        inherited_line = next(
            (t.line for t in templates if t.line and t.line.type != "none"), Line.none()
        )
        pic_line = self._parse_line(sp_pr, base_line=copy.deepcopy(inherited_line))
        theme_colors, _fmt, clr_map, clr_map_ovr = self._resolve_theme_context(
            layout_info, slide_clr_map_ovr
        )
        pic_shadow = self._parse_shadow(
            sp_pr, theme_colors=theme_colors, clr_map=clr_map, clr_map_ovr=clr_map_ovr
        )
        pic_glow = self._parse_glow(
            sp_pr, theme_colors=theme_colors, clr_map=clr_map, clr_map_ovr=clr_map_ovr
        )
        pic_geom, pic_adj, pic_custom = self._parse_geometry_with_adj(sp_pr)
        if placeholder is not None and not has_geometry(sp_pr):
            shaped = next((t for t in templates if t.geom), None)
            if shaped is not None:
                pic_geom = shaped.geom
                pic_adj = copy.deepcopy(shaped.adj)
                pic_custom = copy.deepcopy(shaped.custom_path)
        wordart_spec: dict[str, Any] | None = None
        pic_ext_lst = _get_child(elem, "extLst")
        if pic_ext_lst is not None:
            for ext in pic_ext_lst:
                for child in ext:
                    if _local_tag(child.tag) == "wordart" and child.text:
                        try:
                            import json as _json

                            parsed_wa = _json.loads(child.text)
                            if isinstance(parsed_wa, dict):
                                wordart_spec = parsed_wa
                        except ValueError:
                            logger.debug("Ignoring malformed WordArt settings", exc_info=True)

        pic_scene3d = self._parse_scene3d(sp_pr)
        pic = Shape(
            id=pic_id or "pic_1",
            type="image",
            name=pic_name or "Picture",
            geom=pic_geom or "rect",
            x=x,
            y=y,
            w=w,
            h=h,
            rot=rot,
            flip_h=flip_h,
            flip_v=flip_v,
            fill=Fill.none(),
            line=pic_line,
            shadow=pic_shadow,
            glow=pic_glow,
            effects=read_effects(sp_pr, SHAPE_EFFECTS),
            adj=pic_adj,
            custom_path=pic_custom,
            media=media_key,
            media_item=media_item,
            crop=crop,
            clr_change=recolored.clr_change,
            brightness=recolored.brightness,
            contrast=recolored.contrast,
            color_mode=recolored.color_mode,
            bilevel_thresh=recolored.bilevel_thresh,
            wordart=wordart_spec,
            placeholder=placeholder,
        )
        if placeholder is not None:
            # Lets the writer leave out an outline the slide never set itself.
            setattr(pic, "_inherited_line", inherited_line.to_dict())
        if pic_scene3d is not None:
            setattr(pic, "scene3d", pic_scene3d)
        return pic

    def _picture_placeholder(
        self, nv_pr: ET.Element | None, layout_info: LayoutInfo | None
    ) -> tuple[PlaceholderInfo | None, list[PlaceholderTemplate]]:
        """The placeholder a picture fills, and those it inherits from, nearest first."""
        ph_elem = _get_child(nv_pr, "ph") if nv_pr is not None else None
        if ph_elem is None:
            return None, []
        placeholder = PlaceholderInfo(
            type=_get_attr(ph_elem, "type", "obj") or "obj",
            idx=safe_int(_get_attr(ph_elem, "idx", "0"), 0),
            sz=_get_attr(ph_elem, "sz", "") or "",
        )
        if layout_info is None:
            return placeholder, []
        masters = layout_info.master.placeholders if layout_info.master else []
        # A slide's placeholder is the layout's one with the same idx, whatever its type.
        same_idx = (t for t in layout_info.placeholders if placeholder.idx == t.idx != 0)
        found = (
            next(same_idx, None) or self._match_layout_ph(layout_info.placeholders, placeholder),
            self._match_master_ph(masters, placeholder.type),
        )
        return placeholder, [t for t in found if t is not None]

    @staticmethod
    def _parse_src_rect(blip_fill: ET.Element | None) -> dict[str, float] | None:
        """Parse <a:srcRect l t r b> (1/1000 percent) into crop fractions.

        Values may be negative (the picture is padded rather than cropped). Returns
        None when no edge is cropped or the crop would leave nothing visible.
        """
        src_rect = _get_child(blip_fill, "srcRect") if blip_fill is not None else None
        if src_rect is None:
            return None
        crop: dict[str, float] = {}
        for key in ("l", "t", "r", "b"):
            try:
                crop[key] = float(_get_attr(src_rect, key, "0") or 0) / 100000.0
            except (TypeError, ValueError):
                crop[key] = 0.0
        if not any(crop.values()):
            return None
        if crop["l"] + crop["r"] >= 1.0 or crop["t"] + crop["b"] >= 1.0:
            return None
        return crop

    def _parse_graphic_frame(
        self,
        elem: ET.Element,
        slide_path: str = "",
        rel_map: dict[str, Any] | None = None,
        layout_info: LayoutInfo | None = None,
        slide_clr_map_ovr: dict[str, str] | None = None,
    ) -> Shape:
        """Parse <p:graphicFrame> table or chart element."""
        c_nv_pr = None
        nv_frame_pr = _get_child(elem, "nvGraphicFramePr")
        if nv_frame_pr is not None:
            c_nv_pr = _get_child(nv_frame_pr, "cNvPr")

        frame_id = _get_attr(c_nv_pr, "id", f"gf_{id(elem)}")
        frame_name = _get_attr(c_nv_pr, "name", "Table")

        xfrm = _get_child(elem, "xfrm")
        x, y, w, h, rot = self._parse_xfrm_element(xfrm)

        graphic = _get_child(elem, "graphic")
        graphic_data = _get_child(graphic, "graphicData") if graphic is not None else None

        # 1. Check if graphicData has chart
        chart_elem = None
        if graphic_data is not None:
            for child in graphic_data:
                if child.tag.endswith("chart"):
                    chart_elem = child
                    break

        if chart_elem is not None:
            r_id = _get_attr(chart_elem, "id")
            chart_dict = None
            frame_rels: dict[str, Any] = {}
            if r_id and rel_map and r_id in rel_map:
                rel = rel_map[r_id]
                frame_rels["chart"] = rel
                chart_target = rel.target if hasattr(rel, "target") else str(rel)
                chart_path = _resolve_path(slide_path, chart_target)
                if self.package.has_part(chart_path):
                    try:
                        from atboffice.modules.presentation.chart.io import parse_chart_xml

                        chart_bytes = self.package.read_part(chart_path)
                        chart_rels = self.package.get_relationships(chart_path)
                        scheme = self._resolve_theme_context(layout_info, slide_clr_map_ovr)[0]
                        # A theme override of the slide, then the chart's own over it
                        for owner, rels in (
                            (slide_path, rel_map.values()),
                            (chart_path, chart_rels),
                        ):
                            scheme = self._overridden_scheme(owner, rels, scheme)
                        accents = (
                            [getattr(scheme, f"accent{i}") for i in range(1, 7)]
                            if scheme is not None
                            else None
                        )
                        chart_obj = parse_chart_xml(
                            chart_bytes,
                            theme_accents=accents,
                            auto_title=True,
                            picture_of=self._picture_reader(chart_path, chart_rels),
                            part_of=self._part_reader(chart_path, chart_rels),
                        )

                        # Look for embedded workbook in chart rels
                        for cr in chart_rels:
                            if (
                                "spreadsheetml" in cr.type.lower()
                                or "package" in cr.type.lower()
                                or cr.target.endswith(".xlsx")
                            ):
                                wb_path = _resolve_path(chart_path, cr.target)
                                if self.package.has_part(wb_path):
                                    chart_obj.embedded_workbook = self.package.read_part(wb_path)
                                    break
                        chart_dict = chart_obj.to_dict()
                    except Exception as exc:
                        self._warnings.append(
                            LoadWarning(scope="chart", location=chart_path, message=str(exc))
                        )
                        chart_dict = None

            chart_shape = Shape(
                id=frame_id or "chart_1",
                type="chart",
                name=frame_name or "Chart",
                x=x,
                y=y,
                w=w,
                h=h,
                rot=rot,
                chart=chart_dict,
            )
            chart_shape.source_frame = source_frame(
                chart_shape, self.package, slide_path, frame_rels
            )
            return chart_shape

        # 1.4 An embedded or linked file, shown by its picture
        ole_elems = object_elements(graphic_data)
        if ole_elems:
            ole_elem = next((el for el in ole_elems if _get_child(el, "pic") is not None), None)
            face = None
            if ole_elem is not None:
                ole_pic = _get_child(ole_elem, "pic")
                assert ole_pic is not None
                face = self._parse_shape(ole_pic, slide_path, rel_map or {})
            ole_elem = ole_elem if ole_elem is not None else ole_elems[0]
            ole = self._parse_ole(ole_elem, slide_path, rel_map or {})
            if face is None:
                name = str((ole or {}).get("name") or ole_elem.get("name") or "Object")
                face = self._object_face(ole_elem.get("spid") or "", name, w, h, slide_path)
            face.id, face.name = frame_id or face.id, frame_name or "Object"
            if xfrm is not None:
                face.x, face.y, face.w, face.h, face.rot = x, y, w, h, rot
            face.ole = ole
            face.source_object = SourceObject(
                ET.tostring(elem, encoding="unicode", with_tail=False), self.package, slide_path
            )
            return face

        # 1.5 Check if graphicData has diagram / SmartArt
        g_uri = _get_attr(graphic_data, "uri") or ""
        is_diagram = "diagram" in g_uri.lower() or any(
            child.tag.endswith("relIds") or "diagram" in child.tag
            for child in (graphic_data if graphic_data is not None else [])
        )
        if is_diagram:
            from atboffice.modules.presentation.smartart.data_model import (
                TREE_LAYOUTS,
                linear_direction,
                outline_texts,
                outline_tree,
                point_text,
            )

            rel_ids_elem = None
            if graphic_data is not None:
                for child in graphic_data:
                    if child.tag.endswith("relIds"):
                        rel_ids_elem = child
                        break

            diag_texts: list[str] = []
            diag_layout = "process"
            diag_colors: str | None = None
            diag_style: str | None = None
            drawing_rid = ""
            diag_rtl = False
            font_limits: dict[str, float] = {}
            dm_xml_root: ET.Element | None = None
            lo_xml_root: ET.Element | None = None
            cs_xml_root: ET.Element | None = None
            diag_rels: dict[str, Any] = {}
            if rel_ids_elem is not None and rel_map is not None:
                dm_rid = ""
                lo_rid = ""
                cs_rid = ""
                for k, v in rel_ids_elem.attrib.items():
                    role = _local_tag(k)
                    if role in ("dm", "lo", "qs", "cs"):
                        diag_rels[role] = rel_map.get(v)
                    if k.endswith("dm"):
                        dm_rid = v
                    elif k.endswith("lo"):
                        lo_rid = v
                    elif k.endswith("}cs") or k == "cs":
                        cs_rid = v
                cs_rel = rel_map.get(cs_rid) if cs_rid else None
                if cs_rel is not None:
                    cs_path = _resolve_path(
                        slide_path, cs_rel.target if hasattr(cs_rel, "target") else str(cs_rel)
                    )
                    if self.package.has_part(cs_path):
                        try:
                            cs_xml_root = ET.fromstring(self.package.read_part(cs_path))
                        except Exception as exc:
                            self._warnings.append(
                                LoadWarning(scope="smartart", location=cs_path, message=str(exc))
                            )

                if dm_rid and dm_rid in rel_map:
                    dm_rel = rel_map[dm_rid]
                    dm_target = dm_rel.target if hasattr(dm_rel, "target") else str(dm_rel)
                    dm_path = _resolve_path(slide_path, dm_target)
                    if self.package.has_part(dm_path):
                        try:
                            dm_xml = ET.fromstring(self.package.read_part(dm_path))
                            dm_xml_root = dm_xml
                            diag_colors, diag_style = _diagram_color_style(dm_xml)
                            diag_rtl = _diagram_is_rtl(dm_xml)
                            for ext_el in dm_xml.iter():
                                if _local_tag(ext_el.tag) == "dataModelExt":
                                    rid_attr = ext_el.attrib.get("relId", "")
                                    if rid_attr:
                                        drawing_rid = rid_attr
                                        break
                            for pt in dm_xml.iter():
                                if pt.tag.endswith("pt"):
                                    pt_type = pt.attrib.get("type", "node")
                                    if pt_type not in ("node", "doc"):
                                        continue
                                    full_line = " ".join(point_text(pt).split())
                                    if full_line and full_line not in diag_texts:
                                        diag_texts.append(full_line)
                        except Exception as exc:
                            self._warnings.append(
                                LoadWarning(scope="smartart", location=dm_path, message=str(exc))
                            )

                if lo_rid and lo_rid in rel_map:
                    lo_rel = rel_map[lo_rid]
                    lo_target = lo_rel.target if hasattr(lo_rel, "target") else str(lo_rel)
                    lo_path = _resolve_path(slide_path, lo_target)
                    if self.package.has_part(lo_path):
                        try:
                            lo_xml = ET.fromstring(self.package.read_part(lo_path))
                            lo_xml_root = lo_xml
                            uid = lo_xml.attrib.get("uniqueId", "")
                            if uid:
                                diag_layout = uid.split("/")[-1]
                            if diag_layout == "list1" and linear_direction(lo_xml) == "fromT":
                                diag_layout = "ruleList"
                            font_limits = _diagram_font_limits(lo_xml)
                        except Exception as exc:
                            self._warnings.append(
                                LoadWarning(scope="smartart", location=lo_path, message=str(exc))
                            )

            from atboffice.modules.presentation.smartart.engine import relayout
            from atboffice.modules.presentation.smartart.layouts import get_layout

            office_layout = diag_layout
            diag_layout = _normalize_smartart_layout(diag_layout, get_layout)

            dsp_kids: list[Shape] = []
            if rel_map is not None:
                if not drawing_rid:
                    drawing_rels = [
                        (rid, rel)
                        for rid, rel in rel_map.items()
                        if str(getattr(rel, "type", "")).endswith("diagramDrawing")
                    ]
                    # With other diagrams on the slide the drawing may be one of theirs.
                    diagrams = [
                        rel
                        for rel in rel_map.values()
                        if str(getattr(rel, "type", "")).endswith("diagramData")
                    ]
                    if len(drawing_rels) == 1 and len(diagrams) == 1:
                        drawing_rid = drawing_rels[0][0]
                if drawing_rid and drawing_rid in rel_map:
                    drw_rel = rel_map[drawing_rid]
                    diag_rels["drawing"] = drw_rel
                    drw_target = drw_rel.target if hasattr(drw_rel, "target") else str(drw_rel)
                    drw_path = _resolve_path(slide_path, drw_target)
                    if self.package.has_part(drw_path):
                        try:
                            dsp_kids = self._parse_diagram_drawing(
                                drw_path,
                                frame_id=frame_id or "diag_1",
                                x=x,
                                y=y,
                                w=w,
                                h=h,
                                rel_map=rel_map,
                                layout_info=layout_info,
                                slide_clr_map_ovr=slide_clr_map_ovr,
                                text_fills=smartart_text_fills(dm_xml_root, cs_xml_root),
                                slots=picture_slots(dm_xml_root, lo_xml_root),
                            )
                        except Exception as exc:
                            self._warnings.append(
                                LoadWarning(scope="smartart", location=drw_path, message=str(exc))
                            )
                            dsp_kids = []

            sa_items: list[dict[str, Any]] = [{"text": t} for t in diag_texts]
            nested = office_layout == "default"  # its sub-items are bullets in the blocks
            if (diag_layout in TREE_LAYOUTS or nested) and dm_xml_root is not None:
                tree = outline_tree(dm_xml_root)
                if nested and not any(item["kids"] for item in tree):
                    tree = []
                elif nested:
                    diag_layout = "bulletList"
                if outline_texts(tree):
                    sa_items, diag_texts = tree, outline_texts(tree)
            sa_items = sa_items or [{"text": "SmartArt"}]
            sa_obj: dict[str, Any] = {
                "layout": diag_layout,
                "items": sa_items,
            }
            if diag_layout == "cycleMatrix" and dm_xml_root is not None:
                sa_obj["looks"] = self._diagram_node_colors(dm_xml_root)
            if diag_layout in ("pList2", "bList2") and dm_xml_root is not None:
                sa_obj["looks"] = self._picture_list_colors(dm_xml_root)
            if diag_layout == "PictureStrips" and dm_xml_root is not None:
                sa_obj["pictures"] = self._diagram_pictures(dm_xml_root, diag_rels, slide_path)
            if dsp_kids:
                sa_obj["from_drawing"] = True
            if diag_rtl:
                sa_obj["rtl"] = True
            if diag_colors:
                # Colour the diagram from this file's theme, as PowerPoint does.
                sa_obj["colors"] = diag_colors
                theme = self._get_theme_colors("")
                if theme is not None:
                    sa_obj["theme"] = {
                        slot: getattr(theme, slot)
                        for slot in (
                            "dk1",
                            "lt1",
                            "dk2",
                            "lt2",
                            "accent1",
                            "accent2",
                            "accent3",
                            "accent4",
                            "accent5",
                            "accent6",
                        )
                        if getattr(theme, slot, None)
                    }
            if diag_style:
                sa_obj["style"] = diag_style
            if font_limits:
                sa_obj["fontLimits"] = {"layout": diag_layout, **font_limits}
            if layout_info and layout_info.master and layout_info.master.minor_font:
                sa_obj["font"] = layout_info.master.minor_font
            combined_txt = "\n".join(diag_texts) if diag_texts else "SmartArt"
            diagram = Shape(
                id=frame_id or "diag_1",
                type="group" if (dsp_kids or diag_texts) else "shape",
                name=frame_name or "Diagram",
                geom="roundRect",
                x=x,
                y=y,
                w=w,
                h=h,
                rot=rot,
                sa=sa_obj,
                text=TextBody.from_text(combined_txt),
            )
            if dsp_kids:
                diagram.kids = dsp_kids
            elif diag_texts:
                # Lay out diagrams whose Office layout the engine draws, so they are painted
                # from their own shapes; any other layout keeps the placeholder.
                try:
                    if get_layout(diag_layout) is not None:
                        relayout(diagram)
                except Exception as exc:
                    self._warnings.append(
                        LoadWarning(scope="smartart", location=slide_path, message=str(exc))
                    )
                    diagram.kids = []
            if "dm" in diag_rels and "lo" in diag_rels:
                diagram.source_frame = source_frame(diagram, self.package, slide_path, diag_rels)
            return diagram

        # 2. Find table in graphicData
        tbl_dict: dict[str, Any] = {"cols": [], "rows": []}
        tbl_elem = _get_child(graphic_data, "tbl") if graphic_data is not None else None

        if tbl_elem is not None:
            kept_ext = frame_extensions(_get_child(nv_frame_pr, "nvPr"))
            if kept_ext:
                tbl_dict["ext"] = kept_ext
            self._parse_table(tbl_elem, tbl_dict, layout_info, slide_clr_map_ovr, w)
            h = grow_frame_to_fit_rows(tbl_dict, h)

        return Shape(
            id=frame_id or "tbl_1",
            type="table",
            name=frame_name or "Table",
            x=x,
            y=y,
            w=w,
            h=h,
            rot=rot,
            tbl=tbl_dict,
        )

    def _diagram_node_colors(self, data_model: ET.Element) -> dict[str, dict[str, str]]:
        """The fill and line colours nodes of a diagram have of their own, by node id."""
        looks: dict[str, dict[str, str]] = {}
        for point in data_model.iter():
            if _local_tag(point.tag) != "pt" or point.get("type", "node") != "node":
                continue
            props = _get_child(point, "spPr")
            look: dict[str, str] = {}
            for name, holder in (("fill", props), ("line", _get_child(props, "ln"))):
                solid = _get_child(holder, "solidFill")
                if solid is not None:
                    color, _alpha = self._extract_color_detail(solid, keep_scheme=True)
                    if color:
                        look[name] = color
            if look:
                looks[point.get("modelId", "")] = look
        return looks

    def _diagram_pictures(
        self, data_model: ET.Element, diag_rels: dict[str, Any], slide_path: str
    ) -> dict[str, dict[str, Any]]:
        """The pictures put in the places of a diagram, by node id (#1362)."""
        data_rel = diag_rels.get("dm")
        if data_rel is None or data_rel.is_external:
            return {}
        part = _resolve_path(slide_path, data_rel.target)
        rels = {rel.id: rel for rel in self.package.get_relationships(part)}
        found: dict[str, dict[str, Any]] = {}
        for point in data_model.iter():
            if _local_tag(point.tag) != "pt" or point.get("type") != "pres":
                continue
            props = _get_child(point, "prSet")
            blip_fill = _get_child(_get_child(point, "spPr"), "blipFill")
            if props is None or blip_fill is None:
                continue
            fill = self._parse_blip_fill(blip_fill, part, rels)
            if fill is not None:
                found[props.get("presAssocID", "")] = kept_picture(fill)
        return found

    def _picture_list_colors(self, data_model: ET.Element) -> dict[str, dict[str, Any]]:
        """The fills shapes of a ``pList2`` or ``bList2`` have of their own, by ``lookId``.

        They are with the points that say how the diagram is presented (#1280).
        """
        looks: dict[str, dict[str, Any]] = {}
        for point in data_model.iter():
            if _local_tag(point.tag) != "pt" or point.get("type") != "pres":
                continue
            props = _get_child(point, "prSet")
            solid = _get_child(_get_child(point, "spPr"), "solidFill")
            if props is None or solid is None:
                continue
            item = props.get("presAssocID", "")
            key = {
                "bkgdShp": "band",
                "imagNode": f"picture:{item}",
                "node": item,
                "childRect": f"card:{item}",
                "parentRect": item,
                "adorn": f"picture:{item}",
            }.get(props.get("presName", ""))
            color, alpha = self._extract_color_detail(solid, keep_scheme=True)
            if key and color:
                looks[key] = {"fill": color, "alpha": alpha}
        return looks

    def _object_face(self, spid: str, name: str, w: float, h: float, slide_path: str) -> Shape:
        """The picture of an object without a ``<p:pic>``: its VML shape's, or a stand-in."""
        media = self._vml_picture(spid, slide_path)
        if media is None:
            from atboffice.modules.presentation.tools.embedded_objects import object_picture

            data = object_picture(name, (w, h))
            media = f"object_{hashlib.sha256(data).hexdigest()[:16]}.png"
            self.media_map[media] = data
        return Shape(
            id="ole_1",
            type="image",
            media=media,
            media_item=MediaItem(
                media_type="image",
                media_path=media,
                poster_path=media,
                poster_bytes=self.media_map[media],
            ),
            fill=Fill.none(),
            line=Line.none(),
        )

    def _vml_picture(self, spid: str, slide_path: str) -> str | None:
        """The media part the VML shape ``spid`` of the slide shows, or None."""
        if not spid:
            return None
        for rel in self.package.get_relationships(slide_path):
            if rel.type != REL_VML or rel.is_external:
                continue
            part = _resolve_path(slide_path, rel.target)
            if not self.package.has_part(part):
                continue
            rid = vml_picture_rid(self.package.read_part(part), spid)
            for image in self.package.get_relationships(part) if rid else ():
                if image.id == rid and not image.is_external:
                    media = _resolve_path(part, image.target)
                    return media if self._read_media_part(media) is not None else None
        return None

    def _parse_ole(
        self, elem: ET.Element, slide_path: str, rel_map: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Where the file of a ``<p:oleObj>`` is; None when the deck does not say."""
        rid = next((v for k, v in elem.attrib.items() if k == f"{{{NS_R}}}id"), "")
        rel = rel_map.get(rid)
        if rel is None:
            return None
        ole: dict[str, Any] = {
            "prog_id": elem.get("progId") or "",
            "name": posixpath.basename(rel.target),
            "label": elem.get("name") or "",
            "icon": elem.get("showAsIcon") in ("1", "true"),
        }
        if rel.is_external:
            ole["link"] = rel.target
            return ole
        part = _resolve_path(slide_path, rel.target)
        if self._read_media_part(part) is None:
            return None
        return {**ole, "key": part, "rel": rel.type}

    def _parse_diagram_drawing(
        self,
        drw_path: str,
        *,
        frame_id: str,
        x: float,
        y: float,
        w: float,
        h: float,
        rel_map: dict[str, Any],
        layout_info: LayoutInfo | None,
        slide_clr_map_ovr: dict[str, str] | None,
        text_fills: dict[str, ET.Element] | None = None,
        slots: Collection[str] = (),
    ) -> list[Shape]:
        """Parse SmartArt fallback shapes from ``ppt/diagrams/drawing*.xml``.

        ``text_fills`` (from :func:`smartart_text_fills`) replaces the ``fontRef`` colour
        of each drawing shape with the text colour its colors part gives it. ``slots`` are
        the ids of the places for pictures (:func:`picture_slots`).
        """
        drawing_xml = ET.fromstring(self.package.read_part(drw_path))
        sp_tree = _get_child(drawing_xml, "spTree")
        if sp_tree is None:
            return []

        drw_rel_map = dict(rel_map)
        for rel in self.package.get_relationships(drw_path):
            drw_rel_map[rel.id] = rel

        chx, chy, sx, sy = 0.0, 0.0, 1.0, 1.0
        grp_sp_pr = _get_child(sp_tree, "grpSpPr")
        xfrm = _get_child(grp_sp_pr, "xfrm") if grp_sp_pr is not None else None
        if xfrm is not None:
            ch_off = _get_child(xfrm, "chOff")
            ch_ext = _get_child(xfrm, "chExt")
            if ch_off is not None:
                chx = emu_to_pt(_get_attr(ch_off, "x"), default=0.0)
                chy = emu_to_pt(_get_attr(ch_off, "y"), default=0.0)
            if ch_ext is not None:
                chw = emu_to_pt(_get_attr(ch_ext, "cx"), default=w)
                chh = emu_to_pt(_get_attr(ch_ext, "cy"), default=h)
                if chw > 0:
                    sx = w / chw
                if chh > 0:
                    sy = h / chh

        dsp_kids: list[Shape] = []
        seen_ids: set[str] = set()
        for child in sp_tree:
            tag = _local_tag(child.tag)
            if tag not in ("sp", "cxnSp", "pic", "grpSp", "AlternateContent"):
                continue
            if text_fills and tag == "sp":
                _apply_text_fill(child, text_fills.get(_get_attr(child, "modelId") or ""))
            kid = self._parse_shape(
                child,
                drw_path,
                drw_rel_map,
                layout_info=layout_info,
                slide_clr_map_ovr=slide_clr_map_ovr,
            )
            if kid is None:
                continue
            if tag == "sp" and _get_attr(child, "modelId") in slots:
                blip = _get_child(_get_child(_get_child(child, "spPr"), "blipFill"), "blip")
                kid.picture_slot = not (_get_attr(blip, "embed") or _get_attr(blip, "link"))

            if tag == "sp":
                tx_xfrm = _get_child(child, "txXfrm")
                if tx_xfrm is not None and kid.text is not None:
                    tx, ty, tw, th, trot = self._parse_xfrm_element(tx_xfrm)
                    l_ins, t_ins, r_ins, b_ins = kid.text.insets
                    text_dir, extra = diagram_text_frame(
                        (kid.x, kid.y, kid.w, kid.h), (tx, ty, tw, th), trot, kid.rot
                    )
                    own = preset_text_rect(kid.geom, kid.w, kid.h, kid.flip_h, kid.flip_v, kid.adj)
                    level = text_dir is None and is_turned_level(kid.rot, trot)
                    if level and not kid.text.vert:
                        # Turned back just as far as its shape is turned (#1361).
                        kid.text.upright = True
                        frame = upright_text_rect(own, kid.rot).translated(kid.x, kid.y)
                        kid.text.insets = (
                            tx - frame.left() + l_ins,
                            ty - frame.top() + t_ins,
                            frame.right() - (tx + tw) + r_ins,
                            frame.bottom() - (ty + th) + b_ins,
                        )
                        own = QRectF(0.0, 0.0, kid.w, kid.h)  # these count from it already
                    elif text_dir is not None and not kid.text.vert:
                        kid.text.vert = text_dir
                        left, top = extra[0] + l_ins, extra[1] + t_ins
                        right, bottom = extra[2] + r_ins, extra[3] + b_ins
                        # A slide's insets are those of the shape's sides, not the text's.
                        kid.text.insets = (
                            (bottom, left, top, right)
                            if text_dir == "vert"
                            else (top, right, bottom, left)
                        )
                    else:
                        insets = (
                            max(0.0, (tx - kid.x) + l_ins),
                            max(0.0, (ty - kid.y) + t_ins),
                            max(0.0, (kid.x + kid.w) - (tx + tw) + r_ins),
                            max(0.0, (kid.y + kid.h) - (ty + th) + b_ins),
                        )
                        if is_half_turn(trot) and kid.text.body_rot is None:
                            # Text turned back half round, so that it reads level (#1207).
                            kid.text.body_rot = 180.0
                            if is_half_turn(kid.rot):
                                # txXfrm is where the text is seen; the shape's sides are turned.
                                insets = (insets[2], insets[3], insets[0], insets[1])
                        kid.text.insets = insets
                    # These count from the shape's box, but text is inset from the part of
                    # it that the preset keeps for text (#1279).
                    kept = (own.x(), own.y(), kid.w - own.right(), kid.h - own.bottom())
                    if any(side > 1e-6 for side in kept):
                        sides = zip(kid.text.insets, kept, strict=True)
                        kid.text.insets = tuple(inset - side for inset, side in sides)

            if abs(sx - 1.0) > 1e-4 or abs(sy - 1.0) > 1e-4:
                new_kx = round(x + (kid.x - chx) * sx, 2)
                new_ky = round(y + (kid.y - chy) * sy, 2)
                kid.scale(sx, sy)
                kid.translate(new_kx - kid.x, new_ky - kid.y)
            else:
                kid.translate(x - chx, y - chy)

            if not kid.id or kid.id == "0" or kid.id in seen_ids:
                kid.id = f"{frame_id}_dsp_{len(dsp_kids)}"
            seen_ids.add(kid.id)
            dsp_kids.append(kid)

        return dsp_kids

    def _parse_table(
        self,
        tbl_elem: ET.Element,
        tbl_dict: dict[str, Any],
        layout_info: LayoutInfo | None,
        slide_clr_map_ovr: dict[str, str] | None,
        width: float = 0.0,
    ) -> None:
        """Parse <a:tbl> grid, cells, cell properties and the referenced table style."""
        master_info = layout_info.master if layout_info else None
        other_style = master_info.other_style if master_info else {}
        default_style = getattr(self, "default_text_style", {})
        theme_colors, _fmt, clr_map, clr_map_ovr = self._resolve_theme_context(
            layout_info, slide_clr_map_ovr
        )

        def cell_color(e: ET.Element) -> tuple[str | None, float]:
            return self._extract_color_detail(
                e,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
                keep_scheme=True,
            )

        def style_color(e: ET.Element) -> tuple[str | None, float]:
            return self._extract_color_detail(
                e, theme_colors=theme_colors, clr_map=clr_map, clr_map_ovr=clr_map_ovr
            )

        def line_of(e: ET.Element) -> dict[str, Any]:
            ln = self._parse_line(
                e,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
            )
            if ln.type == "none":
                return {"c": None, "w": 0.0, "dash": "solid"}
            out_ln: dict[str, Any] = {
                "c": ln.color or "tx1",
                "w": float(ln.width or 0.75),
                "dash": "double" if ln.cmpd == "dbl" and ln.dash == "solid" else ln.dash,
            }
            if ln.cmpd and ln.cmpd != "sng":
                out_ln["cmpd"] = ln.cmpd
            return out_ln

        tbl_pr = _get_child(tbl_elem, "tblPr")
        flags = {
            name: _get_attr(tbl_pr, name) in ("1", "true", "on")
            for name in ("firstRow", "lastRow", "firstCol", "lastCol", "bandRow", "bandCol")
        }
        style_id = tstyles.table_style_id(tbl_pr)
        if style_id:
            tbl_dict["style_id"] = style_id
        tbl_dict.update(flags)
        kept = table_property_extras(tbl_pr)
        if kept:
            tbl_dict["pr"] = kept
        shadow = self._parse_shadow(
            tbl_pr, theme_colors=theme_colors, clr_map=clr_map, clr_map_ovr=clr_map_ovr
        )
        if shadow is not None:
            # For painting only: "pr" has the markup that is saved.
            outer = _get_child(_get_child(tbl_pr, "effectLst"), "outerShdw")
            shadow.blur = emu_to_pt(_get_attr(outer, "blurRad"), default=0.0)
            shadow.dist = emu_to_pt(_get_attr(outer, "dist"), default=0.0)
            tbl_dict["shadow"] = shadow.to_dict()

        tbl_grid = _get_child(tbl_elem, "tblGrid")
        if tbl_grid is not None:
            for col_elem in _get_children(tbl_grid, "gridCol"):
                tbl_dict["cols"].append(emu_to_pt(_get_attr(col_elem, "w"), default=100.0))

        for tr_elem in _get_children(tbl_elem, "tr"):
            h_pt = emu_to_pt(_get_attr(tr_elem, "h"), default=30.0)
            row_cells: list[dict[str, Any]] = []
            for tc_elem in _get_children(tr_elem, "tc"):
                tx_body = _get_child(tc_elem, "txBody")
                cell_text = self._parse_text_body(tx_body) if tx_body is not None else TextBody()
                for para in cell_text.paragraphs:
                    _settle_bullet_color(para.props)
                tc_pr = _get_child(tc_elem, "tcPr")
                if _get_attr(tc_pr, "anchor") in ("ctr", "b"):
                    cell_text.anchor = _get_attr(tc_pr, "anchor")
                if _get_attr(tc_pr, "vert") in CELL_DIRECTIONS and cell_text.vert in (None, "horz"):
                    cell_text.vert = _get_attr(tc_pr, "vert")
                fill, bd, own = tstyles.parse_cell_properties(tc_pr, cell_color, line_of)
                cell: dict[str, Any] = {
                    "tx": cell_text,
                    "text": cell_text.plain_text,
                    "fill": fill,
                    "bd": bd,
                    "own": own,
                }
                # Cell margins; a side left out has the default.
                if any(_get_attr(tc_pr, a) for a in ("marL", "marT", "marR", "marB")):
                    cell["mar"] = [
                        emu_to_pt(_get_attr(tc_pr, attr), default=default)
                        for attr, default in zip(
                            ("marL", "marT", "marR", "marB"), tstyles.DEFAULT_CELL_MARGINS
                        )
                    ]
                note_cell(cell, tc_pr)
                for key, attr in (("gs", "gridSpan"), ("rs", "rowSpan")):
                    span = safe_int(_get_attr(tc_elem, attr, "1"), 1)
                    if span > 1:
                        cell[key] = span
                for key, attr in (("hm", "hMerge"), ("vm", "vMerge")):
                    if _get_attr(tc_elem, attr) in ("1", "true", "on"):
                        cell[key] = True
                row_cells.append(cell)
            tbl_dict["rows"].append({"h": h_pt, "cells": row_cells})

        if style_id:
            cache_key = (style_id, id(theme_colors))
            if cache_key not in self._table_style_cache:

                def scheme_hex(token: str) -> str:
                    slot = COLOR_SLOT_MAP.get(token, token)
                    if theme_colors is not None and hasattr(theme_colors, slot):
                        return str(getattr(theme_colors, slot))
                    return resolve_color(token, fallback="#4472C4")

                def tint(hex_color: str, val: float) -> str:
                    return apply_color_mods(hex_color, [{"name": "tint", "val": val}])

                self._table_style_cache[cache_key] = tstyles.resolve_style_parts(
                    style_id,
                    self._table_styles,
                    style_color,
                    line_of,
                    scheme_hex,
                    tint,
                )
            parts = self._table_style_cache[cache_key]
            if parts:
                tstyles.apply_table_style(
                    tbl_dict["rows"], len(tbl_dict["cols"]), copy.deepcopy(parts), flags
                )

        # Table cells inherit remaining text properties from otherStyle and defaultTextStyle
        for row in tbl_dict["rows"]:
            for cell in row["cells"]:
                for p in cell["tx"].paragraphs:
                    lvl = p.level
                    def_s = default_style.get(lvl) or default_style.get(0) or {}
                    oth_s = other_style.get(lvl) or other_style.get(0) or {}
                    base_s = copy.deepcopy(def_s)
                    base_s.update(oth_s)
                    sz = base_s.get("sz", 18.0)
                    font = base_s.get("font") or (
                        master_info.minor_font if master_info else "Arial"
                    )
                    clr = base_s.get("color")
                    for r in p.runs:
                        if r.size is None:
                            r.size = sz
                        if r.font is None:
                            r.font = r.font_inherited = font
                        if r.color is None and clr:
                            r.color = clr
        grow_rows_to_fit_text(tbl_dict["rows"], default_style, other_style, tbl_dict["cols"], width)

    def _parse_group_element(
        self,
        elem: ET.Element,
        slide_path: str,
        rel_map: dict[str, Any],
        layout_info: LayoutInfo | None = None,
        slide_clr_map_ovr: dict[str, str] | None = None,
        group_fill: Fill | None = None,
    ) -> Shape:
        """Parse <p:grpSp> group element recursively."""
        nv_grp_pr = _get_child(elem, "nvGrpSpPr")
        c_nv_pr = _get_child(nv_grp_pr, "cNvPr") if nv_grp_pr is not None else None
        grp_id = _get_attr(c_nv_pr, "id", f"grp_{id(elem)}")
        grp_name = _get_attr(c_nv_pr, "name", "Group")

        grp_sp_pr = _get_child(elem, "grpSpPr")
        x, y, w, h, rot = self._parse_transform(grp_sp_pr)
        grp_flip_h, grp_flip_v = self._parse_flip(grp_sp_pr)

        # Inherit or parse group fill
        theme_colors, theme_fmt, clr_map, clr_map_ovr = self._resolve_theme_context(
            layout_info, slide_clr_map_ovr
        )
        grp_fill = None
        if grp_sp_pr is not None:
            parsed_grp_fill = self._parse_fill(
                grp_sp_pr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
                group_fill=group_fill,
            )
            if parsed_grp_fill.type != "none":
                grp_fill = parsed_grp_fill
        if grp_fill is None and group_fill is not None:
            grp_fill = group_fill

        xfrm = _get_child(grp_sp_pr, "xfrm") if grp_sp_pr is not None else None
        ch_off = _get_child(xfrm, "chOff") if xfrm is not None else None
        ch_ext = _get_child(xfrm, "chExt") if xfrm is not None else None
        child_box = (
            _exact_pt(_get_attr(ch_off, "x"), 0.0) if ch_off is not None else 0.0,
            _exact_pt(_get_attr(ch_off, "y"), 0.0) if ch_off is not None else 0.0,
            _exact_pt(_get_attr(ch_ext, "cx"), w) if ch_ext is not None else w,
            _exact_pt(_get_attr(ch_ext, "cy"), h) if ch_ext is not None else h,
        )
        stretch = Stretch.between(child_box, _file_box(elem) or (x, y, w, h))
        # Kept for saving when it is not exactly the group's own box. A mirrored group is
        # written with its members mirrored, so its child space would not fit them.
        keeps_space = (
            min(w, h, child_box[2], child_box[3]) > 0.001
            and not (grp_flip_h or grp_flip_v)
            and child_box != (x, y, w, h)
        )

        kids: list[Shape] = []
        for child in elem:
            tag = _local_tag(child.tag)
            if tag in ("sp", "cxnSp", "pic", "graphicFrame", "grpSp", "AlternateContent"):
                kid_shape = self._parse_shape(
                    child,
                    slide_path,
                    rel_map,
                    layout_info=layout_info,
                    slide_clr_map_ovr=slide_clr_map_ovr,
                    group_fill=grp_fill,
                )
                if kid_shape:
                    note_file_box(kid_shape, _file_box(child))
                    if ch_off is not None or ch_ext is not None:
                        place_member(kid_shape, stretch)
                    if grp_flip_h or grp_flip_v:
                        _mirror_in_group(kid_shape, x, y, w, h, grp_flip_h, grp_flip_v)
                    kids.append(kid_shape)

        group = Shape(
            id=grp_id or "grp_1",
            type="group",
            name=grp_name or "Group",
            x=x,
            y=y,
            w=w,
            h=h,
            rot=rot,
            effects=read_effects(grp_sp_pr),
            kids=kids,
            child_space=child_box if keeps_space else None,
        )
        note_file_box(group, _file_box(elem))
        return group

    def _parse_transform(
        self, sp_pr: ET.Element | None
    ) -> tuple[float, float, float, float, float]:
        """Extract x, y, w, h and rotation from <a:xfrm> inside spPr."""
        if sp_pr is None:
            return (0.0, 0.0, 100.0, 100.0, 0.0)
        xfrm = _get_child(sp_pr, "xfrm")
        return self._parse_xfrm_element(xfrm)

    def _parse_xfrm_element(
        self, xfrm: ET.Element | None
    ) -> tuple[float, float, float, float, float]:
        """Parse an <a:xfrm> element into (x, y, w, h, rot) in points."""
        if xfrm is None:
            return (0.0, 0.0, 100.0, 100.0, 0.0)

        off = _get_child(xfrm, "off")
        ext = _get_child(xfrm, "ext")

        x = emu_to_pt(_get_attr(off, "x"), default=0.0)
        y = emu_to_pt(_get_attr(off, "y"), default=0.0)
        w = emu_to_pt(_get_attr(ext, "cx"), default=100.0)
        h = emu_to_pt(_get_attr(ext, "cy"), default=100.0)

        rot_val = _get_attr(xfrm, "rot")
        rot = round(safe_float(rot_val, 0.0) / 60000.0, 2) if rot_val else 0.0

        return (x, y, w, h, rot)

    @staticmethod
    def _parse_flip(xfrm_parent: ET.Element | None) -> tuple[bool, bool]:
        """Return (flipH, flipV) from the <a:xfrm> child of spPr/grpSpPr."""
        xfrm = _get_child(xfrm_parent, "xfrm") if xfrm_parent is not None else None
        if xfrm is None:
            return False, False
        return (
            _get_attr(xfrm, "flipH", "0") in ("1", "true"),
            _get_attr(xfrm, "flipV", "0") in ("1", "true"),
        )

    def _parse_geometry(self, sp_pr: ET.Element | None) -> tuple[str, dict[str, Any] | None]:
        """Parse preset geometry name or DrawingML a:custGeom custom path."""
        geom, _adj, custom_path = self._parse_geometry_with_adj(sp_pr)
        return geom, custom_path

    def _parse_geometry_with_adj(
        self, sp_pr: ET.Element | None
    ) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
        """Parse ``prstGeom`` (with ``avLst`` adjustments) or ``custGeom``."""
        if sp_pr is None:
            return "rect", None, None
        prst_geom = _get_child(sp_pr, "prstGeom")
        if prst_geom is not None:
            geom = _get_attr(prst_geom, "prst", "rect") or "rect"
            adj: dict[str, Any] = {}
            av_lst = _get_child(prst_geom, "avLst")
            if av_lst is not None:
                for gd in _get_children(av_lst, "gd"):
                    fmla = (_get_attr(gd, "fmla") or "").split()
                    if len(fmla) == 2 and fmla[0] == "val":
                        try:
                            adj[_get_attr(gd, "name", "adj") or "adj"] = float(fmla[1])
                        except ValueError:
                            continue
            return geom, (adj or None), None
        cust_geom = _get_child(sp_pr, "custGeom")
        if cust_geom is not None:
            xfrm = _get_child(sp_pr, "xfrm")
            ext = _get_child(xfrm, "ext") if xfrm is not None else None
            ext_w = safe_float(_get_attr(ext, "cx", "0"), 0.0)
            ext_h = safe_float(_get_attr(ext, "cy", "0"), 0.0)
            custom_path = self._parse_custom_geometry(cust_geom, ext_w, ext_h)
            if custom_path:
                return "custom", None, custom_path
        return "rect", None, None

    def _parse_custom_geometry(
        self, cust_geom: ET.Element, ext_w_emu: float, ext_h_emu: float
    ) -> dict[str, Any] | None:
        """Parse <a:custGeom> with avLst/gdLst guide evaluation and pathLst commands."""
        env = _guide_env(ext_w_emu, ext_h_emu)
        av_lst = _get_child(cust_geom, "avLst")
        if av_lst is not None:
            _eval_guides(_get_children(av_lst, "gd"), env)
        gd_lst = _get_child(cust_geom, "gdLst")
        if gd_lst is not None:
            _eval_guides(_get_children(gd_lst, "gd"), env)

        def resolve_val(tok: str | None) -> float:
            if tok is None:
                return 0.0
            if tok in env:
                return env[tok]
            try:
                return float(tok)
            except (ValueError, TypeError):
                return 0.0

        path_lst = _get_child(cust_geom, "pathLst")
        if path_lst is None:
            return None

        # Path coordinates live in each path's own (w, h) space, which may be tiny
        # (e.g. w="100"): convert without emu_to_pt's 0.01 pt rounding, which would
        # collapse such paths. The renderer rescales (w, h) to the shape box.
        def to_pt(val: float) -> float:
            return val / EMUS_PER_PT

        paths: list[dict[str, Any]] = []
        for p_elem in _get_children(path_lst, "path"):
            pw_str = _get_attr(p_elem, "w")
            ph_str = _get_attr(p_elem, "h")
            pw = safe_float(pw_str, ext_w_emu) if pw_str else ext_w_emu
            ph = safe_float(ph_str, ext_h_emu) if ph_str else ext_h_emu
            pw_pt = to_pt(pw) if pw > 0 else 100.0
            ph_pt = to_pt(ph) if ph > 0 else 100.0

            cmds: list[list[Any]] = []
            for cmd_elem in p_elem:
                tag = _local_tag(cmd_elem.tag)
                pts: list[tuple[float, float]] = []
                for pt_elem in _get_children(cmd_elem, "pt"):
                    px = to_pt(resolve_val(_get_attr(pt_elem, "x")))
                    py = to_pt(resolve_val(_get_attr(pt_elem, "y")))
                    pts.append((px, py))

                if tag == "moveTo" and pts:
                    cmds.append(["M", pts[0][0], pts[0][1]])
                elif tag == "lnTo" and pts:
                    cmds.append(["L", pts[0][0], pts[0][1]])
                elif tag == "cubicBezTo" and len(pts) >= 3:
                    cmds.append(
                        [
                            "C",
                            pts[0][0],
                            pts[0][1],
                            pts[1][0],
                            pts[1][1],
                            pts[2][0],
                            pts[2][1],
                        ]
                    )
                elif tag == "quadBezTo" and len(pts) >= 2:
                    cmds.append(["Q", pts[0][0], pts[0][1], pts[1][0], pts[1][1]])
                elif tag == "arcTo":
                    wr = to_pt(resolve_val(_get_attr(cmd_elem, "wR")))
                    hr = to_pt(resolve_val(_get_attr(cmd_elem, "hR")))
                    st_ang = resolve_val(_get_attr(cmd_elem, "stAng")) / 60000.0
                    sw_ang = resolve_val(_get_attr(cmd_elem, "swAng")) / 60000.0
                    cmds.append(["A", wr, hr, st_ang, sw_ang])
                elif tag == "close":
                    cmds.append(["Z"])

            if cmds:
                paths.append(
                    {
                        "w": pw_pt,
                        "h": ph_pt,
                        "cmds": cmds,
                        "fill": _get_attr(p_elem, "fill", "norm"),
                        "stroke": _get_attr(p_elem, "stroke", "1") not in ("0", "false"),
                    }
                )

        if paths:
            return {"paths": paths}
        return None

    def _picture_reader(self, owner: str, rels: Any) -> Callable[[str], tuple[bytes, str] | None]:
        """Reads the embedded pictures of part ``owner`` by relationship id."""
        by_id = {rel.id: rel for rel in rels}

        def picture_of(r_id: str) -> tuple[bytes, str] | None:
            rel = by_id.get(r_id)
            if rel is None or rel.is_external:
                return None
            path = _resolve_path(owner, rel.target)
            data = self._read_media_part(path)
            return (data, path.rsplit(".", 1)[-1].lower()) if data else None

        return picture_of

    def _part_reader(self, owner: str, rels: Any) -> Callable[[str], bytes | None]:
        """Reads the parts that part ``owner`` names by relationship id."""
        by_id = {rel.id: rel for rel in rels}

        def part_of(r_id: str) -> bytes | None:
            rel = by_id.get(r_id)
            path = _resolve_path(owner, rel.target) if rel is not None else ""
            if rel is None or rel.is_external or not self.package.has_part(path):
                return None
            return self.package.read_part(path)

        return part_of

    def _parse_blip_fill(
        self,
        blip_fill: ET.Element,
        part_path: str,
        rel_map: dict[str, Any] | None,
    ) -> Fill | None:
        """Parse an <a:blipFill> element into an image Fill when its media resolves."""
        if not rel_map:
            return None
        blip = _get_child(blip_fill, "blip")
        r_id = _get_attr(blip, "embed") if blip is not None else None
        rel = rel_map.get(r_id) if r_id else None
        if rel is None or rel.is_external:
            return None
        media_path = _resolve_path(part_path, rel.target)
        data = self._read_media_part(media_path)
        if not data:
            return None
        self.media_map[media_path] = data
        tile = _get_child(blip_fill, "tile")
        fill = Fill.image_fill(media_path, tile=tile is not None, image_bytes=data)
        fill.alpha = _blip_opacity(blip)
        fill.blip_effects = kept_effects(blip)
        fill.src_rect = _source_rect(blip_fill)
        if tile is not None:
            fill.tile_attrs = clean_tile({k: _get_attr(tile, k) for k in DEFAULT_TILE})
        else:
            fill.fill_to_rect = _stretch_fill_rect(blip_fill)
        return fill

    def _parse_grad_fill_elem(
        self,
        grad_fill: ET.Element,
        ph_clr: str | None = None,
        theme_colors: ColorScheme | None = None,
        clr_map: dict[str, str] | None = None,
        clr_map_ovr: dict[str, str] | None = None,
    ) -> Fill:
        gs_lst = _get_child(grad_fill, "gsLst")
        stops: list[dict[str, Any]] = []
        if gs_lst is not None:
            for gs in _get_children(gs_lst, "gs"):
                pos = safe_float(_get_attr(gs, "pos", "0"), 0.0) / 100000.0
                clr, alpha = self._extract_color_detail(
                    gs,
                    ph_clr=ph_clr,
                    theme_colors=theme_colors,
                    clr_map=clr_map,
                    clr_map_ovr=clr_map_ovr,
                )
                stop = {"p": pos, "c": clr or "#FFFFFF", "a": alpha}
                if token := theme_color_token(gs):
                    stop["src"] = token
                stops.append(stop)
        angle = 90.0
        path_kind = "lin"
        fill_to_rect: tuple[float, float, float, float] | None = None
        lin_el = _get_child(grad_fill, "lin")
        if lin_el is not None:
            angle = safe_float(_get_attr(lin_el, "ang", "0"), 0.0) / 60000.0
        path_el = _get_child(grad_fill, "path")
        if path_el is not None:
            path_kind = _get_attr(path_el, "path", "circle") or "circle"
            ftr = _get_child(path_el, "fillToRect")
            if ftr is not None:
                # Not limited to 0..1: the centre of the gradient may lie outside the shape.
                left, top, right, bottom = (
                    safe_float(_get_attr(ftr, side, "0"), 0.0) / 100000.0 for side in "ltrb"
                )
                fill_to_rect = (left, top, right, bottom)
        fill = Fill.gradient(stops, angle=angle, path=path_kind, fill_to_rect=fill_to_rect)
        fill.rot_with_shape = _get_attr(grad_fill, "rotWithShape") not in ("0", "false")
        tile = _get_child(grad_fill, "tileRect")
        if tile is not None:
            left, top, right, bottom = (
                safe_float(_get_attr(tile, side, "0"), 0.0) / 100000.0 for side in "ltrb"
            )
            fill.tile_rect = (left, top, right, bottom)
        flip = _get_attr(grad_fill, "flip")
        fill.tile_flip = flip if flip in TILE_FLIPS else None
        return fill

    def _parse_patt_fill_elem(
        self,
        patt_fill: ET.Element,
        ph_clr: str | None = None,
        theme_colors: ColorScheme | None = None,
        clr_map: dict[str, str] | None = None,
        clr_map_ovr: dict[str, str] | None = None,
    ) -> Fill:
        prst = _get_attr(patt_fill, "prst", "pct50") or "pct50"
        fg_el = _get_child(patt_fill, "fgClr")
        bg_el = _get_child(patt_fill, "bgClr")
        fg, _ = self._extract_color_detail(
            fg_el,
            ph_clr=ph_clr,
            theme_colors=theme_colors,
            clr_map=clr_map,
            clr_map_ovr=clr_map_ovr,
        )
        bg, bg_alpha = self._extract_color_detail(
            bg_el,
            ph_clr=ph_clr,
            theme_colors=theme_colors,
            clr_map=clr_map,
            clr_map_ovr=clr_map_ovr,
        )
        return Fill.pattern_fill(prst, fg or "#000000", bg or "#FFFFFF", bg_alpha=bg_alpha)

    def _parse_fill(
        self,
        sp_pr: ET.Element | None,
        ph_clr: str | None = None,
        theme_colors: ColorScheme | None = None,
        clr_map: dict[str, str] | None = None,
        clr_map_ovr: dict[str, str] | None = None,
        group_fill: Fill | None = None,
        part_path: str = "",
        rel_map: dict[str, Any] | None = None,
    ) -> Fill:
        """Parse shape fill style (solid, gradient, pattern, image, none, group fill)."""
        if sp_pr is None:
            return Fill.none()

        tag = _local_tag(sp_pr.tag)
        if tag == "noFill":
            return Fill.none()
        elif tag == "blipFill":
            img_fill = self._parse_blip_fill(sp_pr, part_path, rel_map)
            return img_fill if img_fill is not None else Fill.none()
        elif tag == "solidFill":
            clr, alpha = self._extract_color_detail(
                sp_pr,
                ph_clr=ph_clr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
                keep_scheme=True,
            )
            return Fill.solid(clr or "#FFFFFF", alpha)
        elif tag == "gradFill":
            return self._parse_grad_fill_elem(
                sp_pr,
                ph_clr=ph_clr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
            )
        elif tag == "pattFill":
            return self._parse_patt_fill_elem(
                sp_pr,
                ph_clr=ph_clr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
            )

        if _get_child(sp_pr, "noFill") is not None:
            return Fill.none()

        if _get_child(sp_pr, "grpFill") is not None:
            if group_fill is not None:
                return copy.deepcopy(group_fill)
            return Fill.none()

        solid_fill = _get_child(sp_pr, "solidFill")
        if solid_fill is not None:
            clr, alpha = self._extract_color_detail(
                solid_fill,
                ph_clr=ph_clr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
                keep_scheme=True,
            )
            return Fill.solid(clr or "#FFFFFF", alpha)

        grad_fill = _get_child(sp_pr, "gradFill")
        if grad_fill is not None:
            return self._parse_grad_fill_elem(
                grad_fill,
                ph_clr=ph_clr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
            )

        patt_fill = _get_child(sp_pr, "pattFill")
        if patt_fill is not None:
            return self._parse_patt_fill_elem(
                patt_fill,
                ph_clr=ph_clr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
            )

        blip_fill = _get_child(sp_pr, "blipFill")
        if blip_fill is not None:
            img_fill = self._parse_blip_fill(blip_fill, part_path, rel_map)
            if img_fill is not None:
                return img_fill

        return Fill.none()

    def _parse_line(
        self,
        sp_pr: ET.Element | None,
        base_line: Line | None = None,
        ph_clr: str | None = None,
        theme_colors: ColorScheme | None = None,
        clr_map: dict[str, str] | None = None,
        clr_map_ovr: dict[str, str] | None = None,
    ) -> Line:
        """Parse shape outline line style."""
        res = copy.deepcopy(base_line) if base_line is not None else Line.none()
        if sp_pr is None:
            return res

        ln_elem = (
            sp_pr
            if _local_tag(sp_pr.tag) in ("ln", "lnL", "lnR", "lnT", "lnB")
            else _get_child(sp_pr, "ln")
        )
        if ln_elem is None:
            return res

        if _get_child(ln_elem, "noFill") is not None:
            return Line.none()

        w_emu = _get_attr(ln_elem, "w")
        if w_emu:
            res.width = emu_to_pt(w_emu, default=res.width or 0.75)
        elif res.type == "none":
            res.width = 0.75

        cap_val = _get_attr(ln_elem, "cap")
        if cap_val in ("flat", "rnd", "sq"):
            res.cap = cap_val

        cmpd_val = _get_attr(ln_elem, "cmpd")
        if cmpd_val:
            res.cmpd = cmpd_val

        solid_fill = _get_child(ln_elem, "solidFill")
        if solid_fill is not None:
            clr, l_alpha = self._extract_color_detail(
                solid_fill,
                ph_clr=ph_clr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
                keep_scheme=True,
            )
            if clr:
                res.set_color(clr)
                res.alpha = l_alpha
                res.type = "solid"

        grad_fill = _get_child(ln_elem, "gradFill")
        if grad_fill is not None:
            gradient = self._parse_grad_fill_elem(
                grad_fill,
                ph_clr=ph_clr,
                theme_colors=theme_colors,
                clr_map=clr_map,
                clr_map_ovr=clr_map_ovr,
            )
            if len(gradient.stops) >= 2:
                res.set_gradient(gradient, gradient_markup(grad_fill))
                res.type = "solid"

        for j_name in ("round", "bevel", "miter"):
            if _get_child(ln_elem, j_name) is not None:
                res.join = j_name
                break

        prst_dash = _get_child(ln_elem, "prstDash")
        if prst_dash is not None:
            res.dash = _get_attr(prst_dash, "val", "solid") or "solid"

        cust_dash = _get_child(ln_elem, "custDash")
        if cust_dash is not None:
            dashes: list[float] = []
            for ds in _get_children(cust_dash, "ds"):
                d_val = safe_float(_get_attr(ds, "d", "0"), 0.0) / 100000.0
                sp_val = safe_float(_get_attr(ds, "sp", "0"), 0.0) / 100000.0
                dashes.extend([d_val, sp_val])
            if dashes:
                res.custom_dash = dashes
                res.dash = "custom"

        for end_name, attr in (("headEnd", "head"), ("tailEnd", "tail")):
            end_elem = _get_child(ln_elem, end_name)
            end_type = _get_attr(end_elem, "type") if end_elem is not None else None
            if end_type and end_type != "none":
                end_dict = {"type": end_type}
                for key in ("w", "len"):
                    val = _get_attr(end_elem, key)
                    if val:
                        end_dict[key] = val
                setattr(res, attr, end_dict)

        # A width of 0 alone does not make a line: without a fill there is none (#1278).
        unfilled_hairline = (
            solid_fill is None and res.grad is None and w_emu is not None and res.width == 0.0
        )
        if (
            res.type == "none"
            and not unfilled_hairline
            and (
                solid_fill is not None
                or w_emu is not None
                or prst_dash is not None
                or cust_dash is not None
            )
        ):
            res.type = "solid"
            if not res.color:
                res.color = "tx1"

        return res

    def _parse_shadow(
        self,
        sp_pr: ET.Element | None,
        *,
        theme_colors: ColorScheme | None = None,
        clr_map: dict[str, str] | None = None,
        clr_map_ovr: dict[str, str] | None = None,
    ) -> Shadow | None:
        """Parse drop shadow from <a:effectLst>/<a:outerShdw>."""
        if sp_pr is None:
            return None
        effect_lst = _get_child(sp_pr, "effectLst")
        if effect_lst is None:
            return None
        outer_shdw = _get_child(effect_lst, "outerShdw")
        if outer_shdw is None:
            return None

        blur = emu_to_pt(_get_attr(outer_shdw, "blurRad"), default=3.0)
        dist = emu_to_pt(_get_attr(outer_shdw, "dist"), default=1.0)
        dir_raw = _get_attr(outer_shdw, "dir")
        angle = safe_float(dir_raw, 5400000.0) / 60000.0 if dir_raw is not None else 90.0
        clr, alpha = self._effect_color(outer_shdw, theme_colors, clr_map, clr_map_ovr)
        if not clr:
            clr = self._extract_color(outer_shdw) or "#000000"
        sx = safe_float(_get_attr(outer_shdw, "sx"), 100000.0) / 100000.0
        sy = safe_float(_get_attr(outer_shdw, "sy"), 100000.0) / 100000.0
        shadow = Shadow(
            blur=blur,
            dist=dist,
            alpha=alpha if clr else 0.28,
            color=clr,
            angle=angle,
            sx=sx,
            sy=sy,
            algn=_get_attr(outer_shdw, "algn") or "b",
        )
        shadow.src = shadow_source(outer_shdw.attrib, shadow)
        return shadow

    def _parse_glow(
        self,
        sp_pr: ET.Element | None,
        *,
        theme_colors: ColorScheme | None = None,
        clr_map: dict[str, str] | None = None,
        clr_map_ovr: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        """Parse <a:effectLst>/<a:glow>."""
        if sp_pr is None:
            return None
        effect_lst = _get_child(sp_pr, "effectLst")
        if effect_lst is None:
            return None
        glow_el = _get_child(effect_lst, "glow")
        if glow_el is None:
            return None
        rad = emu_to_pt(_get_attr(glow_el, "rad"), default=0.0)  # the schema's default
        clr, alpha = self._effect_color(glow_el, theme_colors, clr_map, clr_map_ovr)
        if not clr:
            clr = self._extract_color(glow_el) or "#FFC000"
        return {"rad": rad, "color": clr, "alpha": alpha}

    def _parse_scene3d(
        self,
        sp_pr: ET.Element | None,
        *,
        theme_colors: ColorScheme | None = None,
        clr_map: dict[str, str] | None = None,
        clr_map_ovr: dict[str, str] | None = None,
        keep_flat: bool = False,
    ) -> dict[str, Any] | None:
        """Parse ``<a:scene3d>`` camera/lighting and ``<a:sp3d>`` extrusion properties.

        ``keep_flat`` returns markup that changes nothing on screen as well, for saving.
        """

        def color_of(el: ET.Element) -> str | None:
            return self._extract_color_detail(
                el, theme_colors=theme_colors, clr_map=clr_map, clr_map_ovr=clr_map_ovr
            )[0]

        return parse_scene3d(sp_pr, color_of, keep_flat=keep_flat)


def _exact_pt(emu: Any, default: float) -> float:
    """EMUs in points, not rounded: small errors in a child space are stretched with it."""
    value = safe_float(emu, math.nan)
    return value / EMUS_PER_PT if math.isfinite(value) else default


def _file_box(elem: ET.Element) -> tuple[float, float, float, float] | None:
    """The box in the ``xfrm`` of a shape, frame or group, in unrounded points."""
    if _local_tag(elem.tag) == "AlternateContent":
        branch = mce.select_branch(elem)
        if branch is None or len(branch) != 1:
            return None
        elem = branch[0]
    holder = next((c for c in elem if _local_tag(c.tag) in ("spPr", "grpSpPr", "xfrm")), None)
    if holder is None:
        return None
    xfrm = holder if _local_tag(holder.tag) == "xfrm" else _get_child(holder, "xfrm")
    off, ext = (_get_child(xfrm, tag) for tag in ("off", "ext"))
    if off is None or ext is None:
        return None
    box = (
        _exact_pt(_get_attr(off, "x"), math.nan),
        _exact_pt(_get_attr(off, "y"), math.nan),
        _exact_pt(_get_attr(ext, "cx"), math.nan),
        _exact_pt(_get_attr(ext, "cy"), math.nan),
    )
    return box if all(math.isfinite(value) for value in box) else None


def _blip_opacity(blip: ET.Element | None) -> float:
    """``a:blip/a:alphaModFix`` as an opacity; 1.0 without one."""
    mod = _get_child(blip, "alphaModFix") if blip is not None else None
    if mod is None:
        return 1.0
    amount = percentage(_get_attr(mod, "amt", "100000"), 100000.0) / 100000.0
    return max(0.0, min(1.0, amount))


def _source_rect(blip_fill: ET.Element) -> tuple[float, float, float, float] | None:
    """``a:srcRect`` (l, t, r, b) as fractions, zeros too; None when there is no such element."""
    rect = _get_child(blip_fill, "srcRect")
    if rect is None:
        return None
    left, top, right, bottom = (
        percentage(_get_attr(rect, side, "0"), 0.0) / 100000.0 for side in "ltrb"
    )
    return left, top, right, bottom


def _stretch_fill_rect(
    blip_fill: ET.Element,
) -> tuple[float, float, float, float] | None:
    """``a:stretch/a:fillRect`` insets (l, t, r, b) as fractions; None when all are zero.

    A negative inset pushes that edge of the picture past the filled box.
    """
    stretch = _get_child(blip_fill, "stretch")
    rect = _get_child(stretch, "fillRect") if stretch is not None else None
    if rect is None:
        return None
    vals = tuple(safe_float(_get_attr(rect, k, "0"), 0.0) / 100000.0 for k in ("l", "t", "r", "b"))
    return vals if any(abs(v) > 1e-9 for v in vals) else None  # type: ignore[return-value]


def _diagram_is_rtl(dm_xml: ET.Element) -> bool:
    """True when the diagram's root sets ``dgm:dir val="rev"`` (right to left).

    The layout variable sits on the presentation point named ``diagram``, the one
    that stands for the whole drawing (older files put it on the doc point).
    """
    for pt in dm_xml.iter():
        if _local_tag(pt.tag) != "pt":
            continue
        pr_set = next((c for c in pt if _local_tag(c.tag) == "prSet"), None)
        is_root = pt.attrib.get("type") == "doc" or (
            pt.attrib.get("type") == "pres"
            and pr_set is not None
            and pr_set.attrib.get("presName") == "diagram"
        )
        if not is_root:
            continue
        for el in pt.iter():
            if _local_tag(el.tag) == "dir":
                return el.attrib.get("val") == "rev"
    return False


def _pick_clr_list_entry(lst: ET.Element, idx: int, count: int) -> ET.Element | None:
    """The colour element a ``dgm:*ClrLst`` gives the ``idx``-th of ``count`` shapes.

    ``repeat`` keeps the last colour for later shapes, ``cycle`` wraps around and
    ``span`` spreads the list over all shapes (nearest stop, no blending).
    """
    entries = [c for c in lst if _local_tag(c.tag).endswith("Clr")]
    if not entries:
        return None
    n = len(entries)
    meth = lst.get("meth", "repeat") or "repeat"
    if meth == "cycle":
        return entries[idx % n]
    if meth == "span" and n > 1 and count > 1:
        return entries[min(n - 1, round(idx * (n - 1) / (count - 1)))]
    return entries[min(max(idx, 0), n - 1)]


def _diagram_font_limits(layout_def: ET.Element) -> dict[str, float]:
    """The largest and smallest text sizes a diagram's layout definition allows.

    ``primFontSz`` is the size of the nodes' text and ``secFontSz`` that of the bullets
    under them. A constraint gives the size to start from, a rule how far it may shrink.
    """
    limits: dict[str, float] = {}
    for elem in layout_def.iter():
        tag = _local_tag(elem.tag)
        kind = elem.get("type")
        if kind not in ("primFontSz", "secFontSz") or tag not in ("constr", "rule"):
            continue
        size = safe_float(elem.get("val"), 0.0)
        if not math.isfinite(size) or size <= 0.0:
            continue
        if tag == "constr":
            key = "maxFont" if kind == "primFontSz" else "maxChildFont"
            limits[key] = max(size, limits.get(key, 0.0))
        elif kind == "primFontSz":
            limits["minFont"] = min(size, limits.get("minFont", size))
    if limits.get("minFont", 0.0) > limits.get("maxFont", math.inf):
        del limits["minFont"]
    return limits


def smartart_text_fills(
    data: ET.Element | None, colors: ET.Element | None
) -> dict[str, ET.Element]:
    """Map each SmartArt presentation point's ``modelId`` to its text colour element.

    PowerPoint colours diagram text from the colors part (``dgm:styleLbl`` /
    ``dgm:txFillClrLst`` of the point's ``presStyleLbl``), not from the cached
    drawing's ``fontRef``, which can name the box colour itself (tdf#93830: white
    ``lt1`` text on white ``lt1`` boxes that PowerPoint shows in ``dk1``).

    Some layouts split a node into a shape and its text, ``level`` and ``levelTx`` of a
    pyramid. The drawing has one shape for both, under the id of the first; when that has no
    text colour of its own, the one of the text point counts (#1213).
    """
    if data is None or colors is None:
        return {}
    tx_fill: dict[str, ET.Element] = {}
    for lbl in colors.iter():
        if _local_tag(lbl.tag) != "styleLbl":
            continue
        lst = _get_child(lbl, "txFillClrLst")
        if lst is not None and len(lst):
            tx_fill[lbl.get("name", "")] = lst
    if not tx_fill:
        return {}
    out: dict[str, ET.Element] = {}
    named: dict[tuple[str, str], str] = {}  # (node, presName) -> presentation point
    for pt in data.iter():
        if _local_tag(pt.tag) != "pt" or pt.get("type") != "pres":
            continue
        pr_set = _get_child(pt, "prSet")
        if pr_set is None:
            continue
        node, name = pr_set.get("presAssocID", ""), pr_set.get("presName", "")
        if node and name:
            named[node, name] = pt.get("modelId", "")
        lst = tx_fill.get(pr_set.get("presStyleLbl", "") or "")
        if lst is None:
            continue
        try:
            idx = int(pr_set.get("presStyleIdx", "0") or "0")
            cnt = int(pr_set.get("presStyleCnt", "1") or "1")
        except ValueError:
            idx, cnt = 0, 1
        entry = _pick_clr_list_entry(lst, idx, cnt)
        if entry is not None:
            out[pt.get("modelId", "")] = entry
    for (node, name), model_id in named.items():
        text_point = named.get((node, f"{name}Tx"), "")
        if model_id not in out and text_point in out:
            out[model_id] = out[text_point]
    return out


def _apply_text_fill(sp: ET.Element, color: ET.Element | None) -> None:
    """Make ``color`` the ``fontRef`` colour of a diagram drawing shape."""
    if color is None:
        return
    style = _get_child(sp, "style")
    font_ref = _get_child(style, "fontRef") if style is not None else None
    if font_ref is None:
        return
    for old in list(font_ref):
        font_ref.remove(old)
    font_ref.append(copy.deepcopy(color))
