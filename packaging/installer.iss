; Inno Setup script: a normal Windows installer for Kanzen (no admin rights needed).
; build_windows.bat runs it when Inno Setup 6 is installed:  ISCC /DDist=<dist folder> /DAppVersion=<version> packaging\installer.iss
; This installer does no cleanup of an install under the app's earlier private name (MangaPipeline):
; packaging\install_windows.ps1 does that. Nobody outside got a build under the old name.
#define AppName "Kanzen"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Dist
  #define Dist "..\dist"
#endif

[Setup]
AppId={{105A40F7-82E9-49AA-88E6-504D4E90F924}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=fujiason
AppPublisherURL=https://github.com/fujiason/kanzen
AppSupportURL=https://github.com/fujiason/kanzen
LicenseFile=licence-notice.txt
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#Dist}
OutputBaseFilename=Kanzen-Setup-{#AppVersion}
SetupIconFile=build\icon.ico
UninstallDisplayIcon={app}\Kanzen.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#Dist}\Kanzen\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\Kanzen.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Kanzen.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Kanzen.exe"; Description: "Open Kanzen"; Flags: nowait postinstall skipifsilent
