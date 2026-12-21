"""Glyph forms for East-Asian vertical text (``eaVert``).

In a vertical column PowerPoint turns brackets, quotes and dashes a quarter
turn and moves sentence punctuation to the top-right of its cell. Unicode has a
vertical presentation form for each of these (U+FE10..FE19, U+FE30..FE4F); a
font without the form gets the horizontal glyph turned 90° clockwise instead.
"""

from __future__ import annotations

from PySide6.QtGui import QFont, QFontMetricsF

VERTICAL_FORMS: dict[str, str] = {
    "【": "︻",
    "】": "︼",
    "〖": "︗",
    "〗": "︘",
    "「": "﹁",
    "」": "﹂",
    "『": "﹃",
    "』": "﹄",
    "“": "﹃",
    "”": "﹄",
    "‘": "﹁",
    "’": "﹂",
    "（": "︵",
    "）": "︶",
    "(": "︵",
    ")": "︶",
    "《": "︽",
    "》": "︾",
    "〈": "︿",
    "〉": "﹀",
    "〔": "︹",
    "〕": "︺",
    "｛": "︷",
    "｝": "︸",
    "{": "︷",
    "}": "︸",
    "［": "﹇",
    "］": "﹈",
    "[": "﹇",
    "]": "﹈",
    "，": "︐",
    "、": "︑",
    "。": "︒",
    "：": "︓",
    "；": "︔",
    "！": "︕",
    "？": "︖",
    "…": "︙",
    "‥": "︰",
    "—": "︱",
    "–": "︲",
    "_": "︳",
}

# Without a vertical form in the font these are turned instead; sentence
# punctuation would only move, so it stays upright.
_ROTATE_FALLBACK = frozenset("【】〖〗「」『』“”‘’（）()《》〈〉〔〕｛｝{}［］[]…‥—–_")
# No vertical form exists for the wave dash; PowerPoint turns it.
_ROTATE_ONLY = frozenset("～~")


def vertical_glyph(ch: str, font: QFont) -> tuple[str, bool]:
    """The character to draw for ``ch`` in a vertical column, and whether to turn it 90°."""
    form = VERTICAL_FORMS.get(ch)
    if form is None:
        return ch, ch in _ROTATE_ONLY
    if QFontMetricsF(font).inFontUcs4(ord(form)):
        return form, False
    return ch, ch in _ROTATE_FALLBACK


__all__ = ["VERTICAL_FORMS", "vertical_glyph"]
