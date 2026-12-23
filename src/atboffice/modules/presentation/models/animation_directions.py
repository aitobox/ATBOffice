# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Directions of animation effects: (key, English name, ``presetSubtype`` in the file)."""

from __future__ import annotations

DIR8 = [
    ("b", "From Bottom", 4),
    ("l", "From Left", 8),
    ("r", "From Right", 2),
    ("t", "From Top", 1),
    ("bl", "From Bottom-Left", 12),
    ("br", "From Bottom-Right", 6),
    ("tl", "From Top-Left", 9),
    ("tr", "From Top-Right", 3),
]

DIR4 = [
    ("b", "From Bottom", 4),
    ("l", "From Left", 8),
    ("r", "From Right", 2),
    ("t", "From Top", 1),
]

HV = [("horz", "Horizontal", 10), ("vert", "Vertical", 5)]
INOUT = [("in", "In", 16), ("out", "Out", 32)]
ACROSS = [("across", "Across", 10), ("down", "Down", 5)]
SPLIT = [
    ("horzIn", "Horizontal In", 26),
    ("horzOut", "Horizontal Out", 42),
    ("vertIn", "Vertical In", 21),
    ("vertOut", "Vertical Out", 37),
]
DIAG = [
    ("dl", "Left Down", 12),
    ("ul", "Left Up", 9),
    ("dr", "Right Down", 6),
    ("ur", "Right Up", 3),
]
SPOKES = [
    ("1", "1 Spoke", 1),
    ("2", "2 Spokes", 2),
    ("3", "3 Spokes", 3),
    ("4", "4 Spokes", 4),
    ("8", "8 Spokes", 8),
]

#: Entrance and exit effects that have a direction -> their directions.
EFFECT_DIRECTIONS = {
    **dict.fromkeys(("flyIn", "flyOut"), DIR8),
    **dict.fromkeys(("peekIn", "wipe"), DIR4),
    **dict.fromkeys(("blinds", "randomBars"), HV),
    **dict.fromkeys(("box", "circle", "diamond", "plus"), INOUT),
    "checkerboard": ACROSS,
    "split": SPLIT,
    "strips": DIAG,
    "wheel": SPOKES,
}
#: A key means the same number for every effect that has it.
_CODES = {key: code for group in EFFECT_DIRECTIONS.values() for key, _name, code in group}


def subtype_of(direction: str | None) -> int:
    """The ``presetSubtype`` of a direction; 0 for none."""
    return _CODES.get(direction or "", 0)


def direction_of(effect: str, subtype: int) -> str | None:
    """The direction of ``effect`` that a ``presetSubtype`` names."""
    return next((k for k, _n, code in EFFECT_DIRECTIONS.get(effect, ()) if code == subtype), None)
