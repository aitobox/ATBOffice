# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #1068: create, export, overview, runtime status and the two resources."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtGui import QImage

from atboffice.control.commands import CommandBus, get_command_registry
from atboffice.control.session import SessionManager
from atboffice.mcp.host import LiveGuiHost
from atboffice.mcp.server import LocalServerStatus, build_server, mcp_available
from atboffice.mcp.tools import (
    ERROR_FILE_EXISTS,
    ERROR_INVALID_PARAMS,
    ERROR_NO_SESSION,
    ERROR_PERMISSION_DENIED,
    ERROR_UNSUPPORTED,
    ToolSurface,
)

requires_mcp = pytest.mark.skipif(
    not mcp_available(), reason="the optional 'mcp' dependency is not installed"
)


@pytest.fixture
def surface(sessions: SessionManager) -> ToolSurface:
    """The tools over every editor's real commands."""
    return ToolSurface(CommandBus(get_command_registry(), sessions), sessions)


def _create(surface: ToolSurface, kind: str, path: Path | None = None) -> str:
    created = surface.create_document(kind, str(path) if path is not None else None)
    assert created["ok"] is True, created
    return str(created["session"]["session_id"])


def _run(surface: ToolSurface, session_id: str, name: str, **params: Any) -> Any:
    done = surface.execute_command(session_id, name, params)
    assert done["ok"] is True, done
    return done["data"]


def _pdf_pages(path: Path) -> int:
    data = path.read_bytes()
    assert data.startswith(b"%PDF")
    return data.count(b"/Type /Page\n") or data.count(b"/Type /Page\r") or data.count(b"/Contents")


def _ink(path: Path) -> int:
    """How many pixels of a picture are not white."""
    image = QImage(str(path)).convertToFormat(QImage.Format.Format_Grayscale8)
    assert not image.isNull()
    return sum(
        1
        for y in range(0, image.height(), 2)
        for x in range(0, image.width(), 2)
        if image.pixelColor(x, y).value() < 200
    )


@pytest.fixture
def document(surface: ToolSurface) -> str:
    """A two-page Quire document with a heading."""
    session_id = _create(surface, "writer")
    text = "\n".join(f"Paragraph {n}" for n in range(80))
    _run(surface, session_id, "quire.insert.text", text=text)
    return session_id


@pytest.fixture
def book(surface: ToolSurface) -> str:
    """A Ledger workbook with two sheets that hold something."""
    session_id = _create(surface, "spreadsheet")
    model = surface.sessions.require(session_id).model
    model.sheets[0].set_cell_value(0, 0, "first sheet")
    model.add_sheet("Second").set_cell_value(1, 1, "second sheet")
    model.set_active_sheet_index(0)
    return session_id


@pytest.fixture
def deck(surface: ToolSurface) -> str:
    """A three-slide Lectern deck whose second slide is hidden."""
    session_id = _create(surface, "presentation")
    for _ in range(2):
        _run(surface, session_id, "lectern.slide.add")
    slides = surface.sessions.require(session_id).model.slides
    slides[1].hidden = True
    return session_id


# -- create_document --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "expected", "name"),
    [
        ("writer", "writer", "new.docx"),
        ("Ledger", "spreadsheet", "new.xlsx"),
        ("lectern", "presentation", "new.pptx"),
    ],
)
def test_a_created_document_is_saved_where_it_was_meant_to_go(
    surface: ToolSurface, tmp_path: Path, kind: str, expected: str, name: str
) -> None:
    target = tmp_path / name
    created = surface.create_document(kind, str(target))
    session = created["session"]
    assert session["kind"] == expected
    assert session["path"] == str(target)
    assert not target.exists()  # Creating writes nothing.

    assert surface.save_document(session["session_id"])["ok"] is True
    assert target.read_bytes()[:2] == b"PK"
    surface.close_document(session["session_id"])
    assert surface.open_document(str(target))["ok"] is True


def test_a_new_document_never_takes_over_a_file(surface: ToolSurface, workbook: Path) -> None:
    refused = surface.create_document("spreadsheet", str(workbook))
    assert refused["error"]["code"] == ERROR_FILE_EXISTS
    assert surface.sessions.sessions == []


def test_a_kind_or_path_no_editor_handles_is_refused(surface: ToolSurface, tmp_path: Path) -> None:
    assert surface.create_document("pdf")["error"]["code"] == ERROR_UNSUPPORTED
    refused = surface.create_document("writer", str(tmp_path / "new.xlsx"))
    assert refused["error"]["code"] == ERROR_UNSUPPORTED
    # Quire opens .doc files that are really RTF, but does not write them.
    assert surface.create_document("writer", str(tmp_path / "a.doc"))["ok"] is False


def test_asking_for_a_window_without_a_screen_still_creates_the_document(
    surface: ToolSurface,
) -> None:
    created = surface.create_document("writer", show=True)
    assert created["ok"] is True
    assert created["session"]["has_window"] is False
    assert "headless" in created["warnings"][0]


@pytest.mark.parametrize(
    ("kind", "command", "params"),
    [
        ("writer", "quire.insert.text", {"text": "typed by the agent"}),
        ("spreadsheet", "ledger.cell.set_values", {"range": "A1", "values": [["agent"]]}),
        ("presentation", "lectern.slide.add", {}),
    ],
)
def test_a_created_document_can_be_shown_edited_and_undone(
    on_screen: None, qtbot: Any, kind: str, command: str, params: dict[str, Any]
) -> None:
    """In every editor the window shows the session's own document."""
    from atboffice.control.session import get_session_manager, reset_session_manager

    reset_session_manager()
    surface = ToolSurface()
    created = surface.create_document(kind, show=True)
    assert created["session"]["has_window"] is True, created
    session = get_session_manager().require(created["session"]["session_id"])
    window = session.window
    qtbot.addWidget(window)
    try:
        assert window.document_model() is session.model
        edited = surface.execute_command(session.session_id, command, params)
        assert edited["ok"] is True, edited
        assert edited["session"]["can_undo"] is True
        # One Ctrl+Z, and nothing the person did not do is left to undo.
        window.undo()
        history = surface.history(session.session_id)
        assert history["undo"] == []
        assert [step["origin"] for step in history["redo"]] == ["agent"]
    finally:
        window.set_modified(False)
        window.close()
        reset_session_manager()


# -- export_document -----------------------------------------------------------------------


def test_a_document_exports_every_page_to_pdf(
    surface: ToolSurface, document: str, tmp_path: Path
) -> None:
    before = surface.sessions.require(document)
    state = (before.path, before.revision, before.dirty)
    target = tmp_path / "out.pdf"
    exported = surface.export_document(document, str(target))
    assert exported["files"] == [str(target)]
    assert _pdf_pages(target) >= 2
    # The open document is where and what it was.
    assert (before.path, before.revision, before.dirty) == state
    assert list(tmp_path.iterdir()) == [target]


def test_pages_become_numbered_pictures(
    surface: ToolSurface, document: str, tmp_path: Path
) -> None:
    exported = surface.export_document(document, str(tmp_path / "page.png"), options={"dpi": 72})
    names = [Path(file).name for file in exported["files"]]
    assert names[:2] == ["page-1.png", "page-2.png"]
    assert all(_ink(Path(file)) > 0 for file in exported["files"])


def test_one_page_becomes_one_picture_at_the_resolution_asked_for(
    surface: ToolSurface, document: str, tmp_path: Path
) -> None:
    target = tmp_path / "page.png"
    sizes = []
    for dpi in (72, 144):
        done = surface.export_document(
            document, str(target), options={"page": 2, "dpi": dpi}, overwrite=True
        )
        assert done["files"] == [str(target)]
        sizes.append(QImage(str(target)).width())
    assert sizes[1] == pytest.approx(2 * sizes[0], abs=2)


@pytest.mark.parametrize(
    ("options", "pages"),
    [({}, 1), ({"sheet": "second"}, 1), ({"all_sheets": True}, 2)],
)
def test_a_workbook_exports_the_sheets_asked_for(
    surface: ToolSurface, book: str, tmp_path: Path, options: dict[str, Any], pages: int
) -> None:
    target = tmp_path / "book.pdf"
    exported = surface.export_document(book, str(target), options=options)
    assert exported["ok"] is True, exported
    assert _pdf_pages(target) == pages
    assert surface.sessions.require(book).model.active_sheet_index == 0


def test_a_sheet_picture_shows_its_cells(surface: ToolSurface, book: str, tmp_path: Path) -> None:
    target = tmp_path / "sheet.png"
    assert surface.export_document(book, str(target), options={"sheet": "Second"})["ok"] is True
    assert _ink(target) > 0


def test_an_unknown_sheet_is_refused_with_the_real_ones(
    surface: ToolSurface, book: str, tmp_path: Path
) -> None:
    refused = surface.export_document(book, str(tmp_path / "x.pdf"), options={"sheet": "Nope"})
    assert refused["error"]["code"] == ERROR_INVALID_PARAMS
    assert refused["error"]["detail"]["sheets"] == ["Sheet1", "Second"]


def test_a_deck_leaves_hidden_slides_out_unless_named(
    surface: ToolSurface, deck: str, tmp_path: Path
) -> None:
    exported = surface.export_document(deck, str(tmp_path / "s.png"), options={"dpi": 72})
    assert [Path(f).name for f in exported["files"]] == ["s-1.png", "s-3.png"]
    assert _pdf_pages(Path(surface.export_document(deck, str(tmp_path / "s.pdf"))["files"][0])) == 2
    named = surface.export_document(deck, str(tmp_path / "hidden.png"), options={"page": 2})
    assert named["ok"] is True
    beyond = surface.export_document(deck, str(tmp_path / "x.png"), options={"page": 4})
    assert beyond["error"]["code"] == ERROR_INVALID_PARAMS


def test_drawing_a_deck_does_not_change_it(surface: ToolSurface, deck: str, tmp_path: Path) -> None:
    """Painting resolves inherited styles; those must not end up in the file."""
    from atboffice.modules.presentation.commands.history import snapshot_presentation

    model = surface.sessions.require(deck).model
    before = repr(snapshot_presentation(model))
    assert surface.export_document(deck, str(tmp_path / "s.pdf"))["ok"] is True
    assert repr(snapshot_presentation(model)) == before


@pytest.mark.parametrize(
    ("kind", "ext"),
    [
        ("writer", ".rtf"),
        ("writer", ".html"),
        ("writer", ".md"),
        ("writer", ".txt"),
        ("writer", ".docx"),
        ("spreadsheet", ".csv"),
        ("spreadsheet", ".tsv"),
        ("spreadsheet", ".html"),
        ("spreadsheet", ".xml"),
        ("spreadsheet", ".xlsx"),
        ("presentation", ".pptx"),
    ],
)
def test_every_editable_format_can_be_exported(
    surface: ToolSurface, tmp_path: Path, kind: str, ext: str
) -> None:
    session_id = _create(
        surface,
        kind,
        tmp_path
        / f"own{'.docx' if kind == 'writer' else '.xlsx' if kind == 'spreadsheet' else '.pptx'}",
    )
    own = surface.sessions.require(session_id).path
    target = tmp_path / f"copy{ext}"
    exported = surface.export_document(session_id, str(target))
    assert exported["ok"] is True, exported
    assert target.is_file()
    assert surface.sessions.require(session_id).path == own


def test_the_format_can_be_named_instead_of_the_extension(
    surface: ToolSurface, document: str, tmp_path: Path
) -> None:
    exported = surface.export_document(document, str(tmp_path / "report"), format="PDF")
    assert exported["files"] == [str(tmp_path / "report.pdf")]
    clash = surface.export_document(document, str(tmp_path / "report.txt"), format="pdf")
    assert clash["error"]["code"] == ERROR_INVALID_PARAMS
    neither = surface.export_document(document, str(tmp_path / "report2"))
    assert neither["error"]["code"] == ERROR_INVALID_PARAMS


def test_an_export_replaces_files_only_when_told_to(
    surface: ToolSurface, document: str, tmp_path: Path
) -> None:
    """With several pictures, one that is in the way stops all of them."""
    taken = tmp_path / "p-2.png"
    taken.write_bytes(b"precious")
    refused = surface.export_document(document, str(tmp_path / "p.png"), options={"dpi": 36})
    assert refused["error"]["code"] == ERROR_FILE_EXISTS
    assert [p.name for p in tmp_path.iterdir()] == ["p-2.png"]
    assert taken.read_bytes() == b"precious"
    done = surface.export_document(
        document, str(tmp_path / "p.png"), options={"dpi": 36}, overwrite=True
    )
    assert done["ok"] is True


def test_an_export_never_replaces_the_document_itself(surface: ToolSurface, workbook: Path) -> None:
    session_id = surface.open_document(str(workbook))["session"]["session_id"]
    refused = surface.export_document(session_id, str(workbook), overwrite=True)
    assert refused["error"]["code"] == ERROR_FILE_EXISTS


def test_a_failed_export_leaves_the_old_file(
    surface: ToolSurface, document: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.pdf"
    target.write_bytes(b"old")

    def full_disk(source: Any, scratch: Path, numbers: Any) -> None:
        scratch.write_bytes(b"half")
        raise OSError("No space left on device")

    monkeypatch.setattr("atboffice.ui.printing.page_export.write_pdf", full_disk)
    failed = surface.export_document(document, str(target), overwrite=True)
    assert "No space" in failed["error"]["message"]
    assert target.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize(
    "options", [{"dpi": 10}, {"dpi": 5000}, {"page": 0}, {"nonsense": 1}, {"page": "two"}]
)
def test_options_that_make_no_sense_are_refused(
    surface: ToolSurface, document: str, tmp_path: Path, options: dict[str, Any]
) -> None:
    refused = surface.export_document(document, str(tmp_path / "x.png"), options=options)
    assert refused["error"]["code"] == ERROR_INVALID_PARAMS
    assert list(tmp_path.iterdir()) == []


def test_an_unsupported_format_names_the_supported_ones(
    surface: ToolSurface, document: str, tmp_path: Path
) -> None:
    refused = surface.export_document(document, str(tmp_path / "x.odt"))
    assert refused["error"]["code"] == ERROR_UNSUPPORTED
    assert {"docx", "rtf", "pdf", "png"} <= set(refused["error"]["detail"]["formats"])


# -- read_document_overview ----------------------------------------------------------------


def test_the_overview_of_a_document(surface: ToolSurface, tmp_path: Path) -> None:
    source = tmp_path / "a.md"
    source.write_text("# Title\n\nBody text\n\n## Part\n\nMore\n", encoding="utf-8")
    session_id = surface.open_document(str(source))["session"]["session_id"]
    seen = surface.read_document_overview(session_id)["overview"]
    assert [(h["level"], h["text"]) for h in seen["headings"]] == [(1, "Title"), (2, "Part")]
    assert seen["paragraph_count"] >= 4
    assert seen["table_count"] == 0
    assert seen["selection"]["collapsed"] is True


def test_the_overview_of_a_workbook(surface: ToolSurface, book: str) -> None:
    surface.sessions.require(book).selection.select(1, 1, 3, 2)
    seen = surface.read_document_overview(book)["overview"]
    assert seen["sheet_count"] == 2
    assert seen["active_sheet"] == "Sheet1"
    assert [s["used_range"] for s in seen["sheets"]] == ["A1", "B2"]
    assert seen["selection"] == {
        "sheet": "Sheet1",
        "active_cell": "B2",
        "ranges": ["B2:C4"],
    }


def test_the_overview_of_a_deck(surface: ToolSurface, deck: str) -> None:
    seen = surface.read_document_overview(deck)["overview"]
    assert seen["slide_count"] == 3
    assert [s["hidden"] for s in seen["slides"]] == [False, True, False]
    assert {"title", "layout", "shape_count"} <= set(seen["slides"][0])
    assert "slide" in seen["selection"]


def test_tools_on_a_closed_session_say_so(surface: ToolSurface, tmp_path: Path) -> None:
    assert surface.read_document_overview("nope")["error"]["code"] == ERROR_NO_SESSION
    refused = surface.export_document("nope", str(tmp_path / "x.pdf"))
    assert refused["error"]["code"] == ERROR_NO_SESSION


# -- get_runtime_status and the restriction ---------------------------------------------------


def test_a_headless_process_says_what_it_is(surface: ToolSurface, document: str) -> None:
    status = surface.get_runtime_status()
    assert status["mode"] == "headless"
    assert status["session_count"] == 1
    assert status["window_count"] == 0
    assert status["restrict_to_open_documents"] is False
    assert status["version"]


def test_the_desktop_reports_its_server_without_the_token(
    surface: ToolSurface, document: str, tmp_path: Path
) -> None:
    state = LocalServerStatus(running=True, host="127.0.0.1", port=7345, token="very-secret")
    server = SimpleNamespace(restrict_to_open_documents=True, status=lambda: state)
    live = surface.with_host(LiveGuiHost(server))
    status = live.get_runtime_status()
    assert status["mode"] == "live_gui"
    assert status["server"]["url"] == "http://127.0.0.1:7345/mcp"
    assert status["restrict_to_open_documents"] is True
    assert "very-secret" not in json.dumps(status)

    refused = live.create_document("writer")
    assert refused["error"]["code"] == ERROR_PERMISSION_DENIED
    refused = live.export_document(document, str(tmp_path / "x.pdf"))
    assert refused["error"]["code"] == ERROR_PERMISSION_DENIED
    assert list(tmp_path.iterdir()) == []


# -- resources ----------------------------------------------------------------------------------


def _resource_json(contents: Any) -> dict[str, Any]:
    """The JSON of a resource, whichever shape the SDK wrapped it in."""
    items = getattr(contents, "contents", contents)
    first = next(iter(items))
    return dict(json.loads(getattr(first, "text", None) or first.content))


@requires_mcp
def test_the_server_offers_both_resources(surface: ToolSurface, book: str) -> None:
    import anyio

    server = build_server(surface)
    assert [str(r.uri) for r in anyio.run(server.list_resources)] == ["atboffice://sessions"]
    templates = anyio.run(server.list_resource_templates)
    uri = getattr(templates[0], "uri_template", None) or templates[0].uriTemplate
    assert uri == "atboffice://session/{session_id}/overview"

    listed = _resource_json(anyio.run(server.read_resource, "atboffice://sessions"))
    assert listed == surface.list_sessions()
    overview = _resource_json(
        anyio.run(server.read_resource, f"atboffice://session/{book}/overview")
    )
    assert overview["overview"]["active_sheet"] == "Sheet1"


# -- a real headless process -----------------------------------------------------------------------


@pytest.fixture
def client() -> Iterator[Any]:
    """``atboffice --mcp --headless`` as a client runs it: one request, one answer."""
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    process = subprocess.Popen(
        [sys.executable, "-m", "atboffice", "--mcp", "--headless"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    assert process.stdin is not None and process.stdout is not None
    stdin, stdout = process.stdin, process.stdout
    ids = iter(range(1, 1000))

    def send(message: dict[str, Any]) -> None:
        stdin.write(json.dumps(message).encode() + b"\n")
        stdin.flush()

    def ask(method: str, **params: Any) -> dict[str, Any]:
        number = next(ids)
        send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        while True:
            answer = json.loads(stdout.readline())
            if answer.get("id") == number:
                return dict(answer["result"])

    def tool(name: str, /, **arguments: Any) -> dict[str, Any]:
        answer = ask("tools/call", name=name, arguments=arguments)
        return dict(json.loads(answer["content"][0]["text"]))

    ask(
        "initialize",
        protocolVersion="2025-06-18",
        capabilities={},
        clientInfo={"name": "tests", "version": "1"},
    )
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    yield tool
    stdin.close()
    assert process.wait(timeout=30) == 0


@requires_mcp
def test_a_headless_process_draws_all_three_kinds(client: Any, tmp_path: Path) -> None:
    """Tools arrive on worker threads there, and widgets must not notice."""
    for kind in ("writer", "spreadsheet", "presentation"):
        created = client("create_document", kind=kind)
        session_id = created["session"]["session_id"]
        if kind == "spreadsheet":
            client(
                "execute_command",
                session_id=session_id,
                name="ledger.cell.set_values",
                params={"range": "A1", "values": [["x"]]},
            )
        for ext in ("pdf", "png"):
            target = tmp_path / f"{kind}.{ext}"
            done = client("export_document", session_id=session_id, target_path=str(target))
            assert done["ok"] is True, done
            assert target.stat().st_size > 0
    assert client("get_runtime_status")["mode"] == "headless"
    assert client("show_document", session_id=session_id)["error"]["code"] == "no_gui"
