# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Undoable floating object commands for Quire canvas (wrap, picture, drawing, format)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtWidgets import QDialog, QWidget

from atboffice.core.editor_window import editor_window
from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable
from atboffice.drawing.dml import DmlFill
from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.writer.commands.object_format import _show_bytes
from atboffice.modules.writer.io.drawing_patch import (
    EFFECTS,
    FILL,
    LINE_COLOR,
    LINE_WIDTH,
    mark_raw_edit,
)
from atboffice.modules.writer.layout.horizontal_rule import rule_of
from atboffice.modules.writer.models.document import reindex
from atboffice.modules.writer.models.drawing import (
    ChartItem,
    Crop,
    FloatProperties,
    PositionH,
    PositionV,
    WrapDist,
    WrapMode,
    WrapSide,
    crop_object,
)
from atboffice.modules.writer.models.groups import leave_simple_pos
from atboffice.modules.writer.models.picture_style import PICTURE_SOURCE_KEY

OBJECT_HINT = "请先在文档中选择图片或图形对象"

_DEFAULT_SHADOW: dict[str, Any] = {
    "blur": 2.0,
    "dist": 4.0,
    "alpha": 0.35,
    "color": "#000000",
    "angle": 45.0,
}


def _show_hint(
    canvas: Any,
    text: str,
    status_cb: Callable[[str], None] | None = None,
) -> None:
    if status_cb is not None:
        status_cb(text)
        return
    win = editor_window(canvas) if hasattr(canvas, "window") else None
    sb = win.statusBar() if win is not None and hasattr(win, "statusBar") else None
    if sb is not None:
        sb.showMessage(text, 3000)


def selected_float_or_hint(
    canvas: Any,
    status_cb: Callable[[str], None] | None = None,
) -> Any | None:
    """Return ``canvas.selected_float()``, or emit a localized hint and return ``None``."""
    item = canvas.selected_float() if hasattr(canvas, "selected_float") else None
    if item is None:
        _show_hint(canvas, safe_tr(OBJECT_HINT), status_cb=status_cb)
        return None
    return item


def _clear_stale_raw_xml(item: Any) -> None:
    """Drop cached verbatim DrawingML XML on edited shapes/pictures so saves reflect edits."""
    if isinstance(item, ChartItem) or getattr(item, "children", None):
        return
    if "OLEObject" in (getattr(item, "raw_xml", None) or ""):
        return  # an embedded file is only in that XML
    if hasattr(item, "raw_xml"):
        item.raw_xml = None


def _set_wordart_image(canvas: Any, item: Any, raw: dict[str, Any], png: bytes) -> None:
    """Store re-rendered WordArt where the painter and DOCX writer read picture bytes."""
    raw["bytes"] = png
    raw["ext"] = "png"
    raw.pop("image_bytes", None)
    raw.pop("pixmap", None)
    raw.pop("image", None)
    cache = getattr(canvas, "_pixmap_cache", None)
    if isinstance(cache, dict):
        cache.pop(getattr(item, "image_part", "") or str(id(item)), None)


def _ensure_line(item: Any) -> DmlLine:
    line = getattr(item, "line", None)
    if line is None:
        line = DmlLine(visible=True, color="#000000", width=0.75, dash="solid")
        item.line = line
    return line


def _set_shadow(item: Any, enabled: bool) -> None:
    item.shadow = bool(enabled)
    raw = getattr(item, "raw_data", None)
    if not isinstance(raw, dict):
        raw = {}
        item.raw_data = raw
    if enabled:
        raw["shadow"] = dict(_DEFAULT_SHADOW)
    else:
        raw.pop("shadow", None)
    if getattr(item, "children", None):
        mark_raw_edit(item, EFFECTS)  # a group keeps its XML, which is patched (#1298)


def _drawn_width(canvas: Any, item: Any) -> float | None:
    """The width ``item`` has on the page, in points."""
    found = canvas._object_box(item) if hasattr(canvas, "_object_box") else None
    return float(found[1].w) if found is not None else None


def _apply_wrap_to_item(item: Any, mode: str | WrapMode, canvas: Any = None) -> None:
    target_mode = mode if isinstance(mode, WrapMode) else WrapMode(str(mode))
    if target_mode == WrapMode.INLINE:
        item.float_pr = None  # the saved XML is patched to inline (drawing_patch)
        return

    fp = getattr(item, "float_pr", None)
    if fp is None:
        if rule_of(item) is not None:  # it no longer has a line to fill (#1300)
            item.width = _drawn_width(canvas, item) or 72.0
        fp = FloatProperties(
            wrap=target_mode,
            pos_h=PositionH(rel="margin", offset=72.0),
            pos_v=PositionV(rel="paragraph", offset=12.0),
        )
        item.float_pr = fp
    fp.wrap = target_mode
    fp.behind = target_mode == WrapMode.BEHIND
    if target_mode in (WrapMode.TIGHT, WrapMode.THROUGH):
        # Text follows what is visible of the object, not its rectangle (#567).
        from atboffice.modules.writer.views.wrap_outline import auto_wrap_polygon

        if (
            target_mode == WrapMode.THROUGH
            and fp.wrap_polygon
            and not fp.wrap_polygon_edited
            and fp.wrap_polygon == auto_wrap_polygon(canvas, item)
        ):
            fp.wrap_polygon = None  # made for tight wrapping, without the open areas (#937)
        if not fp.wrap_polygon:
            fp.wrap_polygon = auto_wrap_polygon(canvas, item, target_mode)
            fp.wrap_polygon_edited = False


def clear_effect_extent(item: Any) -> None:
    """Forget a stored effect extent once the object turns: it was for the old angle."""
    fp = getattr(item, "float_pr", None)
    if fp is not None:
        fp.effect_extent = WrapDist(0.0, 0.0, 0.0, 0.0)


def _is_in_cell(doc: Any, item: Any) -> bool:
    """Whether ``item`` is anchored in a paragraph of a table cell."""
    if doc._idx_dirty or not doc._idx:
        reindex(doc)
    entries = list(doc._idx.values())
    return any(e["parents"] and any(run is item for run in e["p"].runs) for e in entries)


def _keep_visual_position(canvas: Any, item: Any, page_idx: int, old_box: Any) -> None:
    """Place a just-floated object where it was drawn inline (#567).

    The object stays anchored to its paragraph; its offsets are measured from the
    new layout, so it moves with the text afterwards like any floating object. In a table
    cell they count from the cell, so that its text wraps around the object (#946).
    """
    from atboffice.modules.writer.views import float_edit

    fp = item.float_pr
    fp.use_simple_pos = False
    if _is_in_cell(canvas.doc, item):
        fp.pos_h = PositionH(rel="column", offset=0.0)
    else:
        fp.pos_h = PositionH(rel="margin", offset=old_box.x - canvas.doc.sect.ml)
    fp.pos_v = PositionV(rel="paragraph", offset=0.0)
    canvas.refresh_layout()
    pages = canvas.pagination.pages if getattr(canvas, "pagination", None) else []
    new_box = float_edit.box_for_item(pages[page_idx], item) if 0 <= page_idx < len(pages) else None
    if new_box is None:
        # The anchor paragraph moved to another page: pin the object to its old page spot.
        fp.pos_h = PositionH(rel="page", offset=old_box.x)
        fp.pos_v = PositionV(rel="page", offset=old_box.y)
        return
    fp.pos_h.offset += old_box.x - new_box.x
    fp.pos_v.offset += old_box.y - new_box.y


def set_wrap_mode(
    canvas: Any,
    mode: str | WrapMode,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Set text wrapping mode on the selected floating object undoably."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False

    target_mode = mode if isinstance(mode, WrapMode) else WrapMode(str(mode))
    old_box = None
    if (
        target_mode != WrapMode.INLINE
        and getattr(item, "float_pr", None) is None
        and hasattr(canvas, "_selected_float_box")
    ):
        old_box = canvas._selected_float_box()

    def mutate() -> bool:
        _apply_wrap_to_item(item, target_mode, canvas)
        if old_box is not None:
            _keep_visual_position(canvas, item, old_box[0], old_box[1])
        return True

    ok = bool(canvas.run_undoable(mutate, label=safe_tr("文字环绕")))
    if ok and target_mode == WrapMode.INLINE and hasattr(canvas, "select_float"):
        canvas.select_float(None, None)
    return ok


def wrap_inline(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Convert the selected floating object to inline layout."""
    return set_wrap_mode(canvas, WrapMode.INLINE, status_cb=status_cb)


def wrap_square(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Set square text wrapping on the selected floating object."""
    return set_wrap_mode(canvas, WrapMode.SQUARE, status_cb=status_cb)


def wrap_tight(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Set tight text wrapping on the selected floating object."""
    return set_wrap_mode(canvas, WrapMode.TIGHT, status_cb=status_cb)


def wrap_through(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Through wrapping: text follows the wrap polygon, also into open areas."""
    return set_wrap_mode(canvas, WrapMode.THROUGH, status_cb=status_cb)


def wrap_top_bottom(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Top and bottom wrapping: no text beside the object."""
    return set_wrap_mode(canvas, WrapMode.TOP_BOTTOM, status_cb=status_cb)


def wrap_behind(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Send the selected floating object behind text."""
    return set_wrap_mode(canvas, WrapMode.BEHIND, status_cb=status_cb)


def wrap_front(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Bring the selected floating object in front of text."""
    return set_wrap_mode(canvas, WrapMode.IN_FRONT, status_cb=status_cb)


def pic_rotate(
    canvas: Any,
    delta: float = 90.0,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Rotate the selected floating object by +90 degrees mod 360 undoably."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False

    def mutate() -> bool:
        cur_rot = float(getattr(item, "rotation", 0.0) or 0.0)
        item.rotation = round((cur_rot + float(delta)) % 360.0, 1)
        clear_effect_extent(item)
        return True

    return bool(canvas.run_undoable(mutate, label=safe_tr("旋转对象")))


def pic_crop(
    canvas: Any,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Toggle crop mode: dragging a sizing handle of the selected picture then crops it.

    Changes no document content by itself, so it returns False; each crop drag is
    its own undo step (see ``float_edit.apply_drag``).
    """
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None or not hasattr(item, "crop") or getattr(item, "t", "") == "shape":
        canvas.crop_mode = False
        return False
    canvas.wrap_points_mode = False
    canvas.crop_mode = not getattr(canvas, "crop_mode", False)
    if canvas.crop_mode:
        _show_hint(canvas, safe_tr("拖动尺寸控点裁剪图片"), status_cb=status_cb)
    canvas.viewport().update()
    return False


def wa_set_shape(
    canvas: Any,
    warp_key: str,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Apply a WordArt warp shape preset to the selected WordArt object undoably."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False

    from atboffice.modules.common.wordart_gallery import render_wordart_png, wordart_box

    warp_map = {
        "plain": "plain",
        "wave": "wave",
        "arch_up": "arch_up",
        "arch_down": "arch_down",
        "circle": "circle",
    }
    target_warp = warp_map.get(warp_key, "plain")

    def mutate() -> bool:
        raw = getattr(item, "raw_data", None)
        if not isinstance(raw, dict):
            raw = {}
            item.raw_data = raw
        spec = raw.get("wordart_spec")
        if isinstance(spec, dict) and isinstance(spec.get("style"), dict):
            style_dict = dict(spec["style"])
            style_dict["warp"] = target_warp
            spec["style"] = style_dict
            png = render_wordart_png(spec)
            w_pt, h_pt = wordart_box(spec)
            _set_wordart_image(canvas, item, raw, png)
            item.width = w_pt
            item.height = h_pt
        raw["wordart_warp"] = target_warp
        _clear_stale_raw_xml(item)
        return True

    return bool(canvas.run_undoable(mutate, label=safe_tr("艺术字形状")))


def wa_format(
    canvas: Any,
    parent: QWidget | None = None,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Format the selected WordArt (edit WordArt text/font when spec exists, else Format Object)."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False
    raw = getattr(item, "raw_data", None)
    spec = raw.get("wordart_spec") if isinstance(raw, dict) else None
    if isinstance(spec, dict) and isinstance(spec.get("style"), dict):
        from atboffice.modules.common.wordart_gallery import (
            WordArtTextDialog,
            render_wordart_png,
            wordart_box,
        )

        style_dict = dict(spec["style"])
        dlg = WordArtTextDialog(
            initial_text=str(spec.get("text") or "WordArt"),
            initial_font=str(style_dict.get("font_family") or "Arial"),
            initial_size=int(spec.get("size") or 36),
            initial_bold=bool(style_dict.get("bold", False)),
            initial_italic=bool(style_dict.get("italic", False)),
            parent=parent,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        res = dlg.get_result()

        def mutate() -> bool:
            style_dict["font_family"] = res.get("font") or style_dict.get("font_family", "Arial")
            style_dict["bold"] = bool(res.get("bold", False))
            style_dict["italic"] = bool(res.get("italic", False))
            spec["text"] = str(res.get("text") or "WordArt")
            spec["size"] = int(res.get("size") or 36)
            spec["style"] = style_dict
            png = render_wordart_png(spec)
            w_pt, h_pt = wordart_box(spec)
            _set_wordart_image(canvas, item, raw, png)
            item.width = w_pt
            item.height = h_pt
            _clear_stale_raw_xml(item)
            return True

        return bool(canvas.run_undoable(mutate, label=safe_tr("设置艺术字格式")))
    return format_object(canvas, parent=parent, status_cb=status_cb)


def pic_reset(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Reset rotation, brightness, contrast, color mode, crop and natural size."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False

    def mutate() -> bool:
        item.rotation = 0.0
        if hasattr(item, "brightness"):
            item.brightness = 0.0
        if hasattr(item, "contrast"):
            item.contrast = 0.0
        if hasattr(item, "grayscale"):
            item.grayscale = False
        if hasattr(item, "washout"):
            item.washout = False
        if hasattr(item, "bw"):
            item.bw = False
        item.color_mode = "auto"
        raw = getattr(item, "raw_data", None)
        if isinstance(raw, dict):
            raw["color_mode"] = "auto"
            source = raw.get(PICTURE_SOURCE_KEY)
            if source is not None:  # artistic effects and Remove Background (#897)
                _show_bytes(item, source["bytes"], source["ext"])
        if hasattr(item, "crop") and item.crop is not None:
            item.crop = Crop()
        nat_w = float(getattr(item, "natural_width", 0.0) or 0.0)
        nat_h = float(getattr(item, "natural_height", 0.0) or 0.0)
        if nat_w > 0.0 and nat_h > 0.0:
            item.width = nat_w
            item.height = nat_h
        _clear_stale_raw_xml(item)
        return True

    return bool(canvas.run_undoable(mutate, label=safe_tr("重设图片")))


def pic_adjust_brightness(
    canvas: Any,
    delta: float,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Adjust brightness of the selected floating object in [-1.0, 1.0]."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False

    label = safe_tr("增加亮度") if delta >= 0 else safe_tr("降低亮度")

    def mutate() -> bool:
        cur = float(getattr(item, "brightness", 0.0) or 0.0)
        item.brightness = round(max(-1.0, min(1.0, cur + float(delta))), 2)
        _clear_stale_raw_xml(item)
        return True

    return bool(canvas.run_undoable(mutate, label=label))


def pic_adjust_contrast(
    canvas: Any,
    delta: float,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Adjust contrast of the selected floating object in [-1.0, 1.0]."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False

    label = safe_tr("增加对比度") if delta >= 0 else safe_tr("降低对比度")

    def mutate() -> bool:
        cur = float(getattr(item, "contrast", 0.0) or 0.0)
        item.contrast = round(max(-1.0, min(1.0, cur + float(delta))), 2)
        _clear_stale_raw_xml(item)
        return True

    return bool(canvas.run_undoable(mutate, label=label))


def pic_set_color_mode(
    canvas: Any,
    mode: str,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Set picture color mode ('auto', 'gray', 'bw', 'washout') undoably."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False

    normalized = "washout" if mode in ("wash", "washout") else mode

    def mutate() -> bool:
        item.grayscale = normalized == "gray"
        item.washout = normalized == "washout"
        item.bw = normalized == "bw"
        item.color_mode = normalized
        raw = getattr(item, "raw_data", None)
        if not isinstance(raw, dict):
            raw = {}
            item.raw_data = raw
        raw["color_mode"] = normalized
        _clear_stale_raw_xml(item)
        return True

    return bool(canvas.run_undoable(mutate, label=safe_tr("图片颜色")))


def _position_changed(fp: FloatProperties, settings: dict[str, Any]) -> bool:
    """Whether the dialog moved an object placed by wp:simplePos."""
    shown = zip(("pos_h", "pos_v"), fp.simple_pos, strict=True)
    for key, at in shown:
        value = settings.get(key)
        if value is None:
            continue
        offset, rel, align = (tuple(value) + (None,))[:3]
        if align or rel != "page" or abs(float(offset) - at) > 0.06:
            return True
    return False


def apply_format_object_settings(target: Any, settings: dict[str, Any]) -> bool:
    """Apply FormatObjectDialog settings dictionary onto ``target``."""
    if settings["width"] is not None:
        target.width = max(1.0, float(settings["width"]))
    target.height = max(1.0, float(settings["height"]))
    target.rotation = round(float(settings["rotation"]) % 360.0, 1)

    _apply_wrap_to_item(target, settings["wrap_mode"])
    fp = getattr(target, "float_pr", None)
    if fp is not None:
        if settings.get("wrap_side"):
            fp.side = WrapSide(str(settings["wrap_side"]))
        dist = settings.get("dist")
        if dist is not None:
            fp.dist = WrapDist(*(max(0.0, float(v)) for v in dist))
        for key in ("locked", "allow_overlap", "layout_in_cell"):
            if key in settings:
                setattr(fp, key, bool(settings[key]))
        if fp.use_simple_pos and _position_changed(fp, settings):
            leave_simple_pos(fp)
        for key, pos in (("pos_h", fp.pos_h), ("pos_v", fp.pos_v)):
            if fp.use_simple_pos:
                break
            value = settings.get(key)
            if value is None:
                continue
            offset, rel, align = (tuple(value) + (None,))[:3]
            if align:  # an aligned position ignores the offset
                pos.align = str(align)
                pos.rel = str(rel or pos.rel)
                pos.percent = None
                continue
            changed = (
                abs(float(offset) - pos.offset) > 0.05
                or bool(rel and rel != pos.rel)
                or pos.align is not None
            )
            if changed:  # an explicit position replaces alignment / percentage placement
                pos.offset = round(float(offset), 2)
                pos.rel = str(rel or pos.rel)
                pos.align = None
                pos.percent = None

    if "alt_text" in settings and hasattr(target, "alt_text"):
        target.alt_text = str(settings["alt_text"] or "")
    crop = settings.get("crop")
    if crop is not None and getattr(target, "crop", None) is not None:
        crop_object(target, *(float(v) for v in crop))

    # Only what the dialog changed is applied: pressing OK must not force a solid fill
    # or drop markup we cannot write back (glow, 3D, gradients) (#572).
    unpatched = False  # an edit drawing_patch cannot write into the original XML
    for key in ("brightness", "contrast"):
        if key in settings and hasattr(target, key):
            value = max(-1.0, min(1.0, round(float(settings[key]), 4)))
            if abs(value - float(getattr(target, key) or 0.0)) > 1e-4:
                setattr(target, key, value)
                unpatched = True

    line = getattr(target, "line", None)
    was_visible = line is not None and line.visible
    if settings.get("line_visible"):
        color = str(settings.get("line_color") or "#000000")
        width = max(0.25, float(settings.get("line_width", 0.75)))
        aspects: list[str] = []
        if not was_visible or str(line.color).upper() != color.upper():
            aspects.append(LINE_COLOR)
        if not was_visible or abs(float(line.width) - width) > 0.01:
            aspects.append(LINE_WIDTH)
        if aspects:
            line = _ensure_line(target)
            line.visible = True
            line.color = color
            line.width = width
            mark_raw_edit(target, *aspects)
    elif was_visible:
        target.line.visible = False
        target.line.width = 0.0
        mark_raw_edit(target, LINE_COLOR)

    fill = getattr(target, "fill", None)
    fill_on = fill is not None and getattr(fill, "kind", "none") != "none"
    if settings.get("fill_enabled"):
        fill_color = str(settings.get("fill_color") or "#FFFFFF")
        if not fill_on or str(getattr(fill, "color", "")).upper() != fill_color.upper():
            if fill is None:
                target.fill = DmlFill(kind="solid", color=fill_color)
            else:
                fill.kind = "solid"
                fill.color = fill_color
            mark_raw_edit(target, FILL)
    elif fill_on:
        target.fill.kind = "none"
        mark_raw_edit(target, FILL)

    raw = getattr(target, "raw_data", None)
    had_shadow = bool(getattr(target, "shadow", False)) or bool(
        isinstance(raw, dict) and raw.get("shadow")
    )
    if bool(settings.get("shadow", False)) != had_shadow:
        _set_shadow(target, bool(settings.get("shadow", False)))
        unpatched = True
    if unpatched:
        _clear_stale_raw_xml(target)
    return True


def anchor_tops(canvas: Any, item: Any) -> tuple[float, float] | None:
    """Height on the page of a floating ``item`` and of the paragraph it is anchored to.

    None if either is not laid out, or they are on different pages.
    """
    found = canvas._object_box(item) if getattr(item, "float_pr", None) is not None else None
    owner = canvas._owner_paragraph(item)
    if found is None or owner is None:
        return None
    from atboffice.modules.writer.models.position import DocPos

    page, pt, _height = canvas.controller.pos_to_canvas(DocPos(owner[0].id, 0))
    return (found[1].y, pt.y()) if page == found[0] else None


def set_move_with_text(
    canvas: Any, on: bool, status_cb: Callable[[str], None] | None = None
) -> bool:
    """Let the selected object move with its paragraph, or fix it on the page (#939).

    It stays where it is; only what its height is counted from changes.
    """
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    fp = getattr(item, "float_pr", None)
    if item is None or fp is None or moves_with_text(item) == on:
        return False
    tops = anchor_tops(canvas, item)
    if tops is None:
        return False
    top, para_top = tops

    def mutate() -> bool:
        leave_simple_pos(fp)
        fp.pos_v = PositionV(
            rel="paragraph" if on else "page", offset=round(top - para_top if on else top, 2)
        )
        return True

    return bool(canvas.run_undoable(mutate, label=safe_tr("布局选项")))


def moves_with_text(item: Any) -> bool:
    """Whether a floating ``item`` is placed from its paragraph or line."""
    fp = item.float_pr
    return not fp.use_simple_pos and fp.pos_v.rel in ("paragraph", "line")


def format_object(
    canvas: Any,
    parent: QWidget | None = None,
    status_cb: Callable[[str], None] | None = None,
) -> bool:
    """Open FormatObjectDialog for the selected floating object and commit undoably."""
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False

    try:
        from atboffice.modules.writer.dialogs.format_object_dialog import FormatObjectDialog
    except ImportError as exc:
        log_unavailable(exc)
        return False

    # A horizontal line as wide as the text shows the width it has there (#1300).
    width = _drawn_width(canvas, item) if rule_of(item) is not None else None
    tops = anchor_tops(canvas, item)
    dlg = FormatObjectDialog(item, parent=parent, tops=tops, width=width)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False

    settings = dlg.get_settings()
    inline = settings.get("wrap_mode") == WrapMode.INLINE.value
    if width is not None and inline and abs(settings["width"] - width) < 0.1:
        settings["width"] = None  # left alone, it goes on following the text
    ok = bool(
        canvas.run_undoable(
            lambda: apply_format_object_settings(item, settings),
            label=safe_tr("设置对象格式"),
        )
    )
    if (
        ok
        and settings.get("wrap_mode") == WrapMode.INLINE.value
        and hasattr(canvas, "select_float")
    ):
        canvas.select_float(None, None)
    return ok
