; Inno Setup recipe. Installs for the current user, so neither the setup nor updates ask for administrator rights.
#ifndef Version
  #define Version "1.0.0"
#endif
; Without `Edition` this is the small setup and the program downloads the model itself. `Edition` (CPU or NVIDIA) and
; `Models` (a folder filled by `packs.install`) build a setup for computers without internet.
; A file of a GitHub release must be smaller than 2 GiB. The NVIDIA edition does not fit even with the strongest
; compression, so its largest model file (`BinName`, `BinSize`, `BinHash`) lies next to the .exe as a .bin.
#ifdef Edition
  #define Name "SpeechPad-" + Version + "-offline-" + Edition
#else
  #define Edition ""
  #define Name "SpeechPad-" + Version + "-setup"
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
OutputBaseFilename={#Name}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\SpeechPad.exe
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
#if Edition == "NVIDIA"
LZMANumBlockThreads=4
#endif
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
#if Edition != ""
; What an interrupted download left behind.
Type: files; Name: "{localappdata}\SpeechPad\models\*.part"
#endif

[Files]
Source: "..\dist\SpeechPad\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
#if Edition != ""
; The same files in the same place as after a download. The uninstaller asks about them, see [Code].
Source: "{#Models}\*"; Excludes: "*.ok,*.fp16.onnx"; DestDir: "{localappdata}\SpeechPad\models"; Flags: ignoreversion nocompression uninsneveruninstall
  #if Edition == "NVIDIA"
Source: "{src}\{#Name}.bin"; DestName: "{#BinName}"; ExternalSize: {#BinSize}; DestDir: "{localappdata}\SpeechPad\models"; Flags: external ignoreversion uninsneveruninstall
Source: "{#Models}\cuda\*"; DestDir: "{localappdata}\SpeechPad\models\cuda"; Flags: ignoreversion uninsneveruninstall
  #endif
; Last: this file says that the model is complete.
Source: "{#Models}\*.ok"; DestDir: "{localappdata}\SpeechPad\models"; Flags: ignoreversion uninsneveruninstall
#endif

[Icons]
Name: "{autoprograms}\SpeechPad"; Filename: "{app}\SpeechPad.exe"; AppUserModelID: "SpeechPad"
Name: "{autodesktop}\SpeechPad"; Filename: "{app}\SpeechPad.exe"; Tasks: desktopicon; AppUserModelID: "SpeechPad"

[Run]
Filename: "{app}\SpeechPad.exe"; Description: "{cm:LaunchProgram,SpeechPad}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im SpeechPad.exe /im speechpad-tray.exe"; Flags: runhidden; RunOnceId: "Stop"

[UninstallDelete]
; Updates add files the setup does not know about. Never delete {app} itself: the user may have chosen a folder
; that also holds other things. An empty folder is removed by the uninstaller.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\*.old-version"
Type: files; Name: "{app}\speechpad-tray.exe"
Type: files; Name: "{app}\files.json"
Type: files; Name: "{app}\update.journal"
Type: dirifempty; Name: "{app}"

[Code]
#if Edition == "NVIDIA"
function InitializeSetup: Boolean;
begin
  if not FileExists(ExpandConstant('{src}\{#Name}.bin')) then begin
    SuppressibleMsgBox(
      'Рядом с установщиком нет файла' + #13#10 + '{#Name}.bin' + #13#10#13#10 +
      'Скачайте оба файла, .exe и .bin, положите их в одну папку, не переименовывайте и запустите .exe ещё раз.',
      mbCriticalError, MB_OK, IDOK);
    Result := False;
    exit;
  end;
  // The driver of the card brings this file. Without a card the model inside is useless.
  Result := FileExists(ExpandConstant('{sys}\nvml.dll')) or (SuppressibleMsgBox(
    'На этом компьютере не найдена видеокарта NVIDIA или её драйвер. Без них эта версия не распознаёт речь.' + #13#10#13#10 +
    'Для такого компьютера подходит установщик «offline-CPU». Всё равно продолжить?',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDYES) = IDYES);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Page: TOutputProgressWizardPage;
  Good: Boolean;
begin
  Page := CreateOutputProgressPage('Проверка файлов', 'Это займёт несколько секунд.');
  Page.SetProgress(1, 2);
  Page.Show;
  try
    try
      Good := CompareText(GetSHA256OfFile(ExpandConstant('{src}\{#Name}.bin')), '{#BinHash}') = 0;
    except
      Good := False;
    end;
  finally
    Page.Hide;
  end;
  if not Good then
    Result := 'Файл {#Name}.bin повреждён или скачан не полностью. Скачайте его ещё раз.';
end;

#endif
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'SpeechPad');
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{localappdata}\SpeechPad')) and not UninstallSilent then
    if MsgBox('Удалить также модель, историю и настройки?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{localappdata}\SpeechPad'), True, True, True);
end;
