# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.page.set_color`` and ``quire.theme.set_effects`` (#871)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.drawing.dml import DmlFill
from atboffice.modules.writer.commands._common import fresh, quire
from atboffice.modules.writer.commands.session import WRITER
from atboffice.modules.writer.io.object_parts import THEME_EFFECTS_KEY
from atboffice.modules.writer.models.document import Document, all_paragraphs
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

_HEX = re.compile(r"#?([0-9A-Fa-f]{6})")


@dataclass
class PageColorParams:
    """Colour every page ``color`` ("#RRGGBB"), or take the colour away with "none"."""

    color: str


def set_page_color(session: DocumentSession, params: PageColorParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    match = _HEX.fullmatch(params.color.strip())
    if match is None and params.color != "none":
        raise CommandError(
            ERROR_INVALID_PARAMS, f'color must be "#RRGGBB" or "none", not {params.color!r}'
        )
    fill = DmlFill(kind="solid", color=f"#{match[1].upper()}") if match else None

    def mutate() -> bool:
        if doc.background == fill:
            return False
        doc.background, doc.background_screen_size = fill, None
        if fill is not None:
            doc.settings["displayBackgroundShape"] = True  # else Word keeps the page white
        else:
            doc.settings.pop("displayBackgroundShape", None)
        return True

    q.edit(mutate, "页面颜色")
    return {"color": fill.color if fill is not None else "none"}


@dataclass
class ThemeEffectsParams:
    """Choose the shadows the theme gives shapes: ``effects`` is one of the named sets."""

    effects: str


def _effect_reference(item: ShapeItem) -> int:
    """Which theme effect style a shape read from a file uses; 0 for none or its own."""
    if not item.raw_xml or "effectRef" not in item.raw_xml:
        return 0
    try:
        root = ET.fromstring(item.raw_xml)
    except ET.ParseError:
        logger.warning("Stored XML of %s is malformed", item.name, exc_info=True)
        return 0
    if any(ET.QName(el).localname == "effectLst" for el in root.iter()):
        return 0
    ref = next((el for el in root.iter() if ET.QName(el).localname == "effectRef"), None)
    raw = ref.get("idx", "0") if ref is not None else "0"
    return int(raw) if raw.isdigit() else 0


def _restyle(doc: Document, rows: list[dict[str, Any] | None]) -> None:
    from atboffice.modules.presentation.models.shape import Shadow

    for para in all_paragraphs(doc):
        for item in para.runs:
            if not isinstance(item, ShapeItem) or item.children:
                continue
            ref = _effect_reference(item)
            if not 1 <= ref <= len(rows):
                continue
            item.raw_data = dict(item.raw_data or {})
            style = rows[ref - 1]
            if style is None:
                item.raw_data.pop("shadow", None)
            else:
                shadow = Shadow.from_dict(style)
                item.raw_data["shadow"] = {
                    "blur": shadow.blur,
                    "dist": shadow.dist,
                    "angle": shadow.angle,
                    "color": shadow.color,
                    "alpha": shadow.alpha,
                }


def set_theme_effects(session: DocumentSession, params: ThemeEffectsParams) -> dict[str, Any]:
    from atboffice.modules.presentation.models.theme_effects import THEME_EFFECTS

    q = quire(session)
    doc = fresh(q.document)
    if params.effects not in THEME_EFFECTS:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"unknown effects {params.effects!r}",
            detail={"effects": sorted(THEME_EFFECTS)},
        )

    def mutate() -> bool:
        if doc.settings.get(THEME_EFFECTS_KEY) == params.effects:
            return False
        doc.settings[THEME_EFFECTS_KEY] = params.effects
        _restyle(doc, THEME_EFFECTS[params.effects][1])
        return True

    q.edit(mutate, "主题效果")
    return {"effects": params.effects}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            scope="document",
        )
        for name, label, run, model, summary in (
            (
                "quire.page.set_color",
                "页面颜色",
                set_page_color,
                PageColorParams,
                "Set or remove the background colour of the pages.",
            ),
            (
                "quire.theme.set_effects",
                "主题效果",
                set_theme_effects,
                ThemeEffectsParams,
                "Choose the shadows the document's theme gives to shapes.",
            ),
        )
    ]
