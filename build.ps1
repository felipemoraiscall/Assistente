# Gera dist\Claudinho\Claudinho.exe e (se o Inno Setup estiver instalado) o instalador Claudinho-Setup.exe
# Uso:  powershell -ExecutionPolicy Bypass -File build.ps1        (CPU)
#       powershell -ExecutionPolicy Bypass -File build.ps1 -Gpu   (inclui CUDA p/ GPU NVIDIA)
param([switch]$Gpu)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .venv)) {
  try { py -3.11 -m venv .venv 2>$null } catch {}
  if (-not (Test-Path .venv)) { python -m venv .venv }
}
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt pyinstaller
$extra = @()
if ($Gpu) {
  & $py -m pip install -r requirements-gpu.txt
  $extra += @("--collect-binaries", "nvidia")
}

& $py -m PyInstaller --noconfirm --clean --windowed --name Claudinho `
  --icon assets\claudinho.ico --paths app `
  --collect-all faster_whisper --collect-all piper --collect-all _sounddevice_data `
  --collect-binaries ctranslate2 --collect-binaries onnxruntime `
  --hidden-import pystray._win32 --hidden-import win32timezone `
  @extra app\main.py

$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (Test-Path $iscc) {
  & $iscc installer.iss
  Write-Host "`nPronto: Output\Claudinho-Setup.exe"
} else {
  Write-Host "`nPronto: dist\Claudinho\Claudinho.exe  (instale o Inno Setup 6 para gerar o instalador)"
}
