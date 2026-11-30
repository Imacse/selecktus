# Cria um atalho "Selecktus" na Área de Trabalho apontando para Selecktus.cmd.
$alvo = Join-Path $PSScriptRoot "Selecktus.cmd"
$atalho = Join-Path ([Environment]::GetFolderPath("Desktop")) "Selecktus.lnk"
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($atalho)
$s.TargetPath = $alvo
$s.WorkingDirectory = $PSScriptRoot
$s.WindowStyle = 7
$s.Description = "Selecktus - Claude Code e Codex no mesmo chat"
$s.Save()
Write-Output "Atalho criado: $atalho"
