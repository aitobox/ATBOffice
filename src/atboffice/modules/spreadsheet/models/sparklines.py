# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Sparklines: small charts inside cells (``x14:sparklineGroups``) (#970).

A group holds what its sparklines share. Every attribute and colour of the file is kept
as it is written there, so a group Ledger changes loses nothing it does not show.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from atboffice.modules.spreadsheet.calc.references import cell_name, parse_cell

NS_X14 = "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main"
NS_XM = "http://schemas.microsoft.com/office/excel/2006/main"
EXT_URI = "{05C60535-1F16-4fd2-B633-F4F36F0B64E0}"

#: ``type`` of a group for each kind; a line is the default and not stated.
KINDS = {"line": "", "column": "column", "win_loss": "stacked"}

#: Colour elements in the order of ``CT_SparklineGroup``.
COLOR_TAGS = (
    "colorSeries",
    "colorNegative",
    "colorAxis",
    "colorMarkers",
    "colorFirst",
    "colorLast",
    "colorHigh",
    "colorLow",
)
#: Colours Excel 2010 gives a new group (its first style), and how they look.
_NEW_COLORS = {tag: {"rgb": "FFD00000"} for tag in COLOR_TAGS} | {
    "colorSeries": {"rgb": "FF376092"},
    "colorAxis": {"rgb": "FF000000"},
}


@dataclass
class Sparkline:
    """One sparkline: the cells it shows and the cell it is in, as the file writes them."""

    source: str
    cell: str

    @property
    def at(self) -> tuple[int, int] | None:
        found = parse_cell(self.cell)
        return (found["r"], found["c"]) if found else None


@dataclass
class SparklineGroup:
    attrs: dict[str, str] = field(default_factory=dict)
    #: Colour element -> its attributes
    colors: dict[str, dict[str, str]] = field(default_factory=dict)
    #: Colour element -> "#RRGGBB" to draw with
    shown: dict[str, str] = field(default_factory=dict)
    date_range: str = ""
    items: list[Sparkline] = field(default_factory=list)

    @property
    def kind(self) -> str:
        """``line``, ``column`` or ``win_loss``."""
        stated = self.attrs.get("type", "")
        return next((kind for kind, name in KINDS.items() if name and name == stated), "line")

    def flag(self, name: str) -> bool:
        return self.attrs.get(name) in ("1", "true")

    def number(self, name: str, default: float) -> float:
        try:
            return float(self.attrs.get(name, default))
        except ValueError:
            return default


def new_group(kind: str) -> SparklineGroup:
    attrs = {"displayEmptyCellsAs": "gap"}
    if KINDS[kind]:
        attrs = {"type": KINDS[kind], **attrs}
    if kind == "win_loss":
        attrs["negative"] = "1"  # losses in their own colour, as Excel draws them
    colors = {tag: dict(spec) for tag, spec in _NEW_COLORS.items()}
    return SparklineGroup(attrs, colors, {tag: f"#{c['rgb'][2:]}" for tag, c in colors.items()})


def to_xml(groups: list[SparklineGroup]) -> str:
    """The worksheet's ``<ext>`` for ``groups``; empty when there is no sparkline."""
    out = []
    for group in groups:
        if not group.items:
            continue
        attrs = "".join(f" {k}={quoteattr(v)}" for k, v in group.attrs.items())
        out.append(f"<x14:sparklineGroup{attrs}>")
        for tag in COLOR_TAGS:
            if tag in group.colors:
                spec = "".join(f" {k}={quoteattr(v)}" for k, v in group.colors[tag].items())
                out.append(f"<x14:{tag}{spec}/>")
        if group.date_range:
            out.append(f"<xm:f>{escape(group.date_range)}</xm:f>")
        out.append("<x14:sparklines>")
        for item in group.items:
            source = f"<xm:f>{escape(item.source)}</xm:f>" if item.source else ""
            out.append(
                f"<x14:sparkline>{source}<xm:sqref>{escape(item.cell)}</xm:sqref></x14:sparkline>"
            )
        out.append("</x14:sparklines></x14:sparklineGroup>")
    if not out:
        return ""
    return (
        f'<ext uri="{EXT_URI}" xmlns:x14="{NS_X14}"><x14:sparklineGroups xmlns:xm="{NS_XM}">'
        f"{''.join(out)}</x14:sparklineGroups></ext>"
    )


def remove(
    groups: list[SparklineGroup], where: Callable[[int, int], bool]
) -> tuple[list[SparklineGroup], int]:
    """``groups`` without the sparklines in cells ``where`` is true of, and how many went."""
    kept, count = [], 0
    for group in groups:
        items = [i for i in group.items if (at := i.at) is None or not where(*at)]
        count += len(group.items) - len(items)
        if items:
            kept.append(_with_items(group, items))
    return kept, count


def _with_items(group: SparklineGroup, items: list[Sparkline]) -> SparklineGroup:
    return SparklineGroup(
        dict(group.attrs),
        {tag: dict(spec) for tag, spec in group.colors.items()},
        dict(group.shown),
        group.date_range,
        items,
    )


def rewrite(sheet: Any, formula: Callable[[str], str | None]) -> None:
    """Pass every range the sheet's sparklines read through ``formula`` (None: unchanged)."""

    def fix(text: str) -> str:
        new = formula(f"={text}") if text else None
        return text if new is None else new.lstrip("=")

    for group in sheet.sparklines:
        group.date_range = fix(group.date_range)
        for item in group.items:
            item.source = fix(item.source)


def move(sheet: Any, point: Callable[[int, int], tuple[int, int] | None]) -> None:
    """Move the sheet's sparklines with their cells; a deleted cell takes its own along."""
    groups = []
    for group in sheet.sparklines:
        items = []
        for item in group.items:
            at = item.at
            to = point(*at) if at is not None else None
            if at is None:
                items.append(item)
            elif to is not None:
                items.append(Sparkline(item.source, cell_name(*to)))
        if items:
            groups.append(_with_items(group, items))
    sheet.sparklines = groups


def take(sheet: Any, inside: Callable[[int, int], bool]) -> list[SparklineGroup]:
    """Remove the sparklines in the cells ``inside`` from the sheet and return them."""
    taken = remove(sheet.sparklines, lambda r, c: not inside(r, c))[0]
    taken = [_with_items(g, [i for i in g.items if i.at is not None]) for g in taken]
    sheet.sparklines = remove(sheet.sparklines, inside)[0]
    return [g for g in taken if g.items]
