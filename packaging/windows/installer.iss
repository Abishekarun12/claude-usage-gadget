; Inno Setup script for Claude Usage Gadget (Windows).
; Built by windows/build.ps1:  iscc /DAppVersion=2.0.0 packaging\windows\installer.iss
; Per-user install: no administrator rights needed.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Claude Usage Gadget"
#define AppExe "ClaudeUsageGadget.exe"

[Setup]
AppId={{6F2B3C1E-8A4D-4C7B-9E21-3D5A7F0C9B42}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Abishek Arunachalam
AppPublisherURL=https://abishek-portfolio.vercel.app
AppSupportURL=https://github.com/Abishekarun12/claude-usage-gadget/issues
AppUpdatesURL=https://github.com/Abishekarun12/claude-usage-gadget/releases
AppCopyright=Copyright (c) 2026 Abishek Arunachalam
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Abishek Arunachalam
VersionInfoDescription={#AppName} setup
DefaultDirName={localappdata}\Programs\ClaudeUsageGadget
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=ClaudeUsageGadget-Setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
LicenseFile=..\..\LICENSE
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "startup"; Description: "Start {#AppName} when I sign in to Windows"; GroupDescription: "Start-up:"
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\..\dist\ClaudeUsageGadget\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; drop files of the previous version before copying the new ones
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; Comment: "Show your Claude usage limits"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ClaudeUsageGadget"; ValueData: """{app}\{#AppExe}"""; Tasks: startup; Flags: uninsdeletevalue

[Run]
; also runs after a silent update, so the app comes back by itself
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName} now"; Flags: nowait postinstall

[UninstallRun]
; take the gadget's hooks out of Claude Code's settings first
Filename: "{app}\{#AppExe}"; Parameters: "--claude-live off"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveHooks"
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#AppExe}"; Flags: runhidden; RunOnceId: "StopApp"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox('Also remove your settings and the saved Personal / Office logins of Claude Usage Gadget?' + #13#10#13#10 +
              'Claude Code itself stays logged in either way.', mbConfirmation, MB_YESNO) = IDYES then
    begin
      DelTree(ExpandConstant('{userappdata}\ClaudeUsageGadget'), True, True, True);
      DelTree(ExpandConstant('{localappdata}\ClaudeUsageGadget'), True, True, True);
    end;
end;
