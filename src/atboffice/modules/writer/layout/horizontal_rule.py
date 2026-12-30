# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Horizontal lines (VML ``o:hr``), which are as wide as the text around them (#1300)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def rule_of(item: Any) -> dict[str, Any] | None:
    """Share of the text width and alignment of a line that states no width of its own."""
    raw = getattr(item, "raw_data", None)
    rule = raw.get("vml_hr") if isinstance(raw, dict) else None
    # A line somebody dragged to a width of its own keeps that.
    if not isinstance(rule, dict) or float(getattr(item, "width", 0.0) or 0.0) > 0.0:
        return None
    return rule


def _share(rule: dict[str, Any], room: float) -> float:
    return max(1.0, room * float(rule["pct"]))


def fit_beside_floats(portion: Any, room: float) -> None:
    """Keep a horizontal line within the ``room`` that objects beside it leave."""
    rule = rule_of(portion.data)
    if rule is not None and portion.width > 0.0:
        portion.width = _share(rule, room)


def fit_rules(portions: Iterable[Any], first_width: float, width: float) -> None:
    """Make the horizontal lines among ``portions`` as wide as their share of the text.

    ``first_width`` is the room in the first line of the paragraph, ``width`` in the others.
    """
    room = first_width
    for portion in portions:
        rule = rule_of(portion.data)
        if rule is not None and portion.width > 0.0:  # a floating one takes no room
            portion.width = _share(rule, room)
        if portion.width > 0.0:
            room = width


def rule_alignment(portions: Iterable[Any]) -> str | None:
    """``o:hralign`` of a line that holds nothing but a horizontal line."""
    shown = [portion for portion in portions if portion.width > 0.0]
    rule = rule_of(shown[0].data) if len(shown) == 1 else None
    return str(rule["align"]) if rule is not None else None
