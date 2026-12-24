; Inno Setup recipe. Installs for the current user, so neither the setup nor updates ask for administrator rights.
#ifndef Version
  #define Version "1.0.0"
#endif

[Setup]
AppId={{7B0F2C5E-5B1B-4B52-9F0B-6D2C8C2F9A11}
AppName=SpeechPad
AppVersion={#Version}
AppVerName=SpeechPad {#Version}
AppPublisher=amanbayoff
AppPublisherURL=https://github.com/amanbayoff/speachpad
DefaultDirName={localappdata}\Programs\SpeechPad
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputDir=..\out
OutputBaseFilename=SpeechPad-{#Version}-setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\SpeechPad.exe
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; A setup over an older version must not leave libraries that are no longer used.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\SpeechPad\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\SpeechPad"; Filename: "{app}\SpeechPad.exe"; AppUserModelID: "SpeechPad"
Name: "{autodesktop}\SpeechPad"; Filename: "{app}\SpeechPad.exe"; Tasks: desktopicon; AppUserModelID: "SpeechPad"

[Run]
Filename: "{app}\SpeechPad.exe"; Description: "{cm:LaunchProgram,SpeechPad}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im SpeechPad.exe"; Flags: runhidden; RunOnceId: "Stop"

[UninstallDelete]
; Updates add files the setup does not know about. Never delete {app} itself: the user may have chosen a folder
; that also holds other things. An empty folder is removed by the uninstaller.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\*.old-version"
Type: files; Name: "{app}\files.json"
Type: files; Name: "{app}\update.journal"
Type: dirifempty; Name: "{app}"

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'SpeechPad');
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{localappdata}\SpeechPad')) and not UninstallSilent then
    if MsgBox('Удалить также модель, историю и настройки?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{localappdata}\SpeechPad'), True, True, True);
end;
