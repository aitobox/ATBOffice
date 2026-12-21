# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide Show options from the Slide Show tab (issue #727)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import lectern, spec_factory
from atboffice.modules.presentation.commands.session import SCOPE_SLIDES


@dataclass
class SetShowOptionsParams:
    """Slide Show > Set Up: ``use_timings`` and ``presenter_view``; None keeps a value."""

    use_timings: bool | None = None
    presenter_view: bool | None = None


def set_show_options(session: DocumentSession, params: SetShowOptionsParams) -> dict[str, Any]:
    s = lectern(session)
    with s.edit(kind="show") as pres:
        if params.use_timings is not None:
            pres.show.use_timings = bool(params.use_timings)
        if params.presenter_view is not None:
            pres.show.presenter_view = bool(params.presenter_view)
    show = s.presentation.show
    return {"use_timings": show.use_timings, "presenter_view": show.presenter_view}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SLIDES)
    return [
        spec(
            "lectern.show.set_options",
            "放映选项",
            set_show_options,
            SetShowOptionsParams,
            "Turn slide timings and Presenter View on or off for the slide show.",
        ),
    ]
