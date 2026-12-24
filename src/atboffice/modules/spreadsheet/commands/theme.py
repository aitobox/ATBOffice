# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.page.theme_effects``: Page Layout > Theme Effects (#905)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.commands._common import ledger
from atboffice.modules.spreadsheet.commands.session import SPREADSHEET
from atboffice.modules.spreadsheet.models.theme_effects import EFFECT_SETS, KEY


@dataclass
class ThemeEffectsParams:
    """Choose the effects of the workbook's theme.

    Attributes:
        effects: ``none``, ``office``, ``soft`` or ``strong``. Shapes with a theme style
            take them when the workbook is opened again.
    """

    effects: str


def set_theme_effects(session: DocumentSession, params: ThemeEffectsParams) -> dict[str, Any]:
    """Body of ``ledger.page.theme_effects``."""
    if params.effects not in EFFECT_SETS:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"effects must be one of {', '.join(EFFECT_SETS)}, not {params.effects!r}",
            detail={"effects": params.effects},
        )
    led = ledger(session)
    extra = led.workbook.extra
    before = extra.get(KEY)

    def put(value: str | None) -> None:
        if value is None:
            extra.pop(KEY, None)
        else:
            extra[KEY] = value

    if before != params.effects:
        put(params.effects)
        led.record_change(
            "theme_effects",
            lambda: put(before),
            lambda: put(params.effects),
            label=safe_tr("主题效果"),
        )
    return {"effects": params.effects}


def commands() -> list[CommandSpec]:
    """The theme commands."""
    return [
        CommandSpec(
            name="ledger.page.theme_effects",
            label="主题效果",
            run=set_theme_effects,
            params_model=ThemeEffectsParams,
            kind=SPREADSHEET,
            summary="选择工作簿主题的效果（形状的阴影）",
        ),
    ]
