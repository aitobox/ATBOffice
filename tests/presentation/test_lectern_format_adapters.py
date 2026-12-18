# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern's formats are FormatAdapter plugins (#706)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from lxml import etree as ET
from PySide6.QtCore import Qt

from atboffice.model.formats import (
    PRESENTATION,
    ReadOptions,
    UnsupportedFormatError,
    WriteOptions,
    get_format_registry,
)
from atboffice.modules.presentation.io.adapters import (
    PPTX_ADAPTER_ID,
    PptxFormatAdapter,
    package_format,
    presentation_adapters,
    read_presentation,
    reader_for,
    write_presentation,
    writer_for,
)
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.slide import Slide

_CT = "{http://schemas.openxmlformats.org/package/2006/content-types}Override"
_MAIN = "application/vnd.openxmlformats-officedocument.presentationml"


def _deck(title: str = "Hello") -> Presentation:
    pres = Presentation.create_new(title=title, empty=True)
    pres.slides.append(Slide(id="s1", layout="blank"))
    return pres


def _main_content_type(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        root = ET.fromstring(package.read("[Content_Types].xml"))
    for override in root.iter(_CT):
        if override.get("PartName") == "/ppt/presentation.xml":
            return str(override.get("ContentType"))
    raise AssertionError("no presentation.xml override")


def test_the_pptx_adapter_is_registered_and_reads_the_family(tmp_path: Path) -> None:
    registry = get_format_registry()
    for adapter in presentation_adapters():
        assert registry.get(adapter.id) is not None
        assert adapter.kind == PRESENTATION
    for name in ("a.pptx", "a.pptm", "a.ppsx", "a.potx"):
        found = reader_for(tmp_path / name)
        assert found is not None and found.id == PPTX_ADAPTER_ID
        written = writer_for(tmp_path / name)
        assert written is not None and written.id == PPTX_ADAPTER_ID


@pytest.mark.parametrize(
    ("suffix", "content_type"),
    [
        (".pptx", f"{_MAIN}.presentation.main+xml"),
        (".pptm", "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml"),
        (".ppsx", f"{_MAIN}.slideshow.main+xml"),
        (".potx", f"{_MAIN}.template.main+xml"),
    ],
)
def test_round_trip_keeps_the_package_flavour(
    tmp_path: Path, suffix: str, content_type: str
) -> None:
    target = tmp_path / f"deck{suffix}"
    adapter = write_presentation(_deck(), target)
    assert adapter.id == PPTX_ADAPTER_ID
    assert _main_content_type(target.read_bytes()).lower() == content_type.lower()
    result = read_presentation(target)
    assert len(result.model.slides) == 1
    assert result.metadata["kind"] == PRESENTATION
    assert result.metadata["adapter"] == PPTX_ADAPTER_ID


def test_a_stream_takes_its_flavour_from_the_options() -> None:
    buffer = io.BytesIO()
    PptxFormatAdapter().write(_deck(), buffer, WriteOptions(extras={"format": "ppsx"}))
    assert "slideshow" in _main_content_type(buffer.getvalue())
    assert package_format(None, None) == "pptx"
    assert package_format(Path("x.potx"), WriteOptions(extras={"format": ".pptm"})) == "pptm"
    assert package_format(Path("draft.tmp"), None) == "pptx"


def test_powerpoint_97_is_neither_read_nor_written(tmp_path: Path) -> None:
    for name in ("old.ppt", "old.pps", "old.pot"):
        assert writer_for(tmp_path / name) is None
        with pytest.raises(UnsupportedFormatError):
            write_presentation(_deck(), tmp_path / name)
    legacy = tmp_path / "old.ppt"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600)
    with pytest.raises(UnsupportedFormatError):
        read_presentation(legacy)


def test_decrypted_bytes_are_read_as_pptx_whatever_the_name(tmp_path: Path) -> None:
    payload = io.BytesIO()
    PptxFormatAdapter().write(_deck("Secret"), payload, WriteOptions())
    result = read_presentation(tmp_path / "locked.ppt", source=payload.getvalue())
    assert len(result.model.slides) == 1


def test_the_adapter_refuses_a_model_that_is_not_a_deck(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedFormatError):
        PptxFormatAdapter().write(object(), tmp_path / "x.pptx", WriteOptions())
    with pytest.raises(FileNotFoundError):
        PptxFormatAdapter().read(tmp_path / "missing.pptx", ReadOptions())


def test_the_window_saves_and_opens_through_the_adapter(qapp: object, tmp_path: Path) -> None:
    from atboffice.ui.shell.base_window import UnsupportedSaveFormatError
    from atboffice.ui.shell.lectern_window import LecternWindow

    window = LecternWindow()
    try:
        target = tmp_path / "show.ppsx"
        assert window.do_save(target)
        assert "slideshow" in _main_content_type(target.read_bytes())
        assert window.do_open(target)
        with pytest.raises(UnsupportedSaveFormatError):
            window.do_save(tmp_path / "old.ppt")
        draft = window.recovery_snapshot()
        assert draft is not None
        draft_path = tmp_path / "draft.autosave"
        draft(draft_path)
        assert "presentation.main" in _main_content_type(draft_path.read_bytes())
    finally:
        window.set_modified(False)
        window.close()
        window.deleteLater()


def test_the_design_reader_reads_on_its_worker_thread(qapp: object, tmp_path: Path) -> None:
    from atboffice.ui.shell.lectern_window import _DesignFileReader

    template = tmp_path / "theme.potx"
    write_presentation(_deck(), template)
    got: list[object] = []
    reader = _DesignFileReader(template)
    reader.loaded.connect(got.append, type=Qt.ConnectionType.DirectConnection)
    reader.start()
    assert reader.wait(20000)
    assert len(got) == 1 and isinstance(got[0], Presentation)
