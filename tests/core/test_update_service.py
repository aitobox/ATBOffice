# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unit tests for cross-platform UpdateService, UpdateDialog install flow, and CI manifest."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import threading
import time
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests
import shiboken6
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.core import update_service as us
from atboffice.core import updater
from atboffice.core.update_service import (
    InstallResult,
    UpdateCancelledError,
    UpdateChecksumError,
    UpdateConfig,
    UpdateEnvironmentError,
    UpdateError,
    UpdateInfo,
    UpdatePermissionError,
    UpdateService,
    compare_versions,
    detect_platform_key,
    platform_lookup_candidates,
)
from atboffice.core.updater import VersionInfo, finalize_update_restart, format_update_error
from atboffice.ui.dialogs.update_dialog import UpdateDialog
from scripts.ci import generate_latest_json


def _make_config(**overrides) -> UpdateConfig:
    defaults = {
        "repo": "aitobox/ATBOffice",
        "app_name": "ATBOffice",
        "current_version": "0.9.0",
        "executable_name": "atboffice.exe",
    }
    defaults.update(overrides)
    return UpdateConfig(**defaults)


def _make_streaming_response(payload: bytes) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.headers = {"Content-Length": str(len(payload))}
    mid = max(1, len(payload) // 2)
    resp.iter_content.return_value = [payload[:mid], payload[mid:]]
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = None
    return resp


def _build_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _non_mas_default(monkeypatch):
    """Ensure tests default to direct (non-MAS) builds unless explicitly testing MAS."""
    monkeypatch.setattr(us, "is_mas_build", lambda: False)
    monkeypatch.setattr("atboffice.core.distribution.is_mas_build", lambda: False)


# ---------------------------------------------------------------------------
# 1. Version Comparison & Platform Key Resolution
# ---------------------------------------------------------------------------


def test_version_comparison_and_platform_keys():
    assert compare_versions("0.9.0", "1.0.0") == 1
    assert compare_versions("v0.9.0", "0.10.0") == 1
    assert compare_versions("0.9.0-beta.1", "0.9.0") == 1
    assert compare_versions("1.2.3", "v1.2.3") == 0
    assert compare_versions("2.0.0", "1.9.9") == -1

    assert detect_platform_key("Darwin", "arm64") == "darwin-aarch64"
    assert detect_platform_key("Darwin", "x86_64") == "darwin-x86_64"
    assert detect_platform_key("Linux", "x86_64") == "linux-x86_64"
    assert detect_platform_key("Linux", "aarch64") == "linux-aarch64"
    assert detect_platform_key("Windows", "AMD64") == "windows-x86_64"
    assert detect_platform_key("Windows", "ARM64") == "windows-aarch64"

    assert platform_lookup_candidates("darwin-aarch64") == ("darwin-aarch64", "darwin-universal")
    assert platform_lookup_candidates("windows-aarch64") == ("windows-aarch64", "windows-x86_64")
    assert platform_lookup_candidates("linux-x86_64") == ("linux-x86_64",)


# ---------------------------------------------------------------------------
# 2. Manifest Checking (latest.json)
# ---------------------------------------------------------------------------


def test_check_for_updates_has_newer():
    service = UpdateService(_make_config(current_version="0.9.0"))
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "version": "1.0.0",
        "notes": "### Highlights\n- Cross-platform updater",
        "pub_date": "2026-12-14T08:00:00.000Z",
        "platforms": {
            "linux-x86_64": {
                "checksum": "deadbeef" * 8,
                "url": "https://github.com/aitobox/ATBOffice/releases/download/v1.0.0/ATBOffice-1.0.0-linux-x86_64.AppImage",
                "format": "appimage",
            }
        },
    }

    with (
        patch.object(service, "_get_platform_key", return_value="linux-x86_64"),
        patch("atboffice.core.update_service.requests.get", return_value=mock_resp),
    ):
        info = service.check_for_updates()

    assert info is not None
    assert info.version == "1.0.0"
    assert info.package_format == "appimage"
    assert info.checksum == "deadbeef" * 8
    assert info.html_url == "https://github.com/aitobox/ATBOffice/releases/tag/v1.0.0"


def test_check_for_updates_already_latest():
    service = UpdateService(_make_config(current_version="1.0.0"))
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"version": "1.0.0", "platforms": {}}

    with patch("atboffice.core.update_service.requests.get", return_value=mock_resp):
        assert service.check_for_updates() is None


def test_check_for_updates_http_error_shows_canonical_url():
    service = UpdateService(_make_config())
    fake_resp = MagicMock(status_code=404, reason="Not Found")
    http_err = requests.HTTPError(
        "404 for https://objects.githubusercontent.com/secret-redirect",
        response=fake_resp,
    )
    mock_resp = MagicMock()
    mock_resp.raise_for_status.side_effect = http_err

    with (
        patch("atboffice.core.update_service.requests.get", return_value=mock_resp),
        pytest.raises(requests.HTTPError) as exc_info,
    ):
        service.check_for_updates()

    assert service.latest_json_url in str(exc_info.value)
    assert "secret-redirect" not in str(exc_info.value)


def test_check_for_updates_windows_arm64_fallback_and_proxy():
    proxy_dict = {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}
    service = UpdateService(_make_config(proxy_provider=lambda: proxy_dict))
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "version": "1.1.0",
        "platforms": {
            "windows-x86_64": {
                "checksum": "abc123",
                "url": "https://github.com/aitobox/ATBOffice/releases/download/v1.1.0/ATBOffice-1.1.0-windows-x64.zip",
            }
        },
    }

    with (
        patch.object(service, "_get_platform_key", return_value="windows-aarch64"),
        patch("atboffice.core.update_service.requests.get", return_value=mock_resp) as mock_get,
    ):
        info = service.check_for_updates()

    assert info is not None
    assert info.platform_key == "windows-x86_64"
    assert info.package_format == "zip"
    assert mock_get.call_args.kwargs["proxies"] == proxy_dict


def test_check_for_updates_rejects_pkg_format_and_mas_builds(monkeypatch):
    service = UpdateService(_make_config(current_version="0.9.0"))

    # Even if a manifest erroneously pointed to a .pkg, UpdateService refuses it.
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "version": "1.0.0",
        "platforms": {
            "darwin-aarch64": {
                "checksum": "abc123",
                "url": "https://github.com/aitobox/ATBOffice/releases/download/v1.0.0/ATBOffice-1.0.0-macos-arm64-mas.pkg",
                "format": "pkg",
            }
        },
    }
    with (
        patch.object(service, "_get_platform_key", return_value="darwin-aarch64"),
        patch("atboffice.core.update_service.requests.get", return_value=mock_resp),
        pytest.raises(UpdateError, match="Unsupported update package format"),
    ):
        service.check_for_updates()

    with pytest.raises(UpdateError, match="Unsupported update package format"):
        service.preflight_check("pkg")

    # MAS build: check_for_updates no-ops without network call; preflight refuses.
    monkeypatch.setattr(us, "is_mas_build", lambda: True)
    with patch("atboffice.core.update_service.requests.get") as mock_get:
        assert service.check_for_updates() is None
    mock_get.assert_not_called()

    with pytest.raises(UpdateEnvironmentError, match="Mac App Store"):
        service.preflight_check("dmg")


# ---------------------------------------------------------------------------
# 3. Checksum Verification & Cancellation
# ---------------------------------------------------------------------------


def test_checksum_mismatch_raises_and_preserves_existing_file(tmp_path):
    appimage = tmp_path / "ATBOffice.AppImage"
    appimage.write_bytes(b"old binary")
    service = UpdateService(_make_config())
    info = UpdateInfo(
        version="1.0.0",
        notes="",
        pub_date="",
        checksum="0" * 64,
        download_url="https://example.com/ATBOffice-1.0.0-linux-x86_64.AppImage",
        platform_key="linux-x86_64",
        package_format="appimage",
    )

    progress_events: list[tuple[int, int]] = []
    with (
        patch.dict("os.environ", {"APPIMAGE": str(appimage)}),
        patch(
            "atboffice.core.update_service.requests.get",
            return_value=_make_streaming_response(b"tampered payload"),
        ),
        pytest.raises(UpdateChecksumError, match="Checksum mismatch"),
    ):
        service.download_and_install(info, on_progress=lambda d, t: progress_events.append((d, t)))

    assert len(progress_events) > 0
    assert appimage.read_bytes() == b"old binary"


def test_download_cancellation_raises_and_cleans_up(tmp_path):
    appimage = tmp_path / "ATBOffice.AppImage"
    appimage.write_bytes(b"old binary")
    service = UpdateService(_make_config())
    info = UpdateInfo(
        version="1.0.0",
        notes="",
        pub_date="",
        checksum="0" * 64,
        download_url="https://example.com/ATBOffice-1.0.0-linux-x86_64.AppImage",
        platform_key="linux-x86_64",
        package_format="appimage",
    )

    with (
        patch.dict("os.environ", {"APPIMAGE": str(appimage)}),
        patch(
            "atboffice.core.update_service.requests.get",
            return_value=_make_streaming_response(b"payload-chunks"),
        ),
        pytest.raises(UpdateCancelledError),
    ):
        service.download_and_install(info, cancel_check=lambda: True)

    assert appimage.read_bytes() == b"old binary"


# ---------------------------------------------------------------------------
# 4. macOS (.dmg) Installer Tests
# ---------------------------------------------------------------------------


def test_macos_dmg_install_success(tmp_path):
    service = UpdateService(_make_config())
    payload = b"mock-dmg-bytes"
    sha = hashlib.sha256(payload).hexdigest()
    info = UpdateInfo(
        version="1.0.0",
        notes="",
        pub_date="",
        checksum=sha,
        download_url="https://example.com/ATBOffice-1.0.0-macos-arm64.dmg",
        platform_key="darwin-aarch64",
        package_format="dmg",
    )

    apps_dir = tmp_path / "Applications"
    apps_dir.mkdir()
    target_app = apps_dir / "ATBOffice.app"
    target_app.mkdir()

    mount_dir = tmp_path / "mnt"
    mount_dir.mkdir()
    (mount_dir / "ATBOffice.app").mkdir()

    commands: list[list[str]] = []
    statuses: list[str] = []

    def fake_run(cmd, *args, **kwargs):
        commands.append(cmd)
        return MagicMock(returncode=0, stdout="", stderr="")

    with (
        patch.object(service, "_resolve_macos_target_app", return_value=target_app),
        patch(
            "atboffice.core.update_service.requests.get",
            return_value=_make_streaming_response(payload),
        ),
        patch(
            "atboffice.core.update_service.tempfile.mkdtemp",
            side_effect=[str(tmp_path / "work"), str(mount_dir)],
        ),
        patch("atboffice.core.update_service.subprocess.run", side_effect=fake_run),
    ):
        (tmp_path / "work").mkdir(exist_ok=True)
        result = service.download_and_install(info, on_status=statuses.append)

    assert result.version == "1.0.0"
    assert result.auto_relaunching is False
    assert result.deferred_command is None
    assert statuses == ["downloading", "verifying", "installing"]
    assert any(c[:2] == ["hdiutil", "attach"] for c in commands)
    assert any(c[0] == "osascript" for c in commands)
    assert any(c[0] == "ditto" for c in commands)
    assert any(c[:2] == ["xattr", "-cr"] for c in commands)
    assert any(c[:2] == ["hdiutil", "detach"] for c in commands)


def test_macos_translocation_and_dev_mode_fail_fast():
    service = UpdateService(_make_config(allow_dev_fallback=False))
    translocated = Path("/private/var/folders/xx/AppTranslocation/ABC/d/ATBOffice.app")
    with (
        patch.object(service, "_resolve_macos_target_app", return_value=translocated),
        pytest.raises(UpdatePermissionError, match="App Translocation"),
    ):
        service.preflight_check("dmg")

    with (
        patch("atboffice.core.update_service.sys.executable", "/usr/bin/python3"),
        pytest.raises(UpdateEnvironmentError, match="packaged .app"),
    ):
        service.preflight_check("dmg")


# ---------------------------------------------------------------------------
# 5. Linux (.AppImage) Installer Tests
# ---------------------------------------------------------------------------


def test_linux_appimage_atomic_replace_success(tmp_path):
    target_appimage = tmp_path / "ATBOffice-0.9.0-linux-x86_64.AppImage"
    target_appimage.write_bytes(b"v1-binary")

    new_payload = b"v2-appimage-binary-content"
    sha = hashlib.sha256(new_payload).hexdigest()
    info = UpdateInfo(
        version="1.0.0",
        notes="",
        pub_date="",
        checksum=sha,
        download_url="https://example.com/ATBOffice-1.0.0-linux-x86_64.AppImage",
        platform_key="linux-x86_64",
        package_format="appimage",
    )

    service = UpdateService(_make_config())
    with (
        patch.dict("os.environ", {"APPIMAGE": str(target_appimage)}),
        patch(
            "atboffice.core.update_service.requests.get",
            return_value=_make_streaming_response(new_payload),
        ),
    ):
        result = service.download_and_install(info)

    assert result.version == "1.0.0"
    assert result.auto_relaunching is False
    assert target_appimage.read_bytes() == new_payload
    if sys.platform != "win32":  # Windows files have no execute bits
        assert target_appimage.stat().st_mode & 0o111 != 0


def test_linux_missing_appimage_env_fails_fast(monkeypatch):
    service = UpdateService(_make_config())
    monkeypatch.delenv("APPIMAGE", raising=False)
    with pytest.raises(UpdateEnvironmentError, match="AppImage"):
        service.preflight_check("appimage")


# ---------------------------------------------------------------------------
# 6. Windows Portable (.zip) Installer Tests
# ---------------------------------------------------------------------------


def test_windows_onedir_portable_zip_stages_bat_with_atboffice_unwrap(tmp_path):
    install_dir = tmp_path / "ATBOffice"
    install_dir.mkdir()
    target_exe = install_dir / "atboffice.exe"
    target_exe.write_bytes(b"old-exe")

    zip_bytes = _build_zip_bytes(
        {
            "ATBOffice/atboffice.exe": b"new-exe",
            "ATBOffice/Qt6Core.dll": b"qt-dll",
        }
    )
    sha = hashlib.sha256(zip_bytes).hexdigest()
    info = UpdateInfo(
        version="1.0.0",
        notes="",
        pub_date="",
        checksum=sha,
        download_url="https://example.com/ATBOffice-1.0.0-windows-x64.zip",
        platform_key="windows-x86_64",
        package_format="zip",
    )

    service = UpdateService(
        _make_config(
            windows_mode="onedir",
            preserve_paths=("data", "config/user.json"),
        )
    )

    with (
        patch.object(
            service,
            "_resolve_windows_target",
            return_value=(install_dir, target_exe, "atboffice.exe"),
        ),
        patch(
            "atboffice.core.update_service.requests.get",
            return_value=_make_streaming_response(zip_bytes),
        ),
    ):
        result = service.download_and_install(info)

    assert result.version == "1.0.0"
    assert result.auto_relaunching is True
    assert result.deferred_command is not None
    assert result.deferred_command[0] == "cmd.exe"
    assert result.deferred_script_path is not None and result.deferred_script_path.is_file()

    bat_content = result.deferred_script_path.read_text(encoding="utf-8")
    # Non-destructive overlay copy (must NOT use /MIR)
    assert 'robocopy "%SRC%" "%DST%" /E' in bat_content
    assert "/MIR" not in bat_content
    # Preserved paths backed up & restored (including nested file)
    assert "config\\user.json" in bat_content
    assert "data" in bat_content
    # Exit code check, auto-relaunch of atboffice.exe, and visible mshta failure dialog
    assert "if %RC% GEQ 8 goto err_copy" in bat_content
    assert 'start "" "' in bat_content
    assert "atboffice.exe" in bat_content
    assert "mshta" in bat_content
    assert "ExpandEnvironmentStrings('%ERR_LOG%')" in bat_content
    assert "\\n'+log" in bat_content

    result.deferred_script_path.unlink(missing_ok=True)


def test_windows_onefile_portable_zip_stages_single_exe_bat(tmp_path):
    install_dir = tmp_path / "bin"
    install_dir.mkdir()
    target_exe = install_dir / "atboffice.exe"
    target_exe.write_bytes(b"old-onefile-exe")

    zip_bytes = _build_zip_bytes({"atboffice.exe": b"new-onefile-exe"})
    sha = hashlib.sha256(zip_bytes).hexdigest()
    info = UpdateInfo(
        version="1.0.0",
        notes="",
        pub_date="",
        checksum=sha,
        download_url="https://example.com/ATBOffice-1.0.0-windows-x64.zip",
        platform_key="windows-x86_64",
        package_format="zip",
    )

    service = UpdateService(_make_config(windows_mode="onefile"))
    with (
        patch.dict("os.environ", {"NUITKA_ONEFILE_BINARY": str(target_exe)}),
        patch(
            "atboffice.core.update_service.requests.get",
            return_value=_make_streaming_response(zip_bytes),
        ),
    ):
        result = service.download_and_install(info)

    assert result.auto_relaunching is True
    assert result.deferred_script_path is not None
    bat_content = result.deferred_script_path.read_text(encoding="utf-8")
    assert 'copy /Y "%SRC_EXE%" "%DST_EXE%"' in bat_content
    assert 'start "" "%DST_EXE%"' in bat_content
    result.deferred_script_path.unlink(missing_ok=True)


def test_windows_zip_slip_and_dev_mode_guards(tmp_path, monkeypatch):
    install_dir = tmp_path / "ATBOffice"
    install_dir.mkdir()
    target_exe = install_dir / "atboffice.exe"

    evil_zip = _build_zip_bytes({"../../evil.dll": b"pwned"})
    sha = hashlib.sha256(evil_zip).hexdigest()
    info = UpdateInfo(
        version="1.0.0",
        notes="",
        pub_date="",
        checksum=sha,
        download_url="https://example.com/ATBOffice-1.0.0-windows-x64.zip",
        platform_key="windows-x86_64",
        package_format="zip",
    )

    service = UpdateService(_make_config())
    with (
        patch.object(
            service,
            "_resolve_windows_target",
            return_value=(install_dir, target_exe, "atboffice.exe"),
        ),
        patch(
            "atboffice.core.update_service.requests.get",
            return_value=_make_streaming_response(evil_zip),
        ),
        pytest.raises(UpdateError, match="Unsafe zip member path"),
    ):
        service.download_and_install(info)

    monkeypatch.delenv("NUITKA_ONEFILE_BINARY", raising=False)
    with (
        patch("atboffice.core.update_service.sys.frozen", False, create=True),
        pytest.raises(UpdateEnvironmentError, match="packaged executable"),
    ):
        service.preflight_check("zip")

    bad_preserve = UpdateService(_make_config(preserve_paths=("../outside",)))
    with (
        patch.object(
            bad_preserve,
            "_resolve_windows_target",
            return_value=(install_dir, target_exe, "atboffice.exe"),
        ),
        pytest.raises(ValueError, match="Unsafe preserve_paths"),
    ):
        bad_preserve.preflight_check("zip")


# ---------------------------------------------------------------------------
# 7. CI Manifest Generator (scripts/ci/generate_latest_json.py) Tests
# ---------------------------------------------------------------------------


def test_generate_latest_json_three_platforms_and_runner_temp_fallback(tmp_path, monkeypatch):
    assets = tmp_path / "release_assets"
    assets.mkdir()

    dmg = assets / "ATBOffice-1.0.0-macos-arm64.dmg"
    appimage = assets / "ATBOffice-1.0.0-linux-x86_64.AppImage"
    win_zip = assets / "ATBOffice-1.0.0-windows-x64.zip"
    dmg.write_bytes(b"macos-dmg-bytes")
    appimage.write_bytes(b"linux-appimage-bytes")
    win_zip.write_bytes(b"windows-zip-bytes")

    runner_temp = tmp_path / "runner_temp"
    runner_temp.mkdir()
    (runner_temp / "release_notes.md").write_text(
        "### Added\n- Auto-update across 3 platforms\n", encoding="utf-8"
    )
    monkeypatch.setenv("RUNNER_TEMP", str(runner_temp))

    out_json = assets / "latest.json"
    out_sums = assets / "checksums.txt"

    rc = generate_latest_json.main(
        [
            "--version",
            "v1.0.0",
            "--tag",
            "v1.0.0",
            "--repo",
            "aitobox/ATBOffice",
            "--artifacts-dir",
            str(assets),
            "--notes-file",
            str(tmp_path / "missing_notes.md"),
            "--pub-date",
            "2026-12-14T08:00:00.000Z",
            "--platform",
            "darwin-aarch64=*macos-arm64*.dmg",
            "--platform",
            "linux-x86_64=*linux-x86_64*.AppImage",
            "--platform",
            "windows-x86_64=*windows-x64*.zip",
            "--output",
            str(out_json),
            "--checksums-output",
            str(out_sums),
        ]
    )

    assert rc == 0
    manifest = json.loads(out_json.read_text(encoding="utf-8"))
    assert manifest["version"] == "1.0.0"
    assert "Auto-update across 3 platforms" in manifest["notes"]
    assert set(manifest["platforms"].keys()) == {
        "darwin-aarch64",
        "linux-x86_64",
        "windows-x86_64",
    }
    assert (
        manifest["platforms"]["darwin-aarch64"]["checksum"]
        == hashlib.sha256(b"macos-dmg-bytes").hexdigest()
    )
    assert manifest["platforms"]["darwin-aarch64"]["format"] == "dmg"
    assert manifest["platforms"]["linux-x86_64"]["format"] == "appimage"
    assert manifest["platforms"]["windows-x86_64"]["format"] == "zip"
    assert manifest["platforms"]["windows-x86_64"]["url"].endswith(
        "/v1.0.0/ATBOffice-1.0.0-windows-x64.zip"
    )

    sum_lines = [line for line in out_sums.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(sum_lines) == 3


def test_generate_latest_json_rejects_mas_pkg(tmp_path):
    assets = tmp_path / "release_assets"
    assets.mkdir()
    pkg = assets / "ATBOffice-1.0.0-macos-arm64-mas.pkg"
    pkg.write_bytes(b"mas-pkg-bytes")

    with pytest.raises(ValueError, match="Unsupported auto-update artifact format 'pkg'"):
        generate_latest_json.build_manifest(
            version="1.0.0",
            tag="v1.0.0",
            repo="aitobox/ATBOffice",
            platform_files={"darwin-aarch64": pkg},
        )


# ---------------------------------------------------------------------------
# 8. Error Formatting, Restart Finalizer & UpdateDialog Integration Tests
# ---------------------------------------------------------------------------


def test_format_update_error_categories():
    assert "权限" in format_update_error(UpdatePermissionError("read-only"))
    assert "浏览器" in format_update_error(UpdateEnvironmentError("dev"))
    assert "校验和" in format_update_error(UpdateChecksumError("bad sha"))
    assert "超时" in format_update_error(requests.Timeout("timed out"))
    assert "网络" in format_update_error(requests.ConnectionError("dns failed"))
    fake_resp = MagicMock(status_code=503)
    assert "503" in format_update_error(requests.HTTPError("503", response=fake_resp))


def test_finalize_update_restart_respects_unsaved_cancel_and_launches_deferred(qapp, monkeypatch):
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)

    result = InstallResult(
        version="1.0.0",
        requires_restart=True,
        auto_relaunching=True,
        deferred_command=["cmd.exe", "/c", "C:\\Temp\\apply.bat"],
    )

    fake_wm = MagicMock()
    fake_wm.quit_application.return_value = False
    with (
        patch("atboffice.core.window_manager.WindowManager.get_instance", return_value=fake_wm),
        patch("atboffice.core.updater.launch_deferred_installer") as mock_launch,
        patch("atboffice.core.updater._schedule_hard_exit") as mock_hard_exit,
    ):
        assert finalize_update_restart(result) is False
        mock_launch.assert_not_called()
        mock_hard_exit.assert_not_called()

    fake_wm.quit_application.return_value = True
    with (
        patch("atboffice.core.window_manager.WindowManager.get_instance", return_value=fake_wm),
        patch("atboffice.core.updater.launch_deferred_installer") as mock_launch,
        patch("atboffice.core.updater._schedule_hard_exit") as mock_hard_exit,
        patch.object(qapp, "quit") as mock_quit,
    ):
        assert finalize_update_restart(result) is True
        mock_launch.assert_called_once_with(result)
        mock_quit.assert_called_once()
        mock_hard_exit.assert_called_once()


def test_update_dialog_in_app_install_flow_success_and_error(qtbot, monkeypatch):
    info = VersionInfo(
        version="1.2.0",
        tag_name="v1.2.0",
        name="ATBOffice v1.2.0",
        body="New release notes",
        html_url="https://github.com/aitobox/ATBOffice/releases/tag/v1.2.0",
        published_at="2026-12-14T08:00:00.000Z",
        download_url="https://example.com/ATBOffice-1.2.0-linux-x86_64.AppImage",
        checksum="a" * 64,
        platform_key="linux-x86_64",
        package_format="appimage",
    )

    # Error flow: preflight / environment error surfaces concisely in lbl_status
    failing_service = MagicMock(spec=UpdateService)
    failing_service.config = _make_config()
    failing_service.download_and_install.side_effect = UpdatePermissionError("read-only")

    dlg = UpdateDialog(info=info, current_version="0.9.0", update_service=failing_service)
    qtbot.addWidget(dlg)
    assert dlg.btn_manual_download.isHidden() is False
    dlg.btn_download.click()
    qtbot.waitUntil(lambda: not dlg._is_installing and dlg.btn_download.isEnabled(), timeout=5000)
    assert "权限" in dlg.lbl_status.fullText()
    dlg.close()

    # Success flow: reports progress and triggers finalize_update_restart
    ok_service = MagicMock(spec=UpdateService)
    ok_service.config = _make_config()

    def _fake_install(upd_info, on_progress=None, on_status=None, cancel_check=None):
        if on_status:
            on_status("downloading")
        if on_progress:
            on_progress(50, 100)
            on_progress(100, 100)
        if on_status:
            on_status("verifying")
            on_status("installing")
        return InstallResult(version=upd_info.version, auto_relaunching=False)

    ok_service.download_and_install.side_effect = _fake_install
    finalized: list[InstallResult] = []
    monkeypatch.setattr(
        updater,
        "finalize_update_restart",
        lambda res, app_name="ATBOffice", parent=None: finalized.append(res) or True,
    )

    dlg2 = UpdateDialog(info=info, current_version="0.9.0", update_service=ok_service)
    qtbot.addWidget(dlg2)
    dlg2.btn_download.click()
    qtbot.waitUntil(lambda: len(finalized) == 1 and not dlg2._is_installing, timeout=5000)
    assert finalized[0].version == "1.2.0"
    dlg2.close()


def _install_dialog(qtbot, install) -> UpdateDialog:
    """A shown update dialog whose service runs ``install`` in the background."""
    info = VersionInfo(
        version="1.2.0",
        tag_name="v1.2.0",
        name="ATBOffice v1.2.0",
        body="New release notes",
        html_url="https://github.com/aitobox/ATBOffice/releases/tag/v1.2.0",
        published_at="2026-12-14T08:00:00.000Z",
        download_url="https://example.com/ATBOffice-1.2.0-linux-x86_64.AppImage",
        checksum="a" * 64,
        platform_key="linux-x86_64",
        package_format="appimage",
    )
    service = MagicMock(spec=UpdateService)
    service.config = _make_config()
    service.download_and_install.side_effect = install
    dlg = UpdateDialog(info=info, current_version="0.9.0", update_service=service)
    qtbot.addWidget(dlg)
    dlg.show()
    return dlg


def _slow_download(started: threading.Event):
    """An install that downloads until it is cancelled."""

    def install(_info, on_progress=None, on_status=None, cancel_check=None):
        on_status("downloading")
        started.set()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if cancel_check():
                raise UpdateCancelledError("cancelled")
            time.sleep(0.005)
        raise AssertionError("nobody cancelled the download")

    return install


def test_update_dialog_survives_many_finished_installs(qtbot):
    """The worker used to be deleted twice, by its thread and by Python, at the same time."""
    dlg = _install_dialog(qtbot, UpdateCancelledError("cancelled"))  # fails without a log
    deadline = time.monotonic() + 30.0
    for _ in range(200):
        dlg.btn_download.click()
        thread, worker = dlg._install_thread, dlg._install_worker
        while dlg._is_installing:  # no pause: the race needs the UI thread to be quick
            QApplication.processEvents()
            assert time.monotonic() < deadline, "an install did not finish"
        assert dlg._install_thread is None and dlg._install_worker is None
        assert not shiboken6.isValid(thread) or thread.isFinished()
        assert shiboken6.isValid(worker), "the worker has a second owner"


def test_closing_during_a_download_cancels_it_without_a_delay(qtbot):
    started = threading.Event()
    dlg = _install_dialog(qtbot, _slow_download(started))
    dlg.btn_download.click()
    assert started.wait(5.0)
    thread = dlg._install_thread
    begin = time.monotonic()
    assert dlg.close()
    assert time.monotonic() - begin < 3.0  # it used to wait for itself, for five seconds
    assert thread.isFinished()
    assert dlg._install_thread is None and not dlg._is_installing


def test_escape_during_a_download_cancels_it_and_keeps_the_dialog(qtbot):
    started = threading.Event()
    dlg = _install_dialog(qtbot, _slow_download(started))
    dlg.btn_download.click()
    assert started.wait(5.0)
    dlg.reject()  # what Esc calls
    assert dlg.isVisible()
    qtbot.waitUntil(lambda: not dlg._is_installing, timeout=5000)
    assert dlg.isVisible() and dlg.btn_download.isEnabled()
    dlg.reject()
    assert not dlg.isVisible()


def test_dialog_stays_open_while_a_stalled_download_cannot_stop(qtbot, monkeypatch):
    started = threading.Event()
    dlg = _install_dialog(qtbot, _slow_download(started))
    dlg.btn_download.click()
    assert started.wait(5.0)
    with monkeypatch.context() as patch:
        patch.setattr(dlg, "_release_install_thread", lambda: False)
        assert not dlg.close()
        assert dlg.isVisible()
    qtbot.waitUntil(lambda: not dlg._is_installing, timeout=5000)
    assert dlg.close()
