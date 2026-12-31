# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Linux multi-distribution packaging scripts, metadata, and manifest extensions."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ci import generate_latest_json
from scripts.linux import render_aur_pkgbuild, sign_artifacts, verify_linux_abi

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_verify_linux_abi_parsers_and_checks() -> None:
    machine = verify_linux_abi.parse_readelf_machine(
        "  Machine:                           AArch64\n"
    )
    assert machine == "EM_AARCH64"

    needed = verify_linux_abi.parse_readelf_needed(
        " 0x0000000000000001 (NEEDED)             Shared library: [libc.so.6]\n"
        " 0x0000000000000001 (NEEDED)             Shared library: [libxcb-cursor.so.0]\n"
    )
    assert needed == ["libc.so.6", "libxcb-cursor.so.0"]

    ver_text = (
        "Version needs section '.gnu.version_r' contains 1 entry:\n"
        "  0x0020:   Name: GLIBC_2.34  Flags: none  Version: 3\n"
        "  0x0030:   Name: GLIBCXX_3.4.25  Flags: none  Version: 4\n"
    )
    versions = verify_linux_abi.parse_readelf_symbol_versions(ver_text)
    assert versions == {"GLIBC_2.34", "GLIBCXX_3.4.25"}

    ok_fact = verify_linux_abi.ElfFacts(
        path="ATBOffice",
        machine="EM_X86_64",
        needed=["libc.so.6", "libxcb-cursor.so.0"],
        versions={"GLIBC_2.28", "GLIBCXX_3.4.25"},
    )
    assert (
        verify_linux_abi.check_bundle_elf_facts([ok_fact], "x86_64", {"libxcb-cursor.so.0"}) == []
    )

    bad_fact = verify_linux_abi.ElfFacts(
        path="ATBOffice",
        machine="EM_X86_64",
        needed=["libc.so.6", "libmissing.so.9"],
        versions=versions,
    )
    violations = verify_linux_abi.check_bundle_elf_facts([bad_fact], "x86_64", set())
    assert any("GLIBC_2.34" in v for v in violations)
    assert any("libmissing.so.9" in v for v in violations)


def test_verify_linux_abi_allows_ffmpeg_only_for_plugin() -> None:
    ffmpeg_libs = [
        "libavformat.so.58",
        "libavcodec.so.58",
        "libswresample.so.3",
        "libswscale.so.5",
        "libavutil.so.56",
    ]
    plugin_fact = verify_linux_abi.ElfFacts(
        path="PySide6/qt-plugins/multimedia/libffmpegmediaplugin.so",
        machine="EM_AARCH64",
        needed=ffmpeg_libs,
        versions={"GLIBC_2.30", "GLIBCXX_3.4.28"},
    )
    assert verify_linux_abi.check_bundle_elf_facts([plugin_fact], "arm64", set()) == []

    app_fact = verify_linux_abi.ElfFacts(
        path="ATBOffice",
        machine="EM_AARCH64",
        needed=["libc.so.6", "libavcodec.so.58"],
        versions={"GLIBC_2.30", "GLIBCXX_3.4.28"},
    )
    app_violations = verify_linux_abi.check_bundle_elf_facts([app_fact], "arm64", set())
    assert any("libavcodec.so.58" in v for v in app_violations)


@pytest.mark.parametrize("tag", ["v1.4.0", "1.4.0"])
def test_render_aur_pkgbuild_and_srcinfo(tag: str) -> None:
    checksum = "a" * 64
    pkgbuild = render_aur_pkgbuild.render("1.4.0", checksum, tag=tag)
    assert "pkgname=atboffice-bin" in pkgbuild
    assert "pkgver=1.4.0" in pkgbuild
    assert f"releases/download/{tag}/ATBOffice-${{pkgver}}-linux-x86_64.tar.gz" in pkgbuild
    assert f"sha256sums=('{checksum}')" in pkgbuild

    srcinfo = render_aur_pkgbuild.render_srcinfo("1.4.0", checksum, tag=tag)
    assert "pkgbase = atboffice-bin" in srcinfo
    assert "\tpkgver = 1.4.0" in srcinfo
    assert f"releases/download/{tag}/ATBOffice-1.4.0-linux-x86_64.tar.gz" in srcinfo
    assert f"\tsha256sums = {checksum}" in srcinfo
    assert "pkgname = atboffice-bin" in srcinfo


def test_sign_artifacts_checksums_and_optional_ed25519(tmp_path: Path) -> None:
    tarball = tmp_path / "ATBOffice-1.4.0-linux-x86_64.tar.gz"
    deb = tmp_path / "ATBOffice-1.4.0-linux-x86_64.deb"
    tarball.write_bytes(b"tarball-bytes")
    deb.write_bytes(b"deb-bytes")

    written = sign_artifacts.sign_directory(tmp_path, private_key=None)
    assert {p.name for p in written} == {
        "ATBOffice-1.4.0-linux-x86_64.tar.gz.sha256",
        "ATBOffice-1.4.0-linux-x86_64.deb.sha256",
    }
    expected_sha = hashlib.sha256(b"tarball-bytes").hexdigest()
    assert (tmp_path / "ATBOffice-1.4.0-linux-x86_64.tar.gz.sha256").read_text(
        encoding="utf-8"
    ) == f"{expected_sha}  ATBOffice-1.4.0-linux-x86_64.tar.gz\n"

    cryptography = pytest.importorskip("cryptography")
    assert cryptography is not None
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    written_signed = sign_artifacts.sign_directory(tmp_path, private_key=priv)
    sig_path = tmp_path / "ATBOffice-1.4.0-linux-x86_64.tar.gz.sig"
    assert sig_path in written_signed
    sig_bytes = bytes.fromhex(sig_path.read_text(encoding="utf-8").strip())
    priv.public_key().verify(
        sig_bytes,
        sign_artifacts.build_signed_message("ATBOffice-1.4.0-linux-x86_64.tar.gz", expected_sha),
    )


def test_generate_latest_json_linux_multidistro_and_sidecars(tmp_path: Path) -> None:
    assets = tmp_path / "assets"
    assets.mkdir()
    appimage = assets / "ATBOffice-1.4.0-linux-x86_64.AppImage"
    deb = assets / "ATBOffice-1.4.0-linux-x86_64.deb"
    rpm = assets / "ATBOffice-1.4.0-linux-x86_64.rpm"
    tarball = assets / "ATBOffice-1.4.0-linux-x86_64.tar.gz"
    for f in (appimage, deb, rpm, tarball):
        f.write_bytes(f.name.encode("utf-8"))
    (assets / f"{deb.name}.sig").write_text("deadbeef\n", encoding="utf-8")

    out_json = assets / "latest.json"
    rc = generate_latest_json.main(
        [
            "--version",
            "1.4.0",
            "--tag",
            "v1.4.0",
            "--repo",
            "aitobox/ATBOffice",
            "--artifacts-dir",
            str(assets),
            "--write-sidecars",
            "--platform",
            "linux-x86_64=*-linux-x86_64.AppImage",
            "--platform",
            "linux-x86_64-deb=*-linux-x86_64.deb",
            "--platform",
            "linux-x86_64-rpm=*-linux-x86_64.rpm",
            "--platform",
            "linux-x86_64-tarball=*-linux-x86_64.tar.gz",
            "--optional-platform",
            "linux-aarch64-deb=*-linux-arm64.deb",
            "--output",
            str(out_json),
        ]
    )
    assert rc == 0
    manifest = json.loads(out_json.read_text(encoding="utf-8"))
    assert manifest["release_url"] == "https://github.com/aitobox/ATBOffice/releases/tag/v1.4.0"
    assert manifest["platforms"]["linux-x86_64-deb"]["format"] == "deb"
    assert manifest["platforms"]["linux-x86_64-deb"]["sig_url"].endswith(f"/{deb.name}.sig")
    assert manifest["platforms"]["linux-x86_64-rpm"]["format"] == "rpm"
    assert manifest["platforms"]["linux-x86_64-tarball"]["format"] == "tar.gz"
    assert "linux-aarch64-deb" not in manifest["platforms"]
    assert (assets / f"{appimage.name}.sha256").is_file()
    assert (assets / f"{rpm.name}.sha256").is_file()


def test_nfpm_yaml_and_referenced_files_exist() -> None:
    nfpm_path = REPO_ROOT / "packaging" / "linux" / "nfpm.yaml"
    data = yaml.safe_load(nfpm_path.read_text(encoding="utf-8"))
    assert data["name"] == "atboffice"
    assert data["vendor"] == "AiToBox"
    assert "office@aitobox.com" in data["maintainer"]

    for item in data["contents"]:
        src = item["src"]
        if src.startswith("/opt/") or "build/linux/stage/" in src:
            continue
        assert (REPO_ROOT / src).is_file(), f"Missing nfpm content file: {src}"


def _working_bash() -> str | None:
    """The bash on PATH, if it runs.

    Run by its full path: on Windows a bare ``bash`` starts System32's WSL launcher, which
    only prints how to install a distribution when none is set up.
    """
    bash = shutil.which("bash")
    if bash is None:
        return None
    try:
        probe = subprocess.run([bash, "-c", "exit 0"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return bash if probe.returncode == 0 else None


def test_linux_shell_scripts_syntax() -> None:
    bash = _working_bash()
    if bash is None:
        pytest.skip("bash not available")
    scripts = [
        *sorted((REPO_ROOT / "scripts" / "linux").glob("*.sh")),
        REPO_ROOT / "packaging" / "linux" / "AppRun",
        REPO_ROOT / "packaging" / "linux" / "bin-atboffice",
    ]
    assert len(scripts) >= 7
    for script in scripts:
        res = subprocess.run([bash, "-n", str(script)], capture_output=True, text=True)
        assert res.returncode == 0, f"bash -n failed for {script}: {res.stderr}"


@pytest.mark.skipif(shutil.which("bash") is None or os.name != "posix", reason="needs bash")
@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        ([sys.executable, "-m", "atboffice"], 0),
        # Ends at once, without a word.
        (["true"], 1),
        # Complains and fails.
        (["false"], 1),
    ],
)
def test_the_package_smoke_test_talks_to_the_mcp_server(arguments: list[str], code: int) -> None:
    """The check the containers run, against this checkout and against duds."""
    if code == 0:
        pytest.importorskip("mcp")
    text = Path("scripts/linux/smoke_test_packages.sh").read_text(encoding="utf-8")
    start = text.index("check_mcp() {")
    function = text[start : text.index("\n}\n", start) + 3]
    script = f'set -euo pipefail\nMCP_SMOKE=1\n{function}check_mcp "$@"\n'
    done = subprocess.run(
        ["bash", "-c", script, "smoke", *arguments],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
        env={**os.environ, "PYTHONPATH": "src"},
    )
    assert done.returncode == code, done.stderr
    assert ("the MCP server answers" in done.stdout) is (code == 0)
