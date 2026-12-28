# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Round 9 decks: load, change something else on the slide, save, and look at the XML."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from pathlib import Path

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[1] / "docs" / "powerpoint" / "craft"
NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "p14": "http://schemas.microsoft.com/office/powerpoint/2010/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
SLIDE = "ppt/slides/slide1.xml"


def fixture(ending: str) -> Path:
    (path,) = CRAFT.glob(f"*{ending}.pptx")
    return path


def load(ending: str) -> Presentation:
    return read_pptx(fixture(ending))


def save(pres: Presentation) -> bytes:
    out = io.BytesIO()
    write_pptx(pres, out)
    return out.getvalue()


def add_textbox(pres: Presentation) -> None:
    pres.slides[0].shapes.append(
        Shape(id="new_box", type="text", x=10, y=10, text=TextBody.from_text("Unrelated"))
    )


def part(source: bytes | Path, name: str = SLIDE) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source) as zf:
        return ET.fromstring(zf.read(name))


def names(source: bytes | Path) -> set[str]:
    with zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source) as zf:
        return {name for name in zf.namelist() if not name.endswith("/")}


def edited(ending: str) -> tuple[ET.Element, ET.Element, bytes]:
    """The slide as loaded and as saved next to a new text box, and the saved file."""
    pres = load(ending)
    add_textbox(pres)
    data = save(pres)
    assert names(fixture(ending)) <= names(data)
    return part(fixture(ending)), part(data), data


def with_parts(source: bytes | Path, changes: dict[str, Callable[[bytes], bytes]]) -> bytes:
    """The deck with some parts changed; each change must change something."""
    out = io.BytesIO()
    left = set(changes)
    with (
        zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source) as src,
        zipfile.ZipFile(out, "w") as dst,
    ):
        for name in src.namelist():
            data = src.read(name)
            if name in changes:
                new = changes[name](data)
                assert new != data, name
                left.discard(name)
                data = new
            dst.writestr(name, data)
    assert not left, left
    return out.getvalue()
