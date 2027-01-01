; ATBOffice Windows Inno Setup 6 Installer Script
; Encoding: UTF-8 with BOM, CRLF line endings.

#ifndef MyAppName
  #define MyAppName "ATBOffice"
#endif
#ifndef MyAppVersion
  #define MyAppVersion "1.8.0"
#endif
#ifndef MyAppVersionNumeric
  #define MyAppVersionNumeric "1.8.0.0"
#endif
#ifndef MyAppExeName
  #define MyAppExeName "atboffice.exe"
#endif
#ifndef MyAppPublisher
  #define MyAppPublisher "AIToBox INC"
#endif
#ifndef MyAppURL
  #define MyAppURL "https://github.com/aitobox/ATBOffice"
#endif
#ifndef MyAppSupportURL
  #define MyAppSupportURL "https://office.aitobox.com"
#endif
#ifndef MyDistDir
  #define MyDistDir "..\..\dist\nuitka_windows\atboffice_launcher.dist"
#endif
#ifndef MyOutputDir
  #define MyOutputDir "..\..\dist"
#endif
#ifndef MyOutputBaseFilename
  #define MyOutputBaseFilename "ATBOffice-1.8.0-windows-x64-setup"
#endif
#ifndef MyIconFile
  #define MyIconFile "..\..\src\atboffice\resources\icons\atboffice.ico"
#endif
#ifndef MyLicenseFile
  #define MyLicenseFile "..\..\LICENSE"
#endif
#ifndef ChineseSimplifiedIsl
  #define ChineseSimplifiedIsl "ChineseSimplified.isl"
#endif

[Setup]
; Stable unique GUID shared across upgrades so Windows replaces prior installs cleanly.
AppId={{8F3B5C1E-4D2A-4A79-9E6B-3C1A7D2E5F80}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppSupportURL}
AppUpdatesURL={#MyAppURL}/releases
VersionInfoVersion={#MyAppVersionNumeric}
VersionInfoProductName={#MyAppName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=ATBOffice Suite
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile={#MyLicenseFile}
SetupIconFile={#MyIconFile}
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir={#MyOutputDir}
OutputBaseFilename={#MyOutputBaseFilename}
#if VER >= 0x06030000
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#else
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
#endif
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
; Default to per-user install (no UAC prompt, supports in-app auto-update), allowing override to all users.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ChangesAssociations=yes
CloseApplications=force
RestartApplications=no
ShowLanguageDialog=auto
LanguageDetectionMethod=uilanguage

[Languages]
Name: "chinesesimplified"; MessagesFile: "{#ChineseSimplifiedIsl}"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
chinesesimplified.PrivilegesRequiredOverrideCurrentUserRecommended=仅为我安装(&M)（推荐，支持应用内自动更新）
chinesesimplified.PrivilegesRequiredOverrideAllUsers=为所有用户安装(&A)（需管理员权限，后续仅支持手动下载更新）
chinesesimplified.PrivilegesRequiredOverrideText2=%1 可以仅为您安装（推荐，支持应用内自动更新），或为所有用户安装（需要管理员权限，应用内自动更新将不可用，后续只能手动下载新版更新）。
english.PrivilegesRequiredOverrideCurrentUserRecommended=Install for me &only (recommended — supports in-app auto-update)
english.PrivilegesRequiredOverrideAllUsers=Install for &all users (requires admin privileges; manual updates only)
english.PrivilegesRequiredOverrideText2=%1 can be installed for you only (recommended — supports in-app auto-update), or for all users (requires administrative privileges; in-app auto-update is unavailable and you must download updates manually).

[CustomMessages]
chinesesimplified.AdminManualUpdateTitle=更新说明（所有用户安装模式）：
chinesesimplified.AdminManualUpdateNote=您选择了“为所有用户安装”（需要管理员权限）。在此模式下应用内自动更新不可用，后续版本需要您手动下载最新安装包进行更新。
chinesesimplified.AssociateFilesTask=将 ATBOffice 设为 .docx、.xlsx、.xls、.pptx 文档的默认打开程序
chinesesimplified.FileAssociationsGroup=文件关联：
chinesesimplified.QuireShortcut=ATBOffice Quire（文字）
chinesesimplified.LedgerShortcut=ATBOffice Ledger（表格）
chinesesimplified.LecternShortcut=ATBOffice Lectern（演示）
chinesesimplified.DocxDescription=ATBOffice 文档 (.docx)
chinesesimplified.XlsxDescription=ATBOffice 工作簿 (.xlsx)
chinesesimplified.XlsDescription=ATBOffice 旧版工作簿 (.xls)
chinesesimplified.PptxDescription=ATBOffice 演示文稿 (.pptx)

english.AdminManualUpdateTitle=Update Notice (All Users Install Mode):
english.AdminManualUpdateNote=You selected "Install for all users" (requires administrator privileges). In-app auto-update is unavailable in this mode; please download and install newer versions manually.
english.AssociateFilesTask=Set ATBOffice as the default program for .docx, .xlsx, .xls, and .pptx files
english.FileAssociationsGroup=File associations:
english.QuireShortcut=ATBOffice Quire
english.LedgerShortcut=ATBOffice Ledger
english.LecternShortcut=ATBOffice Lectern
english.DocxDescription=ATBOffice Document (.docx)
english.XlsxDescription=ATBOffice Spreadsheet (.xlsx)
english.XlsDescription=ATBOffice Legacy Spreadsheet (.xls)
english.PptxDescription=ATBOffice Presentation (.pptx)

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "associate_files"; Description: "{cm:AssociateFilesTask}"; GroupDescription: "{cm:FileAssociationsGroup}"; Flags: unchecked

[Files]
Source: "{#MyDistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:QuireShortcut}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "quire"
Name: "{group}\{cm:LedgerShortcut}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "ledger"
Name: "{group}\{cm:LecternShortcut}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "lectern"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Register Open With application entry (HKA maps to HKCU for per-user, HKLM for all users).
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".docx"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".xlsx"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".xls"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".pptx"; ValueData: ""

; Register ATBOffice ProgIDs.
Root: HKA; Subkey: "Software\Classes\ATBOffice.Document"; ValueType: string; ValueName: ""; ValueData: "{cm:DocxDescription}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\ATBOffice.Document\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"
Root: HKA; Subkey: "Software\Classes\ATBOffice.Document\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

Root: HKA; Subkey: "Software\Classes\ATBOffice.Spreadsheet"; ValueType: string; ValueName: ""; ValueData: "{cm:XlsxDescription}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\ATBOffice.Spreadsheet\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"
Root: HKA; Subkey: "Software\Classes\ATBOffice.Spreadsheet\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

Root: HKA; Subkey: "Software\Classes\ATBOffice.LegacySpreadsheet"; ValueType: string; ValueName: ""; ValueData: "{cm:XlsDescription}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\ATBOffice.LegacySpreadsheet\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"
Root: HKA; Subkey: "Software\Classes\ATBOffice.LegacySpreadsheet\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

Root: HKA; Subkey: "Software\Classes\ATBOffice.Presentation"; ValueType: string; ValueName: ""; ValueData: "{cm:PptxDescription}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\ATBOffice.Presentation\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"
Root: HKA; Subkey: "Software\Classes\ATBOffice.Presentation\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

; Always add ATBOffice to OpenWithProgids (never delete shared extension keys on uninstall).
Root: HKA; Subkey: "Software\Classes\.docx\OpenWithProgids"; ValueType: string; ValueName: "ATBOffice.Document"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.xlsx\OpenWithProgids"; ValueType: string; ValueName: "ATBOffice.Spreadsheet"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.xls\OpenWithProgids"; ValueType: string; ValueName: "ATBOffice.LegacySpreadsheet"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.pptx\OpenWithProgids"; ValueType: string; ValueName: "ATBOffice.Presentation"; ValueData: ""; Flags: uninsdeletevalue

; Register Windows Default Apps capabilities.
Root: HKA; Subkey: "Software\ATBOffice\Capabilities"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\ATBOffice\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#MyAppName}"
Root: HKA; Subkey: "Software\ATBOffice\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "ATBOffice Suite (Quire, Ledger, Lectern)"
Root: HKA; Subkey: "Software\ATBOffice\Capabilities\FileAssociations"; ValueType: string; ValueName: ".docx"; ValueData: "ATBOffice.Document"
Root: HKA; Subkey: "Software\ATBOffice\Capabilities\FileAssociations"; ValueType: string; ValueName: ".xlsx"; ValueData: "ATBOffice.Spreadsheet"
Root: HKA; Subkey: "Software\ATBOffice\Capabilities\FileAssociations"; ValueType: string; ValueName: ".xls"; ValueData: "ATBOffice.LegacySpreadsheet"
Root: HKA; Subkey: "Software\ATBOffice\Capabilities\FileAssociations"; ValueType: string; ValueName: ".pptx"; ValueData: "ATBOffice.Presentation"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#MyAppName}"; ValueData: "Software\ATBOffice\Capabilities"; Flags: uninsdeletevalue

; Optional default file associations (opt-in task, unchecked by default).
Root: HKA; Subkey: "Software\Classes\.docx"; ValueType: string; ValueName: ""; ValueData: "ATBOffice.Document"; Flags: uninsdeletevalue; Tasks: associate_files
Root: HKA; Subkey: "Software\Classes\.xlsx"; ValueType: string; ValueName: ""; ValueData: "ATBOffice.Spreadsheet"; Flags: uninsdeletevalue; Tasks: associate_files
Root: HKA; Subkey: "Software\Classes\.xls"; ValueType: string; ValueName: ""; ValueData: "ATBOffice.LegacySpreadsheet"; Flags: uninsdeletevalue; Tasks: associate_files
Root: HKA; Subkey: "Software\Classes\.pptx"; ValueType: string; ValueName: ""; ValueData: "ATBOffice.Presentation"; Flags: uninsdeletevalue; Tasks: associate_files

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  S: String;
begin
  S := '';
  if MemoUserInfoInfo <> '' then
    S := S + MemoUserInfoInfo + NewLine + NewLine;
  if MemoDirInfo <> '' then
    S := S + MemoDirInfo + NewLine + NewLine;
  if MemoTypeInfo <> '' then
    S := S + MemoTypeInfo + NewLine + NewLine;
  if MemoComponentsInfo <> '' then
    S := S + MemoComponentsInfo + NewLine + NewLine;
  if MemoGroupInfo <> '' then
    S := S + MemoGroupInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then
    S := S + MemoTasksInfo + NewLine + NewLine;
  if IsAdminInstallMode then
    S := S + ExpandConstant('{cm:AdminManualUpdateTitle}') + NewLine
           + Space + ExpandConstant('{cm:AdminManualUpdateNote}') + NewLine;
  Result := S;
end;
