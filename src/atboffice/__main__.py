# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Command-line entry point for ATBOffice suite and module launchers."""

from __future__ import annotations

import sys
from typing import Any

from atboffice import __version__

__all__ = [
    "main",
    "main_lectern",
    "main_ledger",
    "main_quire",
    "parse_cli_args",
    "parse_diagnostic_args",
]


def parse_diagnostic_args(args: list[str]) -> tuple[dict[str, Any], list[str]]:
    """Extract diagnostic-related flags, leaving core application args intact.

    Args:
        args: List of command-line arguments.

    Returns:
        tuple[dict[str, Any], list[str]]: Diagnostic options dict and filtered args.
    """
    diag_opts: dict[str, Any] = {
        "diagnostics": False,
        "crash_log": None,
        "simulate_crash": None,
        "replay_action": None,
        "replay_iterations": 1,
    }
    remaining: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--diagnostics":
            diag_opts["diagnostics"] = True
            i += 1
        elif arg == "--crash-log" and i + 1 < len(args):
            diag_opts["crash_log"] = args[i + 1]
            diag_opts["diagnostics"] = True
            i += 2
        elif arg.startswith("--crash-log="):
            diag_opts["crash_log"] = arg.split("=", 1)[1]
            diag_opts["diagnostics"] = True
            i += 1
        elif arg == "--simulate-crash" and i + 1 < len(args):
            diag_opts["simulate_crash"] = args[i + 1]
            i += 2
        elif arg.startswith("--simulate-crash="):
            diag_opts["simulate_crash"] = arg.split("=", 1)[1]
            i += 1
        elif arg == "--replay-action" and i + 1 < len(args):
            diag_opts["replay_action"] = args[i + 1]
            i += 2
        elif arg.startswith("--replay-action="):
            diag_opts["replay_action"] = arg.split("=", 1)[1]
            i += 1
        elif arg == "--replay-iterations" and i + 1 < len(args):
            diag_opts["replay_iterations"] = int(args[i + 1])
            i += 2
        elif arg.startswith("--replay-iterations="):
            diag_opts["replay_iterations"] = int(arg.split("=", 1)[1])
            i += 1
        else:
            remaining.append(arg)
            i += 1
    return diag_opts, remaining


def parse_cli_args(args: list[str]) -> tuple[str, str | None]:
    """Parse command line arguments into an action and optional document path.

    Args:
        args: List of command-line arguments (typically sys.argv[1:] or sub-arguments).

    Returns:
        tuple[str, str | None]: (action, path) where action is one of:
            'start_center', 'quire', 'ledger', 'lectern', 'file', 'version', 'help'.
    """
    if not args:
        return "start_center", None

    # Strip executable name if caller passed raw sys.argv
    normalized = list(args)
    first_item = normalized[0].strip()
    first_lower = first_item.lower()
    if first_lower in ("atboffice", "atboffice.py", "__main__.py") or first_lower.endswith(
        ("/atboffice", "\\atboffice", ".py")
    ):
        normalized = normalized[1:]

    if not normalized:
        return "start_center", None

    token = normalized[0].strip()

    if token in ("-s", "--start-center"):
        return "start_center", None

    if token in ("-v", "--version"):
        return "version", None

    if token in ("-h", "--help"):
        return "help", None

    if token == "--smoke-test":
        return "smoke_test", None

    subcommands: dict[str, str] = {
        "quire": "quire",
        "--quire": "quire",
        "ledger": "ledger",
        "--ledger": "ledger",
        "lectern": "lectern",
        "--lectern": "lectern",
    }

    if token in subcommands:
        action = subcommands[token]
        path: str | None = None
        for item in normalized[1:]:
            val = item.strip()
            if val and not val.startswith("-"):
                path = val
                break
        return action, path

    # If argument starts with '-' but wasn't recognized as a known option, fallback to start center
    if token.startswith("-"):
        return "start_center", None

    # Non-flag positional argument is treated as a direct file path
    return "file", token


#: Serve documents to an MCP client over stdio instead of opening the GUI.
MCP_FLAG = "--mcp"


def wants_mcp(args: list[str]) -> bool:
    """Whether the command line asks for the MCP server rather than the GUI.

    An editor subcommand comes first when there is one, and it opens a window.
    """
    editors = ("quire", "--quire", "ledger", "--ledger", "lectern", "--lectern")
    return MCP_FLAG in args and args[0].strip() not in editors


def _application_args(raw_argv: list[str], *, from_process: bool) -> list[str]:
    """The arguments after the program name, if ``raw_argv`` starts with one."""
    if from_process:
        return raw_argv[1:]
    # Check if caller provided full argv with script/binary name at index 0
    if raw_argv:
        first_lower = raw_argv[0].lower()
        if first_lower in ("atboffice", "atboffice.py", "__main__.py") or first_lower.endswith(
            ("/atboffice", "\\atboffice", ".py")
        ):
            return raw_argv[1:]
    return raw_argv


def main(argv: list[str] | None = None, exec_app: bool = True) -> int:
    """Start the ATBOffice desktop application.

    Args:
        argv: Command-line arguments. If None, sys.argv is used.
        exec_app: If True, execute the Qt event loop via app.exec().

    Returns:
        Exit code (0 for success).
    """
    raw_argv = argv if argv is not None else sys.argv
    cli_args = _application_args(raw_argv, from_process=argv is None)
    if wants_mcp(cli_args):
        # Before any Qt import: an MCP client starts this as a subprocess and
        # must never get a window, and the bridge runs without Qt altogether.
        from atboffice.mcp.cli import run_mcp_cli

        return run_mcp_cli([arg for arg in cli_args if arg != MCP_FLAG])

    from atboffice.core.app import create_application
    from atboffice.core.window_manager import WindowManager

    app = create_application(raw_argv)
    from atboffice.core.settings import get_app_settings

    get_app_settings().apply_startup_settings()
    win_mgr = WindowManager.get_instance()

    diag_opts, filtered_args = parse_diagnostic_args(cli_args)
    if diag_opts["diagnostics"]:
        from atboffice.core.diagnostics import CrashDiagnostics

        diagnostics = CrashDiagnostics(diag_opts["crash_log"])
        diagnostics.enable()
    else:
        from atboffice.core.diagnostics import install_default_crash_handler

        install_default_crash_handler()

    from atboffice.core.diagnostics import record_action, record_document_sha

    if diag_opts["simulate_crash"]:
        crash_type = diag_opts["simulate_crash"]
        record_action("simulate_crash", "cli", {"crash_type": crash_type})
        if crash_type == "segfault":
            import ctypes

            ctypes.string_at(0)
        elif crash_type == "exception":
            raise RuntimeError("Simulated unhandled exception for crash diagnostics baseline")

    action, path = parse_cli_args(filtered_args)
    record_action("cli_action", "cli", {"action": action, "path": str(path) if path else None})
    if path:
        record_document_sha(path, label="cli_target_doc")

    if action == "version":
        print(f"ATBOffice {__version__}")
        return 0

    if action == "help":
        print("Usage: atboffice [quire|ledger|lectern] [file] [-s|--start-center]")
        print("       atboffice --mcp [--headless] [--log-level LEVEL] [file ...]")
        return 0

    if action == "smoke_test":
        from pathlib import Path

        import certifi
        import lxml.etree  # noqa: F401
        import msoffcrypto  # noqa: F401
        import requests  # noqa: F401
        import xlrd  # noqa: F401

        from atboffice.resources.icons import get_app_icon

        if not Path(certifi.where()).is_file():
            raise RuntimeError(f"certifi CA bundle missing: {certifi.where()}")
        if get_app_icon().isNull():
            raise RuntimeError("ATBOffice application icon failed to load")

        print(f"ATBOffice {__version__} smoke-test OK")
        return 0

    window: Any
    if action == "quire":
        window = win_mgr.open_quire(path)
    elif action == "ledger":
        window = win_mgr.open_ledger(path)
    elif action == "lectern":
        window = win_mgr.open_lectern(path)
    elif action == "file" and path:
        window = win_mgr.open_file_auto(path)
    else:
        start_beh = get_app_settings().get_value("general/start_behavior", "start_center")
        if start_beh == "new_doc":
            window = win_mgr.open_quire()
        else:
            window = win_mgr.show_start_center()

    if window is None:
        # The requested file failed to open (the user has already seen why), so fall
        # back to the Start Center instead of leaving no window at all.
        window = win_mgr.show_start_center()

    app.register_main_window(window)

    if diag_opts["replay_action"]:
        action_name = diag_opts["replay_action"]
        from PySide6.QtCore import QEvent, QPoint, Qt
        from PySide6.QtGui import QMouseEvent

        from atboffice.core.diagnostics import drain_event_loop

        drain_event_loop(2)
        if action_name == "switch_windows":
            win2 = win_mgr.open_ledger() if action != "ledger" else win_mgr.open_quire()
            drain_event_loop(2)
            window.activateWindow()
            drain_event_loop(2)
            win2.activateWindow()
            drain_event_loop(2)
            win2.close()
            window.close()
        elif action_name == "hover_canvas":
            central = window.centralWidget() if hasattr(window, "centralWidget") else None
            if central is not None:
                move_ev = QMouseEvent(
                    QEvent.Type.MouseMove,
                    QPoint(50, 50),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
                app.sendEvent(central, move_ev)
            drain_event_loop(2)
            window.close()
        elif action_name == "stress_interaction":
            iterations = diag_opts.get("replay_iterations") or 100
            central = window.centralWidget() if hasattr(window, "centralWidget") else None
            for idx in range(iterations):
                if central is not None:
                    x = 50 + (idx % 20) * 10
                    y = 50 + (idx % 15) * 10
                    move_ev = QMouseEvent(
                        QEvent.Type.MouseMove,
                        QPoint(x, y),
                        Qt.MouseButton.NoButton,
                        Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier,
                    )
                    app.sendEvent(central, move_ev)
                drain_event_loop(1)
            window.close()
        elif action_name == "dialog_lifecycle":
            record_action("dialog_lifecycle", "replay")
            from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout

            dlg = QDialog(window)
            dlg.setWindowTitle("Lifecycle Dialog")
            dlg_layout = QVBoxLayout(dlg)
            dlg_layout.addWidget(QLabel("Testing dialog lifecycle"))
            dlg.show()
            drain_event_loop(2)
            dlg.close()
            drain_event_loop(2)
            window.close()
        elif action_name == "open_during_edit":
            if hasattr(window, "set_modified"):
                window.set_modified(True)
            record_action("modify_document", "replay")
            drain_event_loop(2)
            win2 = win_mgr.open_quire() if action != "quire" else win_mgr.open_ledger()
            drain_event_loop(2)
            win2.activateWindow()
            drain_event_loop(2)
            win2.close()
            if hasattr(window, "set_modified"):
                window.set_modified(False)
            window.close()
        elif action_name == "switch_views":
            record_action("switch_views", "replay")
            if hasattr(window, "spreadsheet_view") and window.spreadsheet_view is not None:
                sv = window.spreadsheet_view
                sv.set_view_mode("page_break", prompt_welcome=False)
                drain_event_loop(2)
                sv.set_view_mode("normal", prompt_welcome=False)
                drain_event_loop(2)
                if len(sv.workbook.sheets) > 1:
                    sv.set_active_sheet_index(1)
                    drain_event_loop(2)
                    sv.set_active_sheet_index(0)
            drain_event_loop(2)
            window.close()
        elif action_name == "modal_menu_dialog":
            record_action("modal_menu_dialog", "replay")
            from PySide6.QtWidgets import QDialog, QLabel, QMenu, QVBoxLayout

            dlg = QDialog(window)
            dlg.setWindowTitle("Modal Replay Dialog")
            dlg_layout = QVBoxLayout(dlg)
            dlg_layout.addWidget(QLabel("Testing modal menu dialog"))
            dlg.show()
            drain_event_loop(2)
            dlg.close()

            central = window.centralWidget() if hasattr(window, "centralWidget") else None
            if central is not None:
                menu = QMenu(central)
                menu.addAction("Test Action")
                menu.popup(QPoint(100, 100))
                drain_event_loop(2)
                menu.close()
            drain_event_loop(2)
            window.close()
        elif action_name == "drag_cancel_lifecycle":
            record_action("drag_cancel_lifecycle", "replay")
            if hasattr(window, "spreadsheet_view") and window.spreadsheet_view is not None:
                grid = window.spreadsheet_view.grid
                press_ev = QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPoint(100, 100),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
                app.sendEvent(grid.viewport(), press_ev)
                drain_event_loop(1)
                move_ev = QMouseEvent(
                    QEvent.Type.MouseMove,
                    QPoint(150, 150),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
                app.sendEvent(grid.viewport(), move_ev)
                drain_event_loop(1)
                grid.cancel_drag(why="api")
                drain_event_loop(2)
            window.close()
        else:
            window.close()

        win_mgr.quit_application()
        drain_event_loop(5)
        return 0

    if not exec_app:
        return 0

    from atboffice.mcp.lifecycle import auto_start

    auto_start()

    try:
        return app.exec()
    finally:
        from atboffice.core.diagnostics import drain_event_loop

        drain_event_loop()


def main_quire(argv: list[str] | None = None, exec_app: bool = True) -> int:
    """Convenience CLI entry point for the Quire word processor.

    Prepends ['quire'] subcommand and invokes main().
    """
    args = argv if argv is not None else sys.argv[1:]
    # Strip binary name if present in custom argv
    if args and (
        args[0] in ("atboffice-quire", "quire")
        or args[0].endswith((".py", "/atboffice-quire", "\\atboffice-quire"))
    ):
        args = args[1:]

    forward_args = args if (args and args[0] in ("quire", "--quire")) else ["quire", *args]
    return main(forward_args, exec_app=exec_app)


def main_ledger(argv: list[str] | None = None, exec_app: bool = True) -> int:
    """Convenience CLI entry point for the Ledger spreadsheet.

    Prepends ['ledger'] subcommand and invokes main().
    """
    args = argv if argv is not None else sys.argv[1:]
    if args and (
        args[0] in ("atboffice-ledger", "ledger")
        or args[0].endswith((".py", "/atboffice-ledger", "\\atboffice-ledger"))
    ):
        args = args[1:]

    forward_args = args if (args and args[0] in ("ledger", "--ledger")) else ["ledger", *args]
    return main(forward_args, exec_app=exec_app)


def main_lectern(argv: list[str] | None = None, exec_app: bool = True) -> int:
    """Convenience CLI entry point for the Lectern presentation tool.

    Prepends ['lectern'] subcommand and invokes main().
    """
    args = argv if argv is not None else sys.argv[1:]
    if args and (
        args[0] in ("atboffice-lectern", "lectern")
        or args[0].endswith((".py", "/atboffice-lectern", "\\atboffice-lectern"))
    ):
        args = args[1:]

    forward_args = args if (args and args[0] in ("lectern", "--lectern")) else ["lectern", *args]
    return main(forward_args, exec_app=exec_app)


if __name__ == "__main__":
    raise SystemExit(main())
