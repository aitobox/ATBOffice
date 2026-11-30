# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

# tests/test_build_linux.py
import os
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from scripts.build.build_linux import build_linux, prepare_appdir, run_nuitka_build
from scripts.build.common import get_icon_path


def test_prepare_appdir(tmp_path):
    dist_dir = tmp_path / "dist_test"
    dist_dir.mkdir()
    (dist_dir / "atboffice.bin").touch()
    appdir = prepare_appdir(dist_dir, tmp_path / "AppDir")

    apprun = appdir / "AppRun"
    assert apprun.is_file()
    apprun_text = apprun.read_text(encoding="utf-8")
    assert "usr/lib/atboffice/atboffice.bin" in apprun_text
    assert "LD_LIBRARY_PATH" not in apprun_text

    assert (appdir / "atboffice.desktop").is_file()

    launcher = appdir / "usr/bin/atboffice"
    assert launcher.is_file()
    assert "../lib/atboffice/atboffice.bin" in launcher.read_text(encoding="utf-8")

    assert (appdir / "usr/lib/atboffice/atboffice.bin").is_file()

    expected_icon = get_icon_path("atboffice-256.png").read_bytes()
    for icon_path in (
        appdir / "atboffice.png",
        appdir / ".DirIcon",
        appdir / "usr/share/icons/hicolor/256x256/apps/atboffice.png",
    ):
        assert icon_path.is_file()
        assert icon_path.read_bytes() == expected_icon


@pytest.mark.parametrize("binary_name", ["atboffice_launcher.bin", "__main__.bin"])
def test_prepare_appdir_avoids_package_data_dir_collision(tmp_path, binary_name):
    dist_dir = tmp_path / "dist_nuitka"
    dist_dir.mkdir()
    (dist_dir / binary_name).write_text(
        "#!/bin/sh\nprintf 'ran:%s\\n' \"$*\"\n",
        encoding="utf-8",
    )
    (dist_dir / "libQt6Core.so.6").touch()
    locale_dir = dist_dir / "atboffice" / "resources" / "locale"
    locale_dir.mkdir(parents=True)
    (locale_dir / "zh-CN.json").write_text("{}", encoding="utf-8")

    appdir = prepare_appdir(dist_dir, tmp_path / "AppDir")

    app_lib = appdir / "usr" / "lib" / "atboffice"
    app_bin = app_lib / "atboffice.bin"
    launcher = appdir / "usr" / "bin" / "atboffice"
    apprun = appdir / "AppRun"

    assert app_bin.is_file()
    assert not (app_lib / binary_name).exists()
    assert (app_lib / "atboffice" / "resources" / "locale" / "zh-CN.json").is_file()
    assert (app_lib / "libQt6Core.so.6").is_file()
    assert launcher.is_file()

    if os.name == "posix":
        assert os.access(apprun, os.X_OK)
        assert os.access(launcher, os.X_OK)
        assert os.access(app_bin, os.X_OK)

        for entry in (apprun, launcher):
            res = subprocess.run(
                [str(entry), "--version"],
                check=True,
                capture_output=True,
                text=True,
            )
            assert res.stdout == "ran:--version\n"


@patch("subprocess.run")
def test_run_nuitka_build_resolves_launcher_dist_dir(mock_run, tmp_path):
    mock_run.return_value = MagicMock(returncode=0)
    expected_dist = tmp_path / "atboffice_launcher.dist"
    expected_dist.mkdir()

    dist_dir = run_nuitka_build(tmp_path)

    assert dist_dir == expected_dist
    cmd = mock_run.call_args.args[0]
    assert cmd[-1].endswith("atboffice_launcher.py")


def test_prepare_appdir_raises_when_executable_missing(tmp_path):
    dist_dir = tmp_path / "dist_missing_bin"
    locale_dir = dist_dir / "atboffice" / "resources" / "locale"
    locale_dir.mkdir(parents=True)
    (locale_dir / "zh-CN.json").write_text("{}", encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        prepare_appdir(dist_dir, tmp_path / "AppDir")


@patch("subprocess.run")
def test_build_linux_invokes_appimagetool(mock_run, tmp_path):
    mock_run.return_value = MagicMock(returncode=0)
    fake_tool = tmp_path / "appimagetool"
    fake_tool.touch()

    fake_dist = tmp_path / "dist"
    (fake_dist / "atboffice" / "resources").mkdir(parents=True)
    (fake_dist / "__main__.bin").touch()

    with patch("scripts.build.build_linux.run_nuitka_build", return_value=fake_dist):
        img_path = build_linux(output_dir=tmp_path, appimagetool_path=fake_tool)
        assert img_path.name.endswith(".AppImage")
        assert "linux-x86_64" in img_path.name

        # Verify environment passed to subprocess.run has APPIMAGE_EXTRACT_AND_RUN=1
        called_env = mock_run.call_args[1].get("env", {})
        assert called_env.get("APPIMAGE_EXTRACT_AND_RUN") == "1"
        assert called_env.get("ARCH") == "x86_64"
