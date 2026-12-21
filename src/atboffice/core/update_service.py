# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cross-platform GitHub Releases auto-update service for ATBOffice.

Supports:
  - macOS:   .dmg (hdiutil attach -> osascript Trash -> ditto -> xattr -cr -> detach)
             Mac App Store (.pkg / sandboxed) builds are explicitly excluded.
  - Linux:   .AppImage (same-filesystem atomic os.replace via $APPIMAGE)
  - Windows: Portable .zip (onedir non-destructive robocopy + preserve_paths, or onefile)
             via detached exit-then-apply .bat helper with auto-relaunch & error visibility.
"""

from __future__ import annotations

import hashlib
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

import requests
from packaging import version as pkg_version

from atboffice.core.distribution import is_mas_build

logger = logging.getLogger(__name__)

DEFAULT_GITHUB_REPO = "aitobox/ATBOffice"
DEFAULT_APP_NAME = "ATBOffice"
DEFAULT_WINDOWS_EXECUTABLE = "atboffice.exe"
SUPPORTED_UPDATE_FORMATS: frozenset[str] = frozenset({"dmg", "appimage", "zip"})


class UpdateError(RuntimeError):
    """Base error for auto-update failures."""


class UpdateEnvironmentError(UpdateError):
    """Raised when running in an unsupported environment (e.g. dev checkout or MAS build)."""


class UpdatePermissionError(UpdateError):
    """Raised when the installation target is read-only or not writable by the current user."""


class UpdateChecksumError(UpdateError, ValueError):
    """Raised when the downloaded package fails SHA256 verification."""


class UpdateCancelledError(UpdateError):
    """Raised when an in-progress update download is cancelled by the user."""


@dataclass(frozen=True)
class UpdateConfig:
    """Configuration injected by the host application."""

    repo: str = DEFAULT_GITHUB_REPO
    app_name: str = DEFAULT_APP_NAME
    current_version: str = "0.0.0"
    executable_name: str = DEFAULT_WINDOWS_EXECUTABLE
    windows_mode: str = "onedir"
    preserve_paths: tuple[str, ...] = ()
    proxy_provider: Callable[[], dict[str, str] | None] | None = None
    allow_dev_fallback: bool = False
    manifest_url_override: str | None = None
    connect_timeout: float = 10.0
    download_timeout: float = 30.0
    chunk_size: int = 65536


@dataclass(frozen=True)
class UpdateInfo:
    """Metadata for an available remote release from latest.json."""

    version: str
    notes: str
    pub_date: str
    checksum: str
    download_url: str
    platform_key: str
    package_format: str
    html_url: str = ""


@dataclass(frozen=True)
class InstallResult:
    """Outcome returned by UpdateService.download_and_install()."""

    version: str
    requires_restart: bool = True
    auto_relaunching: bool = False
    deferred_command: list[str] | None = None
    deferred_script_path: Path | None = None


def default_update_config(
    *,
    current_version: str | None = None,
    manifest_url_override: str | None = None,
) -> UpdateConfig:
    """Build the default ATBOffice UpdateConfig."""
    from atboffice import __app_name__, __version__

    return UpdateConfig(
        repo=DEFAULT_GITHUB_REPO,
        app_name=__app_name__,
        current_version=current_version if current_version is not None else __version__,
        executable_name=DEFAULT_WINDOWS_EXECUTABLE,
        windows_mode="onedir",
        preserve_paths=(),
        manifest_url_override=manifest_url_override,
    )


def _parse_version_tuple(version_str: str) -> tuple[int, ...]:
    """Parse a semantic version string into an integer tuple as a fallback."""
    cleaned = version_str.strip().lstrip("vV")
    base = re.split(r"[-+]", cleaned, maxsplit=1)[0]
    parts: list[int] = []
    for segment in base.split("."):
        digits = "".join(ch for ch in segment if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def compare_versions(current_ver: str, remote_ver: str) -> int:
    """Compare two semantic version strings.

    Returns:
        1 if remote_ver is newer than current_ver
        0 if both versions are identical
        -1 if remote_ver is older than current_ver
    """
    clean_cur = current_ver.strip().lstrip("vV")
    clean_rem = remote_ver.strip().lstrip("vV")

    try:
        v_cur = pkg_version.parse(clean_cur)
        v_rem = pkg_version.parse(clean_rem)
        if v_rem > v_cur:
            return 1
        if v_rem < v_cur:
            return -1
        return 0
    except Exception:
        t_cur = _parse_version_tuple(clean_cur)
        t_rem = _parse_version_tuple(clean_rem)
        if t_rem > t_cur:
            return 1
        if t_rem < t_cur:
            return -1
        return 0


def detect_platform_key(system_name: str | None = None, machine: str | None = None) -> str:
    """Normalize current OS and CPU architecture into a latest.json platform key."""
    sys_name = (system_name or platform.system()).lower()
    arch_raw = (machine or platform.machine()).lower()

    if sys_name == "darwin":
        os_key = "darwin"
    elif sys_name == "linux":
        os_key = "linux"
    elif sys_name == "windows":
        os_key = "windows"
    else:
        os_key = sys_name

    if arch_raw in ("arm64", "aarch64"):
        arch_key = "aarch64"
    elif arch_raw in ("x86_64", "amd64", "x64"):
        arch_key = "x86_64"
    else:
        arch_key = arch_raw

    return f"{os_key}-{arch_key}"


def platform_lookup_candidates(platform_key: str) -> tuple[str, ...]:
    """Return ordered manifest lookup keys (exact match first, then safe fallbacks)."""
    if platform_key in ("darwin-aarch64", "darwin-x86_64"):
        return (platform_key, "darwin-universal")
    if platform_key == "windows-aarch64":
        return ("windows-aarch64", "windows-x86_64")
    return (platform_key,)


def infer_package_format(url: str, declared_format: str = "") -> str:
    """Infer installer format from manifest metadata or URL path."""
    if declared_format.strip():
        return declared_format.strip().lower()
    path = urlparse(url).path.lower()
    if path.endswith(".dmg"):
        return "dmg"
    if path.endswith(".appimage"):
        return "appimage"
    if path.endswith(".zip"):
        return "zip"
    return Path(path).suffix.lstrip(".") or "unknown"


def _sanitize_slug(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip())
    return cleaned or "app"


def _is_directory_writable(directory: Path) -> bool:
    """Reliable cross-platform writability probe (handles Windows UAC/ACLs accurately)."""
    if not directory.is_dir():
        return False
    probe_path = directory / f".update_write_probe_{os.getpid()}"
    try:
        with probe_path.open("wb") as fh:
            fh.write(b"1")
        probe_path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _validate_preserve_relpath(rel_path: str) -> Path:
    """Validate that a preserve_paths entry is strictly relative and inside the install dir."""
    normalized = rel_path.replace("\\", "/").strip("/")
    if not normalized:
        raise ValueError("preserve_paths entries must not be empty")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or ".." in pure.parts or ":" in normalized:
        raise ValueError(f"Unsafe preserve_paths entry: {rel_path!r}")
    return Path(*pure.parts)


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extract zip archive after rejecting Zip Slip path traversal entries."""
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = (dest_resolved / member.filename).resolve()
            if member_path != dest_resolved and dest_resolved not in member_path.parents:
                raise UpdateError(f"Unsafe zip member path detected: {member.filename!r}")
        zf.extractall(dest_resolved)


def _resolve_extracted_root(extract_dir: Path, executable_name: str = "") -> Path:
    """Unwrap a single top-level directory inside a portable zip if present."""
    entries = [p for p in extract_dir.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    if executable_name:
        for entry in entries:
            if entry.is_dir() and (entry / executable_name).is_file():
                return entry
    return extract_dir


def _bat_escape(value: str) -> str:
    """Escape percent signs so batch scripts do not expand arbitrary %VAR% tokens in paths."""
    return value.replace("%", "%%")


def _js_escape(value: str) -> str:
    """Escape characters for a single-quoted JavaScript string inside mshta."""
    return value.replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"')


def _derive_release_page_url(repo: str, version_str: str, download_url: str) -> str:
    """Derive a human-facing GitHub Release page URL from download_url or repo+version."""
    match = re.search(r"/releases/download/([^/]+)/", download_url)
    clean_repo = repo.strip().strip("/")
    if match:
        tag = match.group(1)
        return f"https://github.com/{clean_repo}/releases/tag/{tag}"
    clean_ver = version_str.strip().lstrip("vV")
    if clean_ver:
        return f"https://github.com/{clean_repo}/releases/tag/v{clean_ver}"
    return f"https://github.com/{clean_repo}/releases"


def launch_deferred_installer(result: InstallResult) -> None:
    """Launch a detached post-exit updater script (used on Windows Portable updates)."""
    if not result.deferred_command:
        return

    creationflags = 0
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        creationflags |= subprocess.CREATE_NO_WINDOW
    if hasattr(subprocess, "DETACHED_PROCESS"):
        creationflags |= subprocess.DETACHED_PROCESS

    logger.info("Launching deferred installer: %s", result.deferred_command)
    subprocess.Popen(
        result.deferred_command,
        creationflags=creationflags,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class UpdateService:
    """Checks GitHub Releases latest.json and installs updates across macOS, Linux, and Windows."""

    def __init__(self, config: UpdateConfig) -> None:
        self.config = config
        if config.windows_mode not in ("onedir", "onefile"):
            raise ValueError(
                f"windows_mode must be 'onedir' or 'onefile', got: {config.windows_mode!r}"
            )

    @property
    def latest_json_url(self) -> str:
        if self.config.manifest_url_override:
            return self.config.manifest_url_override
        repo = self.config.repo.strip().strip("/")
        return f"https://github.com/{repo}/releases/latest/download/latest.json"

    def _get_proxies(self) -> dict[str, str] | None:
        if not self.config.proxy_provider:
            return None
        try:
            return self.config.proxy_provider()
        except (KeyError, ValueError, OSError, TypeError, RuntimeError) as exc:
            logger.debug("Proxy provider failed, falling back to direct/env: %s", exc)
            return None

    def _get_platform_key(self) -> str:
        return detect_platform_key()

    # ------------------------------------------------------------------
    # Target Resolution & Pre-Download Preflight Guards
    # ------------------------------------------------------------------

    def _resolve_macos_target_app(self) -> Path:
        exe_path = Path(sys.executable).resolve()
        for parent in exe_path.parents:
            if parent.suffix == ".app":
                return parent
        if self.config.allow_dev_fallback:
            return Path(f"/Applications/{self.config.app_name}.app")
        raise UpdateEnvironmentError(
            "In-app macOS update requires running from the packaged .app bundle."
        )

    def _resolve_linux_appimage(self) -> Path:
        raw = os.environ.get("APPIMAGE", "").strip()
        if not raw:
            raise UpdateEnvironmentError(
                "In-app Linux update requires running from the packaged .AppImage."
            )
        appimage_path = Path(raw).resolve()
        if not appimage_path.is_file():
            raise UpdateEnvironmentError(f"APPIMAGE target not found: {appimage_path}")
        return appimage_path

    def _resolve_windows_target(self) -> tuple[Path, Path, str]:
        """Return (install_dir, target_exe_path, executable_name)."""
        nuitka_onefile = os.environ.get("NUITKA_ONEFILE_BINARY", "").strip()
        main_mod = sys.modules.get("__main__")
        is_frozen = (
            getattr(sys, "frozen", False)
            or bool(nuitka_onefile)
            or (main_mod is not None and hasattr(main_mod, "__compiled__"))
        )
        if not is_frozen:
            raise UpdateEnvironmentError(
                "In-app Windows update requires running from the packaged executable."
            )

        if self.config.windows_mode == "onefile" and nuitka_onefile:
            exe_path = Path(nuitka_onefile).resolve()
        else:
            exe_path = Path(sys.executable).resolve()

        install_dir = exe_path.parent
        exe_name = self.config.executable_name.strip() or exe_path.name
        return install_dir, exe_path, exe_name

    def preflight_check(self, package_format: str) -> None:
        """Fail fast before downloading large binaries if target cannot be updated."""
        if is_mas_build():
            raise UpdateEnvironmentError(
                "Mac App Store (.pkg) builds do not support in-app updates."
            )

        fmt = package_format.lower()
        if fmt == "dmg":
            target_app = self._resolve_macos_target_app()
            # Compare in POSIX form, the form macOS paths take, whatever the host.
            target_str = target_app.as_posix()
            if "/AppTranslocation/" in target_str:
                raise UpdatePermissionError(
                    "App is running under macOS App Translocation. Move it to /Applications first."
                )
            if target_str.startswith("/Volumes/") and not _is_directory_writable(target_app.parent):
                raise UpdatePermissionError(
                    "App is running from a read-only disk image. Move it to /Applications first."
                )
            if not _is_directory_writable(target_app.parent):
                raise UpdatePermissionError(
                    f"No write permission for {target_app.parent}. Update manually or move the app."
                )
            if target_app.exists() and not os.access(target_app, os.W_OK):
                raise UpdatePermissionError(f"No write permission to replace {target_app}.")
        elif fmt == "appimage":
            appimage_path = self._resolve_linux_appimage()
            if not _is_directory_writable(appimage_path.parent):
                raise UpdatePermissionError(
                    f"No write permission in {appimage_path.parent} "
                    f"to replace {appimage_path.name}."
                )
        elif fmt == "zip":
            install_dir, _exe_path, _exe_name = self._resolve_windows_target()
            if not _is_directory_writable(install_dir):
                raise UpdatePermissionError(
                    f"No write permission in {install_dir}. "
                    "Move the portable folder to a user-writable location."
                )
            for rel in self.config.preserve_paths:
                _validate_preserve_relpath(rel)
        else:
            raise UpdateError(f"Unsupported update package format: {package_format!r}")

    # ------------------------------------------------------------------
    # Step 1: Check Remote Manifest
    # ------------------------------------------------------------------

    def check_for_updates(self) -> UpdateInfo | None:
        """Fetch latest.json and return UpdateInfo if remote version is strictly newer."""
        if is_mas_build():
            logger.debug("Skipping update check on Mac App Store build.")
            return None

        proxies = self._get_proxies()
        url = self.latest_json_url
        logger.info("Checking for updates at %s (proxy=%s)", url, bool(proxies))

        try:
            resp = requests.get(
                url,
                timeout=self.config.connect_timeout,
                proxies=proxies,
                headers={"User-Agent": f"{self.config.app_name}-Updater"},
            )
            resp.raise_for_status()
        except requests.HTTPError as exc:
            status = getattr(exc.response, "status_code", "unknown")
            reason = getattr(exc.response, "reason", "HTTP Error")
            # Re-raise showing canonical URL rather than GitHub's redirect target
            raise requests.HTTPError(f"{status} {reason} — {url}", response=exc.response) from exc

        data: dict[str, Any] = resp.json()
        remote_ver_str = str(data.get("version", "")).strip()
        if not remote_ver_str:
            raise ValueError("Update manifest is missing 'version'")

        cmp_result = compare_versions(self.config.current_version, remote_ver_str)
        logger.info(
            "Version check: current=%s, remote=%s, cmp=%d",
            self.config.current_version,
            remote_ver_str,
            cmp_result,
        )

        if cmp_result <= 0:
            return None

        platforms = data.get("platforms") or {}
        if not isinstance(platforms, dict):
            raise ValueError("Update manifest has invalid 'platforms' field")

        current_key = self._get_platform_key()
        matched_key: str | None = None
        platform_info: dict[str, Any] | None = None

        for candidate in platform_lookup_candidates(current_key):
            entry = platforms.get(candidate)
            if isinstance(entry, dict) and entry.get("url"):
                matched_key = candidate
                platform_info = entry
                break

        if not matched_key or not platform_info:
            raise ValueError(f"No update artifact published for platform '{current_key}'")

        download_url = str(platform_info.get("url", "")).strip()
        checksum = str(platform_info.get("checksum", "")).strip()
        if not download_url or not checksum:
            raise ValueError(f"Missing download URL or checksum for platform '{matched_key}'")

        package_format = infer_package_format(download_url, str(platform_info.get("format", "")))
        if package_format not in SUPPORTED_UPDATE_FORMATS:
            raise UpdateError(f"Unsupported update package format: {package_format!r}")

        html_url = str(data.get("html_url", "")).strip() or _derive_release_page_url(
            self.config.repo, remote_ver_str, download_url
        )

        return UpdateInfo(
            version=remote_ver_str.lstrip("vV"),
            notes=str(data.get("notes", "")),
            pub_date=str(data.get("pub_date", "")),
            checksum=checksum,
            download_url=download_url,
            platform_key=matched_key,
            package_format=package_format,
            html_url=html_url,
        )

    # ------------------------------------------------------------------
    # Step 2: Download, Verify SHA256, and Install
    # ------------------------------------------------------------------

    def download_and_install(
        self,
        info: UpdateInfo,
        on_progress: Callable[[int, int], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> InstallResult:
        """Preflight, stream-download, verify SHA256, and apply platform update."""
        # Fail fast before downloading large binaries
        self.preflight_check(info.package_format)

        slug = _sanitize_slug(self.config.app_name)
        work_dir = Path(tempfile.mkdtemp(prefix=f"{slug}_upd_"))
        filename = (
            Path(urlparse(info.download_url).path).name
            or f"{slug}-{info.version}.{info.package_format}"
        )
        pkg_path = work_dir / filename
        keep_work_dir = False

        try:
            # 1. Streaming download
            if on_status:
                on_status("downloading")
            proxies = self._get_proxies()
            logger.info("Downloading update from %s to %s", info.download_url, pkg_path)

            with requests.get(
                info.download_url,
                stream=True,
                timeout=self.config.download_timeout,
                proxies=proxies,
                headers={"User-Agent": f"{self.config.app_name}-Updater"},
            ) as resp:
                resp.raise_for_status()
                total_size = int(
                    resp.headers.get("content-length") or resp.headers.get("Content-Length") or 0
                )
                downloaded = 0

                with pkg_path.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=self.config.chunk_size):
                        if cancel_check and cancel_check():
                            raise UpdateCancelledError("Update download cancelled.")
                        if chunk:
                            fh.write(chunk)
                            downloaded += len(chunk)
                            if on_progress:
                                on_progress(downloaded, total_size)

            if cancel_check and cancel_check():
                raise UpdateCancelledError("Update download cancelled.")

            # 2. SHA256 verification
            if on_status:
                on_status("verifying")
            logger.info("Verifying SHA256 checksum...")
            hasher = hashlib.sha256()
            with pkg_path.open("rb") as fh:
                while True:
                    if cancel_check and cancel_check():
                        raise UpdateCancelledError("Update verification cancelled.")
                    block = fh.read(self.config.chunk_size)
                    if not block:
                        break
                    hasher.update(block)
            computed_sha = hasher.hexdigest()

            if computed_sha.lower() != info.checksum.lower():
                logger.error("SHA256 mismatch: expected %s, got %s", info.checksum, computed_sha)
                pkg_path.unlink(missing_ok=True)
                raise UpdateChecksumError(
                    f"Checksum mismatch! Expected {info.checksum}, got {computed_sha}"
                )

            # 3. Platform-specific installation
            if on_status:
                on_status("installing")

            fmt = info.package_format.lower()
            if fmt == "dmg":
                return self._install_macos_dmg(pkg_path, info)
            if fmt == "appimage":
                return self._install_linux_appimage(pkg_path, info)
            if fmt == "zip":
                result = self._install_windows_portable_zip(pkg_path, work_dir, info)
                keep_work_dir = True  # Deferred .bat cleans up work_dir after applying update
                return result

            raise UpdateError(f"Unsupported package format: {info.package_format!r}")
        finally:
            if not keep_work_dir:
                shutil.rmtree(work_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Platform Installer 1: macOS (.dmg)
    # ------------------------------------------------------------------

    def _install_macos_dmg(self, dmg_path: Path, info: UpdateInfo) -> InstallResult:
        target_app = self._resolve_macos_target_app()
        slug = _sanitize_slug(self.config.app_name)
        mount_point = Path(tempfile.mkdtemp(prefix=f"{slug}_mnt_"))

        logger.info("Attaching DMG %s at %s", dmg_path, mount_point)
        attach = subprocess.run(
            ["hdiutil", "attach", str(dmg_path), "-nobrowse", "-mountpoint", str(mount_point)],
            capture_output=True,
            text=True,
            check=False,
        )
        if attach.returncode != 0:
            shutil.rmtree(mount_point, ignore_errors=True)
            raise UpdateError(f"Failed to mount DMG: {attach.stderr.strip()}")

        try:
            apps = sorted(mount_point.glob("*.app"))
            if not apps:
                raise UpdateError(f"No .app bundle found inside {mount_point}")
            src_app = apps[0]

            if target_app.exists():
                escaped_target = str(target_app).replace("\\", "\\\\").replace('"', '\\"')
                script = f'tell application "Finder" to move POSIX file "{escaped_target}" to trash'
                trash_res = subprocess.run(
                    ["osascript", "-e", script],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if trash_res.returncode != 0:
                    logger.warning(
                        "osascript trash failed (%s); moving old app aside",
                        trash_res.stderr.strip(),
                    )
                    backup = Path(tempfile.gettempdir()) / f"{slug}_old_{os.getpid()}.app"
                    if backup.exists():
                        shutil.rmtree(backup, ignore_errors=True)
                    try:
                        target_app.rename(backup)
                        shutil.rmtree(backup, ignore_errors=True)
                    except OSError:
                        shutil.rmtree(target_app, ignore_errors=True)

            ditto_res = subprocess.run(
                ["ditto", str(src_app), str(target_app)],
                capture_output=True,
                text=True,
                check=False,
            )
            if ditto_res.returncode != 0:
                raise UpdateError(f"Failed to install .app via ditto: {ditto_res.stderr.strip()}")

            # Strip Gatekeeper quarantine xattrs so user is not blocked on relaunch
            subprocess.run(
                ["xattr", "-cr", str(target_app)],
                capture_output=True,
                text=True,
                check=False,
            )
            logger.info("Successfully installed macOS update to %s", target_app)
        finally:
            subprocess.run(
                ["hdiutil", "detach", str(mount_point), "-force"],
                capture_output=True,
                check=False,
            )
            shutil.rmtree(mount_point, ignore_errors=True)

        return InstallResult(version=info.version, requires_restart=True, auto_relaunching=False)

    # ------------------------------------------------------------------
    # Platform Installer 2: Linux (.AppImage)
    # ------------------------------------------------------------------

    def _install_linux_appimage(self, downloaded_path: Path, info: UpdateInfo) -> InstallResult:
        target_appimage = self._resolve_linux_appimage()
        # Stage in target_appimage.parent so os.replace() stays on the same filesystem (no EXDEV)
        staged_path = target_appimage.parent / f".{target_appimage.name}.new.{os.getpid()}"
        try:
            shutil.copy2(downloaded_path, staged_path)
            os.chmod(staged_path, 0o755)
            os.replace(staged_path, target_appimage)
            logger.info("Atomically replaced AppImage at %s", target_appimage)
        except Exception:
            staged_path.unlink(missing_ok=True)
            raise

        return InstallResult(version=info.version, requires_restart=True, auto_relaunching=False)

    # ------------------------------------------------------------------
    # Platform Installer 3: Windows Portable (.zip)
    # ------------------------------------------------------------------

    def _install_windows_portable_zip(
        self,
        zip_path: Path,
        work_dir: Path,
        info: UpdateInfo,
    ) -> InstallResult:
        install_dir, target_exe, exe_name = self._resolve_windows_target()
        extract_dir = work_dir / "extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)

        _safe_extract_zip(zip_path, extract_dir)
        zip_path.unlink(missing_ok=True)

        src_root = _resolve_extracted_root(extract_dir, exe_name)
        slug = _sanitize_slug(self.config.app_name)
        bat_path = Path(tempfile.gettempdir()) / f"{slug}_apply_update_{os.getpid()}.bat"
        error_log = Path(tempfile.gettempdir()) / f"{slug}_update_error.log"

        if self.config.windows_mode == "onefile":
            script_text = self._render_windows_onefile_bat(
                pid=os.getpid(),
                src_root=src_root,
                target_exe=target_exe,
                exe_name=exe_name,
                work_dir=work_dir,
                error_log=error_log,
            )
        else:
            script_text = self._render_windows_onedir_bat(
                pid=os.getpid(),
                src_root=src_root,
                install_dir=install_dir,
                exe_name=exe_name,
                work_dir=work_dir,
                preserve_paths=self.config.preserve_paths,
                error_log=error_log,
            )

        bat_path.write_text(script_text, encoding="utf-8", newline="\r\n")
        logger.info("Staged Windows portable update script at %s", bat_path)

        return InstallResult(
            version=info.version,
            requires_restart=True,
            auto_relaunching=True,
            deferred_command=["cmd.exe", "/c", str(bat_path)],
            deferred_script_path=bat_path,
        )

    def _render_windows_onedir_bat(
        self,
        *,
        pid: int,
        src_root: Path,
        install_dir: Path,
        exe_name: str,
        work_dir: Path,
        preserve_paths: tuple[str, ...],
        error_log: Path,
    ) -> str:
        preserved_root = work_dir / "preserved"
        src_s = _bat_escape(str(src_root))
        dst_s = _bat_escape(str(install_dir))
        work_s = _bat_escape(str(work_dir))
        pres_s = _bat_escape(str(preserved_root))
        exe_s = _bat_escape(str(install_dir / exe_name))
        log_s = _bat_escape(str(error_log))
        app_s = _bat_escape(self.config.app_name)
        app_js = _js_escape(self.config.app_name)
        mshta_line = (
            "mshta \"javascript:var sh=new ActiveXObject('WScript.Shell');"
            "var log=sh.ExpandEnvironmentStrings('%ERR_LOG%');"
            f"sh.Popup('{app_js} update failed. Please check log:\\n'+log,"
            f"0,'{app_js} Update Error',16);close();\""
        )

        backup_lines: list[str] = []
        restore_lines: list[str] = []
        for raw_rel in preserve_paths:
            rel = _validate_preserve_relpath(raw_rel)
            rel_win = _bat_escape(str(rel).replace("/", "\\"))
            rel_parent_win = (
                _bat_escape(str(rel.parent).replace("/", "\\")) if str(rel.parent) != "." else ""
            )

            dst_item = f"{dst_s}\\{rel_win}"
            bak_item = f"{pres_s}\\{rel_win}"
            bak_parent = f"{pres_s}\\{rel_parent_win}" if rel_parent_win else pres_s
            dst_parent = f"{dst_s}\\{rel_parent_win}" if rel_parent_win else dst_s

            backup_lines.extend(
                [
                    f'if exist "{dst_item}\\*" (',
                    (
                        f'    robocopy "{dst_item}" "{bak_item}" '
                        "/E /R:3 /W:1 /NFL /NDL /NJH /NJS /NP >nul"
                    ),
                    f') else if exist "{dst_item}" (',
                    f'    if not exist "{bak_parent}" mkdir "{bak_parent}"',
                    f'    copy /Y "{dst_item}" "{bak_item}" >nul',
                    ")",
                ]
            )
            restore_lines.extend(
                [
                    f'if exist "{bak_item}\\*" (',
                    (
                        f'    robocopy "{bak_item}" "{dst_item}" '
                        "/E /R:3 /W:1 /NFL /NDL /NJH /NJS /NP >nul"
                    ),
                    f') else if exist "{bak_item}" (',
                    f'    if not exist "{dst_parent}" mkdir "{dst_parent}"',
                    f'    copy /Y "{bak_item}" "{dst_item}" >nul',
                    ")",
                ]
            )

        backup_block = (
            "\n".join(backup_lines) if backup_lines else "rem No preserve_paths configured"
        )
        restore_block = (
            "\n".join(restore_lines) if restore_lines else "rem No preserve_paths to restore"
        )

        return f"""@echo off
setlocal EnableExtensions
chcp 65001 >nul

set "PID={pid}"
set "SRC={src_s}"
set "DST={dst_s}"
set "WORK={work_s}"
set "ERR_LOG={log_s}"
set "WAIT_COUNT=0"

:wait_exit
tasklist /FI "PID eq %PID%" 2>nul | findstr /R /C:" %PID% " >nul
if not errorlevel 1 (
    set /a WAIT_COUNT+=1
    if %WAIT_COUNT% GEQ 60 goto err_timeout
    timeout /t 1 /nobreak >nul
    goto wait_exit
)

rem Brief grace period for Windows file handles to flush
timeout /t 1 /nobreak >nul

rem 1. Backup user-preserved paths (supports files and nested directories)
{backup_block}

rem 2. Non-destructive overlay copy (never wipes unrelated files in shared directories)
robocopy "%SRC%" "%DST%" /E /R:5 /W:2 /NFL /NDL /NJH /NJS /NP > "%ERR_LOG%" 2>&1
set "RC=%ERRORLEVEL%"
if %RC% GEQ 8 goto err_copy

rem 3. Restore preserved user paths so user config/data always wins
{restore_block}

rem 4. Cleanup staging files and relaunch updated application
if exist "%ERR_LOG%" del /F /Q "%ERR_LOG%" >nul 2>&1
rmdir /S /Q "%WORK%" >nul 2>&1
start "" "{exe_s}"
(goto) 2>nul & del /F /Q "%~f0"
exit /b 0

:err_timeout
echo Update failed: {app_s} (PID %PID%) did not exit within 60 seconds. > "%ERR_LOG%"
goto show_error

:err_copy
echo Update failed: robocopy exited with code %RC%. >> "%ERR_LOG%"

:show_error
{mshta_line}
exit /b 1
"""

    def _render_windows_onefile_bat(
        self,
        *,
        pid: int,
        src_root: Path,
        target_exe: Path,
        exe_name: str,
        work_dir: Path,
        error_log: Path,
    ) -> str:
        candidate = src_root / exe_name
        if not candidate.is_file():
            exes = sorted(src_root.glob("*.exe"))
            if not exes:
                raise UpdateError(f"No .exe found inside extracted zip at {src_root}")
            candidate = exes[0]

        src_exe_s = _bat_escape(str(candidate))
        dst_exe_s = _bat_escape(str(target_exe))
        work_s = _bat_escape(str(work_dir))
        log_s = _bat_escape(str(error_log))
        app_s = _bat_escape(self.config.app_name)
        app_js = _js_escape(self.config.app_name)
        mshta_line = (
            "mshta \"javascript:var sh=new ActiveXObject('WScript.Shell');"
            "var log=sh.ExpandEnvironmentStrings('%ERR_LOG%');"
            f"sh.Popup('{app_js} update failed. Please check log:\\n'+log,"
            f"0,'{app_js} Update Error',16);close();\""
        )

        return f"""@echo off
setlocal EnableExtensions
chcp 65001 >nul

set "PID={pid}"
set "SRC_EXE={src_exe_s}"
set "DST_EXE={dst_exe_s}"
set "WORK={work_s}"
set "ERR_LOG={log_s}"
set "WAIT_COUNT=0"

:wait_exit
tasklist /FI "PID eq %PID%" 2>nul | findstr /R /C:" %PID% " >nul
if not errorlevel 1 (
    set /a WAIT_COUNT+=1
    if %WAIT_COUNT% GEQ 60 goto err_timeout
    timeout /t 1 /nobreak >nul
    goto wait_exit
)

timeout /t 1 /nobreak >nul

set "COPY_TRY=0"
:retry_copy
copy /Y "%SRC_EXE%" "%DST_EXE%" > "%ERR_LOG%" 2>&1
if not errorlevel 1 goto copy_ok
set /a COPY_TRY+=1
if %COPY_TRY% GEQ 5 goto err_copy
timeout /t 2 /nobreak >nul
goto retry_copy

:copy_ok
if exist "%ERR_LOG%" del /F /Q "%ERR_LOG%" >nul 2>&1
rmdir /S /Q "%WORK%" >nul 2>&1
start "" "%DST_EXE%"
(goto) 2>nul & del /F /Q "%~f0"
exit /b 0

:err_timeout
echo Update failed: {app_s} (PID %PID%) did not exit within 60 seconds. > "%ERR_LOG%"
goto show_error

:err_copy
echo Update failed: could not replace %DST_EXE%. >> "%ERR_LOG%"

:show_error
{mshta_line}
exit /b 1
"""
