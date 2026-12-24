# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The AutoShapes gallery (Insert > Shapes), the same in Quire, Ledger and Lectern."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from atboffice.core.i18n import safe_tr
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES

ARROW_HEAD = {"type": "triangle", "w": "med", "len": "med"}


@dataclass(frozen=True)
class GalleryShape:
    """A shape to draw: its command, Chinese name and DrawingML preset geometry.

    ``arrows`` is how many ends of a line have an arrow head: 0, 1 (the end) or 2.
    """

    aid: str
    label: str
    geom: str
    arrows: int = 0

    @property
    def is_line(self) -> bool:
        return self.geom in OPEN_GEOMETRIES


#: Category name -> its shapes. The first shape's id also names the category's submenu.
SHAPE_GALLERY: tuple[tuple[str, tuple[GalleryShape, ...]], ...] = (
    (
        "线条",
        (
            GalleryShape("ashape_lines", "直线", "line"),
            GalleryShape("ashape_line_arrow", "箭头", "line", 1),
            GalleryShape("ashape_line_double_arrow", "双箭头", "line", 2),
        ),
    ),
    (
        "连接符",
        (
            GalleryShape("ashape_conn_straight", "直接连接符", "straightConnector1"),
            GalleryShape("ashape_connectors", "肘形连接符", "bentConnector2"),
            GalleryShape("ashape_conn_elbow", "双肘形连接符", "bentConnector3"),
            GalleryShape("ashape_conn_curved", "曲线连接符", "curvedConnector3"),
        ),
    ),
    (
        "基本形状",
        (
            GalleryShape("ashape_basic", "矩形", "rect"),
            GalleryShape("ashape_basic_roundrect", "圆角矩形", "roundRect"),
            GalleryShape("ashape_basic_oval", "椭圆", "ellipse"),
            GalleryShape("ashape_basic_triangle", "等腰三角形", "triangle"),
            GalleryShape("ashape_basic_diamond", "菱形", "diamond"),
            GalleryShape("ashape_basic_parallelogram", "平行四边形", "parallelogram"),
            GalleryShape("ashape_basic_trapezoid", "梯形", "trapezoid"),
            GalleryShape("ashape_basic_pentagon", "五边形", "pentagon"),
            GalleryShape("ashape_basic_hexagon", "六边形", "hexagon"),
            GalleryShape("ashape_basic_octagon", "八边形", "octagon"),
            GalleryShape("ashape_basic_plus", "十字形", "plus"),
            GalleryShape("ashape_basic_heart", "心形", "heart"),
            GalleryShape("ashape_basic_cloud", "云形", "cloud"),
        ),
    ),
    (
        "箭头总汇",
        (
            GalleryShape("ashape_arrows", "右箭头", "rightArrow"),
            GalleryShape("ashape_arrow_left", "左箭头", "leftArrow"),
            GalleryShape("ashape_arrow_up", "上箭头", "upArrow"),
            GalleryShape("ashape_arrow_down", "下箭头", "downArrow"),
            GalleryShape("ashape_arrow_leftright", "左右箭头", "leftRightArrow"),
        ),
    ),
    (
        "流程图",
        (
            GalleryShape("ashape_flowchart", "流程图: 过程", "flowChartProcess"),
            GalleryShape("ashape_fc_decision", "流程图: 决策", "flowChartDecision"),
            GalleryShape("ashape_fc_terminator", "流程图: 终止", "flowChartTerminator"),
            GalleryShape("ashape_fc_data", "流程图: 数据", "flowChartData"),
        ),
    ),
    (
        "星与旗帜",
        (
            GalleryShape("ashape_stars", "五角星", "star5"),
            GalleryShape("ashape_star_4", "四角星", "star4"),
            GalleryShape("ashape_star_8", "八角星", "star8"),
        ),
    ),
    (
        "标注",
        (
            GalleryShape("ashape_callouts", "矩形标注", "wedgeRectCallout"),
            GalleryShape("ashape_callout_round", "圆角矩形标注", "wedgeRoundRectCallout"),
            GalleryShape("ashape_callout_cloud", "云形标注", "cloudCallout"),
        ),
    ),
)

GALLERY_SHAPES: tuple[GalleryShape, ...] = tuple(s for _name, group in SHAPE_GALLERY for s in group)

_NAMES = {s.geom: s.label for s in reversed(GALLERY_SHAPES)} | {"textbox": "文本框"}


def new_shape_name(geom: str, taken: Iterable[str]) -> str:
    """The name of a new ``geom`` shape or ``textbox``, such as "Rectangle 3".

    ``taken`` are the names of the objects beside it; the new name is none of them, so
    each row of the Selection pane can be told apart.
    """
    names = set(taken)
    label = safe_tr(_NAMES.get(geom, "图形"))
    number = next(n for n in range(1, len(names) + 2) if f"{label} {n}" not in names)
    return f"{label} {number}"


def toolbar_items() -> list[tuple[str, str, str, list[tuple[str, str, bool, bool]]]]:
    """The gallery as the nested menu items the toolbar builders take."""
    return [
        ("submenu", group[0].aid, name, [(s.aid, s.label, True, False) for s in group])
        for name, group in SHAPE_GALLERY
    ]
