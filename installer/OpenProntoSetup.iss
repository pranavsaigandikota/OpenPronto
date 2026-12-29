; Inno Setup script for OpenPronto (native Windows OpenProntoSetup.exe)
; Compile with: iscc installer\OpenProntoSetup.iss (after running scripts\build_release.ps1)

[Setup]
AppId={{8E3C6B14-5A2F-4F4A-9B88-BUDDYAI00001}
AppName=OpenPronto
AppPublisher=Pranavsai Gandikota
AppVersion=0.5.0
UninstallDisplayIcon={app}\assets\openpronto.ico
UninstallDisplayName=OpenPronto
DefaultDirName={localappdata}\OpenPronto
DefaultGroupName=OpenPronto
UsePreviousGroup=no
OutputDir=..\dist
OutputBaseFilename=OpenProntoSetup
SetupIconFile=..\assets\openpronto.ico
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
; Inno Setup 6.7 blocks folder links made without administrator rights, and everything setup starts inherits that.
; uv keeps its Python behind such a link, so setup failed with "untrusted mount point" (os error 448).
; The protection is for elevated installers. This one never asks for administrator rights.
#if Ver >= 0x06070000
RedirectionGuard=no
#endif
WizardStyle=modern
CloseApplications=yes

[Files]
Source: "..\dist\OpenPronto\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

; Before 0.5.0 the app was called Buddy AI. An update keeps that folder with its chats, and only replaces the old names.
[InstallDelete]
Type: files; Name: "{app}\BuddyAI.exe"
Type: files; Name: "{app}\Install-Buddy.bat"
Type: files; Name: "{app}\Install-Buddy-Mac.command"
Type: files; Name: "{app}\run_buddy.bat"
Type: files; Name: "{app}\run_buddy_voice.bat"
Type: files; Name: "{app}\scripts\install_buddy.ps1"
Type: files; Name: "{app}\scripts\uninstall_buddy.ps1"
Type: files; Name: "{app}\installer\BuddyLauncher.cs"
Type: files; Name: "{app}\installer\BuddySetup.iss"
Type: files; Name: "{app}\assets\buddy.ico"
Type: files; Name: "{app}\assets\voices\buddy.wav"
Type: files; Name: "{app}\assets\voices\buddy.txt"
Type: files; Name: "{autodesktop}\Buddy AI.lnk"
Type: files; Name: "{autoprograms}\Buddy AI\Buddy AI.lnk"
Type: files; Name: "{autoprograms}\Buddy AI\Uninstall Buddy AI.lnk"
Type: dirifempty; Name: "{autoprograms}\Buddy AI"

[Icons]
Name: "{group}\OpenPronto"; Filename: "{app}\OpenPronto.exe"; WorkingDir: "{app}"; IconFilename: "{app}\assets\openpronto.ico"
Name: "{group}\Uninstall OpenPronto"; Filename: "{uninstallexe}"; IconFilename: "{app}\assets\openpronto.ico"
Name: "{autodesktop}\OpenPronto"; Filename: "{app}\OpenPronto.exe"; WorkingDir: "{app}"; IconFilename: "{app}\assets\openpronto.ico"

; {sysnative}: 32-bit PowerShell cannot see nvidia-smi, so PCs with an NVIDIA card got the settings for PCs without one.
[Run]
Filename: "{sysnative}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\install_openpronto.ps1"" -NonInteractive"; Description: "Finish setting up OpenPronto and launch"; Flags: postinstall runascurrentuser

[UninstallRun]
Filename: "{sysnative}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\uninstall_openpronto.ps1"" -Silent -KeepAppDir{code:RemovalFlags}"; Flags: runhidden; RunOnceId: "OpenProntoCleanupVenv"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\.pytest_cache"
Type: files; Name: "{app}\*.log"

[Code]
var
  RemoveData, RemoveModels: Boolean;

function RemovalFlags(Param: String): String;
begin
  Result := '';
  if RemoveData then Result := Result + ' -RemoveUserData';
  if RemoveModels then Result := Result + ' -RemoveModels';
end;

{ Both questions default to No, and a silent uninstall keeps everything. }
function InitializeUninstall(): Boolean;
begin
  Result := True;
  if UninstallSilent then Exit;
  RemoveData := MsgBox('Also delete your Pronto chats, memories and settings?' + #13#10 + 'Choose No to keep them for a later install.',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  if DirExists(ExpandConstant('{localappdata}\OpenPronto\models')) or DirExists(ExpandConstant('{localappdata}\BuddyAI\models')) then
    RemoveModels := MsgBox('Also delete the AI models Pronto downloaded?' + #13#10 + 'Other programs that use Ollama may be using them too.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;
