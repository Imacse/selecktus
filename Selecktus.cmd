@echo off
rem Abre o Selecktus (janela de aplicativo do Edge, sem console).
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -m selecktus & exit /b)
where py >nul 2>nul && (py -m selecktus & exit /b)
echo Python 3.10+ nao encontrado. Instale em https://www.python.org/downloads/ ou com: winget install Python.Python.3.13
pause
