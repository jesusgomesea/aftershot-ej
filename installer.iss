; Inno Setup script — build with:  ISCC.exe installer.iss   (after PyInstaller)
#define AppName "PickShot"
#define AppVersion "1.0.0"

[Setup]
AppId={{6B0C6E9A-4F3B-4C2B-9C61-7D2E5A1F0B11}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=PickShot
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=PickShot-Setup-{#AppVersion}
SetupIconFile=pickshot\assets\pickshot.ico
UninstallDisplayIcon={app}\PickShot.exe
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"

[Files]
Source: "dist\PickShot\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\PickShot.exe"
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\PickShot.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PickShot.exe"; Description: "Abrir o {#AppName}"; Flags: nowait postinstall skipifsilent
