[Home](index.md) · **Download & Install** · [1. First 5 Minutes](01-first-5-minutes.md) · [2. Quire](02-quire-writer.md) · [3. Ledger](03-ledger-spreadsheet.md) · [4. Lectern](04-lectern-presentations.md) · [5. Highlights & Shortcuts](05-highlights-and-tips.md) · [6. Privacy Policy](privacy_policy.md)

---

# Download & Install ATBOffice

Download the latest prebuilt installers, packages, and portable archives from **[GitHub Releases](https://github.com/aitobox/ATBOffice/releases/latest)**, or install on Linux via our official GPG-signed package repositories at **[aitobox.github.io/ATBOffice](https://aitobox.github.io/ATBOffice/)**.

---

## Quick Overview

| Platform | Architecture | Package / Channel | Updates |
|---|---|---|---|
| **macOS** | Apple Silicon (`arm64`) | `ATBOffice-<version>-macos-arm64.dmg` | Built-in updater (GitHub Releases) |
| **macOS** | Apple Silicon (`arm64`) | Mac App Store (`.pkg` store edition) | Apple App Store |
| **Windows** | `x64` (`x86_64`) | `ATBOffice-<version>-windows-x64.zip` | Built-in updater (writable folder) |
| **Linux (Debian / Ubuntu)** | `x86_64`, `arm64` | APT repository or `.deb` | `apt upgrade` |
| **Linux (Fedora / RHEL / Rocky / AlmaLinux)** | `x86_64`, `arm64` | DNF repository or `.rpm` | `dnf upgrade` |
| **Linux (openSUSE)** | `x86_64`, `arm64` | Zypper repository or `.rpm` | `zypper update` |
| **Linux (Arch / Manjaro / EndeavourOS)** | `x86_64` | AUR (`atboffice-bin`) or `PKGBUILD` | `yay -Syu` / `makepkg -si` |
| **Linux (Universal / Portable)** | `x86_64` | `ATBOffice-<version>-linux-x86_64.AppImage` | Built-in updater |
| **Linux (Portable Archive)** | `x86_64`, `arm64` | `ATBOffice-<version>-linux-<arch>.tar.gz` | Manual replacement |
| **From Source** | All platforms | Python 3.12+ (`pip install -e .`) | `git pull` |

> Replace `<version>` in filenames below with the release version number (for example, `1.4.0`).

---

## macOS (Apple Silicon `arm64`)

### Direct Download (DMG)

1. Download `ATBOffice-<version>-macos-arm64.dmg` from [GitHub Releases](https://github.com/aitobox/ATBOffice/releases/latest).
2. Double-click the `.dmg` file to mount it.
3. Drag **ATBOffice.app** into your **Applications** folder.
4. Eject the disk image and launch **ATBOffice** from Launchpad or `/Applications`.

- Direct DMG releases are **code-signed and notarized** by Apple.
- In-app update checks pull new DMG releases from GitHub Releases automatically when you click **Check for Updates** in the Start Center.

### Mac App Store

Mac App Store builds run inside the Apple App Sandbox. In-app updates are disabled in store builds; all updates are delivered automatically through the **Apple App Store**.

---

## Windows (`x64`)

1. Download `ATBOffice-<version>-windows-x64.zip` from [GitHub Releases](https://github.com/aitobox/ATBOffice/releases/latest).
2. Extract the archive into a **user-writable folder**, for example:
   - `%LOCALAPPDATA%\ATBOffice`
   - `D:\Apps\ATBOffice`
   *(Avoid protected folders such as `C:\Program Files\` if you want in-app updates to work without administrator prompts.)*
3. Run `atboffice.exe` inside the extracted folder.
4. *(Optional)* Right-click `atboffice.exe` → **Send to → Desktop (create shortcut)** or **Pin to taskbar** for quick access.

> **Windows SmartScreen note:** If Windows displays *"Windows protected your PC"* on first launch for an unsigned portable build, click **More info** → **Run anyway** after confirming the file's SHA-256 checksum below.

---

## Linux (`x86_64` & `arm64`)

### System Requirements

| Architecture | Minimum ABI | Tested Distributions |
|---|---|---|
| **`x86_64` (`amd64`)** | `glibc >= 2.28`, `GLIBCXX >= 3.4.25` | Ubuntu 20.04+, Debian 10+, Fedora 36+, RHEL / AlmaLinux / Rocky 8+, openSUSE Leap 15+, Arch Linux |
| **`arm64` (`aarch64`)** | `glibc >= 2.31`, `GLIBCXX >= 3.4.28` | Ubuntu 20.04+, Debian 11+, Raspberry Pi OS Bullseye+, Fedora 36+, RHEL / AlmaLinux / Rocky 9+ |

A Wayland or X11 desktop with OpenGL/EGL, `fontconfig`, D-Bus, and `xkbcommon` is required (included on standard desktop installations).

---

### Option 1: Official GPG-Signed Package Repositories *(Recommended)*

Installing through your distribution's package manager keeps ATBOffice updated automatically alongside the rest of your system. Repository configuration files and public keys are hosted at **[https://aitobox.github.io/ATBOffice/](https://aitobox.github.io/ATBOffice/)**.

#### Debian / Ubuntu (APT)

Supports `amd64` and `arm64` using the modern DEB822 `.sources` format:

```bash
curl -fsSL https://aitobox.github.io/ATBOffice/atboffice.gpg | sudo tee /usr/share/keyrings/atboffice.gpg >/dev/null
curl -fsSL https://aitobox.github.io/ATBOffice/atboffice.sources | sudo tee /etc/apt/sources.list.d/atboffice.sources >/dev/null
sudo apt update
sudo apt install atboffice
```

#### Fedora / RHEL / Rocky Linux / AlmaLinux (DNF)

Supports `x86_64` and `aarch64`:

```bash
sudo curl -fsSL https://aitobox.github.io/ATBOffice/atboffice.repo -o /etc/yum.repos.d/atboffice.repo
sudo dnf install atboffice
```

#### openSUSE Leap / Tumbleweed (Zypper)

Supports `x86_64` and `aarch64`:

```bash
sudo rpm --import https://aitobox.github.io/ATBOffice/atboffice.asc
sudo zypper addrepo -f https://aitobox.github.io/ATBOffice/atboffice.repo
sudo zypper refresh
sudo zypper install atboffice
```

#### Arch Linux (AUR)

Using an AUR helper such as `yay`:

```bash
yay -S atboffice-bin
```

If you prefer building without an AUR helper, download `PKGBUILD` from [GitHub Releases](https://github.com/aitobox/ATBOffice/releases/latest) into an empty directory and run:

```bash
makepkg -si
```

---

### Option 2: Direct Standalone Downloads from GitHub Releases

#### AppImage (`x86_64`)

No installation required, and supports built-in in-app updates:

```bash
chmod +x ATBOffice-<version>-linux-x86_64.AppImage
./ATBOffice-<version>-linux-x86_64.AppImage
```

> **No FUSE available?** (e.g., containers or minimal installs) Run with:
> ```bash
> ./ATBOffice-<version>-linux-x86_64.AppImage --appimage-extract-and-run
> ```

#### Direct `.deb` Package (`x86_64`, `arm64`)

```bash
sudo apt install ./ATBOffice-<version>-linux-x86_64.deb
# or on arm64:
sudo apt install ./ATBOffice-<version>-linux-arm64.deb
```

#### Direct `.rpm` Package (`x86_64`, `arm64`)

On Fedora / RHEL / Rocky / AlmaLinux:

```bash
sudo dnf install ./ATBOffice-<version>-linux-x86_64.rpm
# or on arm64:
sudo dnf install ./ATBOffice-<version>-linux-arm64.rpm
```

On openSUSE:

```bash
sudo zypper install ./ATBOffice-<version>-linux-x86_64.rpm
# or on arm64:
sudo zypper install ./ATBOffice-<version>-linux-arm64.rpm
```

*(If installing a local RPM without importing the signing key first, add `--allow-unsigned-rpm` with `zypper`.)*

#### Portable `.tar.gz` Archive (`x86_64`, `arm64`)

The portable tarball bundles Python, Qt 6, and XCB glue libraries (including `libxcb-cursor0`), so it runs even on minimal systems such as Ubuntu 20.04:

```bash
tar -xzf ATBOffice-<version>-linux-x86_64.tar.gz
./ATBOffice-<version>-linux-x86_64/bin/atboffice
```

*(Optional)* Symlink the launcher into your `PATH`:

```bash
sudo ln -s "$PWD/ATBOffice-<version>-linux-x86_64/bin/atboffice" /usr/local/bin/atboffice
```

`atboffice.desktop`, `atboffice.svg`, and `atboffice.png` are included inside the extracted directory if you want to add a desktop menu entry manually.

> **Wayland / X11 tip:** Linux launchers default to `QT_QPA_PLATFORM="wayland;xcb"` (preferring native Wayland and falling back to X11). To force X11 explicitly, launch with:
> ```bash
> QT_QPA_PLATFORM=xcb atboffice
> ```

---

## Install from Source (Python 3.12+)

Requirements: **Python 3.12 or higher** on Windows, macOS, or Linux.

```bash
git clone https://github.com/aitobox/ATBOffice.git
cd ATBOffice

python -m venv .venv
# Activate your virtual environment:
#   macOS / Linux: source .venv/bin/activate
#   Windows (PowerShell): .venv\Scripts\Activate.ps1

python -m pip install -e .
```

The packaged downloads above already contain the [MCP server for AI assistants](../mcp.md).
From source it is an optional extra:

```bash
python -m pip install -e ".[mcp]"
```

Launch the Start Center or an individual editor directly:

```bash
atboffice            # Start Center (or: python -m atboffice)
atboffice-quire      # Word Processor
atboffice-ledger     # Spreadsheet
atboffice-lectern    # Presentations
```

---

## Verifying Downloads (SHA-256)

Every GitHub Release includes `checksums.txt` and per-artifact `.sha256` sidecar files.

**Linux:**

```bash
sha256sum -c ATBOffice-<version>-linux-x86_64.tar.gz.sha256
# or check against checksums.txt:
sha256sum -c --ignore-missing checksums.txt
```

**macOS:**

```bash
shasum -a 256 -c --ignore-missing checksums.txt
```

**Windows (PowerShell):**

```powershell
Get-FileHash .\ATBOffice-<version>-windows-x64.zip -Algorithm SHA256
```

Compare the output hash against the corresponding line in `checksums.txt`.

---

## Updating & Need Help?

- **Built-in updater:** Supported on direct macOS `.dmg`, Windows portable `.zip` (in a writable folder), and Linux `.AppImage` builds via **Check for Updates** in the Start Center.
- **Package managers:** Update via `apt upgrade`, `dnf upgrade`, `zypper update`, or your AUR helper (`yay -Syu`).
- **Issues & feedback:** Open an issue on [GitHub Issues](https://github.com/aitobox/ATBOffice/issues) or email [office@aitobox.com](mailto:office@aitobox.com).

---

[← Back to Handbook Home](index.md) | [Next: 1. First 5 Minutes →](01-first-5-minutes.md)
