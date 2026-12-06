# Compila el motor Python (backend/) en un .exe y lo deja donde Tauri lo busca.
# Uso:  powershell -ExecutionPolicy Bypass -File desktop\build-sidecar.ps1
$ErrorActionPreference = "Stop"

$desktop = $PSScriptRoot
$root = Split-Path -Parent $desktop
$binaries = Join-Path $desktop "src-tauri\binaries"
$work = Join-Path $desktop "src-tauri\target\pyinstaller"

Set-Location $root

$cargoBin = Join-Path $HOME ".cargo\bin"
if (Test-Path $cargoBin) { $env:Path = "$cargoBin;$env:Path" }

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

$python = Join-Path $root ".venv\Scripts\python.exe"
& $python -m pip install --upgrade pip
& $python -m pip install -r requirements.txt pyinstaller

$triple = "x86_64-pc-windows-msvc"
try {
    $hostLine = (& rustc -vV 2>$null | Select-String '^host:')
    if ($hostLine) { $triple = $hostLine.ToString().Split(':')[1].Trim() }
} catch {
    Write-Host "rustc no encontrado; usando $triple"
}

New-Item -ItemType Directory -Force -Path $binaries | Out-Null
New-Item -ItemType Directory -Force -Path $work | Out-Null

& (Join-Path $root ".venv\Scripts\pyinstaller.exe") `
    --noconfirm --clean --onefile --noconsole `
    --name tiktok-sidecar `
    --distpath (Join-Path $work "dist") `
    --workpath (Join-Path $work "build") `
    --specpath $work `
    --paths (Join-Path $root "backend") `
    --collect-all TikTokLive `
    --collect-all TikTokLiveProto `
    (Join-Path $root "backend\bot.py")

Copy-Item -Force `
    (Join-Path $work "dist\tiktok-sidecar.exe") `
    (Join-Path $binaries "tiktok-sidecar-$triple.exe")

Write-Host "Listo: src-tauri/binaries/tiktok-sidecar-$triple.exe"
Write-Host "Ahora: cd desktop/src-tauri; cargo tauri build"
