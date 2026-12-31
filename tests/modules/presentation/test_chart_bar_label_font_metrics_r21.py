# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1337: a large or bold label past the end of a bar does not lie on the bar."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QFontMetricsF

from atboffice.modules.presentation.chart.model import SeriesData
from atboffice.modules.presentation.chart.renderers.common import chart_font
from tests.modules.presentation.bar_chart_r21_helpers import bar_chart, outdoor_bars, paint


def test_the_labels_of_the_gallery_chart_are_past_their_bars(qapp, monkeypatch) -> None:
    out = paint(monkeypatch, outdoor_bars())
    ends = {round(rect.center().y(), 2): rect.right() for _color, rect in out.bars}
    labels = [(text, rect) for text, rect in out.texts if round(rect.center().y(), 2) in ends]
    labels = [(text, rect) for text, rect in labels if text.replace(".", "").isdigit()]
    assert {"428", "600", "1000", "246.2352531", "1594.36831", "1189.679009"} <= {
        text for text, _rect in labels
    }
    for text, rect in labels:
        gap = rect.left() - ends[round(rect.center().y(), 2)]
        assert gap == pytest.approx(3.0), text


@pytest.mark.parametrize("look", [{}, {"sz": 20.0, "b": True}])
def test_labels_of_negative_bars_are_left_of_them(qapp, monkeypatch, look) -> None:
    chart = bar_chart(legend="none")
    chart.series = [SeriesData(name="S", vals=[-123456.0, 123456.0], color="#ff0000")]
    chart.series[0].lbl = {"show": True, **look}
    out = paint(monkeypatch, chart)
    (low, high) = (rect for _color, rect in out.bars)
    middles = [round(r.center().y(), 2) for r in (low, high)]
    labels = {round(rect.center().y(), 2): rect for text, rect in out.texts if "3456" in text}
    below, above = (labels[y] for y in middles)
    assert below.right() == pytest.approx(low.left() - 3.0)
    assert above.left() == pytest.approx(high.right() + 3.0)
    if look:
        assert above.width() > QFontMetricsF(chart_font()).horizontalAdvance("123456") * 1.5
