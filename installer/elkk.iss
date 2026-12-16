; Inno Setup script for Elkk App. Build with tools\build.ps1.
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6E2B6F5C-4C1B-4B1E-9C47-7A0D1C0E1F11}
AppName=Elkk App
AppVersion={#AppVersion}
AppPublisher=Elkk
AppPublisherURL=https://github.com/VariantFrixzy/elkk-app
DefaultDirName={autopf}\Elkk App
DefaultGroupName=Elkk App
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=Elkk-App-Setup
SetupIconFile=..\assets\elkk.ico
UninstallDisplayIcon={app}\Elkk.exe
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
WizardStyle=modern
LicenseFile=..\LICENSE
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start Elkk App with Windows (minimised to the tray, so Instant Replay is always ready)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\Elkk\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Elkk App"; Filename: "{app}\Elkk.exe"
Name: "{group}\Uninstall Elkk App"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Elkk App"; Filename: "{app}\Elkk.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Elkk App"; ValueData: """{app}\Elkk.exe"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\Elkk.exe"; Description: "Start Elkk App"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Settings, scene collections and clips are kept on uninstall (they live in %APPDATA%\Elkk App and your Videos folder).
Type: filesandordirs; Name: "{app}\__pycache__"
