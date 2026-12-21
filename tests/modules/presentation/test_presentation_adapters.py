# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #725: macro-enabled shows (.ppsm) and templates (.potm) open and save."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from atboffice.model.formats import PRESENTATION_EXTENSIONS
from atboffice.modules.presentation.io.adapters import (
    PPTX_ADAPTER_ID,
    PPTX_EXTENSIONS,
    package_format,
    read_presentation,
    reader_for,
    write_presentation,
    writer_for,
)
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun

MACRO_CT = {
    "ppsm": "application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml",
    "potm": "application/vnd.ms-powerpoint.template.macroEnabled.main+xml",
}
VBA_CT = "application/vnd.ms-office.vbaProject"
VBA_REL = "http://schemas.microsoft.com/office/2006/relationships/vbaProject"
VBA_BYTES = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"fake vba project" * 8

CORPUS = Path(__file__).resolve().parents[2] / "docs/full_corpus/full_corpus/powerpoint"
CORPUS_MACRO_FILES = [
    "openxml-sdk__505b62aef6e2__macro enabled.ppsm",
    "poi__e6ebfb23870a__testPPT.ppsm",
    "openxml-sdk__6767bae025ca__macro enabled.potm",
]


def _deck(text: str = "Hello") -> Presentation:
    shape = Shape(id="t1", type="text", x=40, y=40, w=300, h=60)
    shape.text = TextBody(paragraphs=[Paragraph(runs=[TextRun(text=text)])])
    pres = Presentation()
    pres.slides = [Slide(id="s1", shapes=[shape])]
    return pres


def _main_content_type(data: bytes) -> str:
    ct = zipfile.ZipFile(io.BytesIO(data)).read("[Content_Types].xml").decode()
    marker = 'PartName="/ppt/presentation.xml" ContentType="'
    start = ct.index(marker) + len(marker)
    return ct[start : ct.index('"', start)]


def _macro_package(flavour: str, path: Path) -> None:
    """A deck of ``flavour`` carrying a vbaProject.bin, as PowerPoint writes it."""
    plain = io.BytesIO()
    write_pptx(_deck(), plain, format=flavour)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(plain.getvalue())) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(
                    b"</Types>",
                    f'<Override PartName="/ppt/vbaProject.bin" ContentType="{VBA_CT}"/>'
                    "</Types>".encode(),
                )
            elif item.filename == "ppt/_rels/presentation.xml.rels":
                data = data.replace(
                    b"</Relationships>",
                    f'<Relationship Id="rIdVba" Type="{VBA_REL}" Target="vbaProject.bin"/>'
                    "</Relationships>".encode(),
                )
            dst.writestr(item, data)
        dst.writestr("ppt/vbaProject.bin", VBA_BYTES)
    path.write_bytes(out.getvalue())


@pytest.mark.parametrize("ext", [".ppsm", ".potm"])
def test_macro_extensions_are_registered(ext: str) -> None:
    assert ext in PPTX_EXTENSIONS
    assert ext in PRESENTATION_EXTENSIONS
    reader = reader_for(Path(f"deck{ext}"))
    writer = writer_for(Path(f"deck{ext}"))
    assert reader is not None and reader.id == PPTX_ADAPTER_ID
    assert writer is not None and writer.id == PPTX_ADAPTER_ID
    assert package_format(Path(f"deck{ext}")) == ext[1:]


@pytest.mark.parametrize("flavour", ["ppsm", "potm"])
def test_new_macro_flavour_gets_its_content_type(flavour: str) -> None:
    buf = io.BytesIO()
    write_pptx(_deck(), buf, format=flavour)
    assert _main_content_type(buf.getvalue()) == MACRO_CT[flavour]


@pytest.mark.parametrize("flavour", ["ppsm", "potm"])
def test_macro_deck_keeps_vba_project_after_edit(tmp_path: Path, flavour: str) -> None:
    src = tmp_path / f"in.{flavour}"
    _macro_package(flavour, src)

    pres = read_presentation(src).model
    pres.slides[0].shapes[0].text.paragraphs[0].runs[0].text = "Edited"
    out = tmp_path / f"out.{flavour}"
    write_presentation(pres, out)

    data = out.read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.read("ppt/vbaProject.bin") == VBA_BYTES
        rels = zf.read("ppt/_rels/presentation.xml.rels").decode()
        assert VBA_REL in rels
    assert _main_content_type(data) == MACRO_CT[flavour]
    reread = read_presentation(out).model
    assert reread.slides[0].shapes[0].text.paragraphs[0].runs[0].text == "Edited"


@pytest.mark.parametrize("name", CORPUS_MACRO_FILES)
def test_corpus_macro_decks_open_and_keep_vba(tmp_path: Path, name: str) -> None:
    path = CORPUS / name
    if not path.exists():
        pytest.skip("full corpus not checked out")
    pres = read_presentation(path).model
    assert pres.slides
    out = tmp_path / f"copy{path.suffix}"
    write_presentation(pres, out)
    with zipfile.ZipFile(path) as before, zipfile.ZipFile(out) as after:
        lost = set(before.namelist()) - set(after.namelist())
        assert not {n for n in lost if n.endswith("vbaProject.bin")}
        for part in before.namelist():
            if part.endswith("vbaProject.bin"):
                assert after.read(part) == before.read(part)
