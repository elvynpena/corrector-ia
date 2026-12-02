# Compila CorrectorIA.exe con PyInstaller y crea el instalador con Inno Setup.
# Uso (PowerShell, en la carpeta del proyecto):
#   .\build.ps1                 # versión tomada de src\corrector_ia\__init__.py
#   .\build.ps1 -Version 0.2.0
param([string]$Version = "")

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not $Version) {
    $Version = (Select-String -Path "src\corrector_ia\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
}
Write-Host "== Corrector IA $Version =="

python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
if ($LASTEXITCODE -ne 0) { throw "pip install falló" }

python tools\make_icon.py

python -m PyInstaller --noconfirm --clean --windowed `
    --name CorrectorIA `
    --icon assets\icon.ico `
    --paths src `
    --collect-submodules pynput `
    --hidden-import pystray._win32 `
    packaging\launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló" }

$iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    foreach ($p in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $p) { $iscc = $p; break }
    }
}
if (-not $iscc) {
    Write-Host "Inno Setup no está instalado; instalándolo con winget/choco..."
    if (Get-Command choco -ErrorAction SilentlyContinue) {
        choco install innosetup -y --no-progress
    } else {
        winget install --id JRSoftware.InnoSetup -e --accept-source-agreements --accept-package-agreements
    }
    foreach ($p in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $p) { $iscc = $p; break }
    }
    if (-not $iscc) { throw "No se encontró ISCC.exe (Inno Setup 6)." }
}

& $iscc "/DMyAppVersion=$Version" packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup falló" }

Write-Host ""
Write-Host "Instalador listo en dist\installer\" -ForegroundColor Green
