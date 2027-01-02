# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""IntelliArt (SmartArt) Layout Engine and Shape Generator."""

from __future__ import annotations

import copy
from typing import Any

from atboffice.modules.presentation.models.shape import Fill, Line, Shape
from atboffice.modules.presentation.models.text import BulletInfo, Paragraph, Run, TextBody
from atboffice.modules.presentation.smartart.item import (
    SmartArtItem,
    add_above,
    add_after,
    add_before,
    add_below,
    blank,
    demote,
    items_from_outline,
    locate,
    move_down,
    move_up,
    new_id,
    outline,
    promote,
    remove_item,
)
from atboffice.modules.presentation.smartart.layouts import (
    CATEGORIES,
    LAYOUTS,
    get_layout,
)
from atboffice.modules.presentation.smartart.palettes import (
    DEFAULT_COLORS,
    DEFAULT_STYLE,
    PALETTES,
    STYLES,
    color_spec,
    mix_hex,
    paint_shape,
    style_info,
    style_lang,
    style_refs,
)
from atboffice.modules.presentation.smartart.pictures import picture_fill
from atboffice.modules.presentation.smartart.text_fitting import (
    DEFAULT_MARGINS,
    LINE_HEIGHT,
    fit_text,
    fits,
    measure_with,
    wrap_text,
)


class SmartArtEngine:
    """SmartArt Layout and Tree Mutation Engine."""

    def new_id(self) -> str:
        """Generate unique item ID."""
        return new_id()

    def blank(self, layout_id: str, n: int | None = None) -> list[SmartArtItem]:
        """Generate blank items for given layout."""
        return blank(layout_id, n)

    def outline(self, items: list[SmartArtItem]) -> list[dict[str, Any]]:
        """Flatten tree to outline list."""
        return outline(items)

    def locate(self, items: list[SmartArtItem], item_id: str) -> dict[str, Any] | None:
        """Locate item in tree."""
        return locate(items, item_id)

    def add_after(self, items: list[SmartArtItem], target_id: str, text: str = "") -> str:
        """Add item after target_id."""
        return add_after(items, target_id, text)

    def add_before(self, items: list[SmartArtItem], target_id: str, text: str = "") -> str:
        """Add item before target_id."""
        return add_before(items, target_id, text)

    def add_above(self, items: list[SmartArtItem], target_id: str, text: str = "") -> str:
        """Add item above target_id."""
        return add_above(items, target_id, text)

    def add_below(self, items: list[SmartArtItem], target_id: str, text: str = "") -> str:
        """Add child item below target_id."""
        return add_below(items, target_id, text)

    def promote(self, items: list[SmartArtItem], target_id: str) -> bool:
        """Promote target item up one hierarchy level."""
        return promote(items, target_id)

    def demote(self, items: list[SmartArtItem], target_id: str) -> bool:
        """Demote target item down into previous sibling's children."""
        return demote(items, target_id)

    def move_up(self, items: list[SmartArtItem], target_id: str) -> bool:
        """Move target item up within its sibling list."""
        return move_up(items, target_id)

    def move_down(self, items: list[SmartArtItem], target_id: str) -> bool:
        """Move target item down within its sibling list."""
        return move_down(items, target_id)

    def remove_item(self, items: list[SmartArtItem], target_id: str) -> bool:
        """Remove target item from tree."""
        return remove_item(items, target_id)

    def items_from_outline(self, lines: list[str]) -> list[SmartArtItem]:
        """Convert outline lines with indentation to SmartArtItem tree."""
        return items_from_outline(lines)

    def layout(
        self,
        layout_id: str,
        items: list[SmartArtItem] | list[dict[str, Any]],
        box: dict[str, float],
        opts: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compute layout shapes for given items within bounding box."""
        opts = opts or {}
        parsed_items: list[SmartArtItem] = [
            SmartArtItem.from_dict(it) if isinstance(it, dict) else it for it in items
        ]
        lay = get_layout(layout_id) or LAYOUTS[0]
        shapes = lay["make"](parsed_items, box)
        fit_text(shapes, opts)
        return {"layout": lay["id"], "shapes": shapes}


def mirror_shapes(shapes: list[dict[str, Any]], box: dict[str, float]) -> None:
    """Mirror a laid-out diagram left to right, for a right-to-left (``dir="rev"``) one.

    Each shape moves to the mirrored spot and is flipped, so arrows point the other
    way; text stays readable because a flip does not mirror a shape's text.
    """
    left, width = float(box["x"]), float(box["w"])
    for s in shapes:
        s["x"] = 2.0 * left + width - float(s["x"]) - float(s["w"])
        text_box = (s.get("text") or {}).get("box")
        if text_box:
            text_box["x"] = 2.0 * left + width - float(text_box["x"]) - float(text_box["w"])
        if s.get("path"):  # its points are places on the slide, like the box
            s["path"] = [[2.0 * left + width - px, py] for px, py in s["path"]]
            s["x"] = min(px for px, _py in s["path"])
        elif s.get("poly"):  # so are the corners of a polygon
            s["poly"] = [[2.0 * left + width - px, py] for px, py in s["poly"]]
        else:
            s["flipH"] = not s.get("flipH", False)
        if s.get("rot"):
            s["rot"] = -float(s["rot"])


def _path_commands(points: list[Any], left: float, top: float) -> list[list[Any]]:
    """The corners of a connector line, in slide coordinates, as a path inside its own box."""
    return [["L" if i else "M", x - left, y - top] for i, (x, y) in enumerate(points)]


def relayout(group_shape: Shape, design: Any = None) -> None:
    """Recompute all child shapes of a SmartArt diagram group based on sa metadata."""
    if not group_shape.sa:
        return
    sa = group_shape.sa
    layout_id = sa.get("layout", "process")
    raw_items = sa.get("items", [])
    items = [SmartArtItem.from_dict(it) if isinstance(it, dict) else it for it in raw_items]

    box = {"x": group_shape.x, "y": group_shape.y, "w": group_shape.w, "h": group_shape.h}
    eng = SmartArtEngine()
    # Limits read from the file's own layout definition; they are for that layout only.
    limits = sa.get("fontLimits") or {}
    opts = {k: v for k, v in limits.items() if k != "layout"}
    res = eng.layout(layout_id, items, box, opts if limits.get("layout") == layout_id else None)
    shapes = res["shapes"]
    if sa.get("rtl"):
        mirror_shapes(shapes, box)

    seen: dict[str, int] = {}
    id_map: dict[str, str] = {}
    for k in group_shape.kids:
        if k.sa and "item" in k.sa and "role" in k.sa:
            tag = f"{k.sa['item']}:{k.sa['role']}"
            seen[tag] = seen.get(tag, 0) + 1
            id_map[f"{tag}:{seen[tag]}"] = k.id

    new_kids: list[Shape] = []
    curr_seen: dict[str, int] = {}
    node_shape_ids: dict[str, str] = {}
    for s in shapes:
        if s.get("role", "node") == "node":
            it_id = s.get("itemId", "")
            tag = f"{it_id}:node"
            cnt = curr_seen.get(tag, 0) + 1
            curr_seen[tag] = cnt
            node_shape_ids[it_id] = id_map.get(f"{tag}:{cnt}") or f"s_{new_id()}"
    curr_seen.clear()

    for s in shapes:
        item_id = s.get("itemId", "")
        role = s.get("role", "node")
        tag = f"{item_id}:{role}"
        curr_seen[tag] = curr_seen.get(tag, 0) + 1
        if role == "node" and item_id in node_shape_ids:
            kid_id = node_shape_ids[item_id]
        else:
            kid_id = id_map.get(f"{tag}:{curr_seen[tag]}") or f"s_{new_id()}"

        p = paint_shape(s, sa)
        fill_dict = p.get("fill", {})
        line_dict = p.get("line", {})

        fill_obj = (
            Fill.none()
            if fill_dict.get("t") == "none"
            else Fill.solid(fill_dict.get("c", "#FFFFFF"), alpha=float(fill_dict.get("a", 1.0)))
        )
        line_obj = (
            Line.none()
            if not line_dict or line_dict.get("t") == "none"
            else Line(
                color=line_dict.get("c", "#000000"),
                width=float(line_dict.get("w", 1.0)),
                dash=line_dict.get("dash", "solid"),
            )
        )

        # Colours the file gives this node itself, not by its colour scheme.
        look = (sa.get("looks") or {}).get(s.get("lookId")) or {}
        if look.get("fill"):
            fill_obj.color = look["fill"]
            fill_obj.alpha = look.get("alpha", fill_obj.alpha)
        if look.get("line") and line_obj.type != "none":
            line_obj.color = look["line"]

        picture = (sa.get("pictures") or {}).get(item_id) if role == "picture" else None
        if picture:
            fill_obj = picture_fill(picture)

        geom = s.get("geom", "rect")
        corner = s["adj"][0] if geom == "roundRect" and s.get("adj") else None
        adj = {"adj": float(corner)} if corner is not None else None
        if geom in ("leftRightArrow", "round2SameRect", "leftBrace") and s.get("adj"):
            adj = {f"adj{i}": float(v) for i, v in enumerate(s["adj"], start=1)}
        poly = s.get("poly") if geom == "poly" else None
        custom_path = None
        if geom == "path" and s.get("path"):
            custom_path = {
                "paths": [
                    {
                        "w": s["w"],
                        "h": s["h"],
                        "cmds": _path_commands(s["path"], s["x"], s["y"]),
                        "fill": "none",
                        "stroke": True,
                    }
                ]
            }

        cxn_start = None
        cxn_end = None
        is_line_geom = geom in ("line", "path", "straightConnector1")
        shape_type = "line" if role == "conn" or is_line_geom else "shape"
        if role == "conn":
            p_id = s.get("parentId")
            c_id = s.get("itemId")
            if p_id and p_id in node_shape_ids:
                cxn_start = {"id": node_shape_ids[p_id], "idx": 1 if s.get("across") else 2}
            if c_id and c_id in node_shape_ids:
                site = s.get("childSite", 3 if s.get("across") else 0)
                if site in (1, 3) and "childSite" in s and sa.get("rtl"):
                    site = 4 - site  # the diagram was mirrored after it was laid out
                cxn_end = {"id": node_shape_ids[c_id], "idx": site}

        tb_obj: TextBody | None = None
        if s.get("text"):
            text_info = s["text"]
            lines = text_info.get("lines", [])
            font_sz = float(s.get("fontSize", 12.0))
            text_color = p.get("text") or "#1F2937"
            align_mode = text_info.get("align", "ctr")
            paras: list[Paragraph] = []
            for ln in lines:
                lvl = ln.get("lvl", 0)
                bullet_info = BulletInfo(type="char", char="•") if lvl else BulletInfo(type="none")
                size = float(ln.get("sz") or font_sz * ln.get("scale", 1.0))
                run = Run(
                    text=str(ln.get("t", "")),
                    size=size,
                    color=text_color,
                    font=sa.get("font"),
                    bold=bool(ln.get("b", False)),
                    italic=bool(ln.get("i", False)),
                )
                props = {"algn": align_mode, "bu": bullet_info.to_dict()}
                # A layout can give paragraph formatting, and lengths in font sizes.
                props.update(copy.deepcopy(ln.get("pp") or {}))
                props.update({k: v * size for k, v in (ln.get("em") or {}).items()})
                paras.append(Paragraph(level=min(lvl, 8), runs=[run], props=props))
            margin_x, margin_y = text_info.get("margins", DEFAULT_MARGINS)
            inset_x, inset_y = font_sz * margin_x, font_sz * margin_y
            # The text stays in the part of the shape its size was fitted to.
            # A triangle's own text area is already smaller than its box.
            text_box = text_info.get("box") if s.get("geom") != "triangle" else None
            text_box = text_box or s
            left = max(0.0, text_box["x"] - s["x"])
            top = max(0.0, text_box["y"] - s["y"])
            right = max(0.0, s["x"] + s["w"] - text_box["x"] - text_box["w"])
            bottom = max(0.0, s["y"] + s["h"] - text_box["y"] - text_box["h"])
            tb_obj = TextBody(
                anchor=text_info.get("anchor", "ctr"),
                paragraphs=paras,
                insets=(left + inset_x, top + inset_y, right + inset_x, bottom + inset_y),
            )

        kid_shape = Shape(
            id=kid_id,
            type=shape_type,
            name=f"{layout_id} {role}",
            geom=geom,
            adj=adj,
            x=s["x"],
            y=s["y"],
            flip_h=bool(s.get("flipH", False)),
            w=max(0.01, s["w"]),
            h=max(0.01, s["h"]),
            rot=float(s.get("rot", 0.0)),
            fill=fill_obj,
            line=line_obj,
            text=tb_obj,
            poly=poly,
            custom_path=custom_path,
            cxn_start=cxn_start,
            cxn_end=cxn_end,
            sa={"item": item_id, "role": role},
            picture_slot=role == "picture" and not picture,
        )
        new_kids.append(kid_shape)

    group_shape.kids = new_kids


def to_shapes(group_shape: Shape) -> None:
    """Convert SmartArt diagram group to plain shapes group."""
    group_shape.sa = None
    group_shape.name = f"Group {group_shape.id}"
    for k in group_shape.kids:
        k.sa = None


__all__ = [
    "SmartArtItem",
    "SmartArtEngine",
    "CATEGORIES",
    "LAYOUTS",
    "get_layout",
    "PALETTES",
    "STYLES",
    "DEFAULT_COLORS",
    "DEFAULT_STYLE",
    "mix_hex",
    "paint_shape",
    "color_spec",
    "style_info",
    "style_lang",
    "style_refs",
    "fit_text",
    "fits",
    "wrap_text",
    "measure_with",
    "LINE_HEIGHT",
    "relayout",
    "to_shapes",
    "new_id",
    "blank",
    "outline",
    "locate",
    "add_after",
    "add_before",
    "add_above",
    "add_below",
    "promote",
    "demote",
    "move_up",
    "move_down",
    "remove_item",
    "items_from_outline",
]
