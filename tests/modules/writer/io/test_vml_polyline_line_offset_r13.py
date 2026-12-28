# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VML lines and polylines are where their own corners put them (#1156)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
POLYLINES = CRAFT / "libreoffice__033db5ce61f6__tdf112450_vml_polyline.docx"
LINE = CRAFT / "libreoffice__2dd94a5d4b88__tdf97517_testVmlLineShapeMirroredX.docx"
V = "{urn:schemas-microsoft-com:vml}"
KEYS = ("from", "to", "points", "style")


def _shapes(doc: Document) -> list[ShapeItem]:
    paras = [b for b in doc.main.blocks if isinstance(b, Paragraph)]
    return [r for p in paras for r in p.runs if isinstance(r, ShapeItem)]


def _saved(doc: Document) -> bytes:
    data = write_docx(doc)
    assert isinstance(data, bytes)
    return data


def _vml(data: bytes) -> list[Any]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    return [e for e in root.iter() if e.tag in (V + "line", V + "polyline")]


def _with_shape(markup: str) -> bytes:
    """The line fixture with its v:line replaced by ``markup``."""
    out = io.BytesIO()
    with zipfile.ZipFile(LINE) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                start = data.index(b"<v:line")
                end = data.index(b"/>", start) + 2
                data = data[:start] + markup.encode() + data[end:]
            dst.writestr(name, data)
    return out.getvalue()


def _box(shape: ShapeItem) -> tuple[float, float, float, float]:
    assert shape.float_pr is not None
    fp = shape.float_pr
    return fp.pos_h.offset, fp.pos_v.offset, shape.width, shape.height


def test_polylines_start_at_their_corners() -> None:
    boxes = [_box(s) for s in _shapes(read_docx(POLYLINES))]
    assert boxes[0] == pytest.approx((76.05, 40.05, 195.0, 54.6))
    assert boxes[1] == pytest.approx((76.5, 31.35, 174.7, 63.7))
    assert boxes[2] == pytest.approx((79.05, 34.95, 159.7, 70.45))


def test_the_text_runs_above_and_on_both_sides(qapp: Any) -> None:
    result = paginate_document(read_docx(POLYLINES))
    fragments = result.pages[0].regions[0].columns[0].fragments
    lines = fragments[0].p_layout.lines
    tops = [round(line.top, 2) for line in lines]
    assert [tops.count(top) for top in tops[:5]] == [1, 1, 1, 2, 2]
    left, right = lines[3], lines[4]
    assert left.indent_left == pytest.approx(0.0)
    assert right.indent_left >= 271.0


def test_the_mirrored_line_is_low_on_the_page() -> None:
    (line,) = _shapes(read_docx(LINE))
    assert _box(line) == pytest.approx((0.0, 280.55, 27.15, 36.2))
    assert line.flip_h


@pytest.mark.parametrize("path", [POLYLINES, LINE])
def test_a_save_changes_nothing(path: Path) -> None:
    saved = _saved(read_docx(path))
    before, after = _vml(path.read_bytes()), _vml(saved)
    assert [{k: e.get(k) for k in KEYS} for e in after] == [
        {k: e.get(k) for k in KEYS} for e in before
    ]
    again = [_box(s) for s in _shapes(read_docx(saved))]
    assert again == [_box(s) for s in _shapes(read_docx(path))]
    with zipfile.ZipFile(path) as a, zipfile.ZipFile(io.BytesIO(saved)) as b:
        assert set(a.namelist()) <= set(b.namelist())


@pytest.mark.parametrize("path", [POLYLINES, LINE])
def test_a_moved_and_resized_shape_is_saved_so(path: Path) -> None:
    doc = read_docx(path)
    for shape in _shapes(doc):
        assert shape.float_pr is not None
        shape.float_pr.pos_h.offset += 10.0
        shape.float_pr.pos_v.offset -= 5.0
        shape.width *= 2.0
    saved = _saved(doc)
    want = [pytest.approx(_box(s), abs=0.05) for s in _shapes(doc)]
    assert [_box(s) for s in _shapes(read_docx(saved))] == want
    for element in _vml(saved):
        assert "margin" not in element.get("style") and "width:" not in element.get("style")


@pytest.mark.parametrize(
    ("markup", "box"),
    [
        # The margins of the style count as well.
        (
            '<v:line style="position:absolute;margin-left:5pt;margin-top:7pt" '
            'from="10pt,20pt" to="40pt,60pt"/>',
            (15.0, 27.0, 30.0, 40.0),
        ),
        # Drawn from the lower right end, and a level line.
        (
            '<v:line style="position:absolute" from="40pt,60pt" to="10pt,20pt"/>',
            (10.0, 20.0, 30.0, 40.0),
        ),
        (
            '<v:line style="position:absolute" from="10pt,20pt" to="40pt,20pt"/>',
            (10.0, 20.0, 30.0, 1.0),
        ),
        # A size in the style of a polyline is its size.
        (
            '<v:polyline style="position:absolute;width:50pt;height:20pt" '
            'points="10pt,20pt,40pt,60pt"/>',
            (10.0, 20.0, 50.0, 20.0),
        ),
    ],
)
def test_other_ways_to_place_one(markup: str, box: tuple[float, ...]) -> None:
    source = _with_shape(markup)
    doc = read_docx(source)
    (shape,) = _shapes(doc)
    assert _box(shape) == pytest.approx(box)
    saved = _saved(doc)
    assert [e.attrib for e in _vml(saved)] == [e.attrib for e in _vml(source)]

    assert shape.float_pr is not None
    shape.float_pr.pos_h.offset += 12.0
    shape.height += 9.0
    (again,) = _shapes(read_docx(_saved(doc)))
    assert _box(again) == pytest.approx((box[0] + 12.0, box[1], box[2], box[3] + 9.0), abs=0.05)


def test_an_aligned_line_keeps_its_ends() -> None:
    source = _with_shape(
        '<v:line style="position:absolute;mso-position-horizontal:center" '
        'from="10pt,20pt" to="40pt,60pt"/>'
    )
    doc = read_docx(source)
    (shape,) = _shapes(doc)
    assert shape.float_pr is not None and shape.float_pr.pos_h.align == "center"
    assert [e.attrib for e in _vml(_saved(doc))] == [e.attrib for e in _vml(source)]
