# Gera dist\Claudinho\Claudinho.exe e (se o Inno Setup estiver instalado) o instalador Claudinho-Setup.exe
# Uso:  powershell -ExecutionPolicy Bypass -File build.ps1        (CPU)
#       powershell -ExecutionPolicy Bypass -File build.ps1 -Gpu   (inclui CUDA p/ GPU NVIDIA)
param([switch]$Gpu)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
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

# voz padrão já vai no instalador (evita download na 1ª vez)
New-Item -ItemType Directory -Force voices | Out-Null
$hf = "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium"
foreach ($f in @("pt_BR-faber-medium.onnx", "pt_BR-faber-medium.onnx.json")) {
  if (-not (Test-Path "voices\$f")) { Invoke-WebRequest "$hf/$f`?download=true" -OutFile "voices\$f" }
}
Remove-Item -Recurse -Force app\__pycache__ -ErrorAction SilentlyContinue

& $py -m PyInstaller --noconfirm --clean --windowed --name Claudinho `
  --icon assets\claudinho.ico --add-data "app;app" --add-data "voices;voices" `
  --collect-all faster_whisper --collect-all piper --collect-all _sounddevice_data `
  --collect-binaries ctranslate2 --collect-binaries onnxruntime `
  --hidden-import pystray._win32 --hidden-import win32timezone `
  @extra launcher.py

$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (Test-Path $iscc) {
  & $iscc installer.iss
  Write-Host "`nPronto: Output\Claudinho-Setup.exe"
} else {
  Write-Host "`nPronto: dist\Claudinho\Claudinho.exe  (instale o Inno Setup 6 para gerar o instalador)"
}
