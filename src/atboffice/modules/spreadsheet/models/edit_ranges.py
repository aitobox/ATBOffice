# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Allow Users to Edit Ranges: parts of a protected sheet that stay editable (#905).

They are the ``<protectedRanges>`` of a worksheet. A range without a password is open to
everyone; one with a password opens for the session once the password was given.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import quoteattr

from atboffice.modules.spreadsheet.calc.references import parse_range, range_name

Rect = tuple[int, int, int, int]

#: ``sheet.extra`` key: the :attr:`EditRange.key` of ranges whose password was given.
OPENED = "opened_edit_ranges"
_OWN = ("name", "sqref")


@dataclass
class EditRange:
    """One ``<protectedRange>``.

    Attributes:
        name: Its title, unique on the sheet.
        rects: The cells, as (r1, c1, r2, c2).
        attrs: Its other attributes: the password hash and the security descriptor.
    """

    name: str
    rects: list[Rect]
    attrs: dict[str, str] = field(default_factory=dict)

    @property
    def has_password(self) -> bool:
        return bool(self.attrs.get("hashValue") or self.attrs.get("password"))

    @property
    def key(self) -> tuple[str, frozenset[tuple[str, str]]]:
        """Names the range with its password: another password makes it another range."""
        return self.name, frozenset(self.attrs.items())

    @property
    def sqref(self) -> str:
        return " ".join(
            range_name({"r1": r1, "c1": c1, "r2": r2, "c2": c2}) for r1, c1, r2, c2 in self.rects
        )

    def contains(self, r: int, c: int) -> bool:
        return any(r1 <= r <= r2 and c1 <= c <= c2 for r1, c1, r2, c2 in self.rects)


def parse_rects(sqref: str) -> list[Rect]:
    """The rectangles of a space-separated list of ranges, unreadable ones left out."""
    found = (parse_range(part) for part in sqref.split())
    return [(rg["r1"], rg["c1"], rg["r2"], rg["c2"]) for rg in found if rg]


def from_attributes(attributes: Iterable[Mapping[str, str]]) -> list[EditRange]:
    """The ranges of a sheet from the attributes of its ``<protectedRange>`` elements."""
    out = []
    for attrs in attributes:
        rects = parse_rects(attrs.get("sqref") or "")
        if rects:
            own = {k: v for k, v in attrs.items() if k not in _OWN}
            out.append(EditRange(attrs.get("name") or "", rects, own))
    return out


def to_xml(ranges: Iterable[EditRange]) -> str:
    """``<protectedRanges>``, or "" without any."""
    items = "".join(
        "<protectedRange "
        + "".join(f"{k}={quoteattr(v)} " for k, v in er.attrs.items())
        + f"sqref={quoteattr(er.sqref)} name={quoteattr(er.name)}/>"
        for er in ranges
    )
    return f"<protectedRanges>{items}</protectedRanges>" if items else ""


def is_open(sheet: Any, r: int, c: int) -> bool:
    """Whether cell (r, c) of a protected sheet is in a range that may be edited now."""
    opened = sheet.extra.get(OPENED) or ()
    return any(
        er.contains(r, c) and (not er.has_password or er.key in opened)
        for er in getattr(sheet, "edit_ranges", None) or ()
    )


def closed_at(sheet: Any, r: int, c: int) -> EditRange | None:
    """The range at (r, c) that a password would open, if there is one."""
    if is_open(sheet, r, c):
        return None
    ranges = getattr(sheet, "edit_ranges", None) or ()
    return next((er for er in ranges if er.contains(r, c)), None)
