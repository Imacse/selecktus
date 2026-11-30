# Gera o executável (PyInstaller, com Python embutido) e o instalador (Inno Setup) do Selecktus.
# Uso:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# Requer: Python 3.10+ com tkinter, PyInstaller (py -m pip install --user pyinstaller) e Inno Setup 6.
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
Set-Location $raiz

$versao = (py -c "import selecktus; print(selecktus.__version__)").Trim()
Write-Output "Selecktus $versao"

# 1) testes
py -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw "Testes falharam" }

# 2) ícone
if (-not (Test-Path "packaging\selecktus.ico")) { py packaging\gerar_icone.py }

# 3) metadados de versão do .exe
$partes = ($versao.Split(".") + @("0", "0", "0"))[0..3] -join ", "
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($partes), prodvers=($partes), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('041604B0', [
    StringStruct('CompanyName', 'Selecktus'), StringStruct('FileDescription', 'Selecktus'),
    StringStruct('FileVersion', '$versao'), StringStruct('InternalName', 'Selecktus'),
    StringStruct('OriginalFilename', 'Selecktus.exe'), StringStruct('ProductName', 'Selecktus'),
    StringStruct('ProductVersion', '$versao')])]), VarFileInfo([VarStruct('Translation', [0x0416, 1200])])]
)
"@ | Set-Content -Encoding utf8 "packaging\versao.txt"

# 4) executável: só o código do app e a interface (sem testes, dados do usuário ou arquivos do PC)
Remove-Item -Recurse -Force build -ErrorAction SilentlyContinue
py -m PyInstaller --noconfirm --clean --windowed --name Selecktus `
  --icon "$raiz\packaging\selecktus.ico" --version-file "$raiz\packaging\versao.txt" `
  --add-data "$raiz\web;web" --hidden-import tkinter --hidden-import tkinter.filedialog `
  --paths "$raiz" --distpath "$raiz\build\dist" --workpath "$raiz\build\work" --specpath "$raiz\build" `
  "$raiz\packaging\launcher.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou" }

# 5) instalador
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 não encontrado (winget install JRSoftware.InnoSetup)" }
& $iscc /Qp "/DAppVersion=$versao" "/DSourceDir=$raiz\build\dist\Selecktus" "$raiz\packaging\Selecktus.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup falhou" }

$exe = Join-Path $raiz "release\Selecktus-Setup-$versao-x64.exe"
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash
"$hash  Selecktus-Setup-$versao-x64.exe" | Set-Content -Encoding ascii "$raiz\release\SHA256SUMS.txt"
Write-Output "Instalador: $exe"
Write-Output "SHA-256: $hash"
