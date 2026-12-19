# Builds dist\Elkk (PyInstaller onedir + libobs runtime), the portable zip and Elkk-Studio-Setup.exe.
# Needs: .venv with PySide6 + pyinstaller (see README), runtime\ (python tools\make_runtime.py), Inno Setup 6.
param([string]$Version = "1.3.0")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path "runtime\bin\obs.dll")) { & $py tools\make_runtime.py }
if (-not (Test-Path "assets\elkk.ico")) { & $py tools\make_icon.py }

Remove-Item build, dist -Recurse -Force -ErrorAction SilentlyContinue
# name and version inside Elkk.exe (code signing checks them)
$v = (@($Version.Split(".")) + "0")[0..3] -join ", "
@"
VSVersionInfo(ffi=FixedFileInfo(filevers=($v), prodvers=($v)), kids=[StringFileInfo([StringTable('040904B0', [
  StringStruct('ProductName', 'Elkk Studio'), StringStruct('ProductVersion', '$Version'),
  StringStruct('FileDescription', 'Elkk Studio'), StringStruct('FileVersion', '$Version'),
  StringStruct('CompanyName', 'Elkk'), StringStruct('LegalCopyright', 'GPL-2.0-or-later'),
  StringStruct('OriginalFilename', 'Elkk.exe')])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"@ | Set-Content version_info.txt
& $py -m PyInstaller --noconfirm --clean --onedir --windowed --name Elkk --icon assets\elkk.ico --version-file (Join-Path $root "version_info.txt") `
    --exclude-module tkinter --exclude-module pytest --exclude-module unittest `
    --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQuick --exclude-module PySide6.Qt3DCore `
    launcher.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }

$app = Join-Path $root "dist\Elkk"
Copy-Item runtime (Join-Path $app "runtime") -Recurse
# libobs looks for these helper programs next to the host executable (Elkk.exe)
foreach ($h in "obs-ffmpeg-mux.exe", "obs-nvenc-test.exe", "obs-amf-test.exe", "obs-qsv-test.exe") {
    Copy-Item (Join-Path $root "runtime\bin\$h") $app -ErrorAction SilentlyContinue
}
Copy-Item LICENSE, README.md, THIRD_PARTY.md, PRIVACY.md $app
Copy-Item assets\elkk.ico $app
if (Test-Path elkapp\google_client.json) { Copy-Item elkapp\google_client.json $app }   # "Connect YouTube"
else { Write-Warning "elkapp\google_client.json is missing: this build has no Connect YouTube button" }
Copy-Item assets\fonts (Join-Path $app "fonts") -Recurse      # the interface font and its licence
Copy-Item assets\tutorial (Join-Path $app "tutorial") -Recurse     # pictures for Help, Tutorial

# Code signing uses the ELKK Tweaks certificate and script; skipped when its config is absent
$store = "C:\Users\USER\Desktop\ElkMacro\ELKK-Store\app"
$sign = Test-Path "$store\signing.cfg"
if ($sign) {
    powershell -NoProfile -ExecutionPolicy Bypass -File "$store\sign.ps1" $app
    if ($LASTEXITCODE) { throw "Signing failed" }
} else { Write-Warning "signing.cfg not found: this build is unsigned" }

$zip = Join-Path $root "dist\Elkk-Studio-$Version-portable.zip"
Remove-Item $zip -ErrorAction SilentlyContinue
Compress-Archive -Path $app -DestinationPath $zip -CompressionLevel Optimal

$iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { $iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe" }   # build server
if ($sign) {
    & $iscc "/DAppVersion=$Version" /DSIGN "/Selkksign=powershell.exe -NoProfile -ExecutionPolicy Bypass -File `$q$store\sign.ps1`$q `$f" installer\elkk.iss
} else { & $iscc "/DAppVersion=$Version" installer\elkk.iss }
if ($LASTEXITCODE) { throw "Inno Setup failed" }
Get-ChildItem dist | Where-Object { -not $_.PSIsContainer } | Select-Object Name, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 1) } }
