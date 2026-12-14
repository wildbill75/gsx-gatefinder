; Classic Windows installer. Built by build_release.py, which passes AppVersion, SourceDir and SeedDir.

[Setup]
AppId={{7C1E5B2A-4F0D-4C9B-9B7E-2D6A8F31C5E4}
AppName=GateFinder
AppVersion={#AppVersion}
AppVerName=GateFinder V{#AppVersion}
AppPublisher=wildbill75
AppPublisherURL=https://github.com/wildbill75/gsx-gatefinder
; Per-user install: GateFinder writes its settings and caches next to the executable and updates itself there
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\GateFinder
DisableProgramGroupPage=yes
OutputDir={#SourceDir}
OutputBaseFilename=GateFinder_Setup_V{#AppVersion}
SetupIconFile={#SourceDir}\icon.ico
UninstallDisplayIcon={app}\GateFinder.exe
AppMutex=Global\GateFinderMutex
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Explicit list: never ship settings.json, logs or a flight session left in the folder by a test run
Source: "{#SourceDir}\GateFinder.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\USER_MANUAL.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\CHANGELOG.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\Enable_MSFS_Network.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\Uninstall_GateFinder.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\airlines_terminals.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\default_airports_db.bin"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\gatefinder-ingame-panel\*"; DestDir: "{app}\gatefinder-ingame-panel"; Flags: ignoreversion recursesubdirs createallsubdirs
; Offline data: installed once, the user's own cache is never overwritten by an upgrade
Source: "{#SeedDir}\*"; DestDir: "{app}"; Flags: onlyifdoesntexist recursesubdirs createallsubdirs skipifsourcedoesntexist

[Icons]
Name: "{userprograms}\GateFinder"; Filename: "{app}\GateFinder.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\GateFinder"; Filename: "{app}\GateFinder.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\GateFinder.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,GateFinder}"; Flags: nowait postinstall skipifsilent

[Code]
// The application knows how to remove its MSFS panel and auto-start entry; it asks before doing anything
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
  ExePath: String;
begin
  ExePath := ExpandConstant('{app}\GateFinder.exe');
  if (CurUninstallStep = usUninstall) and (not UninstallSilent) and FileExists(ExePath) then
    Exec(ExePath, '--uninstall', '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
end;
