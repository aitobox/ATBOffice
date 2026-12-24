# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The menus of Picture Tools and Drawing Tools > Format, shared by the three editors.

An editor describes the selected object as an :class:`ObjectLook`, so that the menus can
check what it has now, and passes a callback that runs its own command. The choices come
from :mod:`atboffice.drawing.object_styles`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QMenu,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.action_registry import ActionRegistry
from atboffice.core.i18n import safe_tr
from atboffice.drawing.object_styles import (
    ARROWS,
    COLORS,
    CORRECTIONS,
    DASHES,
    EFFECTS,
    LINE_WEIGHTS,
    PICTURE_STYLES,
    SHAPE_STYLES,
    PictureStyle,
    ShapeStyle,
    dash_of,
)
from atboffice.drawing.shape_gallery import SHAPE_GALLERY, GalleryShape
from atboffice.ui.icons import get_office_icon

NONE = "none"


@dataclass(frozen=True)
class ObjectLook:
    """What the selected object looks like now; None for what is unknown or mixed.

    Colours are ``#RRGGBB`` or "none"; brightness and contrast run from -1 to 1.
    """

    fill: str | None = None
    line: str | None = None
    line_width: float | None = None
    line_dash: str | None = None
    effect: str | None = None
    shadow: bool | None = None  # whether it has one, of the menus or not
    arrows: str | None = None
    is_line: bool | None = None  # whether it can have arrowheads; None for a picture
    brightness: float | None = None
    contrast: float | None = None
    artistic: str | None = None


def add_choice(
    menu: QMenu,
    text: str,
    run: Callable[[], Any],
    *,
    checked: bool | None = None,
    enabled: bool = True,
    color: str | None = None,
) -> QAction:
    """Add an entry; ``text`` is already translated, ``color`` a swatch before it."""
    act = menu.addAction(text)
    if color is not None:
        act.setIcon(get_office_icon("fillColor", swatch_color=color))
    if checked is not None:
        act.setCheckable(True)
        act.setChecked(checked)
    act.setEnabled(enabled)
    act.triggered.connect(lambda _c=False: run())
    return act


def add_submenu(menu: QMenu, label: str) -> QMenu:
    """Add a submenu titled with the Chinese ``label``.

    It is built here, not by ``menu.addMenu(title)``: PySide drops its hold on a menu Qt
    made, and code that walks ``menu.actions()`` later would get a deleted object.
    """
    submenu = QMenu(safe_tr(label), menu)
    menu.addMenu(submenu)
    return submenu


def pick_color(parent: QWidget | None, start: str | None, title: str) -> str | None:
    """Ask for a colour; ``#RRGGBB``, or None when cancelled."""
    begin = QColor(start if start and start != NONE else "#FFFFFF")
    chosen = QColorDialog.getColor(begin, parent, safe_tr(title))
    return chosen.name().upper() if chosen.isValid() else None


def add_colors(
    menu: QMenu,
    parent: QWidget,
    apply: Callable[[str], Any],
    *,
    now: str | None = None,
    none: str | None = None,
    more: str = "其他颜色(&M)...",
    title: str = "颜色",
) -> None:
    """Add the colours, an entry for no colour when ``none`` names one, and More Colors."""
    current = now.upper() if now and now != NONE else now
    for label, color in COLORS:
        add_choice(
            menu,
            safe_tr(label),
            lambda c=color: apply(c),
            checked=current == color,
            color=color,
        )
    menu.addSeparator()
    if none is not None:
        add_choice(menu, safe_tr(none), lambda: apply(NONE), checked=now == NONE)

    def ask() -> None:
        color = pick_color(parent, now, title)
        if color is not None:
            apply(color)

    add_choice(menu, safe_tr(more), ask)


def fill_menu(parent: QWidget, look: ObjectLook, apply: Callable[[str], Any]) -> QMenu:
    """Shape Fill."""
    menu = QMenu(parent)
    add_colors(
        menu,
        parent,
        apply,
        now=look.fill,
        none="无填充",
        more="其他填充颜色...",
        title="形状填充",
    )
    return menu


def outline_menu(parent: QWidget, look: ObjectLook, apply: Callable[..., Any]) -> QMenu:
    """Shape Outline and Picture Border: colour, weight, dashes and arrows.

    ``apply`` is called with one of ``line`` (a colour or "none"), ``line_width``
    (points), ``line_dash`` and ``arrows``. Arrows are for shapes, and only a line can
    have them.
    """
    menu = QMenu(parent)
    add_colors(
        menu,
        parent,
        lambda c: apply(line=c),
        now=look.line,
        none="无轮廓",
        more="其他轮廓颜色...",
        title="形状轮廓",
    )
    menu.addSeparator()
    visible = look.line is not None and look.line != NONE
    weights = add_submenu(menu, "粗细")
    for width in LINE_WEIGHTS:
        add_choice(
            weights,
            safe_tr("{0} 磅", f"{width:g}"),
            lambda w=width: apply(line_width=w),
            checked=visible and look.line_width == width,
        )
    dashes = add_submenu(menu, "虚线线型")
    for dash, label in DASHES.items():
        add_choice(
            dashes,
            safe_tr(label),
            lambda d=dash: apply(line_dash=d),
            checked=visible and dash_of(look.line_dash) == dash,
        )
    if look.is_line is not None:
        arrows = add_submenu(menu, "箭头")
        arrows.menuAction().setEnabled(look.is_line)
        for key, (label, _start, _end) in ARROWS.items():
            add_choice(
                arrows,
                safe_tr(label),
                lambda k=key: apply(arrows=k),
                checked=look.is_line and look.arrows == key,
            )
    return menu


def effects_menu(parent: QWidget, look: ObjectLook, apply: Callable[[str], Any]) -> QMenu:
    """Shape Effects and Picture Effects: shadows and glows, by their key."""
    menu = QMenu(parent)
    for key, (label, _shadow, _glow) in EFFECTS.items():
        add_choice(menu, safe_tr(label), lambda k=key: apply(k), checked=look.effect == key)
    return menu


def shape_styles_menu(
    parent: QWidget, look: ObjectLook, apply: Callable[[ShapeStyle], Any]
) -> QMenu:
    """Shape Styles: fill, outline and text colour together."""
    menu = QMenu(parent)
    now = ((look.fill or "").upper(), (look.line or "").upper())
    for style in SHAPE_STYLES:
        add_choice(
            menu,
            safe_tr(style.label),
            lambda s=style: apply(s),
            checked=now == (style.fill, style.line),
            color=style.fill,
        )
    return menu


def picture_styles_menu(
    parent: QWidget, apply: Callable[[PictureStyle], Any], geometries: Iterable[str] = ("rect",)
) -> QMenu:
    """Picture Styles; ``geometries`` are the shapes the editor can cut a picture to."""
    menu = QMenu(parent)
    allowed = set(geometries)
    for style in PICTURE_STYLES:
        if style.geom in allowed:
            add_choice(menu, safe_tr(style.label), lambda s=style: apply(s))
    return menu


def corrections_menu(
    parent: QWidget,
    look: ObjectLook,
    apply: Callable[[float, float], Any],
    options: Callable[[], Any] | None = None,
) -> QMenu:
    """Corrections: brightness and contrast together, and the dialog with every setting."""
    menu = QMenu(parent)
    for brightness, contrast in CORRECTIONS:
        same = (
            look.brightness is not None
            and look.contrast is not None
            and abs(look.brightness - brightness) < 0.005
            and abs(look.contrast - contrast) < 0.005
        )
        add_choice(
            menu,
            safe_tr("亮度: {0}  对比度: {1}", f"{brightness:+.0%}", f"{contrast:+.0%}"),
            lambda b=brightness, c=contrast: apply(b, c),
            checked=same,
        )
    if options is not None:
        menu.addSeparator()
        add_choice(menu, safe_tr("图片更正选项..."), options)
    return menu


def artistic_menu(parent: QWidget, look: ObjectLook, apply: Callable[[str], Any]) -> QMenu:
    """Artistic Effects by key, "none" for the picture as it was; the one in use is checked."""
    from atboffice.modules.presentation.tools.picture_effects import ARTISTIC_EFFECTS

    menu = QMenu(parent)
    for key, label in ((NONE, "无效果"), *((k, v[0]) for k, v in ARTISTIC_EFFECTS.items())):
        add_choice(menu, safe_tr(label), lambda k=key: apply(k), checked=look.artistic == key)
    return menu


# -- Insert ----------------------------------------------------------------------------


def shape_gallery_menu(parent: QWidget, draw: Callable[[GalleryShape], Any]) -> QMenu:
    """Insert > Shapes: the categories, each with its shapes; ``draw`` starts drawing one."""
    menu = QMenu(parent)
    for name, group in SHAPE_GALLERY:
        submenu = add_submenu(menu, name)
        for shape in group:
            add_choice(submenu, safe_tr(shape.label), lambda s=shape: draw(s))
    return menu


# -- Arrange ---------------------------------------------------------------------------

#: Arrange > Rotate: label, icon and the turn (degrees clockwise) or the flip axis.
ROTATE_ITEMS: tuple[tuple[str, str, str, int | str], ...] = (
    ("objRotateRight90", "向右旋转 90°", "rotateR", 90),
    ("objRotateLeft90", "向左旋转 90°", "rotateL", -90),
    ("objFlipVertical", "垂直翻转", "flipV", "v"),
    ("objFlipHorizontal", "水平翻转", "flipH", "h"),
)


def action_menu(parent: QWidget, registry: ActionRegistry, ids: Iterable[str | None]) -> QMenu:
    """A menu of registered commands; None is a separator, and a missing command is left out."""
    menu = QMenu(parent)
    for aid in ids:
        if aid is None:
            if menu.actions() and not menu.actions()[-1].isSeparator():
                menu.addSeparator()
            continue
        action = registry.get_action(aid)
        if action is not None:
            menu.addAction(action)
    return menu


# -- Compress Pictures -----------------------------------------------------------------


class CompressPicturesDialog(QDialog):
    """Which pictures to compress, and to what resolution."""

    TARGETS = ((220, "打印(220 ppi)(&P)"), (150, "屏幕(150 ppi)(&S)"), (96, "电子邮件(96 ppi)(&E)"))

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.only_selected = QCheckBox(self)
        self.only_selected.setChecked(True)
        self.delete_cropped = QCheckBox(self)
        self.delete_cropped.setChecked(True)
        self.group = QButtonGroup(self)
        root = QVBoxLayout(self)
        root.addWidget(self.only_selected)
        root.addWidget(self.delete_cropped)
        for ppi, _label in self.TARGETS:
            radio = QRadioButton(self)
            self.group.addButton(radio, ppi)
            root.addWidget(radio)
        self.group.button(150).setChecked(True)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("压缩图片"))
        self.only_selected.setText(safe_tr("仅应用于此图片(&A)"))
        self.delete_cropped.setText(safe_tr("删除图片的剪裁区域(&D)"))
        for ppi, label in self.TARGETS:
            self.group.button(ppi).setText(safe_tr(label))
