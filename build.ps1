# Compila Corrector IA y crea el instalador.
#   1. CorrectorIA.exe con PyInstaller
#   2. Motor de IA (llama-server de llama.cpp, versiones CPU y Vulkan) en dist\CorrectorIA\engine
#   3. Instalador con Inno Setup en dist\installer
# Uso (PowerShell, en la carpeta del proyecto):
#   .\build.ps1
#   .\build.ps1 -Version 0.2.0 -LlamaTag b12774
# Por defecto usa la versión más nueva de llama.cpp que tenga paquetes para Windows
# (hace falta una reciente para los modelos nuevos, como Qwen 4).
param(
    [string]$Version = "",
    [string]$LlamaTag = "latest"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest es muy lento con la barra de progreso
Set-Location $PSScriptRoot

if (-not $Version) {
    $Version = (Select-String -Path "src\corrector_ia\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
}
Write-Host "== Corrector IA $Version (llama.cpp $LlamaTag) =="

# ---------------------------------------------------------------- 1. exe
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
if ($LASTEXITCODE -ne 0) { throw "pip install falló" }

python tools\make_icon.py

python -m PyInstaller --noconfirm --clean --windowed `
    --name CorrectorIA `
    --icon assets\icon.ico `
    --paths src `
    --collect-submodules pynput `
    --collect-submodules corrector_ia `
    --hidden-import pystray._win32 `
    packaging\launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló" }

# ------------------------------------------------------- 2. motor de IA
$engineDir = "dist\CorrectorIA\engine"
$cache = "build\downloads"
New-Item -ItemType Directory -Force -Path $cache | Out-Null

$headers = @{ "User-Agent" = "corrector-ia-build" }
if ($env:GITHUB_TOKEN) { $headers["Authorization"] = "Bearer $env:GITHUB_TOKEN" }
function Test-WindowsAssets($rel) {
    $names = $rel.assets | ForEach-Object { $_.name }
    return ($names -like "*-bin-win-cpu-x64.zip") -and ($names -like "*-bin-win-vulkan-x64.zip")
}
if ($LlamaTag -eq "latest") {
    $releases = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=30"
    # llama.cpp marca todas sus versiones "bNNNNN" como pre-release: no se filtran por eso.
    $release = $releases | Where-Object { -not $_.draft -and $_.tag_name -match '^b\d+$' -and (Test-WindowsAssets $_) } |
        Select-Object -First 1
    if (-not $release) {
        Write-Warning "No encontré una versión reciente con paquetes para Windows; uso b12774."
        $release = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/b12774"
    }
    $LlamaTag = $release.tag_name
    Write-Host "Usando llama.cpp $LlamaTag"
} else {
    $release = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/$LlamaTag"
}

# Librerías de Visual C++ que llama.cpp puede necesitar (se pueden distribuir junto al programa).
$runtimeDlls = @("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll", "vcomp140.dll")
$libomp = Get-ChildItem "${env:ProgramFiles}\Microsoft Visual Studio" -Recurse -Filter "libomp140.x86_64.dll" -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match "x64" } | Select-Object -First 1

foreach ($flavor in @("cpu", "vulkan")) {
    $asset = $release.assets | Where-Object { $_.name -like "*-bin-win-$flavor-x64.zip" } | Select-Object -First 1
    if (-not $asset) {
        $names = ($release.assets | ForEach-Object { $_.name }) -join ", "
        throw "La versión $LlamaTag de llama.cpp no tiene el paquete win-$flavor-x64. Paquetes: $names"
    }
    $zip = Join-Path $cache $asset.name
    if (-not (Test-Path $zip)) {
        Write-Host "Descargando $($asset.name)..."
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip
    }
    $dest = Join-Path $engineDir $flavor
    if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $dest -Force

    # Si el zip trae una subcarpeta, subir su contenido.
    $server = Get-ChildItem $dest -Recurse -Filter "llama-server.exe" | Select-Object -First 1
    if (-not $server) { throw "El paquete $($asset.name) no contiene llama-server.exe" }
    if ($server.DirectoryName -ne (Resolve-Path $dest).Path) {
        Get-ChildItem $server.DirectoryName | Move-Item -Destination $dest -Force
    }
    # Solo hace falta el servidor: borrar las demás herramientas para ahorrar espacio.
    Get-ChildItem $dest -Filter "*.exe" | Where-Object { $_.Name -ne "llama-server.exe" } | Remove-Item -Force

    foreach ($dll in $runtimeDlls) {
        $src = Join-Path "$env:SystemRoot\System32" $dll
        if ((Test-Path $src) -and -not (Test-Path (Join-Path $dest $dll))) { Copy-Item $src $dest }
    }
    if ($libomp -and -not (Test-Path (Join-Path $dest $libomp.Name))) { Copy-Item $libomp.FullName $dest }

    & (Join-Path $dest "llama-server.exe") --version
    if ($LASTEXITCODE -ne 0) {
        if ($flavor -eq "cpu") { throw "llama-server (cpu) no arranca (código $LASTEXITCODE)" }
        Write-Warning "llama-server ($flavor) no arranca en esta máquina (código $LASTEXITCODE); normal si no hay tarjeta gráfica."
    }
}
"llama.cpp $LlamaTag" | Out-File -Encoding utf8 (Join-Path $engineDir "VERSION.txt")

# ------------------------------------------- comprobación del ejecutable
$p = Start-Process -FilePath "dist\CorrectorIA\CorrectorIA.exe" -ArgumentList "--selftest" -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "La autoprueba de CorrectorIA.exe falló (código $($p.ExitCode))" }
Write-Host "Autoprueba de CorrectorIA.exe correcta."

# --------------------------------------------------------- 3. instalador
$iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
$isccPaths = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")
if (-not $iscc) { $iscc = $isccPaths | Where-Object { Test-Path $_ } | Select-Object -First 1 }
if (-not $iscc) {
    Write-Host "Inno Setup no está instalado; instalándolo..."
    if (Get-Command choco -ErrorAction SilentlyContinue) {
        choco install innosetup -y --no-progress
    } else {
        winget install --id JRSoftware.InnoSetup -e --accept-source-agreements --accept-package-agreements
    }
    $iscc = $isccPaths | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { throw "No se encontró ISCC.exe (Inno Setup 6)." }
}

& $iscc "/DMyAppVersion=$Version" packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup falló" }

Write-Host ""
Write-Host "Instalador listo en dist\installer\" -ForegroundColor Green
