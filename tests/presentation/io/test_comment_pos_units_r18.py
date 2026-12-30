# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1282: the place of a comment counts in eighths of a point, and its bubble has a number."""

from __future__ import annotations

import io

import pytest
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.presentation.io.pptx_common import comment_position
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.comment import Comment
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.views.comment_overlay import CommentMarkerItem
from tests.presentation.pptx_r9_helpers import NS, edited, load, part, save

DECK = "tdf89064"
COMMENTS = "ppt/comments/comment1.xml"


def _places(data: bytes) -> list[dict[str, str]]:
    return [dict(el.attrib) for el in part(data, COMMENTS).iterfind(".//p:pos", NS)]


def test_the_comment_stands_where_powerpoint_has_it() -> None:
    pres = load(DECK)
    (comment,) = pres.slides[0].comments
    assert (comment.x, comment.y) == (359.88, 269.88)
    # As far across and down as in PowerPoint 2010's picture.
    assert (comment.x / pres.w, comment.y / pres.h) == pytest.approx((0.455, 0.455), abs=0.005)


def test_the_place_is_saved_as_it_was() -> None:
    _before, _after, data = edited(DECK)
    assert _places(data) == [{"x": "2879", "y": "2159"}]
    assert (read_pptx(io.BytesIO(data)).slides[0].comments[0].x) == 359.88


def test_a_new_deck_has_the_right_units_too() -> None:
    pres = Presentation.create_new(title="Notes", empty=True)
    slide = Slide(id="s1", layout="blank")
    slide.comments.append(Comment(id="c", author_id="0", text="Hi", x=100.0, y=62.5))
    pres.slides.append(slide)
    data = save(pres)
    assert _places(data) == [{"x": "800", "y": "500"}]


def test_places_lectern_saved_in_emus_are_still_right() -> None:
    slide = (720.0, 540.0)
    assert comment_position(50 * 12700.0, 1 * 12700.0, slide) == (50.0, 1.0)
    assert comment_position(12700.0, 12700.0, slide) == (1.0, 1.0)
    assert comment_position(5760.0, 4320.0, slide) == slide
    assert comment_position(-80.0, 0.0, slide) == (-10.0, 0.0)
    assert comment_position(56 * 72 * 8.0, 0.0, (4032.0, 720.0)) == (4032.0, 0.0)


@pytest.mark.parametrize(
    ("idx", "modern", "label"),
    [(1, False, "A1"), (0, False, "A"), (1234, False, "A1234"), (1, True, "A")],
)
def test_the_bubble_shows_the_initials_and_the_number(qapp, idx, modern, label) -> None:
    pres = load(DECK)
    comment = pres.slides[0].comments[0]
    comment.idx, comment.is_modern = idx, modern
    drawn = []

    class Recorder(QPainter):
        def drawText(self, rect, flags, text):  # noqa: N802
            drawn.append((text, self.fontMetrics().horizontalAdvance(text)))
            super().drawText(rect, flags, text)

    image = QImage(80, 80, QImage.Format.Format_ARGB32)
    painter = Recorder(image)
    painter.translate(40, 40)
    CommentMarkerItem(comment, pres).paint(painter, None)
    painter.end()
    ((text, width),) = drawn
    assert text == label and width <= CommentMarkerItem.BUBBLE.width()
