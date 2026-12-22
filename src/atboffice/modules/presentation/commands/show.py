# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide Show options from the Slide Show tab (issue #727)."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import invalid, lectern, spec_factory
from atboffice.modules.presentation.commands.session import SCOPE_SLIDES


@dataclass
class SetShowOptionsParams:
    """Slide Show > Set Up and Monitors; None keeps a value.

    ``custom_show`` names a custom show to run ("" runs the whole deck). ``monitor`` is a
    screen name ("" picks one) and ``resolution`` "WIDTHxHEIGHT" ("" uses the screen's own).
    """

    use_timings: bool | None = None
    presenter_view: bool | None = None
    show_media_controls: bool | None = None
    custom_show: str | None = None
    monitor: str | None = None
    resolution: str | None = None


def set_show_options(session: DocumentSession, params: SetShowOptionsParams) -> dict[str, Any]:
    s = lectern(session)
    values = {f.name: getattr(params, f.name) for f in fields(params)}
    values = {name: value for name, value in values.items() if value is not None}
    names = [c.name for c in s.presentation.custom_shows]
    if values.get("custom_show") and values["custom_show"] not in names:
        raise invalid(f"no custom show {values['custom_show']!r}", custom_shows=names)
    if values.get("resolution") and not re.fullmatch(r"\d{3,5}x\d{3,5}", values["resolution"]):
        raise invalid("resolution must look like 1280x720", resolution=values["resolution"])
    with s.edit(kind="show") as pres:
        for name, value in values.items():
            setattr(pres.show, name, value)
    show = s.presentation.show
    return {f.name: getattr(show, f.name) for f in fields(params)}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SLIDES)
    return [
        spec(
            "lectern.show.set_options",
            "放映选项",
            set_show_options,
            SetShowOptionsParams,
            "Set how the slide show runs: timings, Presenter View, media controls, custom show, "
            "screen and resolution.",
        ),
    ]
