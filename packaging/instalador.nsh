; Incluído pelo electron-builder no instalador NSIS do Selecktus.
; Migração: a 0.2.0 usava Inno Setup na mesma pasta (%LOCALAPPDATA%\Programs\Selecktus).
; Remove essa instalação antiga antes de instalar a nova, para não misturar arquivos nem atalhos.
; O histórico em %APPDATA%\Selecktus é preservado.
!macro customInit
  IfFileExists "$LOCALAPPDATA\Programs\Selecktus\unins000.exe" 0 selecktus_sem_versao_antiga
    DetailPrint "Removendo a versão anterior do Selecktus (0.2.x)..."
    ExecWait '"$LOCALAPPDATA\Programs\Selecktus\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
    Sleep 1500
  selecktus_sem_versao_antiga:
!macroend
