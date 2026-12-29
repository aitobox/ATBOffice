# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Charts and diagrams that are members of a group (#1223)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.commands.object_format import _scale_members
from atboffice.modules.writer.commands.objects import (
    UngroupObjectsParams,
    anchored_objects,
    ungroup_objects,
)
from atboffice.modules.writer.commands.session import QuireSession
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document
from atboffice.modules.writer.models.drawing import ChartItem, ShapeItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__47f9ffb25a9c__tdf124398_groupshapeChart.docx"
)


def _objects(doc: Document) -> list[Any]:
    return [item for _p, item in anchored_objects(doc)]


def _group(doc: Document) -> ShapeItem:
    return next(o for o in _objects(doc) if o.name == "Group 11")


def _changed(path: Path, change: Any) -> Path:
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(path, "w") as out:
        for name in src.namelist():
            data = src.read(name)
            out.writestr(name, change(data) if name == "word/document.xml" else data)
    return path


def _parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def test_the_chart_and_its_caption_are_members_in_their_places() -> None:
    chart, caption = _group(read_docx(FIXTURE)).children
    assert isinstance(chart.item, ChartItem) and chart.item.chart.series
    assert (chart.item.name, caption.item.name) == ("Chart 5", "Text Box 10")
    assert (chart.x, chart.y) == pytest.approx((7.5, 0.0))
    assert (chart.item.width, chart.item.height) == pytest.approx((423.0, 249.8), abs=0.01)
    assert (caption.x, caption.y) == pytest.approx((0.0, 264.1), abs=0.01)


def test_the_place_follows_the_scale_of_the_group(tmp_path: Path) -> None:
    def halved(xml: bytes) -> bytes:
        old = b'<a:chExt cx="5467350" cy="3620770"/>'
        assert old in xml
        return xml.replace(old, b'<a:chExt cx="10934700" cy="7241540"/>')

    chart = _group(read_docx(_changed(tmp_path / "half.docx", halved))).children[0]
    assert chart.x == pytest.approx(3.75)
    assert (chart.item.width, chart.item.height) == pytest.approx((211.5, 124.9), abs=0.01)


def test_the_chart_is_painted_in_the_group(qapp) -> None:
    group = _group(read_docx(FIXTURE))
    assert not group.is_invisible
    view = WriterCanvasView()
    for is_vector in (False, True):
        image = QImage(int(group.width), int(group.height), QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        view._paint_picture(painter, group, QRectF(image.rect()), 1.0, is_vector)
        painter.end()
        ink = sum(
            image.pixelColor(x, y).lightness() < 200
            for x in range(20, image.width() - 20, 2)
            for y in range(10, 240, 2)
        )
        assert ink > 100


def test_the_group_is_saved_as_it_was(tmp_path: Path) -> None:
    out = tmp_path / "saved.docx"
    write_docx(read_docx(FIXTURE), str(out))
    before, after = _parts(FIXTURE), _parts(out)
    assert set(before) <= set(after)
    assert before["word/charts/chart1.xml"] == after["word/charts/chart1.xml"]
    assert after["word/document.xml"].count(b"graphicFrame>") == 2
    assert len(_group(read_docx(out)).children) == 2


def test_a_chart_that_cannot_be_read_leaves_the_other_members(tmp_path: Path) -> None:
    path = _changed(tmp_path / "broken.docx", lambda x: re.sub(rb'r:id="rId9"', b'r:id="x"', x))
    doc = read_docx(path)
    assert [c.item.name for c in _group(doc).children] == ["Text Box 10"]
    ungroup_objects(QuireSession(model=doc), UngroupObjectsParams([_index(doc)]))
    assert any(o.name == "Text Box 10" and o.raw_xml for o in _objects(doc))


def _index(doc: Document) -> int:
    return next(i for i, o in enumerate(_objects(doc)) if o.name == "Group 11")


def test_the_chart_survives_ungrouping() -> None:
    doc = read_docx(FIXTURE)
    ungroup_objects(QuireSession(model=doc), UngroupObjectsParams([_index(doc)]))
    objects = {o.name: o for o in _objects(read_docx(write_docx(doc)))}
    chart = objects["Chart 5"]
    assert isinstance(chart, ChartItem) and chart.chart.series
    assert (chart.width, chart.height) == pytest.approx((423.0, 249.8), abs=0.01)
    assert objects["Text Box 10"].has_text()


def test_the_chart_is_resized_with_the_group() -> None:
    group = _group(read_docx(FIXTURE))
    _scale_members(group, 2.0, 0.5)
    chart = group.children[0]
    assert (chart.x, chart.item.width, chart.item.height) == pytest.approx(
        (15.0, 846.0, 124.9), abs=0.01
    )
