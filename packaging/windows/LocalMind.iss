; LocalMind installer (Inno Setup 6). Built by build.ps1:
;   iscc /DAppVersion=0.1.0 /DDistDir=<PyInstaller output> /DOutputDir=<folder> LocalMind.iss
;
; Per-user install without administrator rights. Program files go to
; %LOCALAPPDATA%\Programs\LocalMind; customer data stays in %LOCALAPPDATA%\LocalMind and is kept
; on uninstall unless the user explicitly asks to delete it.
;
; Command-line options (besides Inno's /SILENT, /VERYSILENT, /SUPPRESSMSGBOXES):
;   /RESTART=1     start LocalMind after a silent install (used by in-app updates)
;   /DELETEDATA=1  with a silent uninstall: also delete the customer data (the environment
;                  variable LOCALMIND_DELETE_DATA=1 does the same; it also reaches the
;                  uninstaller's temporary second-phase copy)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef DistDir
  #define DistDir "..\..\dist\LocalMind"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist"
#endif
#define DataDir "{localappdata}\LocalMind"

[Setup]
; Never change AppId: upgrades and uninstall find earlier versions by it.
AppId={{A24C4803-D01E-4A55-9252-0BE594DFFB03}
AppName=LocalMind
AppVersion={#AppVersion}
AppVerName=LocalMind {#AppVersion}
AppPublisher=LocalMind
DefaultDirName={localappdata}\Programs\LocalMind
DefaultGroupName=LocalMind
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputDir}
OutputBaseFilename=LocalMind-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=LocalMind
UninstallDisplayIcon={app}\LocalMind.exe
; LocalMind is stopped by PrepareToInstall below, not by Restart Manager.
CloseApplications=no
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[CustomMessages]
english.DesktopIcon=Create a desktop shortcut
russian.DesktopIcon=Создать ярлык на рабочем столе
english.Autostart=Start LocalMind when I sign in to Windows
russian.Autostart=Запускать LocalMind при входе в Windows
english.StartNow=Start LocalMind
russian.StartNow=Запустить LocalMind
english.StopShortcut=Stop LocalMind
russian.StopShortcut=Остановить LocalMind
english.DeleteData=Also delete your LocalMind data from this computer?%n%nThis removes documents, settings, conversations, backups and the downloaded AI runtime (%1). AI models stay in Ollama's model folder.%n%nChoose No to keep the data for a later reinstall.
russian.DeleteData=Удалить также данные LocalMind с этого компьютера?%n%nБудут удалены документы, настройки, беседы, резервные копии и загруженная AI-среда (%1). ИИ-модели остаются в папке моделей Ollama.%n%nВыберите «Нет», чтобы сохранить данные для повторной установки.
english.StopFailed=LocalMind is still running and could not be stopped. Quit it and run the installer again.
russian.StopFailed=LocalMind всё ещё работает, и его не удалось остановить. Закройте его и запустите установку снова.

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"
Name: "autostart"; Description: "{cm:Autostart}"; Flags: unchecked

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

; Old program files are replaced wholesale on upgrade.
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\LocalMind"; Filename: "{app}\LocalMind.exe"
Name: "{autoprograms}\{cm:StopShortcut}"; Filename: "{app}\LocalMind.exe"; Parameters: "--stop"
Name: "{autodesktop}\LocalMind"; Filename: "{app}\LocalMind.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
  ValueName: "LocalMind"; ValueData: """{app}\LocalMind.exe"" --background"; \
  Tasks: autostart; Flags: uninsdeletevalue
; Removed on uninstall even when it was switched on in the app's settings.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "LocalMind"; \
  Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\LocalMind.exe"; Description: "{cm:StartNow}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\LocalMind.exe"; Flags: nowait; Check: RestartRequested

[UninstallRun]
Filename: "{app}\LocalMind.exe"; Parameters: "--stop"; Flags: runhidden waituntilterminated; \
  RunOnceId: "StopLocalMind"

[Code]
function RestartRequested: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RESTART|0}') = '1');
end;

{ Stop a running LocalMind (it asks the server to finish and stop its private AI runtime)
  before its files are replaced. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Exe: String;
  Code: Integer;
begin
  Result := '';
  Exe := ExpandConstant('{app}\LocalMind.exe');
  if FileExists(Exe) then
  begin
    if not Exec(Exe, '--stop', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      Result := CustomMessage('StopFailed');
  end;
end;

{ Keep a copy of this installer next to the data, so a failed update can return to this
  version (LocalMind keeps the newest few). }
procedure CurStepChanged(CurStep: TSetupStep);
var
  Folder: String;
begin
  if CurStep = ssPostInstall then
  begin
    Folder := ExpandConstant('{#DataDir}\updates\installers');
    ForceDirectories(Folder);
    FileCopy(ExpandConstant('{srcexe}'), Folder + '\LocalMind-Setup-{#AppVersion}.exe', False);
  end;
end;

{ True if the uninstaller was asked to delete the data: /DELETEDATA=1 on its command line or
  LOCALMIND_DELETE_DATA=1 in the environment (param constants are avoided in the
  uninstaller, which runs as a temporary second-phase copy). }
function DeleteDataRequested: Boolean;
var
  I: Integer;
begin
  Result := GetEnv('LOCALMIND_DELETE_DATA') = '1';
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/DELETEDATA=1') = 0 then
      Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
  Delete: Boolean;
begin
  Log(Format('Uninstall step %d', [Ord(CurUninstallStep)]));
  if CurUninstallStep <> usPostUninstall then
    exit;
  Data := ExpandConstant('{#DataDir}');
  Log(Format('Customer data folder %s exists: %d', [Data, Ord(DirExists(Data))]));
  if not DirExists(Data) then
    exit;
  if UninstallSilent then
    Delete := DeleteDataRequested
  else
    Delete := MsgBox(FmtMessage(CustomMessage('DeleteData'), [Data]), mbConfirmation,
      MB_YESNO or MB_DEFBUTTON2) = IDYES;
  Log(Format('Delete customer data: %d (silent: %d)', [Ord(Delete), Ord(UninstallSilent)]));
  if Delete then
    if DelTree(Data, True, True, True) then
      Log('Customer data deleted')
    else
      Log('Some customer data could not be deleted');
end;
