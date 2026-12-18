; Inno Setup script for Elkk Studio (called Elkk App in 1.0.0). Build with tools\build.ps1.
#ifndef AppVersion
  #define AppVersion "1.2.7"
#endif

[Setup]
AppId={{6E2B6F5C-4C1B-4B1E-9C47-7A0D1C0E1F11}
AppName=Elkk Studio
AppVersion={#AppVersion}
AppPublisher=Elkk
AppPublisherURL=https://github.com/VariantFrixzy/elkk-app
DefaultDirName={autopf}\Elkk Studio
DefaultGroupName=Elkk Studio
UsePreviousGroup=no
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=Elkk-Studio-Setup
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
InfoBeforeFile=..\PRIVACY.md
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Elkk Studio
VersionInfoProductVersion={#AppVersion}
CloseApplications=yes
#ifdef SIGN
SignTool=elkksign
SignedUninstaller=yes
#endif

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start Elkk Studio with Windows (minimised to the tray, so Instant Replay is always ready)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\Elkk\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
; shortcuts left by 1.0.0, when the app was called Elkk App
Type: files; Name: "{autodesktop}\Elkk App.lnk"
Type: filesandordirs; Name: "{autoprograms}\Elkk App"

[Icons]
Name: "{group}\Elkk Studio"; Filename: "{app}\Elkk.exe"
Name: "{group}\Uninstall Elkk Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Elkk Studio"; Filename: "{app}\Elkk.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Elkk App"; Flags: deletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Elkk Studio"; ValueData: """{app}\Elkk.exe"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
; Windows caches shortcut icons: ask it to redraw them, or an older logo stays on the desktop
Filename: "{sys}\ie4uinit.exe"; Parameters: "-show"; Flags: runhidden nowait
Filename: "{app}\Elkk.exe"; Description: "Start Elkk Studio"; Flags: nowait postinstall skipifsilent

; after an update started from inside the app (silent setup with /RELAUNCH=1), open it again
Filename: "{app}\Elkk.exe"; Flags: nowait; Check: Relaunch

[Code]
function Relaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

[UninstallDelete]
; Settings, scene collections and clips are kept on uninstall (they live in %APPDATA%\Elkk App, the old name, and your Videos folder).
Type: filesandordirs; Name: "{app}\__pycache__"
