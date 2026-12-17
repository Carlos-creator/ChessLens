; Instalador de Windows de ChessLens (Inno Setup 6).
; Compilar:  ISCC.exe packaging\chesslens.iss   (después de PyInstaller, ver packaging\build_windows.ps1)

#define AppVersion "3.2.2"

[Setup]
AppId={{6B0E7C1A-3C4F-4B7B-9D2E-5C1E9A7B3F10}
AppName=ChessLens
AppVersion={#AppVersion}
AppPublisher=Carlos-creator
AppPublisherURL=https://github.com/Carlos-creator/ChessLens
DefaultDirName={localappdata}\Programs\ChessLens
DefaultGroupName=ChessLens
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\build\installer
OutputBaseFilename=ChessLens-{#AppVersion}-Setup
SetupIconFile=..\assets\chesslens.ico
UninstallDisplayIcon={app}\ChessLens.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el Escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "..\build\dist\ChessLens\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "STOCKFISH-LICENCIA.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\ChessLens"; Filename: "{app}\ChessLens.exe"
Name: "{group}\Desinstalar ChessLens"; Filename: "{uninstallexe}"
Name: "{userdesktop}\ChessLens"; Filename: "{app}\ChessLens.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ChessLens.exe"; Description: "Abrir ChessLens"; Flags: nowait postinstall skipifsilent
