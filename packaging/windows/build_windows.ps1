<#
.SYNOPSIS
    Build a single-file Windows x64 installer (VoPort-Setup-<ver>.exe).
.DESCRIPTION
    Packages host/tray_app.py with PyInstaller (excluding heavy offline models/),
    generates a multi-resolution Windows .ico brand icon, and compiles a single
    self-contained Inno Setup installer .exe that:
      - Defaults to user-scope installation (%LOCALAPPDATA%\Programs\VoPort) with
        ZERO UAC elevation required (so normal users and AI agents can run
        `VoPort-Windows-x64-Setup.exe /VERYSILENT /NORESTART` unattended)
      - Optionally supports machine-wide admin install (/ALLUSERS), automatically
        configuring Windows Defender Firewall (TCP 8768 / UDP 8769) silently
      - Creates Desktop / Start Menu shortcuts and optional Start-with-Windows auto-launch
      - Cleanly stops any running VoPort.exe before upgrading and launches the new build
      - Removes firewall rules cleanly on admin uninstall
#>
[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$Python = "",
    [string]$OutDir = "",
    [string]$IsccPath = "",
    [switch]$InstallDeps,
    [switch]$CreateZip
)

$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$PackagingDir = Join-Path $RootDir "packaging"
$SpecFile = Join-Path $PackagingDir "pyinstaller.spec"
if ([string]::IsNullOrWhiteSpace($Version)) {
    $VersionFile = Join-Path $RootDir "VERSION"
    if (Test-Path $VersionFile) {
        $Version = (Get-Content -Raw $VersionFile).Trim()
    } else {
        $Version = "1.3.41"
    }
}
$CleanVersion = $Version.TrimStart("v")

if ([string]::IsNullOrWhiteSpace($OutDir)) {
    $OutDir = Join-Path $RootDir "dist\windows"
} elseif (-not [System.IO.Path]::IsPathRooted($OutDir)) {
    $OutDir = [System.IO.Path]::GetFullPath((Join-Path (Get-Location).Path $OutDir))
}

if ([string]::IsNullOrWhiteSpace($Python)) {
    $VenvPy = Join-Path $RootDir ".venv\Scripts\python.exe"
    if (Test-Path $VenvPy) {
        $Python = $VenvPy
    } else {
        $Python = (Get-Command python -ErrorAction Stop).Source
    }
}

$WorkDir = Join-Path $RootDir "build\pyinstaller-windows"
$DistPyi = Join-Path $RootDir "dist\pyinstaller-windows"

Write-Host "==> Building VoPort v$CleanVersion single-file Windows installer"
Write-Host "    Python: $Python"

if ($InstallDeps) {
    Write-Host "[1/4] Installing desktop dependencies and PyInstaller..."
    & $Python -m pip install --upgrade pip
    & $Python -m pip install -r (Join-Path $PackagingDir "requirements-desktop.txt") "pyinstaller>=6.0.0"
} else {
    Write-Host "[1/4] Verifying PyInstaller availability..."
    & $Python -m PyInstaller --version | Out-Null
}

Write-Host "[2/4] Generating Windows .ico and running PyInstaller (slim bundle without models/)..."
if (Test-Path $WorkDir) { Remove-Item -Recurse -Force $WorkDir }
if (Test-Path $DistPyi) { Remove-Item -Recurse -Force $DistPyi }
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$IconPath = Join-Path $WorkDir "voport.ico"
$IconGenPy = @"
import sys
from pathlib import Path
sys.path.insert(0, r'$RootDir\host')
from tray_app import build_tray_icon_image
img = build_tray_icon_image(size=256, online=True, lightweight=False)
img.save(r'$IconPath', format='ICO', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
print('ICO generated:', Path(r'$IconPath').stat().st_size, 'bytes')
"@
& $Python -c $IconGenPy

$env:VOPORT_VERSION = $CleanVersion
$env:VOPORT_ICON_ICO = $IconPath
& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --workpath $WorkDir `
    --distpath $DistPyi `
    $SpecFile

$AppDir = Join-Path $DistPyi "VoPort"
if (-not (Test-Path $AppDir)) {
    throw "Expected PyInstaller output directory not found: $AppDir"
}

if ($CreateZip) {
    Write-Host "[3/4] Creating optional portable ZIP archive..."
    $ZipPath = Join-Path $OutDir "VoPort-win64.zip"
    if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
    Compress-Archive -Path $AppDir -DestinationPath $ZipPath -CompressionLevel Optimal
} else {
    Write-Host "[3/4] Skipping portable ZIP (single-file Setup EXE mode)..."
}

Write-Host "[4/4] Compiling single-file Windows installer with Inno Setup..."
$IsccExe = ""
if (-not [string]::IsNullOrWhiteSpace($IsccPath) -and (Test-Path $IsccPath)) {
    $IsccExe = (Resolve-Path $IsccPath).Path
} else {
    $cmdIscc = Get-Command iscc -ErrorAction SilentlyContinue
    if ($cmdIscc) {
        $IsccExe = $cmdIscc.Source
    } else {
        $candidates = @(
            "${env:ProgramFiles}\Inno Setup 7\ISCC.exe",
            "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
            "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
            "$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe",
            "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
        )
        foreach ($c in $candidates) {
            if (Test-Path $c) {
                $IsccExe = $c
                break
            }
        }
    }
}

if ([string]::IsNullOrWhiteSpace($IsccExe)) {
    throw "Inno Setup compiler (ISCC.exe) not found. Install Inno Setup 6 or pass -IsccPath."
}

Write-Host "    Using ISCC: $IsccExe"
$IssPath = Join-Path $WorkDir "voport.iss"
$LicensePath = Join-Path $RootDir "LICENSE"
$SetupBaseName = "VoPort-Setup-$CleanVersion"

$IssContent = @"
[Setup]
AppId={{8E9B7F2A-4D26-4E9B-9E8A-4D32A7B5C101}
AppName=VoPort
AppVersion=$CleanVersion
AppPublisher=VoPort
DefaultDirName={autopf}\VoPort
DefaultGroupName=VoPort
SetupIconFile=$IconPath
UninstallDisplayIcon={app}\VoPort.exe
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=$OutDir
OutputBaseFilename=$SetupBaseName
LicenseFile=$LicensePath
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
CloseApplications=force
RestartApplications=no
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut (VoPort)"; GroupDescription: "Additional options:"
Name: "autostart"; Description: "Start VoPort automatically with Windows"; GroupDescription: "Additional options:"

[Files]
Source: "$AppDir\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\VoPort"; Filename: "{app}\VoPort.exe"
Name: "{group}\Uninstall VoPort"; Filename: "{uninstallexe}"
Name: "{autodesktop}\VoPort"; Filename: "{app}\VoPort.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "VoPort"; ValueData: """{app}\VoPort.exe"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
; Configure Windows Defender Firewall silently when running in admin/all-users mode (skipped in non-admin user mode so UAC is never required)
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""VoPort (App)"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AI Passport Companion (App)"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""VoPort (App)"" dir=in action=allow program=""{app}\VoPort.exe"" enable=yes profile=private,domain"; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""VoPort (HTTP 8768)"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AI Passport Companion (HTTP 8768)"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""VoPort (HTTP 8768)"" dir=in action=allow protocol=TCP localport=8768 profile=private,domain"; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""VoPort (UDP Discovery 8769)"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AI Passport Companion (UDP Discovery 8769)"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""VoPort (UDP Discovery 8769)"" dir=in action=allow protocol=UDP localport=8769 profile=private,domain"; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."; Check: IsAdminInstallMode
; Automatically launch standalone companion desktop window when setup finishes (also runs in silent upgrade mode with --minimized)
Filename: "{app}\VoPort.exe"; Parameters: "--minimized"; Flags: nowait runasoriginaluser; Check: WizardSilent
Filename: "{app}\VoPort.exe"; Description: "Launch VoPort"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""VoPort (App)"""; Flags: runhidden; RunOnceId: "DelFwApp"; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""VoPort (HTTP 8768)"""; Flags: runhidden; RunOnceId: "DelFwHttp"; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""VoPort (UDP Discovery 8769)"""; Flags: runhidden; RunOnceId: "DelFwUdp"; Check: IsAdminInstallMode

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  // Gracefully stop any running VoPort.exe (including legacy Program Files installs)
  // so the single-instance tray lock (~/.voport/tray.lock) is released before upgrade.
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM VoPort.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
"@

Set-Content -Path $IssPath -Value $IssContent -Encoding UTF8
& $IsccExe $IssPath

$SetupExe = Join-Path $OutDir "$SetupBaseName.exe"
if (-not (Test-Path $SetupExe)) {
    throw "Expected installer not found: $SetupExe"
}

Write-Host "==> Done!"
Get-Item $SetupExe | Select-Object FullName, @{Name="SizeMB";Expression={[math]::Round($_.Length / 1MB, 2)}}
