# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

# tests/test_build_macos.py
import importlib.util
import json
import os
import plistlib
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.build.build_macos import (
    DEFAULT_ENTITLEMENTS_PATH,
    _is_macho_file,
    _resolve_macos_bundle_version,
    build_dmg_settings,
    build_macos,
    create_dmg,
    notarize_and_staple,
    relocate_macos_bundle_resources,
    run_nuitka_build,
    setup_temp_keychain,
    sign_app_bundle,
)

MACHO_64_LE = b"\xcf\xfa\xed\xfe" + b"\x00" * 12
FAT_MACHO_BE = b"\xca\xfe\xba\xbe\x00\x00\x00\x02" + b"\x00" * 8
JAVA_CLASS = b"\xca\xfe\xba\xbe\x00\x00\x00\x3d" + b"\x00" * 8


def _write_file(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _build_mock_app(tmp_path: Path) -> dict[str, Path]:
    app_path = tmp_path / "ATBOffice.app"
    contents = app_path / "Contents"
    _write_file(
        contents / "Info.plist",
        plistlib.dumps({"CFBundleExecutable": "__main__"}),
    )

    main_exec = _write_file(contents / "MacOS" / "__main__", MACHO_64_LE)
    top_so = _write_file(contents / "MacOS" / "zlib.so", MACHO_64_LE)
    qt_conf = _write_file(contents / "MacOS" / "qt6.conf", b"[Paths]\nPrefix = .\n")
    ru_json = _write_file(
        contents / "MacOS" / "atboffice" / "resources" / "locale" / "ru.json",
        b"{}",
    )

    qt_so = _write_file(contents / "MacOS" / "PySide6" / "QtCore.abi3.so", MACHO_64_LE)
    qt_so.chmod(0o444)
    qt_dylib = _write_file(
        contents / "MacOS" / "PySide6" / "qt-plugins" / "platforms" / "libqcocoa.dylib",
        MACHO_64_LE,
    )

    # Simulate a dot-named QML directory that Nuitka already moved to Contents/Resources.
    qml_dir = contents / "Resources" / "PySide6" / "qml" / "QtQuick.2"
    qmldir_file = _write_file(qml_dir / "qmldir", b"module QtQuick\n")
    (contents / "MacOS" / "PySide6" / "qml").mkdir(parents=True, exist_ok=True)
    (contents / "MacOS" / "PySide6" / "qml" / "QtQuick.2").symlink_to(
        "../../../Resources/PySide6/qml/QtQuick.2"
    )

    fw_root = contents / "Frameworks" / "QtWebEngineCore.framework"
    fw_bin = _write_file(fw_root / "Versions" / "A" / "QtWebEngineCore", MACHO_64_LE)
    helper_app = fw_root / "Versions" / "A" / "Helpers" / "QtWebEngineProcess.app"
    helper_exec = _write_file(
        helper_app / "Contents" / "MacOS" / "QtWebEngineProcess",
        MACHO_64_LE,
    )
    (fw_root / "Versions" / "Current").symlink_to("A")
    (fw_root / "Helpers").symlink_to("Versions/Current/Helpers")

    # Simulate Nuitka's framework symlink inside Contents/MacOS/PySide6/Qt/lib/.
    (contents / "MacOS" / "PySide6" / "Qt" / "lib").mkdir(parents=True, exist_ok=True)
    (contents / "MacOS" / "PySide6" / "Qt" / "lib" / "QtWebEngineCore.framework").symlink_to(
        "../../../../Frameworks/QtWebEngineCore.framework"
    )

    json_file = _write_file(contents / "Resources" / "locale" / "en.json", b"{}")

    return {
        "app": app_path,
        "main_exec": main_exec,
        "top_so": top_so,
        "qt_conf": qt_conf,
        "relocated_qt_conf": contents / "Resources" / "qt6.conf",
        "ru_json": ru_json,
        "relocated_ru_json": (
            contents / "Resources" / "atboffice" / "resources" / "locale" / "ru.json"
        ),
        "qt_so": qt_so,
        "relocated_qt_so": contents / "Resources" / "PySide6" / "QtCore.abi3.so",
        "qt_dylib": qt_dylib,
        "relocated_qt_dylib": (
            contents / "Resources" / "PySide6" / "qt-plugins" / "platforms" / "libqcocoa.dylib"
        ),
        "qmldir_file": qmldir_file,
        "fw_root": fw_root,
        "fw_bin": fw_bin,
        "helper_app": helper_app,
        "helper_exec": helper_exec,
        "json_file": json_file,
    }


def test_setup_temp_keychain_skip_when_no_secrets():
    with patch.dict("os.environ", {}, clear=True):
        keychain = setup_temp_keychain()
        assert keychain is None


def test_build_macos_strict_signing_raises_without_secrets(tmp_path):
    with patch.dict("os.environ", {}, clear=True):
        with pytest.raises(RuntimeError, match="Signing secrets"):
            build_macos(output_dir=tmp_path, strict_signing=True)


def test_build_macos_skip_signing_generates_dmg(tmp_path):
    app_bundle = tmp_path / "ATBOffice.app"
    app_bundle.mkdir()

    def _fake_dmgbuild(dmg_output_path: Path, volume_name: str, settings: dict) -> None:
        assert volume_name == "ATBOffice"
        dmg_output_path.write_bytes(b"dmg")

    with (
        patch("scripts.build.build_macos.run_nuitka_build", return_value=app_bundle),
        patch("scripts.build.build_macos._invoke_dmgbuild", side_effect=_fake_dmgbuild),
    ):
        dmg_path = build_macos(output_dir=tmp_path, skip_signing=True, skip_notarize=True)
        assert dmg_path.name.endswith(".dmg")
        assert "macos-arm64" in dmg_path.name
        assert dmg_path.is_file()


def test_entitlements_plist_is_valid_and_notarizable():
    assert DEFAULT_ENTITLEMENTS_PATH.is_file()
    data = plistlib.loads(DEFAULT_ENTITLEMENTS_PATH.read_bytes())
    assert data["com.apple.security.cs.allow-jit"] is True
    assert data["com.apple.security.cs.allow-unsigned-executable-memory"] is True
    assert data["com.apple.security.cs.disable-library-validation"] is True
    assert "com.apple.security.get-task-allow" not in data


def test_is_macho_file(tmp_path):
    macho = _write_file(tmp_path / "bin_le", MACHO_64_LE)
    fat_macho = _write_file(tmp_path / "bin_fat", FAT_MACHO_BE)
    java_cls = _write_file(tmp_path / "Test.class", JAVA_CLASS)
    text_file = _write_file(tmp_path / "readme.txt", b"hello world")
    symlink_macho = tmp_path / "bin_link"
    symlink_macho.symlink_to(macho)

    assert _is_macho_file(macho) is True
    assert _is_macho_file(fat_macho) is True
    assert _is_macho_file(java_cls) is False
    assert _is_macho_file(text_file) is False
    assert _is_macho_file(symlink_macho) is False


def test_resolve_macos_bundle_version():
    assert _resolve_macos_bundle_version("v0.4.0") == "0.4.0"
    assert _resolve_macos_bundle_version("0.4.0") == "0.4.0"
    with patch("scripts.build.build_macos.get_app_version", return_value="0.4.0"):
        assert _resolve_macos_bundle_version("test1.0.0") == "0.4.0"
        assert _resolve_macos_bundle_version(None) == "0.4.0"


@patch("subprocess.run")
def test_sign_app_bundle_inside_out_with_developer_id(mock_run, tmp_path):
    mock_run.return_value = MagicMock(returncode=0)
    paths = _build_mock_app(tmp_path)
    keychain = tmp_path / "build.keychain"
    keychain.write_text("", encoding="utf-8")

    sign_app_bundle(
        paths["app"],
        identity="Developer ID Application: Test (TEAM123)",
        keychain_path=keychain,
    )

    calls = [call.args[0] for call in mock_run.call_args_list]
    assert Path(calls[0][0]).name == "xattr"
    assert calls[0][1:] == ["-cr", str(paths["app"])]

    verify_cmd = calls[-1]
    assert Path(verify_cmd[0]).name == "codesign"
    assert "--verify" in verify_cmd
    assert "--deep" in verify_cmd
    assert "--strict" in verify_cmd
    assert verify_cmd[-1] == str(paths["app"])

    sign_calls = calls[1:-1]
    assert sign_calls, "Expected codesign invocations"

    signed_targets = [cmd[-1] for cmd in sign_calls]
    assert str(paths["top_so"]) in signed_targets
    assert str(paths["relocated_qt_so"]) in signed_targets
    assert str(paths["relocated_qt_dylib"]) in signed_targets
    assert str(paths["fw_bin"]) in signed_targets
    assert str(paths["helper_exec"]) in signed_targets
    assert str(paths["helper_app"]) in signed_targets
    assert str(paths["fw_root"]) in signed_targets
    assert signed_targets[-1] == str(paths["app"])

    # Relocated symlinks under Contents/MacOS must remain valid and point into ../Resources.
    assert (paths["app"] / "Contents" / "MacOS" / "atboffice").is_symlink()
    assert (paths["app"] / "Contents" / "MacOS" / "PySide6").is_symlink()
    assert (paths["app"] / "Contents" / "MacOS" / "qt6.conf").is_symlink()
    assert paths["ru_json"].is_file()
    assert paths["qt_conf"].is_file()
    assert (
        paths["app"] / "Contents" / "MacOS" / "PySide6" / "qml" / "QtQuick.2" / "qmldir"
    ).is_file()
    assert (
        paths["app"]
        / "Contents"
        / "MacOS"
        / "PySide6"
        / "Qt"
        / "lib"
        / "QtWebEngineCore.framework"
        / "Versions"
        / "A"
        / "QtWebEngineCore"
    ).is_file()

    # Symlinks, main_exec (signed via outer app bundle), and JSON/conf must not be signed directly.
    assert str(paths["json_file"]) not in signed_targets
    assert str(paths["relocated_ru_json"]) not in signed_targets
    assert str(paths["relocated_qt_conf"]) not in signed_targets
    assert str(paths["main_exec"]) not in signed_targets
    assert all("Current" not in t for t in signed_targets)
    assert all(not t.endswith("/Helpers") for t in signed_targets)

    # Read-only .so must have been made user-writable before signing.
    assert bool(paths["relocated_qt_so"].stat().st_mode & stat.S_IWUSR)

    # Inside-out ordering: leaf Mach-O -> helper app -> framework -> outer app.
    idx = {target: i for i, target in enumerate(signed_targets)}
    assert idx[str(paths["helper_exec"])] < idx[str(paths["helper_app"])]
    assert idx[str(paths["helper_app"])] < idx[str(paths["fw_root"])]
    assert idx[str(paths["fw_bin"])] < idx[str(paths["fw_root"])]
    assert idx[str(paths["fw_root"])] < idx[str(paths["app"])]
    assert idx[str(paths["top_so"])] < idx[str(paths["app"])]
    assert idx[str(paths["relocated_qt_so"])] < idx[str(paths["app"])]
    assert idx[str(paths["relocated_qt_dylib"])] < idx[str(paths["app"])]

    for cmd in sign_calls:
        target = cmd[-1]
        assert Path(cmd[0]).name == "codesign"
        assert "--deep" not in cmd
        assert "--force" in cmd
        assert "--timestamp" in cmd
        assert "--options" in cmd and "runtime" in cmd
        assert "--keychain" in cmd and str(keychain) in cmd

        if target in {
            str(paths["top_so"]),
            str(paths["relocated_qt_so"]),
            str(paths["relocated_qt_dylib"]),
            str(paths["fw_root"]),
        }:
            assert "--entitlements" not in cmd
        elif target in {
            str(paths["helper_exec"]),
            str(paths["helper_app"]),
            str(paths["app"]),
        }:
            assert "--entitlements" in cmd
            assert str(DEFAULT_ENTITLEMENTS_PATH) in cmd


@patch("subprocess.run")
def test_sign_app_bundle_adhoc_omits_runtime_timestamp_entitlements(mock_run, tmp_path):
    mock_run.return_value = MagicMock(returncode=0)
    paths = _build_mock_app(tmp_path)

    sign_app_bundle(paths["app"], identity="-")

    sign_calls = [call.args[0] for call in mock_run.call_args_list][1:-1]
    assert sign_calls
    for cmd in sign_calls:
        assert "--timestamp" not in cmd
        assert "--options" not in cmd
        assert "--entitlements" not in cmd
        assert "--deep" not in cmd


@patch("subprocess.run")
def test_notarize_and_staple_accepted(mock_run, tmp_path):
    dmg_path = tmp_path / "ATBOffice-0.4.0-macos-arm64.dmg"
    dmg_path.write_bytes(b"dmg")

    mock_run.side_effect = [
        MagicMock(
            returncode=0,
            stdout=json.dumps({"id": "sub-123", "status": "Accepted"}),
            stderr="",
        ),
        MagicMock(returncode=0),
        MagicMock(returncode=0),
    ]

    with patch.dict(
        "os.environ",
        {
            "APPLE_ID": "dev@example.com",
            "APPLE_PASSWORD": "secret-app-password",
            "APPLE_TEAM_ID": "TEAM123",
        },
        clear=True,
    ):
        notarize_and_staple(dmg_path)

    calls = [call.args[0] for call in mock_run.call_args_list]
    assert calls[0][:4] == ["xcrun", "notarytool", "submit", str(dmg_path)]
    assert "--output-format" in calls[0] and "json" in calls[0]
    assert calls[1] == ["xcrun", "stapler", "staple", str(dmg_path)]
    assert calls[2] == ["xcrun", "stapler", "validate", str(dmg_path)]


@patch("subprocess.run")
def test_notarize_and_staple_invalid_fetches_log_and_fails(mock_run, tmp_path, capsys):
    dmg_path = tmp_path / "ATBOffice-0.4.0-macos-arm64.dmg"
    dmg_path.write_bytes(b"dmg")
    secret = "super-secret-password"

    mock_run.side_effect = [
        MagicMock(
            returncode=0,
            stdout=json.dumps({"id": "sub-invalid-999", "status": "Invalid"}),
            stderr="",
        ),
        MagicMock(
            returncode=0,
            stdout=json.dumps({"status": "Invalid", "issues": [{"message": "unsigned dylib"}]}),
            stderr="",
        ),
    ]

    with patch.dict(
        "os.environ",
        {
            "APPLE_ID": "dev@example.com",
            "APPLE_PASSWORD": secret,
            "APPLE_TEAM_ID": "TEAM123",
        },
        clear=True,
    ):
        with pytest.raises(RuntimeError, match="sub-invalid-999") as exc_info:
            notarize_and_staple(dmg_path)

    assert secret not in str(exc_info.value)
    captured = capsys.readouterr()
    assert "unsigned dylib" in captured.err
    assert secret not in captured.out
    assert secret not in captured.err

    calls = [call.args[0] for call in mock_run.call_args_list]
    assert len(calls) == 2
    assert calls[1][:4] == ["xcrun", "notarytool", "log", "sub-invalid-999"]


@patch("subprocess.run")
def test_notarize_and_staple_nonzero_returncode_fails_without_secret_leak(
    mock_run, tmp_path, capsys
):
    dmg_path = tmp_path / "ATBOffice-0.4.0-macos-arm64.dmg"
    dmg_path.write_bytes(b"dmg")
    secret = "super-secret-password"

    mock_run.return_value = MagicMock(
        returncode=1,
        stdout="",
        stderr="Error: HTTP 401 unauthorized",
    )

    with patch.dict(
        "os.environ",
        {
            "APPLE_ID": "dev@example.com",
            "APPLE_PASSWORD": secret,
            "APPLE_TEAM_ID": "TEAM123",
        },
        clear=True,
    ):
        with pytest.raises(RuntimeError, match="Apple notarization failed") as exc_info:
            notarize_and_staple(dmg_path)

    assert secret not in str(exc_info.value)
    captured = capsys.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err


@pytest.mark.parametrize("bundle_name", ["atboffice_launcher.app", "__main__.app"])
@patch("subprocess.run")
def test_run_nuitka_build_avoids_case_insensitive_collision_with_package_data(
    mock_run, tmp_path, bundle_name
):
    def _fake_nuitka(cmd, check=True, env=None):
        (tmp_path / bundle_name / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
        return MagicMock(returncode=0)

    mock_run.side_effect = _fake_nuitka

    app_path = run_nuitka_build(tmp_path, version="v0.4.0")

    cmd = mock_run.call_args.args[0]
    assert "--macos-signed-app-name=com.aitobox.atboffice" in cmd
    assert "--macos-app-version=0.4.0" in cmd
    icon_flags = [arg for arg in cmd if arg.startswith("--macos-app-icon=")]
    assert len(icon_flags) == 1
    assert icon_flags[0].endswith("atboffice.icns")
    for arg in cmd:
        if arg.startswith("--output-filename="):
            assert arg.split("=", 1)[1].lower() != "atboffice"
    assert app_path == tmp_path / "ATBOffice.app"
    assert app_path.is_dir()
    assert not (tmp_path / bundle_name).exists()


def test_relocate_macos_bundle_resources_merges_nuitka_symlinks_idempotently(tmp_path):
    paths = _build_mock_app(tmp_path)

    relocate_macos_bundle_resources(paths["app"])
    # Second invocation must be a safe no-op.
    relocate_macos_bundle_resources(paths["app"])

    macos_dir = paths["app"] / "Contents" / "MacOS"
    assert paths["main_exec"].is_file() and not paths["main_exec"].is_symlink()
    assert paths["top_so"].is_file() and not paths["top_so"].is_symlink()

    assert os.readlink(macos_dir / "atboffice") == str(Path("..") / "Resources" / "atboffice")
    assert os.readlink(macos_dir / "PySide6") == str(Path("..") / "Resources" / "PySide6")
    assert os.readlink(macos_dir / "qt6.conf") == str(Path("..") / "Resources" / "qt6.conf")
    assert paths["relocated_ru_json"].is_file()
    assert paths["ru_json"].is_file()
    assert paths["qmldir_file"].is_file()
    assert (macos_dir / "PySide6" / "qml" / "QtQuick.2" / "qmldir").is_file()


@pytest.mark.skipif(
    sys.platform != "darwin" or not shutil.which("clang") or not Path("/usr/bin/codesign").exists(),
    reason="Requires macOS clang and /usr/bin/codesign",
)
def test_sign_app_bundle_real_codesign_strict_on_macos(tmp_path):
    app_path = tmp_path / "ATBOffice.app"
    contents = app_path / "Contents"
    macos = contents / "MacOS"
    resources = contents / "Resources"
    fw_ver = contents / "Frameworks" / "Dummy.framework" / "Versions" / "A"
    macos.mkdir(parents=True)
    resources.mkdir(parents=True)
    fw_ver.mkdir(parents=True)

    c_exe = tmp_path / "main.c"
    c_exe.write_text("int main(void) { return 0; }\n", encoding="utf-8")
    c_lib = tmp_path / "lib.c"
    c_lib.write_text("int foo(void) { return 42; }\n", encoding="utf-8")

    subprocess.run(
        ["clang", "-arch", "arm64", str(c_exe), "-o", str(macos / "__main__")],
        check=True,
    )
    subprocess.run(
        ["clang", "-arch", "arm64", "-dynamiclib", str(c_lib), "-o", str(macos / "zlib.so")],
        check=True,
    )
    (macos / "PySide6").mkdir(parents=True)
    subprocess.run(
        [
            "clang",
            "-arch",
            "arm64",
            "-dynamiclib",
            str(c_lib),
            "-o",
            str(macos / "PySide6" / "QtCore.abi3.so"),
        ],
        check=True,
    )
    _write_file(macos / "atboffice" / "resources" / "locale" / "ru.json", b"{}")
    _write_file(macos / "qt6.conf", b"[Paths]\nPrefix = .\n")

    subprocess.run(
        ["clang", "-arch", "arm64", "-dynamiclib", str(c_lib), "-o", str(fw_ver / "Dummy")],
        check=True,
    )
    _write_file(
        fw_ver / "Resources" / "Info.plist",
        plistlib.dumps(
            {
                "CFBundleIdentifier": "com.aitobox.dummy",
                "CFBundleExecutable": "Dummy",
                "CFBundlePackageType": "FMWK",
            }
        ),
    )
    (fw_ver.parent / "Current").symlink_to("A")
    (fw_ver.parent.parent / "Dummy").symlink_to("Versions/Current/Dummy")
    (fw_ver.parent.parent / "Resources").symlink_to("Versions/Current/Resources")

    _write_file(
        contents / "Info.plist",
        plistlib.dumps(
            {
                "CFBundleDisplayName": "ATBOffice",
                "CFBundleName": "ATBOffice",
                "CFBundleIdentifier": "com.aitobox.atboffice",
                "CFBundleExecutable": "__main__",
                "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": "0.4.0",
            }
        ),
    )

    sign_app_bundle(app_path, identity="-")

    assert (macos / "atboffice" / "resources" / "locale" / "ru.json").is_file()
    assert (macos / "PySide6" / "QtCore.abi3.so").is_file()
    assert (macos / "qt6.conf").is_file()


def test_build_dmg_settings_configures_icon_background_and_layout(tmp_path):
    app_path = tmp_path / "ATBOffice.app"
    settings = build_dmg_settings(app_path)

    assert settings["format"] == "UDZO"
    assert settings["files"] == [str(app_path)]
    assert settings["symlinks"] == {"Applications": "/Applications"}
    assert settings["icon"].endswith("atboffice.icns")
    assert settings["background"].endswith("dmg_background.png")
    assert settings["window_rect"] == ((200, 120), (600, 400))
    assert settings["icon_size"] == 128
    assert settings["icon_locations"] == {
        "ATBOffice.app": (165, 200),
        "Applications": (435, 200),
    }


def test_create_dmg_raises_when_output_missing_or_empty(tmp_path):
    app_path = tmp_path / "ATBOffice.app"
    app_path.mkdir()
    dmg_path = tmp_path / "out.dmg"

    with patch("scripts.build.build_macos._invoke_dmgbuild"):
        with pytest.raises(RuntimeError, match="missing or empty"):
            create_dmg(app_path, dmg_path)


def test_create_dmg_raises_helpful_error_without_dmgbuild(tmp_path):
    app_path = tmp_path / "ATBOffice.app"
    app_path.mkdir()
    dmg_path = tmp_path / "out.dmg"

    with patch.dict(sys.modules, {"dmgbuild": None}):
        with pytest.raises(RuntimeError, match="dmgbuild is required"):
            create_dmg(app_path, dmg_path)


@pytest.mark.skipif(
    sys.platform != "darwin" or importlib.util.find_spec("dmgbuild") is None,
    reason="Requires macOS with dmgbuild installed",
)
def test_create_dmg_real_macos_preserves_symlinks_and_branding(tmp_path):
    app_path = tmp_path / "ATBOffice.app"
    macos_dir = app_path / "Contents" / "MacOS"
    res_dir = app_path / "Contents" / "Resources"
    macos_dir.mkdir(parents=True)
    res_dir.mkdir(parents=True)
    (macos_dir / "__main__").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (res_dir / "atboffice").mkdir()
    (res_dir / "atboffice" / "marker.txt").write_text("ok", encoding="utf-8")
    (macos_dir / "atboffice").symlink_to("../Resources/atboffice")

    dmg_path = tmp_path / "ATBOffice-test-macos-arm64.dmg"
    create_dmg(app_path, dmg_path)
    assert dmg_path.is_file() and dmg_path.stat().st_size > 0

    mount_dir = tmp_path / "mnt"
    mount_dir.mkdir()
    subprocess.run(
        [
            "hdiutil",
            "attach",
            "-nobrowse",
            "-readonly",
            "-mountpoint",
            str(mount_dir),
            str(dmg_path),
        ],
        check=True,
        capture_output=True,
    )
    try:
        mounted_app = mount_dir / "ATBOffice.app"
        assert mounted_app.is_dir()
        assert (mount_dir / "Applications").is_symlink()
        assert os.readlink(mount_dir / "Applications") == "/Applications"
        assert (mount_dir / ".VolumeIcon.icns").is_file()
        assert (mount_dir / ".DS_Store").is_file()
        assert (mount_dir / ".background.tiff").is_file() or (
            mount_dir / ".background.png"
        ).is_file()
        # Internal relocated symlinks inside ATBOffice.app must remain intact.
        relocated_link = mounted_app / "Contents" / "MacOS" / "atboffice"
        assert relocated_link.is_symlink()
        assert os.readlink(relocated_link) == "../Resources/atboffice"
        assert (relocated_link / "marker.txt").read_text(encoding="utf-8") == "ok"
    finally:
        subprocess.run(["hdiutil", "detach", str(mount_dir)], check=False, capture_output=True)
