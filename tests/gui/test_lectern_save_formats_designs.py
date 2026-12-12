# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#616: legacy save formats, macro-enabled decks, design-template import, Fill Effects."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.designs import build_design
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.ui.shell.base_window import UnsupportedSaveFormatError
from atboffice.ui.shell.lectern_window import LecternWindow

MACRO_CT = "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml"


@pytest.fixture
def win(qapp):
    window = LecternWindow()
    yield window
    window.set_modified(False)
    window.close()


def _main_content_type(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        types = zf.read("[Content_Types].xml").decode("utf-8")
    for ct in (
        MACRO_CT,
        "presentationml.slideshow.main+xml",
        "presentationml.template.main+xml",
        "presentationml.presentation.main+xml",
    ):
        if ct in types:
            return ct
    return ""


@pytest.mark.parametrize("suffix", [".ppt", ".pps", ".pot"])
def test_legacy_formats_raise_a_clear_error(win, tmp_path, suffix):
    with pytest.raises(UnsupportedSaveFormatError):
        win.do_save(tmp_path / f"deck{suffix}")


def test_save_as_does_not_offer_legacy_formats(win):
    patterns = set(re.findall(r"\*\.(\w+)", win.get_save_file_filter()))
    assert patterns == {"pptx", "pptm", "ppsx", "potx"}


@pytest.mark.parametrize(
    ("suffix", "expected"),
    [
        (".pptm", MACRO_CT),
        (".ppsx", "presentationml.slideshow.main+xml"),
        (".potx", "presentationml.template.main+xml"),
        (".pptx", "presentationml.presentation.main+xml"),
    ],
)
def test_each_format_gets_its_main_content_type(win, tmp_path, suffix, expected):
    target = tmp_path / f"deck{suffix}"
    assert win.do_save(target)
    assert _main_content_type(target.read_bytes()) == expected


def test_pptm_round_trip_keeps_macros(win, tmp_path):
    src = tmp_path / "macro.pptm"
    data = write_pptx(Presentation.create_new(), format="pptm")
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as zin, zipfile.ZipFile(buf, "w") as zout:
        for item in zin.infolist():
            payload = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                payload = payload.replace(
                    b"</Types>",
                    b'<Default Extension="bin" '
                    b'ContentType="application/vnd.ms-office.vbaProject"/></Types>',
                )
            zout.writestr(item, payload)
        zout.writestr("ppt/vbaProject.bin", b"VBA-PROJECT")
    src.write_bytes(buf.getvalue())

    assert win.open_file(src)
    out = tmp_path / "saved.pptm"
    assert win.do_save(out)
    saved = out.read_bytes()
    assert _main_content_type(saved) == MACRO_CT
    with zipfile.ZipFile(io.BytesIO(saved)) as zf:
        assert zf.read("ppt/vbaProject.bin") == b"VBA-PROJECT"


def _design_source(tmp_path: Path) -> Path:
    pres = Presentation.create_new()
    d1 = build_design("default", pres.w, pres.h)
    d1.name = "Imported One"
    d2 = build_design("default", pres.w, pres.h)
    d2.name = "Imported Two"
    d2.id = d1.id + "_b"
    pres.designs = {d1.id: d1, d2.id: d2}
    for s in pres.slides:
        s.design_id = d1.id
    extra = pres.add_slide("text", design_id=d2.id)
    extra.design_id = d2.id
    path = tmp_path / "designs.potx"
    write_pptx(pres, path, format="potx")
    return path


def _browse(win, qtbot, monkeypatch, path: Path, answer: str) -> None:
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(win, "_ask_design_scope", lambda: {"all": True, "sel": False}.get(answer))
    before = len(win.presentation.designs)
    win._on_browse_design_template()
    if answer in ("all", "sel"):
        qtbot.waitUntil(lambda: len(win.presentation.designs) > before, timeout=5000)


def test_browse_design_to_selected_slide_only_with_unique_ids(win, qtbot, monkeypatch, tmp_path):
    pres = win.presentation
    while len(pres.slides) < 3:
        pres.add_slide("text")
    ws = win.presentation_view.workspace
    ws._refresh_thumbnails()
    ws.set_current_slide_index(1)
    old_ids = [s.design_id for s in pres.slides]
    n_designs = len(pres.designs)
    path = _design_source(tmp_path)

    _browse(win, qtbot, monkeypatch, path, "sel")
    imported = set(pres.designs) - set(old_ids)
    assert len(pres.designs) - n_designs >= 2, "all designs of the file are imported"
    assert pres.slides[1].design_id in imported
    assert pres.slides[0].design_id == old_ids[0] and pres.slides[2].design_id == old_ids[2]
    first_ids = set(pres.designs)

    _browse(win, qtbot, monkeypatch, path, "all")
    assert set(pres.designs) > first_ids, "a second import never overwrites the first"
    assert len({s.design_id for s in pres.slides}) == 1
    assert win.is_modified is True


def test_browse_design_cancel_changes_nothing(win, qtbot, monkeypatch, tmp_path):
    pres = win.presentation
    before = dict(pres.designs)
    _browse(win, qtbot, monkeypatch, _design_source(tmp_path), "cancel")
    assert pres.designs == before


def test_unreadable_design_file_is_reported(win, qtbot, monkeypatch, tmp_path):
    bad = tmp_path / "broken.potx"
    bad.write_bytes(b"not a zip")
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(bad), ""))
    monkeypatch.setattr(win, "_ask_design_scope", lambda: True)
    win._on_browse_design_template()
    qtbot.waitUntil(lambda: bool(warnings), timeout=5000)
    assert "broken.potx" in warnings[0]


def test_fill_effects_reports_unreadable_picture(win, monkeypatch, tmp_path):
    from atboffice.modules.presentation.dialogs import FillEffectsDialog
    from atboffice.modules.presentation.models.shape import Fill

    pic = tmp_path / "pic.png"
    pic.write_bytes(b"x")
    fill = Fill.solid("#FFFFFF")
    fill.type = "img"
    fill.image_path = str(pic)
    monkeypatch.setattr(FillEffectsDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(FillEffectsDialog, "get_fill", lambda self: fill)
    real_read = Path.read_bytes

    def deny(self):
        if self == pic:
            raise PermissionError("denied")
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", deny)
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    win.set_modified(False)
    win.open_fill_effects_dialog()
    assert warnings and "pic.png" in warnings[0]
    assert win.is_modified is False


def test_second_browse_while_reading_is_ignored(win, qtbot, monkeypatch, tmp_path):
    class _Busy:
        def isRunning(self) -> bool:
            return True

    import atboffice.ui.shell.lectern_window as lw

    monkeypatch.setattr(lw, "is_alive", lambda obj: True)
    win._design_reader = _Busy()
    asked: list[bool] = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(tmp_path / "x"), ""))
    monkeypatch.setattr(win, "_ask_design_scope", lambda: asked.append(True) or True)
    win._on_browse_design_template()
    assert asked == []
    win._design_reader = None
