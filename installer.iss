; Instalador do ARK Trader (antigo Claudinho; .exe e pastas mantêm o nome antigo) (Inno Setup 6). Não precisa de administrador.
#define AppVer "1.0.0"

[Setup]
AppId={{6B7F1C2E-9D4A-4C55-9C1E-3C1A1D0C1A7D}
AppName=ARK Trader
AppVersion={#AppVer}
AppPublisher=ARK Trader
DefaultDirName={localappdata}\Programs\Claudinho
DefaultGroupName=ARK Trader
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=ARK-Trader-Setup
SetupIconFile=assets\claudinho.ico
UninstallDisplayIcon={app}\Claudinho.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "autostart"; Description: "Iniciar o ARK Trader junto com o Windows"
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; Flags: unchecked

[Files]
Source: "dist\Claudinho\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\ARK Trader"; Filename: "{app}\Claudinho.exe"
Name: "{group}\Desinstalar ARK Trader"; Filename: "{uninstallexe}"
Name: "{userdesktop}\ARK Trader"; Filename: "{app}\Claudinho.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Claudinho"; ValueData: """{app}\Claudinho.exe"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Claudinho.exe"; Description: "Abrir o ARK Trader agora"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/IM Claudinho.exe /F"; Flags: runhidden; RunOnceId: "KillClaudinho"
