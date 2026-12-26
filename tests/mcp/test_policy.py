# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #1067: every format headlessly, and what an agent may do to files."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from atboffice.control.commands import CommandBus, CommandRegistry
from atboffice.control.session import SessionManager
from atboffice.mcp.host import LiveGuiHost
from atboffice.mcp.tools import (
    ERROR_FILE_EXISTS,
    ERROR_INVALID_PARAMS,
    ERROR_PASSWORD_REQUIRED,
    ERROR_PERMISSION_DENIED,
    ERROR_UNSUPPORTED,
    ToolSurface,
)


def _open(surface: ToolSurface, path: Path, **options: Any) -> dict[str, Any]:
    opened = surface.open_document(str(path), **options)
    assert opened["ok"] is True, opened
    return dict(opened["session"])


def _paragraphs(surface: ToolSurface, session_id: str) -> str:
    from atboffice.modules.writer.io.adapters import document_plain_text

    session = surface.sessions.get(session_id)
    assert session is not None
    return document_plain_text(session.model)


# -- formats --------------------------------------------------------------------------


TEXT = "First line\nSecond line\n"


@pytest.mark.parametrize("ext", [".docx", ".docm", ".rtf", ".html", ".md", ".txt"])
def test_a_document_round_trips_in_every_format_quire_saves(
    surface: ToolSurface, tmp_path: Path, ext: str
) -> None:
    source = tmp_path / "source.txt"
    source.write_text(TEXT, encoding="utf-8")
    session = _open(surface, source)
    assert session["kind"] == "writer"

    target = tmp_path / f"copy{ext}"
    saved = surface.save_document(session["session_id"], path=str(target))
    assert saved["ok"] is True, saved
    surface.close_document(session["session_id"])

    again = _open(surface, target)
    lines = [
        line for line in _paragraphs(surface, again["session_id"]).splitlines() if line.strip()
    ]
    assert [line.strip() for line in lines] == ["First line", "Second line"]


def test_a_doc_that_is_really_rtf_opens_but_is_saved_under_another_name(
    surface: ToolSurface, tmp_path: Path
) -> None:
    source = tmp_path / "old.doc"
    source.write_bytes(rb"{\rtf1\ansi Disguised\par}")
    session = _open(surface, source)
    assert "Disguised" in _paragraphs(surface, session["session_id"])

    refused = surface.save_document(session["session_id"])
    assert refused["error"]["code"] == ERROR_UNSUPPORTED
    assert source.read_bytes().startswith(rb"{\rtf1")
    saved = surface.save_document(session["session_id"], path=str(tmp_path / "new.docx"))
    assert saved["ok"] is True


def test_a_binary_word_file_is_refused_in_words(surface: ToolSurface, tmp_path: Path) -> None:
    source = tmp_path / "word97.doc"
    source.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600))
    assert surface.open_document(str(source))["error"]["code"] == ERROR_UNSUPPORTED


@pytest.mark.parametrize("ext", [".xlsx", ".csv", ".tsv", ".xml"])
def test_a_workbook_round_trips_in_every_format_ledger_saves(
    surface: ToolSurface, workbook: Path, tmp_path: Path, ext: str
) -> None:
    session = _open(surface, workbook)
    target = tmp_path / f"copy{ext}"
    assert surface.save_document(session["session_id"], path=str(target))["ok"] is True
    surface.close_document(session["session_id"])

    again = _open(surface, target)
    assert again["kind"] == "spreadsheet"
    model = surface.sessions.require(again["session_id"]).model
    assert model.sheets[0].get_cell_value(0, 0) == "hello"


def test_a_deck_round_trips_and_keeps_parts_the_suite_does_not_model(
    surface: ToolSurface, tmp_path: Path
) -> None:
    import zipfile

    from atboffice.modules.presentation.io.pptx_writer import write_pptx
    from atboffice.modules.presentation.models.presentation import Presentation, Slide

    source = tmp_path / "deck.pptx"
    write_pptx(Presentation(slides=[Slide(id="1"), Slide(id="2")]), source)
    with zipfile.ZipFile(source, "a") as package:
        package.writestr("customXml/item1.xml", "<custom>kept</custom>")

    session = _open(surface, source)
    target = tmp_path / "copy.pptx"
    assert surface.save_document(session["session_id"], path=str(target))["ok"] is True
    with zipfile.ZipFile(target) as package:
        assert package.read("customXml/item1.xml") == b"<custom>kept</custom>"
    surface.close_document(session["session_id"])
    again = _open(surface, target)
    assert len(surface.sessions.require(again["session_id"]).model.slides) == 2


def test_bytes_a_text_import_could_not_decode_are_reported(
    surface: ToolSurface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The agent hears about it, as the person would in a window."""
    monkeypatch.setattr(
        "atboffice.modules.writer.io.text_io.decode_text",
        lambda data: SimpleNamespace(text="a\ufffd", encoding="utf-8", lossy=True),
    )
    source = tmp_path / "odd.txt"
    source.write_bytes(b"a\xff")
    opened = surface.open_document(str(source))
    assert len(opened["warnings"]) == 1
    assert "odd.txt" in opened["warnings"][0]


def test_a_protected_document_exported_as_text_is_text(
    surface: ToolSurface, workbook: Path, tmp_path: Path
) -> None:
    """Only OOXML packages can be encrypted; a wrapped .csv would open nowhere."""
    from atboffice.vfs.crypto import encrypt_package

    protected = tmp_path / "protected.xlsx"
    protected.write_bytes(encrypt_package(workbook.read_bytes(), passcode="hunter2"))
    assert surface.open_document(str(protected))["error"]["code"] == ERROR_PASSWORD_REQUIRED
    session = _open(surface, protected, password="hunter2")
    target = tmp_path / "plain.csv"
    assert surface.save_document(session["session_id"], path=str(target))["ok"] is True
    assert target.read_text(encoding="utf-8-sig").startswith("hello")


# -- replacing files ---------------------------------------------------------------------


def test_save_as_does_not_replace_a_file_unless_told_to(
    surface: ToolSurface, workbook: Path, tmp_path: Path
) -> None:
    session_id = _open(surface, workbook)["session_id"]
    other = tmp_path / "other.xlsx"
    other.write_bytes(b"precious")

    refused = surface.save_document(session_id, path=str(other))
    assert refused["error"]["code"] == ERROR_FILE_EXISTS
    assert other.read_bytes() == b"precious"

    assert surface.save_document(session_id, path=str(other), overwrite=True)["ok"] is True
    assert other.read_bytes()[:2] == b"PK"


def test_a_document_may_always_replace_its_own_file(surface: ToolSurface, workbook: Path) -> None:
    session_id = _open(surface, workbook)["session_id"]
    assert surface.save_document(session_id)["ok"] is True
    # However it is spelled.
    indirect = workbook.parent / "." / workbook.name
    assert surface.save_document(session_id, path=str(indirect))["ok"] is True


def test_a_file_that_appeared_where_a_new_document_was_to_go_is_kept(
    surface: ToolSurface, tmp_path: Path
) -> None:
    target = tmp_path / "new.docx"
    session_id = surface.create_document("writer", str(target))["session"]["session_id"]
    target.write_bytes(b"precious")
    refused = surface.save_document(session_id)
    assert refused["error"]["code"] == ERROR_FILE_EXISTS
    assert target.read_bytes() == b"precious"
    assert surface.save_document(session_id, overwrite=True)["ok"] is True
    # From now on the file is the document's own.
    assert surface.save_document(session_id)["ok"] is True


@pytest.mark.parametrize("ext", [".csv", ".tsv"])
def test_a_table_in_another_format_can_become_a_workbook(
    surface: ToolSurface, workbook: Path, tmp_path: Path, ext: str
) -> None:
    source = tmp_path / f"table{ext}"
    session_id = _open(surface, workbook)["session_id"]
    assert surface.export_document(session_id, str(source))["ok"] is True
    table = _open(surface, source)["session_id"]
    exported = surface.export_document(table, str(tmp_path / "exported.xlsx"))
    assert exported["ok"] is True, exported
    assert surface.save_document(table, path=str(tmp_path / "saved.xlsx"))["ok"] is True


def test_another_open_document_is_never_replaced(
    surface: ToolSurface, workbook: Path, tmp_path: Path
) -> None:
    """Two sessions over one file would each lose the other's work."""
    other = tmp_path / "other.xlsx"
    other.write_bytes(workbook.read_bytes())
    first = _open(surface, workbook)["session_id"]
    _open(surface, other)
    refused = surface.save_document(first, path=str(other), overwrite=True)
    assert refused["error"]["code"] == ERROR_FILE_EXISTS
    assert "open document" in refused["error"]["message"]


def test_read_only_covers_the_documents_own_path_too(surface: ToolSurface, workbook: Path) -> None:
    session_id = _open(surface, workbook, read_only=True)["session_id"]
    refused = surface.save_document(session_id, path=str(workbook), overwrite=True)
    assert refused["error"]["code"] == ERROR_INVALID_PARAMS


# -- the restriction, in the desktop application only -----------------------------------


@pytest.fixture
def server() -> Any:
    """Stands in for the in-app server: only the person's choice matters here."""
    return SimpleNamespace(restrict_to_open_documents=True, status=lambda: None)


@pytest.fixture
def live(
    registry: CommandRegistry, qtbot: Any, workbook: Path, server: Any
) -> Iterator[SimpleNamespace]:
    """A Ledger window the person opened, and a live surface onto the process."""
    from atboffice.control.session import get_session_manager, reset_session_manager
    from atboffice.core.window_manager import WindowManager

    reset_session_manager()
    window = WindowManager.get_instance().open_ledger(str(workbook))
    qtbot.addWidget(window)
    surface = ToolSurface(CommandBus(registry), get_session_manager(), LiveGuiHost(server))
    yield SimpleNamespace(window=window, surface=surface)
    window.set_modified(False)
    window.close()
    reset_session_manager()


def _tool(surface: ToolSurface, tool: str, /, **arguments: Any) -> dict[str, Any]:
    """Call a tool the way the server does, through its host."""
    result: dict[str, Any] = surface.host.run(lambda: getattr(surface, tool)(**arguments))
    return result


def test_a_window_is_listed_before_its_first_command(live: Any, workbook: Path) -> None:
    """Otherwise an agent would open a second copy of what the person is typing in."""
    sessions = _tool(live.surface, "list_sessions")["sessions"]
    assert [Path(s["path"]) for s in sessions] == [workbook.resolve()]
    assert sessions[0]["has_window"] is True


def test_the_restriction_allows_only_what_is_on_screen(
    live: Any, workbook: Path, tmp_path: Path
) -> None:
    opened = _tool(live.surface, "open_document", path=str(workbook))
    assert opened["ok"] is True
    session_id = opened["session"]["session_id"]
    assert _tool(live.surface, "save_document", session_id=session_id)["ok"] is True

    other = tmp_path / "other.xlsx"
    other.write_bytes(workbook.read_bytes())
    refused = _tool(live.surface, "open_document", path=str(other))
    assert refused["error"]["code"] == ERROR_PERMISSION_DENIED
    copy = tmp_path / "copy.xlsx"
    refused = _tool(live.surface, "save_document", session_id=session_id, path=str(copy))
    assert refused["error"]["code"] == ERROR_PERMISSION_DENIED
    assert not copy.exists()


def test_the_restriction_covers_what_an_agent_opened_before_it(
    live: Any, server: Any, workbook: Path, tmp_path: Path
) -> None:
    server.restrict_to_open_documents = False
    other = tmp_path / "other.xlsx"
    other.write_bytes(workbook.read_bytes())
    background = _tool(live.surface, "open_document", path=str(other))["session"]["session_id"]
    server.restrict_to_open_documents = True
    cell = {"row": 0, "column": 0, "value": "x"}
    for tool, arguments in (
        ("execute_command", {"name": "ledger.cell.set_value", "params": cell}),
        ("save_document", {}),
        ("read_document_overview", {}),
        ("undo", {}),
        ("history", {}),
        ("show_document", {}),
    ):
        refused = _tool(live.surface, tool, session_id=background, **arguments)
        assert refused["error"]["code"] == ERROR_PERMISSION_DENIED, tool
    assert _tool(live.surface, "close_document", session_id=background)["ok"] is True


def test_the_restriction_covers_commands_that_take_a_file(live: Any, workbook: Path) -> None:
    """Inserting a picture reads a file, and saving a chart template writes one."""
    session_id = _tool(live.surface, "list_sessions")["sessions"][0]["session_id"]
    for name, params in (
        ("ledger.sheet.background", {"image_path": "/etc/hosts"}),
        ("ledger.chart.save_template", {"object_id": 1, "path": "/tmp/x.crtx"}),
    ):
        refused = _tool(
            live.surface, "execute_command", session_id=session_id, name=name, params=params
        )
        assert refused["error"]["code"] == ERROR_PERMISSION_DENIED
    cell = {"row": 0, "column": 0, "value": "/etc/hosts"}
    allowed = _tool(
        live.surface,
        "execute_command",
        session_id=session_id,
        name="ledger.cell.set_value",
        params=cell,
    )
    assert allowed["ok"] is True


def test_every_command_that_opens_a_file_is_known_to_the_policy() -> None:
    """A new one must use a parameter name the policy knows, or be added to it."""
    import re

    from atboffice.mcp.policy import FILE_PARAMS

    modules = Path(__file__).resolve().parents[2] / "src" / "atboffice" / "modules"
    used = {
        name
        for source in modules.glob("*/commands/*.py")
        for name in re.findall(r"Path\(params\.(\w+)", source.read_text(encoding="utf-8"))
    }
    assert used == set(FILE_PARAMS)


def test_the_person_can_lift_the_restriction_at_any_time(
    live: Any, server: Any, workbook: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other.xlsx"
    other.write_bytes(workbook.read_bytes())
    server.restrict_to_open_documents = False
    assert _tool(live.surface, "open_document", path=str(other))["ok"] is True


def test_a_headless_process_is_never_restricted(surface: ToolSurface, workbook: Path) -> None:
    from atboffice.core.settings import get_app_settings

    settings = get_app_settings()
    settings.set_value("mcp/restrict_to_open_documents", True)
    try:
        assert surface.host.restricted is False
        _open(surface, workbook)
    finally:
        settings.set_value("mcp/restrict_to_open_documents", False)


def test_an_agent_save_keeps_a_window_document_protected(live: Any, tmp_path: Path) -> None:
    from atboffice.vfs.crypto import is_encrypted_package

    live.window._package_password = "hunter2"
    session_id = _tool(live.surface, "list_sessions")["sessions"][0]["session_id"]
    saved = _tool(live.surface, "save_document", session_id=session_id)
    assert saved["ok"] is True
    assert is_encrypted_package(Path(saved["path"])) is True


# -- threads --------------------------------------------------------------------------------


def test_a_live_tool_runs_on_the_gui_thread(live: Any, off_thread: Any) -> None:
    seen = off_thread(lambda: live.surface.host.run(threading.get_ident))
    assert seen == threading.get_ident()


def test_a_shown_document_follows_the_agent_and_keeps_its_password(
    live: Any,
    server: Any,
    off_thread: Any,
    qtbot: Any,
    on_screen: None,
    workbook: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """From another thread: opening the window, and the repaint after an edit."""
    from atboffice.vfs.crypto import encrypt_package

    server.restrict_to_open_documents = False
    protected = tmp_path / "protected.xlsx"
    protected.write_bytes(encrypt_package(workbook.read_bytes(), passcode="hunter2"))
    surface = live.surface

    def agent() -> str:
        opened = _tool(surface, "open_document", path=str(protected), password="hunter2")
        session_id = str(opened["session"]["session_id"])
        shown = _tool(surface, "show_document", session_id=session_id)
        assert shown["ok"] is True, shown
        return session_id

    session = surface.sessions.require(off_thread(agent))
    window = session.window
    qtbot.addWidget(window)
    assert window._package_password == "hunter2"

    repaints: list[int] = []
    monkeypatch.setattr(
        type(window), "refresh_after_external_change", lambda self: repaints.append(1)
    )
    params = {"row": 1, "column": 1, "value": "x"}
    edited = off_thread(
        lambda: _tool(
            surface,
            "execute_command",
            session_id=session.session_id,
            name="ledger.cell.set_value",
            params=params,
        ),
    )
    assert edited["ok"] is True
    assert repaints == [1]
    window.set_modified(False)
    window.close()


def test_policy_reads_the_same_paths_the_sessions_use(tmp_path: Path) -> None:
    from atboffice.mcp.policy import check_open, check_write

    sessions = SessionManager()
    session = sessions.create(kind="pdf", path=tmp_path / "a.pdf")
    assert check_open(tmp_path / "a.pdf", sessions, restricted=True) is not None
    session.attach_window(object())
    assert check_open(tmp_path / "x" / ".." / "a.pdf", sessions, restricted=True) is None
    # An export has no file of its own, so not even the document may be replaced.
    refusal = check_write(tmp_path / "a.pdf", sessions, own=None, overwrite=True, restricted=False)
    assert refusal is not None and refusal.code == ERROR_FILE_EXISTS
