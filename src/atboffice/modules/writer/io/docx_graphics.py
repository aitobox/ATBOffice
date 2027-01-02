# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""WordprocessingML graphic frames: charts (``c:chart``) and SmartArt (``dgm:relIds``).

Charts are parsed with the shared presentation chart reader into a :class:`ChartItem`.
SmartArt uses the diagram drawing Word stores next to the data model
(``word/diagrams/drawing*.xml``): every ``dsp:sp`` becomes a child of a group
:class:`ShapeItem`, painted by the same shape painter as text boxes. Diagrams saved
without a drawing are laid out from the data model (process row, cycle, hierarchy, list),
like the original ``smartArtFromData``.
"""

from __future__ import annotations

import copy
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from atboffice.core.i18n import safe_tr
from atboffice.drawing.bullets import bullet_glyph, format_bullet_number
from atboffice.drawing.diagram_data import DiagramBox, diagram_color, layout_data_model
from atboffice.drawing.diagram_text import diagram_text_frame
from atboffice.drawing.dml import (
    DmlFill,
    MediaResolver,
    child,
    first_color,
    local_name,
    parse_fill,
)
from atboffice.drawing.shape_style import (
    DmlLine,
    cast_shadow,
    font_ref_color,
    parse_effect_lst,
    parse_shape_geometry,
    resolve_shape_fill,
    resolve_shape_line,
)
from atboffice.modules.writer.io.docx_fonts import ThemeFonts
from atboffice.modules.writer.io.docx_shapes import EMU_PER_PT, parse_solid, parse_xfrm
from atboffice.modules.writer.layout.shape_text import OWN_TEXT_FRAME_KEY
from atboffice.modules.writer.models.document import BreakItem, Paragraph, Story, TabItem, TextItem
from atboffice.modules.writer.models.drawing import ShapeChild, ShapeItem
from atboffice.modules.writer.models.properties import (
    IndentProperties,
    ParagraphProperties,
    RunProperties,
    SpacingProperties,
    TabStop,
)
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

_PERCENT_RE = re.compile(r"^-?\d+(\.\d+)?%$")
_JC = {"l": "left", "ctr": "center", "r": "right", "just": "both", "dist": "distribute"}


def normalize_percentages(root: ET.Element) -> ET.Element:
    """Strict OOXML writes percentages as ``"60%"``; turn them into 1/1000ths (``60000``)."""
    for el in root.iter():
        for key, val in el.attrib.items():
            if _PERCENT_RE.match(val):
                el.set(key, str(round(float(val[:-1]) * 1000)))
    return root


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


def read_chart(
    xml_text: str,
    part_of: Callable[[str], bytes | None] | None = None,
    theme_colors: Mapping[str, str] | None = None,
) -> Any | None:
    """Parse chart part XML (namespaces already transitional) into ``ChartData``.

    Returns ``None`` when the part has no ``c:chart`` (the shared parser would
    otherwise invent a sample chart). ``part_of`` gives the parts the chart names,
    ``theme_colors`` the document's theme (#1241).
    """
    from atboffice.modules.presentation.chart.io import parse_chart_xml

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    chart_el = next((c for c in root if local_name(c.tag) == "chart"), None)
    if chart_el is None:
        return None
    try:
        # Word draws an embedded chart like a worksheet chart, with a thin grey border and
        # the automatic title, but shows the page through an area without a fill (#868).
        accents = [(theme_colors or {}).get(f"accent{i}", "") for i in range(1, 7)]
        data = parse_chart_xml(
            xml_text,
            worksheet_defaults=True,
            implicit_fill=False,
            theme_accents=accents if all(accents) else None,
            part_of=part_of,
        )
    except Exception:
        return None
    # Office auto title: a title element without text on a one-series chart shows the
    # series name (unless the auto title is deleted).
    title_el = child(chart_el, "title")
    deleted = child(chart_el, "autoTitleDeleted")
    if (
        title_el is not None
        and not data.title
        and (deleted is None or deleted.get("val") in ("0", "false"))
    ):
        named = any(
            local_name(c.tag) == "ser" and child(c, "tx") is not None for c in chart_el.iter()
        )
        if len(data.series) == 1 and named and data.series[0].name:
            data.title = data.series[0].name
        elif data.series:  # a chart without any series is blank (#1409)
            # An unnamed series or several of them: Word's placeholder title
            data.title = safe_tr("图表标题")
    return data


# ---------------------------------------------------------------------------
# DrawingML text bodies
# ---------------------------------------------------------------------------


def _bool_attr(raw: str | None) -> bool | None:
    if raw is None:
        return None
    return raw in ("1", "true", "on")


def _number(el: ET.Element | None, attr: str, default: float = 0.0) -> float:
    try:
        return float(el.get(attr, default)) if el is not None else default
    except ValueError:
        logger.debug("Ignoring malformed diagram text value %s", attr, exc_info=True)
        return default


class _ListNumbers:
    """Counts the ``a:buAutoNum`` paragraphs of one text body, per level."""

    def __init__(self) -> None:
        self._last: dict[int, tuple[str, int, int]] = {}  # level: scheme, start, number

    def label(self, p_pr: ET.Element | None) -> str:
        """The bullet or number of the next paragraph with text, "" for none."""
        level = int(_number(p_pr, "lvl"))
        char, auto = child(p_pr, "buChar"), child(p_pr, "buAutoNum")
        numbered = auto is not None and child(p_pr, "buNone") is None
        # A paragraph ends the lists of deeper levels, and one without a number its own.
        for deeper in [k for k in self._last if k > level or (k == level and not numbered)]:
            del self._last[deeper]
        if child(p_pr, "buNone") is not None:
            return ""
        if auto is not None:
            scheme = auto.get("type") or "arabicPeriod"
            start = int(_number(auto, "startAt", 1.0))
            last = self._last.get(level)
            number = last[2] + 1 if last is not None and last[:2] == (scheme, start) else start
            self._last[level] = (scheme, start, number)
            return format_bullet_number(number, scheme)
        return bullet_glyph(char.get("char")) if char is not None else ""


def _add_bullet(
    para: Paragraph, label: str, p_pr: ET.Element | None, theme: Mapping[str, str]
) -> None:
    """Put ``label`` before the text of ``para``, hanging as ``marL`` and ``indent`` say (#1226)."""
    from atboffice.modules.writer.layout.portions import map_symbol_char

    first = next(run for run in para.runs if isinstance(run, TextItem)).r_pr
    r_pr = copy.copy(first)
    color = first_color(child(p_pr, "buClr"), theme)
    if color is not None:
        r_pr.color = color[0].lstrip("#").upper()
    size, points = child(p_pr, "buSzPct"), child(p_pr, "buSzPts")
    if size is not None:
        r_pr.sz = max(1.0, float(first.sz or 18.0) * _number(size, "val", 100000.0) / 100000.0)
    elif points is not None:
        r_pr.sz = max(1.0, _number(points, "val", 1800.0) / 100.0)
    bu_font = child(p_pr, "buFont")
    face = (bu_font.get("typeface") or "") if bu_font is not None else ""
    if any(name in face.lower() for name in ("symbol", "wingdings", "webdings")):
        label = map_symbol_char(label, face)  # as Unicode, so any text font has it
    elif face and not face.startswith("+"):
        r_pr.font = face
        r_pr.font_explicit = True

    left = _number(p_pr, "marL") / EMU_PER_PT
    first_line = _number(p_pr, "indent") / EMU_PER_PT
    para.p_pr.ind = IndentProperties(
        left=left, first_line=first_line, left_explicit=True, first_line_explicit=True
    )
    # The tab leads to the margin. Behind a bullet too wide for its indent it takes one of
    # these stops, a point apart, so the text follows right after the bullet, as in Word. The
    # width is not known here, as the font may come from the document.
    widest = max(0.0, first_line) + len(label) * float(r_pr.sz or 18.0)
    para.p_pr.tabs = [TabStop(pos=left + step) for step in range(1, int(widest) + 2)]
    para.runs[:0] = [TextItem(label, r_pr), TabItem(r_pr=r_pr)]


def dml_text_story(
    tx_body: ET.Element | None,
    theme: Mapping[str, str],
    fonts: ThemeFonts | None = None,
    font_slot: str = "",
) -> Story | None:
    """Convert a DrawingML ``txBody`` (``a:p`` paragraphs) into a writer :class:`Story`.

    Text without a font of its own has the ``font_slot`` ("major" or "minor") one of ``fonts``,
    and without these that of the document's default paragraph.
    """
    if tx_body is None:
        return None
    blocks: list[Any] = []
    numbers = _ListNumbers()
    for ap in tx_body:
        if local_name(ap.tag) != "p":
            continue
        p_pr_el = child(ap, "pPr")
        sp = SpacingProperties(before=0.0, after=0.0, line=0.9, line_rule="auto")
        # DrawingML text does not take the spacing of the document's default paragraph.
        sp.before_explicit = sp.after_explicit = True
        sp.line_explicit = sp.line_rule_explicit = True
        ln_spc = child(child(p_pr_el, "lnSpc"), "spcPct")
        if ln_spc is not None:
            try:
                sp.line = max(0.1, float(ln_spc.get("val", "100000")) / 100000.0)
            except ValueError:
                logger.debug("Ignoring malformed chart line spacing", exc_info=True)
        for tag, attr in (("spcBef", "before"), ("spcAft", "after")):
            pts = child(child(p_pr_el, tag), "spcPts")
            if pts is not None:
                try:
                    setattr(sp, attr, float(pts.get("val", "0")) / 100.0)
                except ValueError:
                    logger.debug("Ignoring malformed chart paragraph spacing", exc_info=True)
        algn = p_pr_el.get("algn") if p_pr_el is not None else None
        p_pr = ParagraphProperties(jc=_JC.get(algn or "ctr", "center"), sp=sp)
        p_pr.jc_explicit = True
        para = Paragraph(p_pr=p_pr)
        end_sz = None
        end_rpr = child(ap, "endParaRPr")
        if end_rpr is not None and end_rpr.get("sz"):
            try:
                end_sz = float(end_rpr.get("sz", "1800")) / 100.0
            except ValueError:
                end_sz = None
        for r in ap:
            name = local_name(r.tag)
            if name == "br":
                para.runs.append(BreakItem(break_type="line"))
                continue
            if name not in ("r", "fld"):
                continue
            t = child(r, "t")
            if t is None or not t.text:
                continue
            para.runs.append(TextItem(t.text, _run_props(child(r, "rPr"), theme, fonts, font_slot)))
        if not para.runs and end_sz is not None:
            para.r_pr = RunProperties(sz=end_sz)
        elif para.runs:
            para.r_pr = para.runs[0].r_pr
        # Spacing in percent is of the height of a line.
        sizes = [run.r_pr.sz for run in para.runs if isinstance(run, TextItem)]
        line_height = 1.2 * float(max((sz for sz in sizes if sz), default=end_sz or 18.0))
        for tag, attr in (("spcBef", "before"), ("spcAft", "after")):
            pct = child(child(p_pr_el, tag), "spcPct")
            if pct is not None:
                try:
                    setattr(sp, attr, line_height * float(pct.get("val", "0")) / 100000.0)
                except ValueError:
                    logger.debug("Ignoring malformed diagram paragraph spacing", exc_info=True)
        if sizes:  # an empty paragraph shows no bullet
            label = numbers.label(p_pr_el)
            if label:
                _add_bullet(para, label, p_pr_el, theme)
        blocks.append(para)
    if not blocks:
        return None
    return Story(kind="textbox", blocks=blocks)


def _set_theme_font(rp: RunProperties, fonts: ThemeFonts | None, slot: str) -> None:
    """Give ``rp`` the "major" or "minor" fonts of the document's theme (#1245)."""
    if fonts is None or slot not in ("major", "minor"):
        return
    if latin := fonts.resolve(f"{slot}HAnsi"):
        rp.font = latin
        rp.font_explicit = True
    if east := fonts.resolve(f"{slot}EastAsia"):
        rp.font_ea = east
        rp.font_ea_explicit = True


def _run_props(
    r_pr: ET.Element | None,
    theme: Mapping[str, str],
    fonts: ThemeFonts | None = None,
    font_slot: str = "",
) -> RunProperties:
    rp = RunProperties(sz=18.0, color="auto")
    latin = child(r_pr, "latin")
    face = latin.get("typeface", "") if latin is not None else ""
    # "+mj-lt" and "+mn-lt" name the slots of the theme.
    _set_theme_font(rp, fonts, {"+mj": "major", "+mn": "minor"}.get(face[:3], font_slot))
    if r_pr is None:
        return rp
    try:
        if r_pr.get("sz"):
            rp.sz = max(1.0, float(r_pr.get("sz", "1800")) / 100.0)
    except ValueError:
        logger.debug("Ignoring malformed chart run font size", exc_info=True)
    b, i = _bool_attr(r_pr.get("b")), _bool_attr(r_pr.get("i"))
    rp.b = bool(b)
    rp.i = bool(i)
    color = first_color(child(r_pr, "solidFill"), theme)
    if color is not None:
        rp.color = color[0].lstrip("#").upper()
    if face and not face.startswith("+"):
        rp.font = face
        rp.font_explicit = True
    return rp


# ---------------------------------------------------------------------------
# SmartArt from the stored drawing
# ---------------------------------------------------------------------------


def _sp_to_shape(
    sp: ET.Element,
    theme: Mapping[str, str],
    text_colors: Mapping[str, str] | None = None,
    fonts: ThemeFonts | None = None,
    media_resolver: MediaResolver | None = None,
) -> ShapeChild | None:
    sp_pr = child(sp, "spPr")
    xf = parse_xfrm(sp_pr)
    if xf is None or xf.w <= 0 or xf.h <= 0:
        return None
    style = child(sp, "style")
    geom, adj, custom = parse_shape_geometry(sp_pr)
    tx_body = child(sp, "txBody")
    font_ref = child(style, "fontRef")
    slot = (font_ref.get("idx") or "") if font_ref is not None else ""
    story = dml_text_story(tx_body, theme, fonts, slot)
    body_pr = child(tx_body, "bodyPr")

    insets = [0.0, 0.0, 0.0, 0.0]
    if body_pr is not None:
        for k, attr in enumerate(("lIns", "tIns", "rIns", "bIns")):
            raw = body_pr.get(attr)
            try:
                insets[k] = float(raw) / EMU_PER_PT if raw is not None else (7.2, 3.6)[k % 2]
            except ValueError:
                insets[k] = 0.0
    text_dir: str | None = None
    tx_el = child(sp, "txXfrm")
    tx = parse_xfrm(_as_sp_pr(tx_el)) if tx_el is not None else None
    if tx is not None and tx.w > 0 and tx.h > 0:
        # The text rectangle may be smaller than the shape (circles, arrows).
        text_dir, extra = diagram_text_frame(
            (xf.x, xf.y, xf.w, xf.h), (tx.x, tx.y, tx.w, tx.h), tx.rot, xf.rot
        )
        insets = [own + more for own, more in zip(insets, extra, strict=True)]

    shape = ShapeItem(
        width=xf.w,
        height=xf.h,
        rotation=xf.rot,
        geometry=geom,
        adjustments=adj,
        custom_path=custom,
        fill=resolve_shape_fill(sp_pr, style, theme, media_resolver=media_resolver),
        line=resolve_shape_line(sp_pr, style, theme),
        flip_h=xf.flip_h,
        flip_v=xf.flip_v,
        story=story,
        insets=(insets[0], insets[1], insets[2], insets[3]),
        v_anchor=(body_pr.get("anchor", "ctr") if body_pr is not None else "ctr") or "ctr",
        text_color=(text_colors or {}).get(sp.get("modelId", "")) or font_ref_color(style, theme),
        text_dir=text_dir or "horz",
        raw_data={OWN_TEXT_FRAME_KEY: True},
    )
    return ShapeChild(item=shape, x=xf.x, y=xf.y)


def _as_sp_pr(txxfrm: ET.Element) -> ET.Element:
    """Wrap ``dsp:txXfrm`` (an xfrm-shaped element) so :func:`parse_xfrm` can read it."""
    holder = ET.Element("spPr")
    xf = ET.SubElement(holder, "xfrm", {"rot": txxfrm.get("rot", "0")})
    for c in txxfrm:
        xf.append(c)
    return holder


def smartart_from_drawing(
    drawing: ET.Element,
    width: float,
    height: float,
    theme: Mapping[str, str],
    text_colors: Mapping[str, str] | None = None,
    fonts: ThemeFonts | None = None,
    media_resolver: MediaResolver | None = None,
) -> ShapeItem | None:
    """Build a group :class:`ShapeItem` from a ``dsp:drawing`` part; ``None`` if empty.

    ``text_colors`` (from :func:`smartart_text_colors`) overrides each shape's ``fontRef``
    text color by the shape's ``modelId``. ``fonts`` are those of the document's theme.
    ``media_resolver`` reads a picture by its relationship of the drawing part (#1379).
    """
    normalize_percentages(drawing)
    tree = next((e for e in drawing.iter() if local_name(e.tag) == "spTree"), None)
    if tree is None:
        return None
    group = ShapeItem(width=width, height=height, fill=DmlFill(kind="none"), line=DmlLine())
    for sp in tree.iter():
        if local_name(sp.tag) != "sp":
            continue
        ch = _sp_to_shape(sp, theme, text_colors, fonts, media_resolver)
        if ch is not None:
            group.children.append(ch)
    return group if group.children else None


# ---------------------------------------------------------------------------
# SmartArt from the data model (no stored drawing)
# ---------------------------------------------------------------------------


def _text_story(
    lines: list[str],
    size: float,
    bullets: bool,
    fonts: ThemeFonts | None = None,
    first_bullet: int = 1,
    color: str = "FFFFFF",
    shrink: float = 0.85,
    bold: bool = False,
) -> Story:
    blocks = []
    for k, text in enumerate(lines):
        sub = bullets and k >= first_bullet
        rp = RunProperties(sz=round(size * (shrink if sub else 1.0) * 2) / 2, color=color)
        if bold and not sub:
            rp.b = True
        _set_theme_font(rp, fonts, "minor")
        p_pr = ParagraphProperties(
            jc="left" if sub else "center",
            sp=SpacingProperties(before=0.0, after=0.0, line=0.95, line_rule="auto"),
        )
        p_pr.jc_explicit = True
        run = TextItem(("• " if sub else "") + text, rp)
        blocks.append(Paragraph(runs=[run], p_pr=p_pr, r_pr=rp))
    return Story(kind="textbox", blocks=blocks or [Paragraph()])


@dataclass(frozen=True)
class DiagramLook:
    """What the shapes of a diagram without a drawing are coloured from (#1273)."""

    colors: ET.Element | None = None  # the part ``dgm:colorsDef``
    styles: ET.Element | None = None  # the part ``dgm:styleDef``
    theme_fmt: Mapping[str, list[ET.Element]] | None = None


_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
#: The list of the colours part that each reference of a style takes its colour from.
_REF_COLORS = {"lnRef": "lin", "fillRef": "fill", "effectRef": "effect", "fontRef": "txFill"}


def _own_picture(
    box: DiagramBox, theme: Mapping[str, str], media_resolver: MediaResolver | None
) -> DmlFill | None:
    """The picture someone has filled the shape of ``box`` with, if it can be read (#1385)."""
    fill = parse_fill(box.own_look, theme, media_resolver=media_resolver)
    return fill if fill is not None and fill.kind == "blip" and fill.image_bytes else None


def _styled_shape(
    box: DiagramBox,
    look: DiagramLook,
    theme: Mapping[str, str],
    fonts: ThemeFonts | None,
    media_resolver: MediaResolver | None = None,
) -> ShapeItem:
    """The shape of ``box`` with the colours and the quick style of its diagram."""
    entry = next(
        (
            el
            for el in (look.styles if look.styles is not None else ())
            if local_name(el.tag) == "styleLbl" and el.get("name") == box.style
        ),
        None,
    )
    stated = child(entry, "style")
    if stated is None:  # as in the "Simple Fill" style
        stated = ET.Element("style")
        for name, idx in (("lnRef", "2"), ("fillRef", "1"), ("effectRef", "0"), ("fontRef", "")):
            ET.SubElement(stated, name, {"idx": idx or "minor"})
        if box.style not in ("alignAccFollowNode1", "revTx"):  # those have dark text
            ET.SubElement(stated[-1], f"{{{_NS_A}}}schemeClr", {"val": "lt1"})
    style = copy.deepcopy(stated)
    for ref in style:
        part = _REF_COLORS.get(local_name(ref.tag), "")
        found = diagram_color(look.colors, box.style, part, box.index, box.count, theme)
        if found is None and part == "fill":
            found = theme.get("accent1", "#4F81BD"), 1.0
        if found is None:
            continue
        for old in list(ref):
            ref.remove(old)
        color = ET.SubElement(ref, f"{{{_NS_A}}}srgbClr", {"val": found[0].lstrip("#")})
        if found[1] < 1.0:
            ET.SubElement(color, f"{{{_NS_A}}}alpha", {"val": str(round(found[1] * 100000))})
    # The 3-D look of a quick style stands beside its references.
    sp_pr = ET.Element("spPr")
    for el in box.own_look if box.own_look is not None else ():
        if local_name(el.tag) != "blipFill":  # see _own_picture
            sp_pr.append(copy.deepcopy(el))  # it stands before the quick style
    for name in ("scene3d", "sp3d"):
        if (el := child(entry, name)) is not None:
            sp_pr.append(copy.deepcopy(el))

    text_color = font_ref_color(style, theme) or theme.get("dk1", "#000000")
    story = _text_story(
        box.lines,
        box.font_size,
        box.bullets,
        fonts,
        box.first_bullet,
        text_color.lstrip("#"),
        1.0 if box.first_bullet == 0 else 0.78,
        box.bold,
    )
    margin = box.font_size * box.margin
    shape = ShapeItem(
        width=box.w,
        height=box.h,
        rotation=box.rotation,
        geometry=box.geometry,
        fill=DmlFill(kind="none"),
        line=DmlLine(),
        story=story if box.lines else None,
        insets=(margin, margin, margin, margin),
        v_anchor=box.anchor,
        text_color=text_color,
    )
    if box.is_bare:
        return shape
    shape.fill = _own_picture(box, theme, media_resolver) or resolve_shape_fill(
        sp_pr, style, theme, theme_fmt=look.theme_fmt
    )
    shape.line = resolve_shape_line(sp_pr, style, theme, theme_fmt=look.theme_fmt)
    effects = parse_effect_lst(sp_pr, theme, style=style, theme_fmt=look.theme_fmt)
    if effects is not None and effects.outer_shadow is not None:
        shape.raw_data["shadow"] = {**effects.outer_shadow, **(cast_shadow(sp_pr) or {})}
    solid = parse_solid(sp_pr, theme)
    if solid is not None:
        shape.raw_data["scene3d"] = solid
    return shape


def smartart_from_data(
    data: ET.Element,
    layout_id: str,
    width: float,
    height: float,
    theme: Mapping[str, str],
    fonts: ThemeFonts | None = None,
    look: DiagramLook | None = None,
    media_resolver: MediaResolver | None = None,
) -> ShapeItem | None:
    """Lay out a SmartArt data model without a stored drawing (``None`` if it has no nodes).

    ``media_resolver`` reads a picture by its relationship of the data part (#1385).
    """
    boxes = layout_data_model(data, layout_id, width, height)
    if not boxes:
        return None
    accent = theme.get("accent1", "#4F81BD")
    fill = DmlFill(kind="solid", color=accent, alpha=1.0)
    line = DmlLine(visible=True, color="#FFFFFF", width=1.5)
    group = ShapeItem(width=width, height=height, fill=DmlFill(kind="none"), line=DmlLine())
    for box in boxes:
        if box.style:
            shape = _styled_shape(box, look or DiagramLook(), theme, fonts, media_resolver)
        elif box.is_arrow:
            shape = ShapeItem(
                width=box.w,
                height=box.h,
                geometry=box.geometry,
                fill=DmlFill(kind="solid", color=accent, alpha=0.45),
                line=DmlLine(),
            )
        else:
            shape = ShapeItem(
                width=box.w,
                height=box.h,
                geometry=box.geometry,
                fill=_own_picture(box, theme, media_resolver) or fill,
                line=line,
                story=_text_story(box.lines, box.font_size, box.bullets, fonts),
                insets=(4.0, 3.0, 4.0, 3.0),
                v_anchor="ctr",
                text_color="#FFFFFF",
                raw_data={OWN_TEXT_FRAME_KEY: True},
            )
        group.children.append(ShapeChild(item=shape, x=box.x, y=box.y))
    return group
