; Instalador do Claudinho (Inno Setup 6). Não precisa de administrador.
#define AppVer "1.0.0"

[Setup]
AppId={{6B7F1C2E-9D4A-4C55-9C1E-3C1A1D0C1A7D}
AppName=Claudinho
AppVersion={#AppVer}
AppPublisher=Claudinho
DefaultDirName={localappdata}\Programs\Claudinho
DefaultGroupName=Claudinho
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=Claudinho-Setup
SetupIconFile=assets\claudinho.ico
UninstallDisplayIcon={app}\Claudinho.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "autostart"; Description: "Iniciar o Claudinho junto com o Windows"
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; Flags: unchecked

[Files]
Source: "dist\Claudinho\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Claudinho"; Filename: "{app}\Claudinho.exe"
Name: "{group}\Desinstalar Claudinho"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Claudinho"; Filename: "{app}\Claudinho.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Claudinho"; ValueData: """{app}\Claudinho.exe"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Claudinho.exe"; Description: "Abrir o Claudinho agora"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/IM Claudinho.exe /F"; Flags: runhidden; RunOnceId: "KillClaudinho"
