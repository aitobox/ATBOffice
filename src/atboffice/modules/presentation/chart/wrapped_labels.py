# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Category labels in several lines under a chart, where they are wider than their slot (#1380)."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetricsF

#: The most of the height of a chart area that the lines take.
_SHARE = 0.3
#: How labels under the plot are drawn, and how they are once they wrap.
LEVEL = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
WRAPPED = LEVEL | int(Qt.TextFlag.TextWordWrap)


def wrapped_height(
    labels: Sequence[str], width: float, fm: QFontMetricsF, area_height: float
) -> float:
    """Height of the highest of ``labels`` in lines of ``width``, in whole lines.

    It is 0 when they stay in one line: all of them fit, have no place to wrap at, or the chart
    is too low for more lines.
    """
    wide = [text for text in labels if fm.horizontalAdvance(text) > width]
    if not wide:
        return 0.0
    box = QRectF(0.0, 0.0, width, 1e6)
    needed = max(fm.boundingRect(box, WRAPPED, text).height() for text in wide)
    lines, most = round(needed / fm.lineSpacing()), int(area_height * _SHARE / fm.lineSpacing())
    if min(lines, most) < 2:
        return 0.0
    return needed if lines <= most else most * fm.lineSpacing()
