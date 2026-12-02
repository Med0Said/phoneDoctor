; Inno Setup script for PhoneDoctor. Built by build.ps1 -Installer, or:
;   ISCC.exe /DAppVersion=0.1.0 installer\phonedoctor.iss
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#define AppName "PhoneDoctor"
#define AppExe "PhoneDoctor.exe"

[Setup]
AppId={{6F3C8D2A-5B41-4E7F-9C2E-8A1D4B7E2F90}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=PhoneDoctor
AppPublisherURL=https://github.com/Med0Said/phoneDoctor
AppSupportURL=https://github.com/Med0Said/phoneDoctor/issues
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Lets the user choose "install for me only" (no admin) or "for all users"
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=PhoneDoctor-Setup-{#AppVersion}
SetupIconFile=..\assets\phonedoctor.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
InfoBeforeFile=info_before.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\PhoneDoctor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; The bundled adb keeps a background server running from the install folder; stop it so files can be removed.
Filename: "{app}\_internal\platform-tools\adb.exe"; Parameters: "kill-server"; Flags: runhidden skipifdoesntexist; RunOnceId: "StopAdb"

[Code]
// Also stop the bundled adb server before an upgrade overwrites its files.
procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  Adb: String;
begin
  if CurStep = ssInstall then
  begin
    Adb := ExpandConstant('{app}\_internal\platform-tools\adb.exe');
    if FileExists(Adb) then
      Exec(Adb, 'kill-server', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
end;
