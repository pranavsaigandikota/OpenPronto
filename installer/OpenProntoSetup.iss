; Inno Setup script for OpenPronto (native Windows OpenProntoSetup.exe)
; Compile with: iscc installer\OpenProntoSetup.iss (after running scripts\build_release.ps1)

[Setup]
AppId={{8E3C6B14-5A2F-4F4A-9B88-BUDDYAI00001}
AppName=OpenPronto
AppPublisher=Pranavsai Gandikota
AppVersion=0.6.0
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

; Until 0.5.0 every module was a file in the top folder. They are in openpronto\ now. Only Pronto's own files are named here:
; data, logs, .venv, skills and voices are never touched.
Type: files; Name: "{app}\actions_mcp.py"
Type: files; Name: "{app}\activity.py"
Type: files; Name: "{app}\agent_profile.py"
Type: files; Name: "{app}\apps.py"
Type: files; Name: "{app}\audio_io.py"
Type: files; Name: "{app}\auto_runtime.py"
Type: files; Name: "{app}\brain.py"
Type: files; Name: "{app}\chat_context.py"
Type: files; Name: "{app}\cli.py"
Type: files; Name: "{app}\cloud_brain.py"
Type: files; Name: "{app}\coder.py"
Type: files; Name: "{app}\computer_use.py"
Type: files; Name: "{app}\config.py"
Type: files; Name: "{app}\core.py"
Type: files; Name: "{app}\data_portability.py"
Type: files; Name: "{app}\demo_skit.py"
Type: files; Name: "{app}\dev_api.py"
Type: files; Name: "{app}\eval_suite.py"
Type: files; Name: "{app}\features.py"
Type: files; Name: "{app}\file_guard.py"
Type: files; Name: "{app}\fit.py"
Type: files; Name: "{app}\git_info.py"
Type: files; Name: "{app}\howto.py"
Type: files; Name: "{app}\hw_setup.py"
Type: files; Name: "{app}\instant.py"
Type: files; Name: "{app}\library.py"
Type: files; Name: "{app}\light.py"
Type: files; Name: "{app}\local_video.py"
Type: files; Name: "{app}\look.py"
Type: files; Name: "{app}\mascot.py"
Type: files; Name: "{app}\mcp_catalog.py"
Type: files; Name: "{app}\mcp_client.py"
Type: files; Name: "{app}\mcp_oauth.py"
Type: files; Name: "{app}\memory_engine.py"
Type: files; Name: "{app}\microphones.py"
Type: files; Name: "{app}\model_store.py"
Type: files; Name: "{app}\modes.py"
Type: files; Name: "{app}\motion.py"
Type: files; Name: "{app}\net_policy.py"
Type: files; Name: "{app}\ollama_client.py"
Type: files; Name: "{app}\openjutsu.py"
Type: files; Name: "{app}\past_jobs.py"
Type: files; Name: "{app}\pc_tools.py"
Type: files; Name: "{app}\perception.py"
Type: files; Name: "{app}\phone_chat.py"
Type: files; Name: "{app}\phone_share.py"
Type: files; Name: "{app}\platform_utils.py"
Type: files; Name: "{app}\publish.py"
Type: files; Name: "{app}\regulated_pipeline.py"
Type: files; Name: "{app}\resource_monitor.py"
Type: files; Name: "{app}\routines.py"
Type: files; Name: "{app}\safety_gate.py"
Type: files; Name: "{app}\sandbox.py"
Type: files; Name: "{app}\sfx.py"
Type: files; Name: "{app}\shortcuts.py"
Type: files; Name: "{app}\skill_gallery.py"
Type: files; Name: "{app}\skill_library.py"
Type: files; Name: "{app}\skill_library_ui.py"
Type: files; Name: "{app}\skills.py"
Type: files; Name: "{app}\studio.py"
Type: files; Name: "{app}\study.py"
Type: files; Name: "{app}\study_ui.py"
Type: files; Name: "{app}\swarm.py"
Type: files; Name: "{app}\teach.py"
Type: files; Name: "{app}\telegram_gateway.py"
Type: files; Name: "{app}\trace_logger.py"
Type: files; Name: "{app}\vault.py"
Type: files; Name: "{app}\video_references.py"
Type: files; Name: "{app}\voice_import.py"
Type: files; Name: "{app}\voiceprint.py"
Type: files; Name: "{app}\wake_lan.py"
Type: files; Name: "{app}\wan_animate.py"
Type: files; Name: "{app}\web_builder.py"
Type: files; Name: "{app}\work_loop.py"
Type: files; Name: "{app}\workspace_ui.py"
Type: files; Name: "{app}\scripts\video_voice.ps1"
Type: files; Name: "{app}\TECHNICAL.md"
Type: files; Name: "{app}\THIRD_PARTY_NOTICES.md"
Type: files; Name: "{app}\requirements-core.txt"
Type: files; Name: "{app}\requirements-mac.txt"
Type: files; Name: "{app}\requirements.txt"
Type: files; Name: "{app}\pytest.ini"
Type: filesandordirs; Name: "{app}\orchestrator"
Type: filesandordirs; Name: "{app}\blender_kit"
Type: filesandordirs; Name: "{app}\__pycache__"

[Icons]
Name: "{group}\OpenPronto"; Filename: "{app}\OpenPronto.exe"; WorkingDir: "{app}"; IconFilename: "{app}\assets\openpronto.ico"
Name: "{group}\Uninstall OpenPronto"; Filename: "{uninstallexe}"; IconFilename: "{app}\assets\openpronto.ico"
Name: "{autodesktop}\OpenPronto"; Filename: "{app}\OpenPronto.exe"; WorkingDir: "{app}"; IconFilename: "{app}\assets\openpronto.ico"

; {sysnative}: 32-bit PowerShell cannot see nvidia-smi, so PCs with an NVIDIA card got the settings for PCs without one.
[Run]
Filename: "{sysnative}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\install_openpronto.ps1"" -NonInteractive{code:ChosenFeatures}"; Description: "Finish setting up OpenPronto and launch"; Flags: postinstall runascurrentuser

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
  Parts: TInputOptionWizardPage;
  PartsRead: Boolean;

{ The names in openpronto\system\features.py }
function PartName(I: Integer): String;
begin
  case I of
    0: Result := 'voice';
    1: Result := 'coding';
    2: Result := 'study';
    3: Result := 'browser';
    4: Result := 'phone';
  else
    Result := 'media';
  end;
end;

procedure InitializeWizard();
begin
  Parts := CreateInputOptionPage(wpSelectDir, 'What will you use Pronto for?',
    'Chat, files, screen help and memory are always there.',
    'Tick what you want. Less means a smaller and quicker install, and you can add or remove these later under Settings.', False, False);
  Parts.Add('Talk to it: voice and the wake phrase "Hey Pronto"');
  Parts.Add('Coding: fixes and writes code in a project folder');
  Parts.Add('Studying: cards and quizzes, and reading PDF and Word files');
  Parts.Add('Helpers with a browser of their own, and more control of Windows programs');
  Parts.Add('Your phone: message Pronto when you are away');
  Parts.Add('Video: saving and working with clips');
  Parts.Values[0] := True;
  Parts.Values[1] := True;
end;

{ Over an older version: tick what is already there. The folder is known only now. }
procedure CurPageChanged(CurPageID: Integer);
var
  Saved: AnsiString;
  Text: String;
  I: Integer;
begin
  if (CurPageID <> Parts.ID) or PartsRead then Exit;
  PartsRead := True;
  if not LoadStringFromFile(ExpandConstant('{app}\data\features.json'), Saved) then Exit;
  Text := String(Saved);
  StringChangeEx(Text, ' ', '', True);
  for I := 0 to 5 do
    Parts.Values[I] := Pos('"' + PartName(I) + '":true', Text) > 0;
end;

function ChosenFeatures(Param: String): String;
var
  I: Integer;
begin
  Result := '';
  { A silent update asks nothing. The setup script then keeps what is there. }
  if WizardSilent or (Parts = nil) then Exit;
  for I := 0 to 5 do
    if Parts.Values[I] then begin
      if Result <> '' then Result := Result + ',';
      Result := Result + PartName(I);
    end;
  if Result = '' then Result := 'none';
  Result := ' -Features ' + Result;
end;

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
