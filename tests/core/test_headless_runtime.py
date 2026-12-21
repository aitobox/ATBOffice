# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Headless Control/Model execution: open, edit and save with no window."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from atboffice.control.runtime import (
    OFFSCREEN_PLATFORM,
    DocumentLoader,
    HeadlessError,
    UnsupportedDocumentError,
    builtin_loaders,
    close_session,
    ensure_headless_application,
    get_loader,
    is_offscreen,
    new_headless_session,
    open_headless_session,
    register_loader,
    reset_loaders,
    save_session,
)
from atboffice.control.session import SessionManager
from atboffice.model.formats import PRESENTATION, SPREADSHEET, WRITER

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def sessions() -> SessionManager:
    """An isolated session registry."""
    return SessionManager()


@pytest.fixture(autouse=True)
def _restore_loaders() -> Any:
    """Put the built-in loaders back after a test replaces one."""
    yield
    reset_loaders()


def _workbook(tmp_path: Path, name: str = "book.xlsx") -> Path:
    """A real .xlsx on disk, written by the suite's own writer."""
    from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    sheet = SheetDataModel(name="Sheet1")
    sheet.set_cell_value(0, 0, "hello")
    target = tmp_path / name
    write_xlsx(WorkbookModel(sheets=[sheet]), target)
    return target


# -- the application ----------------------------------------------------------


def test_the_offscreen_application_is_reused_not_replaced(qapp: Any) -> None:
    """Only one application can exist per process, so an existing one is kept."""
    from PySide6.QtGui import QGuiApplication

    app = ensure_headless_application()
    assert app is QGuiApplication.instance()
    assert ensure_headless_application() is app


def test_the_test_suite_itself_runs_offscreen(qapp: Any) -> None:
    """``QT_QPA_PLATFORM=offscreen`` is what CI and headless callers use."""
    assert OFFSCREEN_PLATFORM == "offscreen"
    assert is_offscreen() is True


# -- loaders --------------------------------------------------------------------


def test_the_builtin_loaders_cover_the_ooxml_families() -> None:
    """Every editor round-trips its own OOXML package."""
    by_kind = {loader.kind: loader for loader in builtin_loaders()}
    assert ".docx" in by_kind[WRITER].extensions
    assert ".xlsx" in by_kind[SPREADSHEET].extensions
    assert ".pptx" in by_kind[PRESENTATION].extensions


def test_a_loader_can_be_replaced_for_a_kind() -> None:
    """An editor epic swaps its loader without this module changing."""
    replacement = DocumentLoader(
        kind=SPREADSHEET,
        extensions=(".xlsx",),
        load=lambda source, path: "replaced",
        save=lambda model, target, original: None,
    )
    register_loader(replacement)
    assert get_loader(SPREADSHEET) is replacement
    reset_loaders()
    loader = get_loader(SPREADSHEET)
    assert loader is not None and loader is not replacement


def test_an_unknown_kind_has_no_loader() -> None:
    """A document kind nobody has written a loader for says so."""
    assert get_loader("pdf") is None


# -- opening ---------------------------------------------------------------------


def test_open_reads_a_workbook_with_no_window(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """The point of the whole task: a document opens without a GUI."""
    target = _workbook(tmp_path)
    session = open_headless_session(target, sessions=sessions)
    assert session.kind == SPREADSHEET
    assert session.has_window is False
    assert session.path == target.resolve()
    assert session.revision == 0
    assert session.dirty is False
    assert session.history is not None
    assert session.model.sheets[0].get_cell_value(0, 0) == "hello"


def test_opening_the_same_file_twice_returns_one_session(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """A headless caller and a window must converge on one document."""
    target = _workbook(tmp_path)
    first = open_headless_session(target, sessions=sessions)
    second = open_headless_session(target, sessions=sessions)
    assert second is first
    assert len(sessions) == 1


def test_a_closed_session_does_not_block_reopening(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """Closing and reopening a file gives a fresh session."""
    target = _workbook(tmp_path)
    first = open_headless_session(target, sessions=sessions)
    close_session(first, sessions=sessions)
    second = open_headless_session(target, sessions=sessions)
    assert second is not first


def test_opening_a_missing_file_raises(qapp: Any, sessions: SessionManager) -> None:
    """A path that is not there is not an empty document."""
    with pytest.raises(FileNotFoundError):
        open_headless_session("/nonexistent/book.xlsx", sessions=sessions)


def test_opening_a_directory_raises(qapp: Any, sessions: SessionManager, tmp_path: Path) -> None:
    """A folder named like a document is not one."""
    folder = tmp_path / "thing.xlsx"
    folder.mkdir()
    with pytest.raises(FileNotFoundError):
        open_headless_session(folder, sessions=sessions)


def test_opening_an_unsupported_format_raises(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """Nothing opens a .zip, and the error says so rather than guessing."""
    target = tmp_path / "archive.zip"
    target.write_bytes(b"PK\x03\x04")
    with pytest.raises(UnsupportedDocumentError):
        open_headless_session(target, sessions=sessions)


def test_opening_a_format_without_a_headless_loader_raises(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """An .ods routes to the spreadsheet editor, but no Ledger adapter reads it."""
    target = tmp_path / "data.ods"
    target.write_bytes(b"PK\x03\x04not really")
    with pytest.raises(UnsupportedDocumentError, match="does not handle"):
        open_headless_session(target, sessions=sessions)


def test_a_csv_opens_headlessly_through_its_format_adapter(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """Every Ledger format a window opens, a headless caller opens too (#688)."""
    target = tmp_path / "data.csv"
    target.write_text("a,b\n1,2\n", encoding="utf-8")
    session = open_headless_session(target, sessions=sessions)
    sheet = session.model.sheets[0]
    assert sheet.name == "data"
    assert sheet.get_cell_value(1, 1) == 2


def test_a_csv_saves_headlessly_through_its_format_adapter(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """Saving goes through the adapter for the target's extension."""
    session = open_headless_session(_workbook(tmp_path), sessions=sessions)
    written = save_session(session, tmp_path / "out.csv")
    # utf-8-sig: on Windows the CSV writer adds a byte-order mark for Excel.
    assert written.read_text(encoding="utf-8-sig").splitlines()[0].startswith("hello")


def test_an_encrypted_document_needs_its_password_up_front(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """There is no dialog to answer, so the password must be passed."""
    from atboffice.model.crypto import PasswordRequiredError
    from atboffice.vfs.crypto import encrypt_package

    plain = _workbook(tmp_path, "plain.xlsx")
    target = tmp_path / "secret.xlsx"
    target.write_bytes(encrypt_package(plain.read_bytes(), passcode="hunter2"))

    with pytest.raises(PasswordRequiredError):
        open_headless_session(target, sessions=sessions)

    session = open_headless_session(target, password="hunter2", sessions=sessions)
    assert session.package_password == "hunter2"
    assert session.model.sheets[0].get_cell_value(0, 0) == "hello"


def test_a_loader_returning_nothing_is_an_error(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """A silent None would become an empty document that overwrites the file."""
    register_loader(
        DocumentLoader(
            kind=SPREADSHEET,
            extensions=(".xlsx",),
            load=lambda source, path: None,
            save=lambda model, target, original: None,
        )
    )
    with pytest.raises(HeadlessError):
        open_headless_session(_workbook(tmp_path), sessions=sessions)


def test_read_only_is_recorded_on_the_session(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """A caller that will not save says so, and the session remembers."""
    session = open_headless_session(_workbook(tmp_path), sessions=sessions, read_only=True)
    assert session.read_only is True


def test_a_session_can_be_opened_over_a_model_built_in_memory(
    qapp: Any, sessions: SessionManager
) -> None:
    """A new document needs no file behind it."""
    session = new_headless_session(SPREADSHEET, {"sheets": []}, sessions=sessions)
    assert session.path is None
    assert session.history is not None


# -- saving -----------------------------------------------------------------------


def test_save_writes_the_document_and_marks_it_clean(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """The round trip the acceptance criterion asks for."""
    from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

    target = _workbook(tmp_path)
    session = open_headless_session(target, sessions=sessions)
    session.model.sheets[0].set_cell_value(0, 1, "world")
    session.commit("cells")
    assert session.dirty is True

    written = save_session(session)
    assert written == target.resolve()
    assert session.dirty is False

    reread = read_xlsx(target)
    assert reread.sheets[0].get_cell_value(0, 0) == "hello"
    assert reread.sheets[0].get_cell_value(0, 1) == "world"


def test_save_to_another_path_leaves_the_original_alone(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """Save As writes elsewhere and repoints the session."""
    from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

    target = _workbook(tmp_path)
    session = open_headless_session(target, sessions=sessions)
    session.model.sheets[0].set_cell_value(0, 1, "copy")

    other = tmp_path / "out" / "copy.xlsx"
    written = save_session(session, other)
    assert written == other.absolute()
    assert session.path == other.absolute()
    assert read_xlsx(target).sheets[0].get_cell_value(0, 1) in (None, "")
    assert read_xlsx(other).sheets[0].get_cell_value(0, 1) == "copy"


def test_saving_an_unsaved_document_without_a_target_is_refused(
    qapp: Any, sessions: SessionManager
) -> None:
    """There is nowhere to write it, and guessing would be worse."""
    session = new_headless_session(SPREADSHEET, object(), sessions=sessions)
    with pytest.raises(HeadlessError, match="never been saved"):
        save_session(session)


def test_saving_to_an_unsupported_extension_is_refused(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """A workbook cannot be saved as .pptx by renaming it."""
    session = open_headless_session(_workbook(tmp_path), sessions=sessions)
    with pytest.raises(UnsupportedDocumentError):
        save_session(session, tmp_path / "book.pptx")


def test_an_encrypted_document_stays_encrypted_when_saved(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """Saving a protected workbook must not quietly unprotect it."""
    from atboffice.vfs.crypto import encrypt_package, is_encrypted_package

    plain = _workbook(tmp_path, "plain.xlsx")
    target = tmp_path / "secret.xlsx"
    target.write_bytes(encrypt_package(plain.read_bytes(), passcode="hunter2"))

    session = open_headless_session(target, password="hunter2", sessions=sessions)
    session.model.sheets[0].set_cell_value(0, 1, "still secret")
    save_session(session)
    assert is_encrypted_package(target) is True

    reopened = open_headless_session(target, password="hunter2", sessions=SessionManager())
    assert reopened.model.sheets[0].get_cell_value(0, 1) == "still secret"


def test_unmodelled_parts_survive_a_save_of_a_protected_workbook(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """The lossless carry-over has to see decrypted bytes, not the OLE container."""
    import zipfile

    from atboffice.vfs.crypto import encrypt_package, is_encrypted_package

    plain = _workbook(tmp_path, "plain.xlsx")
    with zipfile.ZipFile(plain, "a") as package:
        package.writestr("customXml/item1.xml", "<custom>kept</custom>")
    target = tmp_path / "secret.xlsx"
    target.write_bytes(encrypt_package(plain.read_bytes(), passcode="hunter2"))

    session = open_headless_session(target, password="hunter2", sessions=sessions)
    session.model.sheets[0].set_cell_value(0, 1, "edited")
    save_session(session)

    assert is_encrypted_package(target) is True
    from atboffice.model.crypto import open_source

    saved = open_source(target, password="hunter2")
    assert saved.data is not None
    with zipfile.ZipFile(io.BytesIO(saved.data)) as package:
        assert package.read("customXml/item1.xml") == b"<custom>kept</custom>"


def test_unmodelled_package_parts_survive_a_headless_round_trip(
    qapp: Any, sessions: SessionManager, tmp_path: Path
) -> None:
    """Saving headlessly must not drop content the suite does not model."""
    import zipfile

    target = _workbook(tmp_path)
    with zipfile.ZipFile(target, "a") as package:
        package.writestr("customXml/item1.xml", "<custom>kept</custom>")

    session = open_headless_session(target, sessions=sessions)
    session.model.sheets[0].set_cell_value(0, 1, "edited")
    save_session(session)

    with zipfile.ZipFile(target) as package:
        assert "customXml/item1.xml" in package.namelist()
        assert package.read("customXml/item1.xml") == b"<custom>kept</custom>"


def test_a_failed_save_leaves_the_file_that_was_there(
    qapp: Any, sessions: SessionManager, tmp_path: Path, monkeypatch: Any
) -> None:
    """A full disk or a writer that raises must not destroy the saved document."""
    from atboffice.control import runtime as runtime_module

    target = _workbook(tmp_path)
    original = target.read_bytes()
    session = open_headless_session(target, sessions=sessions)
    session.model.sheets[0].set_cell_value(0, 1, "lost")

    loader = runtime_module.get_loader("spreadsheet")
    assert loader is not None

    def explode(model: Any, path: Path, source: Any) -> None:
        path.write_bytes(b"half written")
        raise OSError("No space left on device")

    monkeypatch.setattr(
        runtime_module,
        "get_loader",
        lambda kind: runtime_module.DocumentLoader(
            kind=loader.kind, extensions=loader.extensions, load=loader.load, save=explode
        ),
    )

    with pytest.raises(OSError):
        save_session(session)

    assert target.read_bytes() == original
    assert list(tmp_path.glob(".*.atbsave*")) == []


def test_a_failed_encryption_never_leaves_plain_text(
    qapp: Any, sessions: SessionManager, tmp_path: Path, monkeypatch: Any
) -> None:
    """A protected document stays protected, or the save fails without writing."""
    from atboffice.control import runtime as runtime_module
    from atboffice.vfs.crypto import encrypt_package, is_encrypted_package

    plain = _workbook(tmp_path, "plain.xlsx")
    target = tmp_path / "secret.xlsx"
    target.write_bytes(encrypt_package(plain.read_bytes(), passcode="hunter2"))

    session = open_headless_session(target, password="hunter2", sessions=sessions)
    session.model.sheets[0].set_cell_value(0, 1, "x")

    def refuse(path: Path, password: str) -> None:
        raise RuntimeError("encryption unavailable")

    monkeypatch.setattr(runtime_module, "_encrypt_in_place", refuse)

    with pytest.raises(RuntimeError):
        save_session(session)

    assert is_encrypted_package(target) is True
    assert list(tmp_path.glob(".*.atbsave*")) == []


# -- closing -------------------------------------------------------------------


def test_close_removes_the_session(qapp: Any, sessions: SessionManager, tmp_path: Path) -> None:
    """A closed document leaves the registry."""
    session = open_headless_session(_workbook(tmp_path), sessions=sessions)
    assert close_session(session, sessions=sessions) is True
    assert len(sessions) == 0
    assert close_session(session.session_id, sessions=sessions) is False


# -- a real standalone process ----------------------------------------------------


def test_a_standalone_process_opens_edits_and_saves_cleanly(tmp_path: Path) -> None:
    """The acceptance criterion, in a process with no display and no draft."""
    target = _workbook(tmp_path)
    recovery = tmp_path / "recovery"
    recovery.mkdir()

    script = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        from atboffice.control.runtime import (
            close_session,
            open_headless_session,
            save_session,
        )

        path = Path(sys.argv[1])
        session = open_headless_session(path)
        session.model.sheets[0].set_cell_value(1, 0, "from a script")
        session.commit("cells")
        save_session(session)
        close_session(session)
        print("revision", session.revision)
        """
    )
    script_path = tmp_path / "headless_edit.py"
    script_path.write_text(script, encoding="utf-8")

    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = OFFSCREEN_PLATFORM
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["XDG_DATA_HOME"] = str(recovery)
    env.pop("DISPLAY", None)

    result = subprocess.run(
        [sys.executable, str(script_path), str(target)],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
        env=env,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "revision 1" in result.stdout

    from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

    assert read_xlsx(target).sheets[0].get_cell_value(1, 0) == "from a script"

    # No crash-recovery draft was left behind: nothing started the autosave.
    drafts = [p for p in recovery.rglob("*") if p.is_file()]
    assert drafts == [], drafts


def test_the_headless_runtime_is_the_only_control_module_using_qtgui() -> None:
    """``QGuiApplication`` lives in QtGui; the rest of Control needs only QtCore."""
    from tests.architecture.layer_rules import LayerRule, check_rule

    rule = LayerRule(
        layer="Control (QtCore only)",
        package="atboffice.control",
        forbidden=("PySide6.QtGui", "PySide6.QtWidgets", "atboffice.ui"),
        exempt_modules=frozenset({"atboffice.control.runtime"}),
    )
    assert check_rule(rule) == []

    widgets_rule = LayerRule(
        layer="Control (no widgets)",
        package="atboffice.control",
        forbidden=("PySide6.QtWidgets", "atboffice.ui"),
    )
    assert check_rule(widgets_rule) == []
