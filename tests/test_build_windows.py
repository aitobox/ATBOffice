# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

# tests/test_build_windows.py
import base64
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.build.build_windows import (
    DEFAULT_ISS_SCRIPT,
    DEFAULT_VENDORED_ZH_ISL,
    _resolve_windows_version,
    build_windows,
    build_windows_targets,
    find_iscc,
    get_installer_artifact_name,
    package_inno_installer,
    package_portable_zip,
    run_nuitka_build,
    sign_windows_binary,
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


def test_get_installer_artifact_name():
    with patch("scripts.build.build_windows.get_app_version", return_value="1.8.0"):
        assert get_installer_artifact_name(None) == "ATBOffice-1.8.0-windows-x64-setup.exe"
    assert get_installer_artifact_name("v2.3.4") == "ATBOffice-2.3.4-windows-x64-setup.exe"
    assert get_installer_artifact_name("test1.0.0") == "ATBOffice-test1.0.0-windows-x64-setup.exe"


def test_find_iscc_resolution_order(tmp_path, monkeypatch):
    explicit = tmp_path / "custom" / "ISCC.exe"
    explicit.parent.mkdir(parents=True)
    explicit.write_text("dummy")
    assert find_iscc(explicit) == explicit

    with pytest.raises(FileNotFoundError, match="not found"):
        find_iscc(tmp_path / "missing" / "ISCC.exe")

    env_iscc = tmp_path / "env" / "ISCC.exe"
    env_iscc.parent.mkdir(parents=True)
    env_iscc.write_text("dummy")
    monkeypatch.setenv("ISCC_PATH", str(env_iscc))
    assert find_iscc() == env_iscc

    monkeypatch.delenv("ISCC_PATH", raising=False)
    path_iscc = tmp_path / "onpath" / "ISCC.exe"
    path_iscc.parent.mkdir(parents=True)
    path_iscc.write_text("dummy")
    with patch("shutil.which", side_effect=lambda name: str(path_iscc) if name == "ISCC" else None):
        assert find_iscc() == path_iscc

    pf_dir = tmp_path / "pf86"
    std_iscc = pf_dir / "Inno Setup 6" / "ISCC.exe"
    std_iscc.parent.mkdir(parents=True)
    std_iscc.write_text("dummy")
    monkeypatch.setenv("ProgramFiles(x86)", str(pf_dir))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf64"))
    with patch("shutil.which", return_value=None):
        assert find_iscc() == std_iscc

    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "none1"))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "none2"))
    with patch("shutil.which", return_value=None):
        with pytest.raises(FileNotFoundError, match="winget install JRSoftware.InnoSetup"):
            find_iscc()


def test_package_inno_installer_passes_defines_and_zh_isl(tmp_path):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "atboffice.exe").write_text("dummy exe")
    out_dir = tmp_path / "out"

    # Case 1: Inno Setup without bundled ChineseSimplified.isl -> uses vendored copy.
    iscc_old = tmp_path / "inno_old" / "ISCC.exe"
    iscc_old.parent.mkdir(parents=True)
    iscc_old.write_text("dummy")

    def _fake_iscc_old(cmd, check):
        assert check is True
        exe_out = out_dir / "ATBOffice-1.9.0-windows-x64-setup.exe"
        exe_out.write_text("installer")
        return MagicMock(returncode=0)

    with (
        patch("scripts.build.build_windows.get_app_version", return_value="1.9.0"),
        patch("subprocess.run", side_effect=_fake_iscc_old) as mock_run,
    ):
        result = package_inno_installer(dist_dir, out_dir, version="v1.9.0", iscc_path=iscc_old)

    assert result == out_dir / "ATBOffice-1.9.0-windows-x64-setup.exe"
    cmd = mock_run.call_args.args[0]
    assert cmd[0] == str(iscc_old)
    assert "/Q" in cmd
    assert "/DMyAppVersion=1.9.0" in cmd
    assert "/DMyAppVersionNumeric=1.9.0" in cmd
    assert f"/DMyDistDir={dist_dir}" in cmd
    assert f"/DMyOutputDir={out_dir}" in cmd
    assert "/DMyOutputBaseFilename=ATBOffice-1.9.0-windows-x64-setup" in cmd
    assert any(arg.startswith("/DMyIconFile=") and arg.endswith("atboffice.ico") for arg in cmd)
    assert any(arg.startswith("/DMyLicenseFile=") and arg.endswith("LICENSE") for arg in cmd)
    assert f"/DChineseSimplifiedIsl={DEFAULT_VENDORED_ZH_ISL}" in cmd
    assert cmd[-1] == str(DEFAULT_ISS_SCRIPT)

    # Case 2: Inno Setup 6.5+ with bundled ChineseSimplified.isl -> prefers compiler copy.
    iscc_new = tmp_path / "inno_new" / "ISCC.exe"
    bundled_zh = iscc_new.parent / "Languages" / "ChineseSimplified.isl"
    bundled_zh.parent.mkdir(parents=True)
    iscc_new.write_text("dummy")
    bundled_zh.write_text("dummy isl")

    def _fake_iscc_new(cmd, check):
        assert check is True
        exe_out = out_dir / "ATBOffice-test1.0.0-windows-x64-setup.exe"
        exe_out.write_text("installer")
        return MagicMock(returncode=0)

    with (
        patch("scripts.build.build_windows.get_app_version", return_value="1.9.0"),
        patch("subprocess.run", side_effect=_fake_iscc_new) as mock_run,
    ):
        result_new = package_inno_installer(
            dist_dir, out_dir, version="test1.0.0", iscc_path=iscc_new
        )

    assert result_new.name == "ATBOffice-test1.0.0-windows-x64-setup.exe"
    cmd_new = mock_run.call_args.args[0]
    assert "/DMyAppVersion=test1.0.0" in cmd_new
    assert "/DMyAppVersionNumeric=1.9.0" in cmd_new
    assert cmd_new[-1] == str(DEFAULT_ISS_SCRIPT.resolve())
    assert r"/DChineseSimplifiedIsl=compiler:Languages\ChineseSimplified.isl" in cmd_new


def test_package_inno_installer_resolves_relative_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rel_dist_dir = Path("dist/nuitka_windows/atboffice_launcher.dist")
    rel_out_dir = Path("dist")
    rel_dist_dir.mkdir(parents=True)
    (rel_dist_dir / "atboffice.exe").write_text("dummy exe")

    iscc = tmp_path / "inno" / "ISCC.exe"
    iscc.parent.mkdir(parents=True)
    iscc.write_text("dummy")

    expected_dist = rel_dist_dir.resolve()
    expected_out = rel_out_dir.resolve()
    expected_exe = expected_out / "ATBOffice-test1.0.0-windows-x64-setup.exe"

    def _fake_iscc(cmd, check):
        assert check is True
        expected_exe.write_text("installer")
        return MagicMock(returncode=0)

    with (
        patch("scripts.build.build_windows.get_app_version", return_value="1.8.0"),
        patch("subprocess.run", side_effect=_fake_iscc) as mock_run,
    ):
        result = package_inno_installer(
            rel_dist_dir, rel_out_dir, version="test1.0.0", iscc_path=iscc
        )

    cmd = mock_run.call_args.args[0]
    assert f"/DMyDistDir={expected_dist}" in cmd
    assert f"/DMyOutputDir={expected_out}" in cmd
    assert result == expected_exe
    assert result.is_absolute()
    assert result.is_file()


def test_build_windows_targets_modes_and_fail_fast(tmp_path):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "atboffice.exe").write_text("dummy exe")
    iscc = tmp_path / "ISCC.exe"
    iscc.write_text("dummy")

    with pytest.raises(ValueError, match="Unsupported Windows target"):
        build_windows_targets(tmp_path / "bad", target="msi")

    # Fail fast before Nuitka when Inno Setup is missing.
    with (
        patch("scripts.build.build_windows.find_iscc", side_effect=FileNotFoundError("no iscc")),
        patch("scripts.build.build_windows.run_nuitka_build") as mock_nuitka,
    ):
        with pytest.raises(FileNotFoundError, match="no iscc"):
            build_windows_targets(tmp_path / "no_iscc", target="exe")
        mock_nuitka.assert_not_called()

    # target="all" runs Nuitka once and produces both zip and exe.
    fake_exe = tmp_path / "all" / "ATBOffice-1.2.3-windows-x64-setup.exe"
    with (
        patch("scripts.build.build_windows.run_nuitka_build", return_value=dist_dir) as mock_nuitka,
        patch(
            "scripts.build.build_windows.package_inno_installer", return_value=fake_exe
        ) as mock_inno,
        patch("scripts.build.build_windows.sign_windows_binary") as mock_sign,
    ):
        fake_exe.parent.mkdir(parents=True, exist_ok=True)
        fake_exe.write_text("exe")
        artifacts = build_windows_targets(
            tmp_path / "all", version="v1.2.3", target="all", iscc_path=iscc
        )
    mock_nuitka.assert_called_once()
    mock_inno.assert_called_once()
    assert set(artifacts) == {"zip", "exe"}
    assert artifacts["zip"].name == "ATBOffice-1.2.3-windows-x64.zip"
    assert artifacts["exe"] == fake_exe
    assert mock_sign.call_count == 2

    # target="exe" skips ZIP creation and returns exe from build_windows().
    fake_exe_only = tmp_path / "exe_only" / "ATBOffice-1.2.3-windows-x64-setup.exe"
    with (
        patch("scripts.build.build_windows.run_nuitka_build", return_value=dist_dir),
        patch("scripts.build.build_windows.package_inno_installer", return_value=fake_exe_only),
        patch("scripts.build.build_windows.package_portable_zip") as mock_zip,
        patch("scripts.build.build_windows.sign_windows_binary"),
    ):
        returned = build_windows(
            tmp_path / "exe_only", version="v1.2.3", target="exe", iscc_path=iscc
        )
    mock_zip.assert_not_called()
    assert returned == fake_exe_only


def test_sign_windows_binary_optional(tmp_path, monkeypatch):
    target = tmp_path / "ATBOffice-setup.exe"
    target.write_text("exe")

    monkeypatch.delenv("WINDOWS_CERT_PFX_BASE64", raising=False)
    monkeypatch.delenv("WINDOWS_CERT_PASSWORD", raising=False)
    assert sign_windows_binary(target) is False

    pfx_b64 = base64.b64encode(b"fake-pfx-bytes").decode("ascii")
    monkeypatch.setenv("WINDOWS_CERT_PFX_BASE64", pfx_b64)
    monkeypatch.setenv("WINDOWS_CERT_PASSWORD", "secret")
    fake_signtool = tmp_path / "signtool.exe"
    fake_signtool.write_text("signtool")
    with (
        patch("scripts.build.build_windows.find_signtool", return_value=fake_signtool),
        patch("subprocess.run") as mock_run,
    ):
        mock_run.return_value = MagicMock(returncode=0)
        assert sign_windows_binary(target) is True
    cmd = mock_run.call_args.args[0]
    assert cmd[0] == str(fake_signtool)
    assert cmd[1] == "sign"
    assert "/fd" in cmd and "SHA256" in cmd
    assert str(target) == cmd[-1]
    pfx_path = Path(cmd[cmd.index("/f") + 1])
    assert not pfx_path.exists()


def test_inno_setup_assets_static_validation():
    iss_bytes = DEFAULT_ISS_SCRIPT.read_bytes()
    isl_bytes = DEFAULT_VENDORED_ZH_ISL.read_bytes()

    assert iss_bytes.startswith(b"\xef\xbb\xbf"), "atboffice.iss must be UTF-8 with BOM"
    assert b"\r\n" in iss_bytes and b"\n" not in iss_bytes.replace(b"\r\n", b""), (
        "atboffice.iss must use CRLF line endings"
    )
    assert isl_bytes.startswith(b"\xef\xbb\xbf"), "ChineseSimplified.isl must be UTF-8 with BOM"

    iss_text = iss_bytes.decode("utf-8-sig")
    isl_text = isl_bytes.decode("utf-8-sig")

    for required in (
        '#define MyAppPublisher "AIToBox INC"',
        '#define MyAppSupportURL "https://office.aitobox.com"',
        "AppSupportURL={#MyAppSupportURL}",
        "PrivilegesRequired=lowest",
        "PrivilegesRequiredOverridesAllowed=dialog",
        "ArchitecturesAllowed=x64compatible",
        "IsAdminInstallMode",
        "UpdateReadyMemo",
        "Root: HKA",
        "OpenWithProgids",
        "RegisteredApplications",
        'Name: "associate_files"',
        "Flags: unchecked",
        'Name: "desktopicon"',
        'Parameters: "quire"',
        'Parameters: "ledger"',
        'Parameters: "lectern"',
        "chinesesimplified.PrivilegesRequiredOverrideAllUsers=",
        "english.PrivilegesRequiredOverrideAllUsers=",
        'ValueData: """{app}\\{#MyAppExeName}"" ""%1"""',
    ):
        assert required in iss_text, f"Missing expected snippet in atboffice.iss: {required}"

    # Desktop icon must be checked by default (no unchecked flag on its line).
    desktop_line = next(
        line for line in iss_text.splitlines() if line.startswith('Name: "desktopicon"')
    )
    assert "unchecked" not in desktop_line

    # Shared extension keys must never use uninsdeletekey.
    for line in iss_text.splitlines():
        if "\\OpenWithProgids" in line:
            assert "uninsdeletekey" not in line

    for required in (
        "[LangOptions]",
        "LanguageID=$0804",
        "LanguageCodePage=936",
        "[Messages]",
        "PrivilegesRequiredOverrideTitle=",
        "PrivilegesRequiredOverrideAllUsers=",
        "PrivilegesRequiredOverrideCurrentUserRecommended=",
    ):
        assert required in isl_text, (
            f"Missing expected snippet in ChineseSimplified.isl: {required}"
        )
