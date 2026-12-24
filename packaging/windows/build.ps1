# Builds the Windows app:
#   dist\ClaudeUsageGadget-Portable.exe   single exe, runs from anywhere
#   dist\ClaudeUsageGadget-Setup.exe      installer (needs Inno Setup 6: winget install JRSoftware.InnoSetup)
#
# Run from the repo root in PowerShell:   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Needs Python 3.12 (python.org or winget install Python.Python.3.12).

$ErrorActionPreference = "Stop"
Set-Location (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent)

$Version = (Select-String -Path claude_usage_gadget.py -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Claude Usage Gadget $Version"

python -m pip install --upgrade pip
python -m pip install -r packaging\windows\requirements.txt

New-Item -ItemType Directory -Force build, dist | Out-Null

# Windows version resource shown in the exe's Properties
$parts = ($Version.Split(".") + @("0")) -join ","
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($parts), prodvers=($parts)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Abishek Arunachalam'),
      StringStruct('FileDescription', 'Claude Usage Gadget'),
      StringStruct('FileVersion', '$Version'),
      StringStruct('ProductName', 'Claude Usage Gadget'),
      StringStruct('ProductVersion', '$Version'),
      StringStruct('LegalCopyright', 'Copyright (c) 2026 Abishek Arunachalam. MIT licence.'),
      StringStruct('OriginalFilename', 'ClaudeUsageGadget.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@ | Set-Content -Encoding UTF8 build\version_info.txt

$common = @(
  "--noconfirm", "--clean", "--windowed",
  "--icon", "packaging\windows\app.ico",
  "--version-file", "build\version_info.txt",
  "--hidden-import", "look_win", "--hidden-import", "paths", "--hidden-import", "hookclient", "--hidden-import", "hooks_setup",
  "--exclude-module", "gi", "--exclude-module", "look",
  "--exclude-module", "tkinter",
  "windows_app.py"
)

# installer build: a folder (starts faster)
python -m PyInstaller --onedir --name ClaudeUsageGadget @common
# portable build: one exe
python -m PyInstaller --onefile --name ClaudeUsageGadget-Portable @common

# smoke test: both exes must start and load every module (a missing import exits non-zero)
foreach ($exe in "dist\ClaudeUsageGadget\ClaudeUsageGadget.exe", "dist\ClaudeUsageGadget-Portable.exe") {
  $p = Start-Process $exe -ArgumentList "--version" -Wait -PassThru -NoNewWindow `
         -RedirectStandardOutput build\smoke.txt -RedirectStandardError build\smoke_err.txt
  $out = (Get-Content build\smoke.txt -Raw) + (Get-Content build\smoke_err.txt -Raw)
  Write-Host "$exe --version -> exit $($p.ExitCode): $out"
  if ($p.ExitCode -ne 0) { throw "$exe failed its start-up test" }
  if ($out -notmatch [regex]::Escape($Version)) { Write-Warning "$exe didn't print version $Version" }
}

$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
if (Test-Path $iscc) {
  & $iscc "/DAppVersion=$Version" packaging\windows\installer.iss
  if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
} else {
  Write-Warning "Inno Setup not found - skipped ClaudeUsageGadget-Setup.exe"
}

Get-ChildItem dist\*.exe | Format-Table Name, Length
