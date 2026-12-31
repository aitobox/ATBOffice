# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture bullets (``a:buBlip``, #1327).

A bullet of type ``"blip"`` has a ``pic``: ``{"media", "xml"}`` as picture-filled text has it
(:mod:`text_picture_fill`), and ``"pct"`` or ``"pts"`` where the paragraph gives it a size.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from atboffice.modules.presentation.io.pptx_common import _get_attr, _get_child, _resolve_path
from atboffice.modules.presentation.io.text_picture_fill import text_picture, text_picture_to_xml

#: How an ``a:buSz*`` element is kept: its tag, the key in ``pic`` and the units in 1.
_SIZES = (("buSzPct", "pct", 100000.0), ("buSzPts", "pts", 100.0))


def read_picture_bullet(
    p_pr: Any, rel_map: dict[str, Any] | None, read_media: Callable[[str], bytes | None]
) -> dict[str, Any] | None:
    """The ``pic`` of the ``a:buBlip`` in ``p_pr``; None without one whose picture is there."""
    bu_blip = _get_child(p_pr, "buBlip")
    blip = _get_child(bu_blip, "blip") if bu_blip is not None else None
    r_id = _get_attr(blip, "embed") if blip is not None else None
    rel = (rel_map or {}).get(r_id) if r_id else None
    if rel is None or rel.is_external:
        return None
    # Slides, layouts and masters all sit one folder below ppt/.
    media_path = _resolve_path("ppt/slides/_.xml", rel.target)
    if not read_media(media_path):
        return None
    pic: dict[str, Any] = dict(text_picture(bu_blip, media_path))
    for tag, key, units in _SIZES:
        size = _get_child(p_pr, tag)
        try:
            value = float(_get_attr(size, "val") or 0.0) / units if size is not None else 0.0
        except ValueError:
            continue
        if value > 0.0:
            pic[key] = value
    return pic


def picture_bullet_to_xml(
    pic: dict[str, Any] | None, resolver: Callable[[str], str] | None, font_xml: str = ""
) -> str:
    """``a:buSz*``, the kept ``a:buFont`` and ``a:buBlip``; "" where no picture can be linked."""
    rid = resolver(str(pic["media"])) if pic and resolver is not None else ""
    if not pic or not rid:
        return ""
    size = "".join(
        f'<a:{tag} val="{int(round(float(pic[key]) * units))}"/>'
        for tag, key, units in _SIZES
        if pic.get(key)
    )
    return size + font_xml + text_picture_to_xml(pic, rid)
