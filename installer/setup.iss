; Inno Setup script. Installs for the current user only, so no admin rights are needed.
#ifndef AppVersion
  #define AppVersion "0.7.0"
#endif
[Setup]
AppId={{7C0B6E0E-5B0B-4C0F-9A57-2D1B9E6F4A31}
AppName=Thumbnail Tester
AppVersion={#AppVersion}
AppPublisher=Thumbnail Tester
DefaultDirName={localappdata}\Programs\Thumbnail Tester
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
AppMutex=RobloxThumbnailTester
OutputDir=..\dist
OutputBaseFilename=ThumbnailTesterSetup
UninstallDisplayIcon={app}\ThumbnailTester.exe
UninstallDisplayName=Thumbnail Tester
WizardStyle=modern
Compression=lzma2
SolidCompression=yes

[Tasks]
Name: desktopicon; Description: "Add a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\ThumbnailTester.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Thumbnail Tester"; Filename: "{app}\ThumbnailTester.exe"
Name: "{autodesktop}\Thumbnail Tester"; Filename: "{app}\ThumbnailTester.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ThumbnailTester.exe"; Description: "Open Thumbnail Tester"; Flags: nowait postinstall skipifsilent

[Code]
function InitializeUninstall(): Boolean;
begin
  Result := SuppressibleMsgBox('Uninstalling does not turn off your Roblox ads. Campaigns you launched keep spending until you turn them off.' + #13#10#13#10 +
    'Continue uninstalling?', mbConfirmation, MB_YESNO, IDYES) = IDYES;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Data: String;
begin
  Data := GetEnv('USERPROFILE') + '\.thumbnail-tester';
  if (Step = usPostUninstall) and (GetEnv('USERPROFILE') <> '') and DirExists(Data) then
    if SuppressibleMsgBox('Also delete your saved data?' + #13#10#13#10 +
      'This removes your API key, settings, thumbnail copies and launch history from this computer. Choose No if you plan to reinstall.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      if not DelTree(Data, True, True, True) then
        SuppressibleMsgBox('Some files could not be deleted. Remove this folder yourself:' + #13#10 + Data, mbError, MB_OK, IDOK);
end;
