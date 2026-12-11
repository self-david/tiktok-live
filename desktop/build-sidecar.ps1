# Compila el motor Python (backend/) como carpeta onedir y lo deja en
# src-tauri/resources/tiktok-sidecar, que Tauri copia junto a la app.
# Uso:  powershell -ExecutionPolicy Bypass -File desktop\build-sidecar.ps1
param([switch]$SkipPip)
$ErrorActionPreference = "Stop"

$desktop = $PSScriptRoot
$root = Split-Path -Parent $desktop
$resources = Join-Path $desktop "src-tauri\resources\tiktok-sidecar"
$work = Join-Path $desktop "src-tauri\target\pyinstaller"

Set-Location $root

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not $SkipPip) {
    & $python -m pip install --upgrade pip
    & $python -m pip install -r requirements.txt pyinstaller
}

# Bundle the integrated Town video engine (assets + renderer) so the installer ships it.
# It runs through the frozen sidecar's town script dispatch.
$townSrc = $env:TOWN_ENGINE_SRC
if (-not $townSrc) { $townSrc = Join-Path $root "town_engine" }
& $python (Join-Path $root "scripts\prepare_town_engine.py") $townSrc
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

New-Item -ItemType Directory -Force -Path $work | Out-Null

& (Join-Path $root ".venv\Scripts\pyinstaller.exe") `
    --noconfirm --clean --onedir --noconsole `
    --name tiktok-sidecar `
    --distpath (Join-Path $work "dist") `
    --workpath (Join-Path $work "build") `
    --specpath $work `
    --paths (Join-Path $root "backend") `
    --collect-all TikTokLive `
    --collect-all TikTokLiveProto `
    --collect-all sherpa_onnx `
    --collect-all edge_tts `
    --collect-all supertonic `
    --collect-all onnxruntime `
    --collect-all huggingface_hub `
    --collect-all imageio_ffmpeg `
    --collect-all numpy `
    --collect-all scipy `
    --collect-all PIL `
    --collect-all cv2 `
    --collect-all soundfile `
    --collect-all pocketsphinx `
    (Join-Path $root "backend\bot.py")

if (Test-Path $resources) {
    Remove-Item -Recurse -Force $resources
}
New-Item -ItemType Directory -Force -Path $resources | Out-Null
Copy-Item -Recurse -Force (Join-Path $work "dist\tiktok-sidecar\*") $resources

Write-Host "Listo: src-tauri/resources/tiktok-sidecar/"
Write-Host "Ahora: cd desktop/src-tauri; npx @tauri-apps/cli build"
