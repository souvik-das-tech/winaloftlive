; Inno Setup recipe. packaging\build.ps1 runs it.
#ifndef Version
  #error Run packaging\build.ps1
#endif

[Setup]
AppId={{7C0B2A53-5A0E-4B0F-9E5C-3D1F6A8E42B7}
AppName=WinAloftLive
AppVersion={#Version}
AppVerName=WinAloftLive {#Version}
AppPublisher=WinAloftLive contributors
AppPublisherURL=https://github.com/souvik-das-tech/winaloftlive
AppSupportURL=https://github.com/souvik-das-tech/winaloftlive/issues
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\WinAloftLive
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile=..\LICENSE.md
SetupIconFile=..\src\winaloftlive\assets\icon.ico
UninstallDisplayIcon={app}\WinAloftLive.exe
OutputDir=..\dist
OutputBaseFilename=WinAloftLive-Setup-{#Version}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "Put a shortcut on the desktop"
Name: autostart; Description: "Start WinAloftLive when I sign in to Windows"; Flags: unchecked

[UninstallDelete]
; The app can make this shortcut itself, with "Open at login".
Type: files; Name: "{userstartup}\WinAloftLive.lnk"

[InstallDelete]
; Files of an older version must not stay next to new ones.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"

[Files]
Source: "..\dist\WinAloftLive\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\WinAloftLive"; Filename: "{app}\WinAloftLive.exe"
Name: "{autodesktop}\WinAloftLive"; Filename: "{app}\WinAloftLive.exe"; Tasks: desktopicon
Name: "{userstartup}\WinAloftLive"; Filename: "{app}\WinAloftLive.exe"; Tasks: autostart

[Run]
Filename: "{app}\WinAloftLive.exe"; Description: "Start WinAloftLive"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\WinAloftLive.exe"; Parameters: "--quit"; RunOnceId: "Quit"

[Code]
var
  Matched: Boolean;

// "Open at login" can have changed since the last installation. Start from what is true now.
procedure MatchAutostart;
begin
  if Matched or not FileExists(ExpandConstant('{localappdata}\Programs\WinAloftLive\WinAloftLive.exe')) then
    exit;
  Matched := True;
  if FileExists(ExpandConstant('{userstartup}\WinAloftLive.lnk')) then
    WizardSelectTasks('autostart')
  else
    WizardSelectTasks('!autostart');
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpSelectTasks then
    MatchAutostart;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\WinAloftLive.exe')) then
    Exec(ExpandConstant('{app}\WinAloftLive.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Data: String;
begin
  Data := GetEnv('USERPROFILE') + '\.winaloftlive';
  if (Step = usPostUninstall) and not UninstallSilent and DirExists(Data) then
    if MsgBox('Also delete your Gemini key, settings and saved workflows?' + #13#10 + Data,
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(Data, True, True, True);
end;
