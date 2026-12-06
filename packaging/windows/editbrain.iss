; Windows' installer for editbrain (docs/releases.md), made by scripts/make_release.py with
; Inno Setup 6: ISCC /DVersion=... /DSource=<the release folder> /DOut=<where> /DName=<file name>.
; It installs for the one user, with no administrator asked for. With /DSign and a signing
; command named editbrain (/Seditbrain=..., given by the script's --sign), the installer and
; its uninstaller are signed.

[Setup]
AppId={{6B0B4C1E-6C0B-4E0B-9A55-0E3F2D7C4A11}
AppName=editbrain
AppVersion={#Version}
AppPublisher=editbrain
AppPublisherURL=https://editbrain.org
AppSupportURL=https://editbrain.org
DefaultDirName={autopf}\editbrain
DefaultGroupName=editbrain
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile={#Source}\LICENSE
OutputDir={#Out}
OutputBaseFilename={#Name}
SetupIconFile=editbrain.ico
UninstallDisplayIcon={app}\editbrain.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; The engine is stopped by this script (below), not by Windows' restart manager.
CloseApplications=no
#ifdef Sign
SignTool=editbrain
SignedUninstaller=yes
#endif

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; A release's files are replaced whole: one of an older release that is no longer part of
; it is not left to be found.
Type: filesandordirs; Name: "{app}\bin"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\scripts"
Type: filesandordirs; Name: "{app}\docs"
Type: filesandordirs; Name: "{app}\crates"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "editbrain.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Python with no console window runs the launcher, which starts the engine and the shell.
Name: "{group}\editbrain"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\scripts\launch.py"""; WorkingDir: "{app}"; IconFilename: "{app}\editbrain.ico"
Name: "{autodesktop}\editbrain"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\scripts\launch.py"""; WorkingDir: "{app}"; IconFilename: "{app}\editbrain.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\scripts\launch.py"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,editbrain}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Settings, projects and libraries are elsewhere and are kept. What is left here is what
; Python wrote beside its own files.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\scripts"

[Code]
// editbrain stopped through the installed launcher (launch.py --stop: the shells quit as
// File, Quit does, then the engine), since Windows will not replace or remove a running
// program's file. Whether nothing of it is left running.
function StopEditbrain(): Boolean;
var
  Python, Launcher: String;
  Code: Integer;
begin
  Result := True;
  Python := ExpandConstant('{app}\runtime\python.exe');
  Launcher := ExpandConstant('{app}\scripts\launch.py');
  if FileExists(Python) and FileExists(Launcher) then
    Result := Exec(Python, '"' + Launcher + '" --stop', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

// Before a release replaces an installed one, and before anything of it is deleted.
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not StopEditbrain() then
    Result := 'editbrain is running and could not be stopped. Quit it (File, Quit), then run this again.';
end;

function InitializeUninstall(): Boolean;
begin
  Result := StopEditbrain();
  if not Result then
    SuppressibleMsgBox('editbrain is running and could not be stopped. Quit it (File, Quit), then uninstall it again.', mbError, MB_OK, IDOK);
end;
