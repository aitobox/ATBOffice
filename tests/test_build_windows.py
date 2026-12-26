# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

# tests/test_build_windows.py
import zipfile
from unittest.mock import MagicMock, patch

import pytest

from scripts.build.build_windows import (
    _resolve_windows_version,
    build_windows,
    package_portable_zip,
    run_nuitka_build,
)


def test_resolve_windows_version():
    assert _resolve_windows_version("v0.5.0") == "0.5.0"
    assert _resolve_windows_version("0.5.0") == "0.5.0"
    assert _resolve_windows_version("1.2.3.4") == "1.2.3.4"

    with patch("scripts.build.build_windows.get_app_version", return_value="0.5.0"):
        assert _resolve_windows_version("test1.0.0") == "0.5.0"
        assert _resolve_windows_version("test-rc1") == "0.5.0"
        assert _resolve_windows_version("v0.5.0-rc1") == "0.5.0"
        assert _resolve_windows_version("1.70000.0") == "0.5.0"
        assert _resolve_windows_version("1.2.3.4.5") == "0.5.0"
        assert _resolve_windows_version(None) == "0.5.0"

    with patch("scripts.build.build_windows.get_app_version", return_value="invalid"):
        assert _resolve_windows_version("test1.0.0") == "0.1.0"
        assert _resolve_windows_version(None) == "0.1.0"


def test_run_nuitka_build_passes_windows_icon_and_metadata(tmp_path):
    default_dir = tmp_path / "default"
    default_dir.mkdir()
    with (
        patch("scripts.build.build_windows.get_app_version", return_value="0.4.0"),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = MagicMock(returncode=0)
        (default_dir / "__main__.dist").mkdir()
        (default_dir / "__main__.dist" / "__main__.exe").write_text("dummy exe")

        dist_dir = run_nuitka_build(default_dir)

    cmd = mock_run.call_args.args[0]
    icon_flags = [arg for arg in cmd if arg.startswith("--windows-icon-from-ico=")]
    assert len(icon_flags) == 1
    assert icon_flags[0].endswith("atboffice.ico")
    assert "--windows-product-name=ATBOffice" in cmd
    # Uses the pipes an MCP client starts it with, and opens no console of its own.
    assert "--windows-console-mode=attach" in cmd
    assert "--windows-console-mode=disable" not in cmd
    assert "--windows-company-name=ATBOffice" in cmd
    assert "--windows-file-description=ATBOffice Suite" in cmd
    assert "--windows-product-version=0.4.0" in cmd
    assert "--windows-file-version=0.4.0" in cmd
    assert (dist_dir / "atboffice.exe").exists()

    explicit_dir = tmp_path / "explicit"
    explicit_dir.mkdir()
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)
        (explicit_dir / "__main__.dist").mkdir()
        (explicit_dir / "__main__.dist" / "__main__.exe").write_text("dummy exe")

        run_nuitka_build(explicit_dir, version="v0.5.0")

    explicit_cmd = mock_run.call_args.args[0]
    assert "--windows-product-version=0.5.0" in explicit_cmd
    assert "--windows-file-version=0.5.0" in explicit_cmd

    launcher_dir = tmp_path / "launcher"
    launcher_dir.mkdir()
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)
        (launcher_dir / "atboffice_launcher.dist").mkdir()
        (launcher_dir / "atboffice_launcher.dist" / "atboffice_launcher.exe").write_text(
            "dummy exe"
        )

        launcher_dist = run_nuitka_build(launcher_dir, version="v0.5.0")

    assert launcher_dist == launcher_dir / "atboffice_launcher.dist"
    assert (launcher_dist / "atboffice.exe").is_file()
    assert not (launcher_dist / "atboffice_launcher.exe").exists()


def test_package_portable_zip(tmp_path):
    dist_dir = tmp_path / "atboffice.dist"
    dist_dir.mkdir()
    (dist_dir / "atboffice.exe").write_text("dummy exe")

    zip_path = tmp_path / "out" / "ATBOffice-windows-x64.zip"
    package_portable_zip(dist_dir, zip_path)

    assert zip_path.exists()
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        assert any(name.endswith("atboffice.exe") for name in names)
        # Ensure all entries use POSIX forward slashes, never backslashes
        assert all("\\" not in name for name in names)


@patch("subprocess.run")
def test_build_windows_creates_zip(mock_run, tmp_path):
    mock_run.return_value = MagicMock(returncode=0)

    with patch("scripts.build.build_windows.run_nuitka_build", return_value=tmp_path / "dist"):
        (tmp_path / "dist").mkdir()
        (tmp_path / "dist" / "atboffice.exe").write_text("dummy exe")
        zip_path = build_windows(output_dir=tmp_path)
        assert zip_path.name.endswith(".zip")
        assert "windows-x64" in zip_path.name
        assert zip_path.exists()


def test_build_windows_passes_version_to_nuitka_build(tmp_path):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "atboffice.exe").write_text("dummy exe")

    with patch(
        "scripts.build.build_windows.run_nuitka_build", return_value=dist_dir
    ) as mock_nuitka:
        zip_path = build_windows(output_dir=tmp_path, version="v0.5.0")

    mock_nuitka.assert_called_once_with(tmp_path / "nuitka_windows", version="v0.5.0")
    assert zip_path.name == "ATBOffice-0.5.0-windows-x64.zip"
    assert zip_path.exists()


def test_a_release_build_checks_the_mcp_server_before_packaging(tmp_path):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "atboffice.exe").write_text("dummy exe")
    with (
        patch("scripts.build.build_windows.run_nuitka_build", return_value=dist_dir),
        patch("scripts.build.build_windows.check_mcp_server") as check,
    ):
        build_windows(output_dir=tmp_path / "plain")
        check.assert_not_called()
        build_windows(output_dir=tmp_path / "checked", check_mcp=True)
        check.assert_called_once_with(dist_dir / "atboffice.exe")
        check.side_effect = RuntimeError("no answer")
        with pytest.raises(RuntimeError):
            build_windows(output_dir=tmp_path / "broken", check_mcp=True)
    assert not list((tmp_path / "broken").glob("*.zip"))
