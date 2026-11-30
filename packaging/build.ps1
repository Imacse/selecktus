# Gera o instalador do Selecktus para Windows x64:
#   1) serviço local (Python empacotado pelo PyInstaller, com runtime próprio)
#   2) app desktop Electron (Chromium embutido, sem Edge/WebView2) + instalador NSIS (electron-builder)
# Uso:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# Requer: Python 3.10+, PyInstaller (py -m pip install --user pyinstaller) e Node.js LTS (winget install OpenJS.NodeJS.LTS).
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
Set-Location $raiz
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')

$versao = (py -c "import selecktus; print(selecktus.__version__)").Trim()
$versaoDesktop = (Get-Content "desktop\package.json" -Raw | ConvertFrom-Json).version
if ($versao -ne $versaoDesktop) { throw "Versões diferentes: selecktus/__init__.py=$versao, desktop/package.json=$versaoDesktop" }
Write-Output "Selecktus $versao"

# 1) testes
py -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw "Testes falharam" }

# 2) ícone
if (-not (Test-Path "packaging\selecktus.ico")) { py packaging\gerar_icone.py }

# 2b) modelo de voz pt-BR (Vosk, offline). Baixe uma vez: https://alphacephei.com/vosk/models/vosk-model-small-pt-0.3.zip
$modelo = Join-Path $raiz "modelos\vosk-model-small-pt-0.3"
if (-not (Test-Path (Join-Path $modelo "final.mdl"))) { throw "Modelo de voz ausente em $modelo (extraia vosk-model-small-pt-0.3.zip em modelos)" }

# 3) serviço local: só o código do app e a interface (sem testes, dados do usuário ou arquivos do PC)
Remove-Item -Recurse -Force build -ErrorAction SilentlyContinue
py -m PyInstaller --noconfirm --clean --console --name selecktus-servidor `
  --icon "$raiz\packaging\selecktus.ico" `
  --add-data "$raiz\web;web" --hidden-import tkinter --hidden-import tkinter.filedialog `
  --add-data "$modelo;modelos/vosk-model-small-pt-0.3" --collect-all vosk --hidden-import sounddevice --collect-all _sounddevice_data `
  --paths "$raiz" --distpath "$raiz\build\dist" --workpath "$raiz\build\work" --specpath "$raiz\build" `
  "$raiz\packaging\launcher.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou" }

# 4) app desktop + instalador
Push-Location desktop
if (-not (Test-Path node_modules)) { npm ci --no-fund --no-audit }
$env:CSC_IDENTITY_AUTO_DISCOVERY = "false"   # sem certificado de assinatura
npx electron-builder --win --x64 --publish never
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "electron-builder falhou" }
Pop-Location

$nome = "Selecktus-Setup-$versao-x64.exe"
$exe = Join-Path $raiz "release\$nome"
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash
"$hash  $nome" | Set-Content -Encoding ascii "$raiz\release\SHA256SUMS.txt"
Write-Output "Instalador: $exe"
Write-Output "SHA-256: $hash"
