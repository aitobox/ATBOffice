# Design: macOS App Store (`.pkg`) Packaging in GitHub Actions

## 1. Intent & Why

ATBOffice currently builds, signs (`Developer ID Application`), notarizes, and publishes a macOS ARM64 `.dmg` via `.github/workflows/release.yml` and `scripts/build/build_macos.py`. To distribute ATBOffice through the **Mac App Store (MAS)** as well, CI needs to produce an App Store-compliant, App Sandbox-enabled `.pkg` alongside the `.dmg` and publish both to GitHub Releases so the maintainer can upload the `.pkg` to App Store Connect using Transporter.

### Goals
1. Produce a Mac App Store-compliant, Apple-signed, App Sandbox-enabled `.pkg` (`ATBOffice-<ver>-macos-arm64-mas.pkg`) from the existing `build-macos` GitHub Actions job.
2. Compile with Nuitka **once** per CI run and produce both `.dmg` (Developer ID + notarized) and `-mas.pkg` (MAS signed) from isolated copies of the raw `.app`.
3. Reuse the existing Bundle ID `com.aitobox.atboffice` and existing GitHub Secrets (`MAC_CERTS_P12_BASE64`, `MAC_CERTS_PASSWORD`, `MAC_PROVISION_PROFILE_BASE64`, `APPLE_TEAM_ID`).
4. Automatically publish `-mas.pkg` alongside `.dmg`, Linux `.AppImage`, and Windows `.zip` to GitHub Releases.
5. Hide/disable GitHub Releases update-check UI entry points and fix App Sandbox `QSettings` preference domain routing in MAS builds.
6. Support targeting `dmg`, `mas-pkg`, or `all` locally and via `workflow_dispatch`.

### Non-Goals
- Automatic upload to App Store Connect / TestFlight or automated App Store review submission from CI.
- Universal (`x86_64` + `arm64`) binaries (remains `arm64`-only, matching the current DMG).
- Security-Scoped Bookmarks for persistent sandbox access to Recent Files across restarts (deferred to a follow-up after App Store testing).
- Hardcoding `ITSAppUsesNonExemptEncryption` in `Info.plist` (handled in App Store Connect compliance form because ATBOffice bundles `msoffcrypto-tool`).

### Anti-Goals
- Breaking existing DMG signing, notarization, `build_macos()`, `package.py`, or `workflow_dispatch` callers.
- Silently producing an unsigned or Developer-ID-signed `.pkg` when `--strict-signing` is enabled.
- Doubling macOS CI runner minutes with duplicate Nuitka compilations.
- Misleading direct GitHub Releases downloaders into picking `-mas.pkg` instead of `.dmg` (mitigated via `-mas.pkg` suffix and documentation).

---

## 2. Constraints

- `MAC_CERTS_P12_BASE64` holds a combined `.p12` containing:
  - `Developer ID Application`
  - `Apple Distribution` (or `3rd Party Mac Developer Application`)
  - `3rd Party Mac Developer Installer` (or `Mac Installer Distribution`)
- `MAC_PROVISION_PROFILE_BASE64` holds the Base64-encoded Mac App Store Provisioning Profile for `com.aitobox.atboffice`.
- `CFBundleVersion` for Mac App Store must be 1–3 dot-separated non-negative integers (`^\d+(?:\.\d+){0,2}$`, Apple ITMS-90059/90060) and must strictly increase per upload for a given `CFBundleShortVersionString`.
- Must pass all CI checks: `ruff check .`, `ruff format --check .`, `mypy src/atboffice/core`, `QT_QPA_PLATFORM=offscreen pytest -n auto`, and never check `PYTEST_CURRENT_TEST` in product code.

---

## 3. Approaches Considered

- **Approach A (Selected): Single macOS CI job + single Nuitka compile + dual-variant staging in `build_macos.py`.**
  - Imports the combined `.p12` into a temporary keychain once, runs Nuitka once, clones `ATBOffice.app` (`shutil.copytree(..., symlinks=True)`) into isolated DMG and MAS staging directories, signs/packages each per its distribution rules, and uploads both artifacts from `build-macos` to `publish-release`.
  - Saves ~50% macOS runner minutes and guarantees binary parity between DMG and MAS builds.
- **Approach B (Rejected): Two parallel macOS CI jobs (`build-macos-dmg` and `build-macos-mas`).**
  - Provides job-level failure isolation, but doubles expensive macOS Nuitka compilation time and runner quota.
- **Approach C (Rejected): One compile job + two downstream packaging jobs transferring `.app` artifact.**
  - High artifact upload/download overhead (~300MB PySide6 bundle) and fragile symlink handling across `actions/upload-artifact`.

---

## 4. Detailed Design

### 4.1 Keychain & Multi-Identity Discovery (`scripts/build/build_macos.py`)
- Pass `-T /usr/bin/productbuild` alongside `/usr/bin/codesign` and `/usr/bin/productsign` in `security import`.
- Query `security find-identity -v -p codesigning <keychain>` for:
  - `identity` (Developer ID Application, fallback `"-"`)
  - `mas_app_identity` (`Apple Distribution:` or `3rd Party Mac Developer Application:`, else `None`)
- Query `security find-identity -v <keychain>` (without `-p codesigning`, because installer certificates do not satisfy the codesigning policy) for:
  - `mas_installer_identity` (`3rd Party Mac Developer Installer:` or `Mac Installer Distribution:`, else `None`)
- Extend `KeychainContext` with `mas_app_identity: str | None = None` and `mas_installer_identity: str | None = None`.

### 4.2 MAS Entitlements & Provisioning Profile
- `scripts/build/entitlements_mas.plist` (main `ATBOffice.app`):
  - `com.apple.security.app-sandbox`: `true`
  - `com.apple.security.files.user-selected.read-write`: `true`
  - `com.apple.security.print`: `true`
  - Explicitly excludes `com.apple.security.cs.disable-library-validation`, `com.apple.security.cs.allow-jit`, `com.apple.security.cs.allow-unsigned-executable-memory`, and `com.apple.security.get-task-allow`.
- `scripts/build/entitlements_mas_inherit.plist` (nested helper executables/sub-bundles):
  - `com.apple.security.app-sandbox`: `true`
  - `com.apple.security.inherit`: `true`
- `embed_provisioning_profile(app_path, profile_bytes)` writes `MAC_PROVISION_PROFILE_BASE64` to `Contents/embedded.provisionprofile` before MAS signing.
- When signing the outer MAS `.app`, merge `com.apple.application-identifier` and `com.apple.developer.team-identifier` from `embedded.provisionprofile` (via `security cms -D -i`, falling back to `APPLE_TEAM_ID` + `com.aitobox.atboffice`) into a temporary entitlements plist.

### 4.3 MAS `Info.plist` Patching & `LSMinimumSystemVersion` Alignment
- `patch_mas_info_plist(app_path, version=None, build_number=None)` updates the MAS staging copy:
  - `CFBundleIdentifier` = `"com.aitobox.atboffice"`
  - `CFBundleShortVersionString` = `_resolve_macos_bundle_version(version)`
  - `CFBundleVersion` = validated `--build-number` matching `^\d+(?:\.\d+){0,2}$` (CI passes `github.run_number`), falling back to `CFBundleShortVersionString` locally
  - `LSApplicationCategoryType` = `"public.app-category.productivity"`
  - `LSMinimumSystemVersion` = `max("12.0", max_macho_minos)` scanned via `otool -l` across Mach-O files in the bundle (plus any existing valid `LSMinimumSystemVersion`)
  - `ATBOfficeDistributionChannel` = `"mas"`

### 4.4 MAS Signing & `.pkg` Creation
- Extend `sign_app_bundle(..., mode="developer-id" | "mas", nested_entitlements_path=None)`:
  - `developer-id` mode remains unchanged.
  - `mas` mode runs inside-out signing (`xattr -cr`, `relocate_macos_bundle_resources`, leaf Mach-O -> nested bundles -> outer `.app`) with `--force --timestamp` (no `--options runtime`), no entitlements on `.dylib`/`.so`/`.framework`, `entitlements_mas_inherit.plist` on nested executables/sub-bundles, merged `entitlements_mas.plist` on outer `.app`, and `codesign --verify --deep --strict --verbose=2`.
- `create_mas_pkg(app_path, pkg_output_path, installer_identity=None, keychain_path=None)`:
  - Runs `/usr/bin/productbuild --component <app_path> /Applications [--sign <installer_identity>] [--keychain <keychain_path>] <pkg_output_path>`.
  - Validates non-empty file and runs `/usr/sbin/pkgutil --check-signature <pkg_output_path>` when signed.
- Naming: `ATBOffice-<ver>-macos-arm64-mas.pkg`.

### 4.5 Dual-Target Orchestration (`build_macos.py` & `package.py`)
- Add `--target {dmg,mas-pkg,all}` (default `dmg` for backward compatibility; CI passes `all` or dispatch selection) and `--build-number` to `build_macos.py` and `package.py macos`.
- `build_macos_targets(...) -> dict[str, Path]` validates targets, build numbers, and `--strict-signing` credentials upfront before Nuitka runs, runs `run_nuitka_build(...)` once, clones `ATBOffice.app` into independent staging directories, builds requested targets, and cleans up the temporary keychain in `finally`.
- `build_macos(...)` delegates to `build_macos_targets(...)` and returns a `Path` for backward compatibility.

### 4.6 GitHub Actions Workflow (`.github/workflows/release.yml`)
- Constrain `build-macos` pip install with `"PySide6>=6.6,<6.11"` so release wheels do not pull PySide6 6.12's `minos 26.0` Mach-O headers.
- Add `workflow_dispatch` inputs `macos_target` (`all`, `dmg`, `mas-pkg`, default `all`) and `macos_build_number` (default `""`, using `github.run_number` when empty).
- Upload `macos-dmg` (`dist/*.dmg`) and `macos-mas-pkg` (`dist/*.pkg`) conditionally with `if-no-files-found: error`; `publish-release` publishes both to GitHub Releases.

### 4.7 MAS Runtime Adaptations (`src/atboffice/`)
- `src/atboffice/core/distribution.py`: `is_mas_build() -> bool` checks `sys.platform == "darwin"` and (`APP_SANDBOX_CONTAINER_ID`, `Contents/_MASReceipt/receipt`, or `ATBOfficeDistributionChannel == "mas"` in enclosing `.app/Contents/Info.plist`).
- Guard/hide GitHub Releases update checks when `is_mas_build()` is `True`:
  - `core/updater.py` (`check_for_updates` early return)
  - `ui/shell/mac_menu.py` (`check_updates` omitted from Help menu)
  - `ui/shell/start_center.py` (`btn_update` hidden, `btn_about` spans bottom row)
  - `ui/dialogs/about_dialog.py` (`btn_check_update` hidden)
  - `modules/common/assistant_scout.py` (update menu item omitted)
- Fix `QSettings` preference domain under App Sandbox:
  - Add `create_qsettings()` in `core/settings.py` returning `QSettings("aitobox.com", "atboffice")` (maps to `com.aitobox.atboffice.plist`) when `is_mas_build()` is `True`, and `QSettings("ATBOffice", "ATBOffice")` otherwise.
  - Use `create_qsettings()` in `AppSettings` and `FunctionCatalogService`, and set `organizationDomain("aitobox.com")` / `applicationName("atboffice")` / `applicationDisplayName("ATBOffice")` in `ATBApplication.__init__` when `is_mas_build()` is `True`.

### 4.8 Tests & Documentation
- Expand `tests/test_build_macos.py`, `tests/test_release_workflow.py`, and add `tests/core/test_distribution.py`.
- Update `docs/build.md` with MAS `.pkg` packaging, combined `.p12` instructions, `CFBundleVersion` rules, `-mas.pkg` vs `.dmg` distinction, and Transporter upload steps.
