[Home](index.md) · **Download & Install** · [1. First 5 Minutes](01-first-5-minutes.md) · [2. Quire](02-quire-writer.md) · [3. Ledger](03-ledger-spreadsheet.md) · [4. Lectern](04-lectern-presentations.md) · [5. Highlights & Shortcuts](05-highlights-and-tips.md) · [AI & MCP](mcp.md) · [6. Privacy Policy](privacy_policy.md)

---

# Download & Install ATBOffice

Thank you for your interest in ATBOffice! ATBOffice is available as prebuilt native packages for **macOS** (`arm64` Apple Silicon), **Windows** (`x64`), and **Linux** (`x86_64` and `arm64` / `aarch64`), and can also run directly from **Python 3.12+ source** on any desktop platform. Choose the section below for your operating system.

---

## 1. macOS

> [!IMPORTANT]
> **System & Architecture Requirements**
>
> - **Standalone DMG Installer**: Native **`arm64` DMG** for Apple Silicon (M1 / M2 / M3 / M4), supporting **macOS 12.0 (Monterey) or later**. Code-signed with Apple Developer ID and notarized by Apple.
> - **Mac App Store Edition**: Currently **in review (coming soon)** for Apple Silicon (`arm64`) Macs.
> - **Intel (`x86_64`) Macs**: Prebuilt Intel packages are not published; Intel Mac users can run ATBOffice directly from Python 3.12+ source (see [Section 4](#4-install-from-source-python-312)).

| Your Mac Configuration | Recommended Option | Minimum OS |
| :--- | :--- | :--- |
| **Apple Silicon (M1 / M2 / M3 / M4)** + macOS 12.0 or later | Standalone **`macos-arm64` DMG** (Recommended) or **Mac App Store** *(Coming Soon)* | macOS 12.0 |
| **Intel (`x86_64`)** | [Install from Source (Python 3.12+)](#4-install-from-source-python-312) | macOS 12.0+ (Python 3.12+) |

*Tip: Not sure which chip or macOS version you have? Click ** > About This Mac** in the top-left corner to check your Chip/Processor and macOS version.*

### 1.1 Standalone DMG Installer (Recommended)

Download the signed and notarized Apple Silicon DMG from either channel below:

- **GitHub Releases**: [github.com/aitobox/ATBOffice/releases](https://github.com/aitobox/ATBOffice/releases)
- **Download Mirror**: [storage.aitobox.com/@s/atbcenter/ATBOffice](https://storage.aitobox.com/@s/atbcenter/ATBOffice)
  - **`ATBOffice-<version>-macos-arm64.dmg`**: For Apple Silicon (M1 / M2 / M3 / M4) Macs (macOS 12.0+)

1. Double-click `ATBOffice-<version>-macos-arm64.dmg` to mount the disk image.
2. Drag **ATBOffice.app** into your **Applications** folder.
3. Eject the disk image and launch **ATBOffice** from `/Applications` or Launchpad.

- **Signing, Updates & AI (MCP)**: Direct DMG releases are **code-signed and notarized** by Apple, include the built-in **[AI Assistant (MCP) server](mcp.md)**, and support **in-app updates** (**Check for Updates** in the Start Center or **Help → Check for Updates**).
- **Verify Checksum (optional)**:
  ```bash
  shasum -a 256 -c ATBOffice-<version>-macos-arm64.dmg.sha256
  ```

### 1.2 Mac App Store *(Coming Soon — In Review)*

The **Mac App Store** edition of ATBOffice is currently under review and will be available soon on the official Mac App Store for Apple Silicon Macs, providing automatic App Store updates and native macOS App Sandbox protection.

*Note: Mac App Store builds run inside the Apple App Sandbox — updates are delivered exclusively through the App Store, and both in-app GitHub update checks and the local [AI Assistant (MCP) server](mcp.md) are disabled in store builds. Do **not** download `ATBOffice-<version>-macos-arm64-mas.pkg` from GitHub Releases for manual installation; that file is signed solely for Apple Transporter submission to App Store Connect.*

---

## 2. Windows

ATBOffice ships as a self-contained portable archive for **64-bit Windows (`x64` / `x86_64`, Windows 10 or Windows 11)** with Python, Qt 6, bundled CJK fonts, spelling dictionaries, and the [AI Assistant (MCP) server](mcp.md) included—no separate installer or runtime setup required.

### 2.1 Portable ZIP Archive (`x64`)

Download the portable Windows archive from either channel below:

- **GitHub Releases**: [github.com/aitobox/ATBOffice/releases](https://github.com/aitobox/ATBOffice/releases)
- **Download Mirror**: [storage.aitobox.com/@s/atbcenter/ATBOffice](https://storage.aitobox.com/@s/atbcenter/ATBOffice)
  - **`ATBOffice-<version>-windows-x64.zip`**: Portable archive for 64-bit Windows (`x64`)

1. Extract `ATBOffice-<version>-windows-x64.zip` into a **user-writable folder**, such as `%LOCALAPPDATA%\ATBOffice` or `D:\Apps\ATBOffice`.
   *(Avoid administrator-protected directories such as `C:\Program Files\` so built-in in-app updates can run without permission prompts.)*
2. Open the extracted `ATBOffice` folder and double-click **`atboffice.exe`**.
3. *(Optional)* Right-click `atboffice.exe` and choose **Pin to taskbar** or **Send to → Desktop (create shortcut)** for quick access.

- **Verify Checksum & SmartScreen**:
  - Verify the archive in PowerShell before first launch and compare the hash against `ATBOffice-<version>-windows-x64.zip.sha256` or `checksums.txt`:
    ```powershell
    Get-FileHash .\ATBOffice-<version>-windows-x64.zip -Algorithm SHA256
    ```
  - If Windows SmartScreen displays *"Windows protected your PC"* on first launch, confirm the SHA-256 hash above, then click **More info → Run anyway**.
- **Updates**: Supports **in-app updates** (**Check for Updates** in the Start Center or **Help → Check for Updates**, verified via SHA-256) when extracted in a user-writable folder.

---

## 3. Linux

ATBOffice runs natively on **Wayland** and **X11** (`QT_QPA_PLATFORM` defaults to `wayland;xcb`; set `QT_QPA_PLATFORM=xcb` to force X11) across both **`x86_64`** (`amd64`) and **`arm64`** (`aarch64`) Linux distributions:

- **`x86_64` (`amd64`)**: `glibc >= 2.28`, `libstdc++` (`GLIBCXX >= 3.4.25`) — Ubuntu 20.04+, Debian 10+, Fedora 36+, RHEL / AlmaLinux / Rocky Linux 8+, openSUSE Leap 15+, Arch Linux.
- **`arm64` (`aarch64`)**: `glibc >= 2.31`, `libstdc++` (`GLIBCXX >= 3.4.28`) — Ubuntu 20.04+, Debian 11+, Raspberry Pi OS Bullseye+, Fedora 36+, RHEL / AlmaLinux / Rocky Linux 9+, Arch Linux ARM.

### 3.1 Install via Official Package Repositories (Recommended)

Installing from our GPG-signed repositories at **[aitobox.github.io/ATBOffice](https://aitobox.github.io/ATBOffice/)** integrates ATBOffice with your distribution's package manager so future releases upgrade automatically alongside system updates.

#### Ubuntu / Debian / Linux Mint / Deepin (`apt` — `amd64` & `arm64`)

1. Add the signing key and repository source once:
   ```bash
   curl -fsSL https://aitobox.github.io/ATBOffice/atboffice.gpg | sudo tee /usr/share/keyrings/atboffice.gpg >/dev/null
   curl -fsSL https://aitobox.github.io/ATBOffice/atboffice.sources | sudo tee /etc/apt/sources.list.d/atboffice.sources >/dev/null
   ```

2. Install ATBOffice:
   ```bash
   sudo apt update
   sudo apt install atboffice
   ```

- **Upgrade**: `sudo apt update && sudo apt upgrade`
- **Uninstall**: `sudo apt remove atboffice`

#### Fedora / RHEL / Rocky Linux / AlmaLinux (`dnf` — `x86_64` & `aarch64`)

1. Add the repository definition and install ATBOffice (`dnf` automatically imports and verifies the GPG key on first install):
   ```bash
   sudo curl -fsSL https://aitobox.github.io/ATBOffice/atboffice.repo -o /etc/yum.repos.d/atboffice.repo
   sudo dnf install atboffice
   ```

- **Upgrade**: `sudo dnf upgrade`
- **Uninstall**: `sudo dnf remove atboffice`

#### openSUSE (`zypper` — `x86_64` & `aarch64`)

1. Import the signing key, add the repository, and install ATBOffice:
   ```bash
   sudo rpm --import https://aitobox.github.io/ATBOffice/atboffice.asc
   sudo zypper addrepo -f https://aitobox.github.io/ATBOffice/atboffice.repo
   sudo zypper refresh
   sudo zypper install atboffice
   ```

- **Upgrade**: `sudo zypper update atboffice`
- **Uninstall**: `sudo zypper remove atboffice`

#### Arch Linux / Manjaro / EndeavourOS (`x86_64`)

- **Via AUR helper** (`atboffice-bin`):
  ```bash
  yay -S atboffice-bin    # or: paru -S atboffice-bin
  ```

- **Build directly from a release `PKGBUILD`** (download `PKGBUILD` from [GitHub Releases](https://github.com/aitobox/ATBOffice/releases) into an empty directory):
  ```bash
  makepkg -si
  ```

- **Upgrade**: `yay -Syu` (or re-run `makepkg -si` with the latest `PKGBUILD`)
- **Uninstall**: `sudo pacman -R atboffice-bin`

### 3.2 Manual Package Download & Installation

If you prefer offline installation, cannot add external repositories, or do not have root privileges (portable AppImage / `.tar.gz`), download the package matching your distribution and CPU architecture from:

- **GitHub Releases**: [github.com/aitobox/ATBOffice/releases](https://github.com/aitobox/ATBOffice/releases)
- **Download Mirror**: [storage.aitobox.com/@s/atbcenter/ATBOffice](https://storage.aitobox.com/@s/atbcenter/ATBOffice)

*(Check your architecture with `uname -m`: `x86_64` corresponds to `amd64` / `x86_64`; `aarch64` corresponds to `arm64` / `aarch64`.)*

1. **Debian / Ubuntu local `.deb` package** (`x86_64` or `arm64`):
   ```bash
   sudo apt update
   sudo apt install ./ATBOffice-<version>-linux-x86_64.deb    # or -linux-arm64.deb on ARM64
   ```
   Installs package `atboffice` into `/opt/atboffice`, exposes `atboffice` on `/usr/bin/atboffice`, and registers the desktop launcher icon.

2. **Fedora / RHEL / openSUSE local `.rpm` package** (`x86_64` or `arm64`):
   ```bash
   # Fedora / RHEL / Rocky / AlmaLinux
   sudo dnf install ./ATBOffice-<version>-linux-x86_64.rpm    # or -linux-arm64.rpm on ARM64

   # openSUSE (import the GPG key first for signed RPM verification)
   sudo rpm --import https://aitobox.github.io/ATBOffice/atboffice.asc
   sudo zypper install ./ATBOffice-<version>-linux-x86_64.rpm    # or -linux-arm64.rpm on ARM64
   ```
   *Tip: Prefer `dnf` or `zypper` over raw `rpm -i` so shared desktop dependencies (`libxcb-cursor`, `mesa-libGL`, etc.) are resolved automatically.*

3. **Portable AppImage** (`x86_64`, no root required):
   ```bash
   chmod +x ATBOffice-<version>-linux-x86_64.AppImage
   ./ATBOffice-<version>-linux-x86_64.AppImage
   ```
   If your system lacks FUSE 2 (`libfuse2` / `libfuse2t64`), run without FUSE:
   ```bash
   ./ATBOffice-<version>-linux-x86_64.AppImage --appimage-extract-and-run
   ```

4. **Portable Binary Tarball (`.tar.gz` — `x86_64` & `arm64`, no root required)**:
   ```bash
   tar -xzf ATBOffice-<version>-linux-x86_64.tar.gz    # or -linux-arm64.tar.gz
   ./ATBOffice-<version>-linux-x86_64/bin/atboffice
   ```
   The tarball bundles Python, Qt 6, and XCB glue libraries (including `libxcb-cursor`), so it runs in place even on minimal systems. Optional: symlink `./bin/atboffice` into `~/.local/bin/atboffice` (or `/usr/local/bin/atboffice`) and copy `atboffice.desktop` / `atboffice.svg` to `~/.local/share/`.

5. **Verify Checksums & Updating**:
   - Verify any downloaded package before installing using its matching `.sha256` sidecar (or `sha256sum -c --ignore-missing checksums.txt`):
     ```bash
     sha256sum -c ATBOffice-<version>-linux-x86_64.tar.gz.sha256
     ```
   - **Updates**: Portable `.AppImage` builds support **in-app updates** (**Check for Updates** in the Start Center or **Help → Check for Updates**, verified via SHA-256). `.deb`, `.rpm`, and AUR installs update cleanly through `apt`, `dnf`, `zypper`, or `yay` / `makepkg`, while portable `.tar.gz` archives update by extracting a newer release tarball.

---

## 4. Install from Source (Python 3.12+)

Running from source works on **macOS** (both Apple Silicon and Intel `x86_64`), **Windows**, and **Linux** with **Python 3.12 or higher**:

```bash
git clone https://github.com/aitobox/ATBOffice.git
cd ATBOffice

python -m venv .venv
# Activate your virtual environment:
#   macOS / Linux:        source .venv/bin/activate
#   Windows (PowerShell): .venv\Scripts\Activate.ps1

python -m pip install -e .
```

All prebuilt packages in Sections 1–3 already bundle the [AI Assistant (MCP) server](mcp.md). When installing from source, enable it with the optional `mcp` extra:

```bash
python -m pip install -e ".[mcp]"
```

Launch the unified Start Center or any standalone editor directly:

```bash
atboffice            # Start Center (or: python -m atboffice)
atboffice-quire      # Quire — Word Processor
atboffice-ledger     # Ledger — Spreadsheet
atboffice-lectern    # Lectern — Presentations
```

---

## 5. Release Package Naming Guide

All downloadable release packages across macOS, Windows, and Linux follow the unified convention **`ATBOffice-<version>-<platform>-<arch>.<ext>`** (while internal Debian/RPM metadata uses package name `atboffice`, so commands like `sudo apt install atboffice` and `sudo dnf install atboffice` remain consistent across versions).

| Filename on GitHub Releases | Platform | Architecture | Format / Purpose |
|---|---|---|---|
| `ATBOffice-<ver>-macos-arm64.dmg` | macOS 12+ | Apple Silicon (`arm64`) | Signed & notarized standalone macOS disk image installer |
| `ATBOffice-<ver>-macos-arm64-mas.pkg` | macOS 12+ | Apple Silicon (`arm64`) | Signed Mac App Store submission bundle *(for Apple Transporter / App Store Connect upload only — not for direct end-user installation)* |
| `ATBOffice-<ver>-windows-x64.zip` | Windows 10/11 | `x64` (`x86_64`) | Portable Windows archive (`ATBOffice/atboffice.exe`, no installer required) |
| `ATBOffice-<ver>-linux-x86_64.AppImage` | Linux | `x86_64` | Single-file portable AppImage (supports in-app updates) |
| `ATBOffice-<ver>-linux-x86_64.tar.gz` | Linux | `x86_64` | Extract-and-run portable archive |
| `ATBOffice-<ver>-linux-arm64.tar.gz` | Linux | `arm64` / `aarch64` | Extract-and-run portable archive |
| `ATBOffice-<ver>-linux-x86_64.deb` | Debian / Ubuntu | `x86_64` (`amd64`) | Native `.deb` package (package name: `atboffice`) |
| `ATBOffice-<ver>-linux-arm64.deb` | Debian / Ubuntu | `arm64` (`aarch64`) | Native `.deb` package (package name: `atboffice`) |
| `ATBOffice-<ver>-linux-x86_64.rpm` | Fedora / RHEL / openSUSE | `x86_64` | GPG-signed native `.rpm` package (package name: `atboffice`) |
| `ATBOffice-<ver>-linux-arm64.rpm` | Fedora / RHEL / openSUSE | `arm64` (`aarch64`) | GPG-signed native `.rpm` package (package name: `atboffice`) |
| `PKGBUILD`, `.SRCINFO` | Arch Linux | `x86_64` | AUR (`atboffice-bin`) / `makepkg` build recipe (uses `linux-x86_64.tar.gz`) |
| `*.sha256`, `*.sig`, `checksums.txt`, `latest.json` | All | All | SHA-256 checksums, Ed25519 Linux signatures, and built-in updater manifest |
| `Packages`, `Packages.gz`, `Release`, `Release.gpg`, `InRelease`, `atboffice.gpg`, `atboffice.asc` | Linux (APT / RPM) | `amd64`, `arm64` | GPG-signed flat APT repository metadata & public signing keys (used automatically by `apt` / `zypper`; manual downloaders can ignore these) |

---

[← Back to Handbook Home](index.md) | [Next: 1. First 5 Minutes →](01-first-5-minutes.md)
