# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

# tests/test_build_common.py
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.build import common
from scripts.build.common import (
    EXPORT_MODULES,
    check_mcp_server,
    ensure_clean_dir,
    get_app_version,
    get_artifact_name,
    get_base_nuitka_args,
    get_mcp_include_args,
    get_nuitka_entry_script,
    get_nuitka_env,
    get_project_root,
    get_qt_translation_include_args,
)


def test_get_project_root():
    root = get_project_root()
    assert (root / "pyproject.toml").exists()


def test_get_app_version():
    ver = get_app_version()
    assert isinstance(ver, str)
    assert len(ver.split(".")) >= 2


def test_get_artifact_name():
    name = get_artifact_name("macos", "arm64", "dmg", version="1.0.0")
    assert name == "ATBOffice-1.0.0-macos-arm64.dmg"


def test_get_artifact_name_strips_tag_prefix():
    assert get_artifact_name("linux", "x86_64", "AppImage", version="v0.2.0") == (
        "ATBOffice-0.2.0-linux-x86_64.AppImage"
    )
    # Test tags keep their full name so pre-release assets stay distinguishable.
    assert get_artifact_name("windows", "x64", "zip", version="test0.2.0") == (
        "ATBOffice-test0.2.0-windows-x64.zip"
    )


def test_get_base_nuitka_args(tmp_path):
    args = get_base_nuitka_args(tmp_path)
    assert "--standalone" in args
    assert "--enable-plugin=pyside6" in args
    assert "--include-package-data=atboffice" in args
    qt_qm_args = get_qt_translation_include_args()
    assert any("qtbase_zh_CN.qm=PySide6/Qt/translations/qtbase_zh_CN.qm" in a for a in qt_qm_args)
    for qm_arg in qt_qm_args:
        assert qm_arg in args

    entry_script = get_nuitka_entry_script()
    assert Path(args[-1]) == entry_script
    assert entry_script.name == "atboffice_launcher.py"
    assert not entry_script.is_relative_to(get_project_root() / "src" / "atboffice")
    assert not (entry_script.parent / "platform").exists()
    assert not (entry_script.parent / "platform.py").exists()
    assert not (entry_script.parent / "__init__.py").exists()


def test_nuitka_entry_dir_does_not_shadow_stdlib_platform():
    entry_script = get_nuitka_entry_script()
    src_dir = get_project_root() / "src"
    code = (
        "import sys; "
        f"sys.path.insert(0, {str(src_dir)!r}); "
        f"sys.path.insert(0, {str(entry_script.parent)!r}); "
        "import platform, uuid, atboffice.__main__; "
        "assert hasattr(platform, 'system'), f'shadowed: {platform.__file__}'"
    )
    subprocess.run([sys.executable, "-I", "-c", code], check=True)


def test_get_nuitka_env():
    env = get_nuitka_env()
    root = get_project_root()
    assert "PYTHONPATH" in env
    assert str(root / "src") in env["PYTHONPATH"]


def test_ensure_clean_dir(tmp_path):
    target = tmp_path / "subdir"
    target.mkdir()
    (target / "dummy.txt").write_text("dummy")
    ensure_clean_dir(target)
    assert target.exists()
    assert list(target.iterdir()) == []


def test_the_mcp_server_is_compiled_in(tmp_path):
    """uvicorn and anyio pick modules by name, so Nuitka must be told about them."""
    pytest.importorskip("mcp")
    args = get_base_nuitka_args(tmp_path)
    for package in ("mcp", "uvicorn", "starlette", "anyio", "pydantic"):
        assert f"--include-package={package}" in args
    # The SDK talks HTTP through one of the two, whichever it depends on.
    assert {"--include-package=httpx", "--include-package=httpx2"} & set(args)
    for arg in args:
        if arg.startswith("--include-package="):
            assert importlib.util.find_spec(arg.split("=", 1)[1]) is not None, arg


def test_modules_looked_up_by_name_are_compiled_in():
    """The list in the build script is the one the exporter uses."""
    from atboffice.control.export import PAGE_SOURCES, PAGE_WRITERS

    used = {dotted.partition(":")[0] for dotted in PAGE_SOURCES.values()} | {PAGE_WRITERS}
    assert set(EXPORT_MODULES) == used
    assert {f"--include-module={module}" for module in used} <= set(get_mcp_include_args())


def test_a_build_without_the_extra_says_so(monkeypatch, capsys):
    monkeypatch.setattr(common.importlib.util, "find_spec", lambda name: None)
    args = get_mcp_include_args()
    assert not any(arg.startswith("--include-package=") for arg in args)
    assert ".[mcp]" in capsys.readouterr().err


def test_a_build_whose_mcp_server_does_not_answer_is_refused(tmp_path):
    broken = tmp_path / "broken.exe"
    with pytest.raises(RuntimeError, match="does not work as an MCP server"):
        check_mcp_server(broken)
