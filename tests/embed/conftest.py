# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared fixtures of the embed tests: a build without the packages a host leaves out."""

from __future__ import annotations

import io
import os
import shutil
import sys
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

from atboffice.embed import EmbedConfig, EmbedMode, OfficeEmbedWidget, create_embed_widget
from tests.architecture.layer_rules import EMBED_EXCLUDED, SRC_ROOT


class ImportBlocker:
    """A ``sys.meta_path`` finder that refuses modules, as a trimmed build does."""

    def __init__(self, prefixes: Iterable[str]) -> None:
        self.prefixes = tuple(prefixes)

    def blocks(self, name: str) -> bool:
        return any(name == p or name.startswith(p + ".") for p in self.prefixes)

    def find_spec(self, name: str, path: object = None, target: object = None) -> None:
        if self.blocks(name):
            raise ModuleNotFoundError(f"No module named {name!r} (trimmed)", name=name)


@pytest.fixture
def trim(monkeypatch: pytest.MonkeyPatch) -> Callable[..., ImportBlocker]:
    """Make the given packages (default: everything a host excludes) fail to import."""

    def install(prefixes: Iterable[str] = EMBED_EXCLUDED) -> ImportBlocker:
        blocker = ImportBlocker(prefixes)
        for name in [name for name in sys.modules if blocker.blocks(name)]:
            monkeypatch.delitem(sys.modules, name)
        monkeypatch.setattr(sys, "meta_path", [blocker, *sys.meta_path])
        return blocker

    return install


def source_environment() -> dict[str, str]:
    """Environment of a fresh interpreter that finds the package without an installation."""
    existing = os.environ.get("PYTHONPATH")
    source = str(SRC_ROOT.parent)
    return {**os.environ, "PYTHONPATH": f"{source}{os.pathsep}{existing}" if existing else source}


#: A part none of the editors knows, in every sample package.
FOREIGN_PART = "customXml/item77.xml"
FOREIGN_XML = b'<?xml version="1.0"?><host:tag xmlns:host="urn:host">kept &amp; whole</host:tag>'
_CUSTOM_XML = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"


def _add_foreign_part(package: Path, main_rels: str) -> None:
    with zipfile.ZipFile(package) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    rel = (
        f'<Relationship Id="rIdHost" Type="{_CUSTOM_XML}" Target="/{FOREIGN_PART}"/>'
        "</Relationships>"
    )
    parts[main_rels] = parts[main_rels].replace(b"</Relationships>", rel.encode())
    parts[FOREIGN_PART] = FOREIGN_XML
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)


def _write_docx(path: Path) -> None:
    from atboffice.modules.writer.io.adapters import write_document
    from atboffice.modules.writer.models.document import Document, Paragraph, TextItem

    doc = Document()
    doc.main.blocks.clear()
    for n in range(90):
        doc.main.blocks.append(Paragraph(runs=[TextItem(text=f"Needle {n} in the hay")]))
    write_document(doc, path)
    _add_foreign_part(path, "word/_rels/document.xml.rels")


def _write_xlsx(path: Path) -> None:
    from atboffice.modules.spreadsheet.io.adapters import write_workbook
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    first, second = SheetDataModel(name="Data"), SheetDataModel(name="More")
    for r in range(5):
        first.set_cell_value(r, 0, f"needle {r}")
        first.set_cell_value(r, 1, r * 10)
    second.set_cell_value(2, 2, "Needle far")
    write_workbook(WorkbookModel(sheets=[first, second]), path)
    _add_foreign_part(path, "xl/_rels/workbook.xml.rels")


def _write_pptx(path: Path) -> None:
    from atboffice.modules.presentation.io.adapters import write_presentation
    from atboffice.modules.presentation.models.presentation import Presentation
    from atboffice.modules.presentation.models.shape import Shape
    from atboffice.modules.presentation.models.slide import create_slide
    from atboffice.modules.presentation.models.text import TextBody

    deck = Presentation.create_new(empty=True)
    design = next(iter(deck.designs.values()))
    for n in range(3):
        slide = create_slide(layout="blank", design=design)
        text = TextBody.from_text(f"Needle {n}")
        slide.add_shape(Shape(id=f"box{n}", type="text", x=80, y=60, w=300, h=60, text=text))
        deck.slides.append(slide)
    write_presentation(deck, path)
    _add_foreign_part(path, "ppt/_rels/presentation.xml.rels")


WRITERS = {"docx": _write_docx, "xlsx": _write_xlsx, "pptx": _write_pptx}


@pytest.fixture(scope="session")
def samples(tmp_path_factory: pytest.TempPathFactory, qapp: object) -> dict[str, Path]:
    """One small package of each kind, holding a part the editors do not know."""
    folder = tmp_path_factory.mktemp("embed-samples")
    made = {}
    for kind, write in WRITERS.items():
        made[kind] = folder / f"sample.{kind}"
        write(made[kind])
    return made


@pytest.fixture
def sample(samples: dict[str, Path], tmp_path: Path) -> Callable[[str], Path]:
    """A fresh copy of a sample package."""

    def copy(kind: str) -> Path:
        return Path(shutil.copy(samples[kind], tmp_path / f"sample.{kind}"))

    return copy


def part(package: Path | bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(package) if isinstance(package, bytes) else package) as z:
        return z.read(name)


@pytest.fixture
def open_embed(qtbot) -> Callable[..., OfficeEmbedWidget]:
    """Create the widget for a file, collect what its signals say, and open the file."""

    def opener(path: Path, mode: str = "basic_edit", **kwargs: object) -> OfficeEmbedWidget:
        widget = create_embed_widget(path, config=EmbedConfig(mode=EmbedMode(mode)))
        qtbot.addWidget(widget)
        widget.resize(1000, 700)
        widget.show()
        widget.heard = {name: [] for name in SIGNALS}
        for name in SIGNALS:
            getattr(widget, name).connect(widget.heard[name].append)
        widget.load_file(path, **kwargs)
        return widget

    return opener


SIGNALS = (
    "document_loaded",
    "load_failed",
    "dirty_changed",
    "saved",
    "zoom_changed",
    "page_or_sheet_changed",
    "selection_format_changed",
)
