; Instalador do Selecktus (Inno Setup 6). Gerado por packaging\build.ps1, que define AppVersion e SourceDir.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\build\dist\Selecktus"
#endif

[Setup]
AppId={{6F3C8E2A-5B1D-4C7A-9E2F-5E1C7A3B9D41}
AppName=Selecktus
AppVersion={#AppVersion}
AppVerName=Selecktus {#AppVersion}
AppPublisher=Selecktus
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Selecktus
VersionInfoDescription=Instalador do Selecktus
DefaultDirName={localappdata}\Programs\Selecktus
DefaultGroupName=Selecktus
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\release
OutputBaseFilename=Selecktus-Setup-{#AppVersion}-x64
SetupIconFile=selecktus.ico
UninstallDisplayIcon={app}\Selecktus.exe
UninstallDisplayName=Selecktus {#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
InfoAfterFile=LEIA-ME.txt
CloseApplications=yes

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; GroupDescription: "Atalhos:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "LEIA-ME.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Selecktus"; Filename: "{app}\Selecktus.exe"; Comment: "Claude Code e Codex no mesmo chat"
Name: "{autoprograms}\Leia-me do Selecktus"; Filename: "{app}\LEIA-ME.txt"
Name: "{autodesktop}\Selecktus"; Filename: "{app}\Selecktus.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Selecktus.exe"; Description: "Abrir o Selecktus agora"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
