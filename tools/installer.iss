[Setup]
AppId=TranscriptionStudio
AppName=Транскрибатор
AppVersion={#ReleaseVersion}
DefaultDirName={localappdata}\Programs\Transcriptor
DefaultGroupName=Transcriptor
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=Transcriptor-Windows-x64-{#ReleaseVersion}-Setup
SetupIconFile=..\build\TranscriptionStudio\studio.ico
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=yes

[Files]
Source: "..\build\TranscriptionStudio\*"; DestDir: "{app}"; Excludes: "__pycache__,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Транскрибатор"; Filename: "{app}\TranscriptionStudio.exe"; WorkingDir: "{app}"

[InstallDelete]
Type: files; Name: "{app}\licenses\ffmpeg-source\ffmpeg-7.1.1.tar.xz"; Check: IsOriginalOldFFmpegSource

[Code]
function IsOriginalOldFFmpegSource: Boolean;
var
  ArchiveName: String;
begin
  Result := False;
  ArchiveName := ExpandConstant('{app}\licenses\ffmpeg-source\ffmpeg-7.1.1.tar.xz');
  if FileExists(ArchiveName) then
    try
      Result := CompareText(GetSHA256OfFile(ArchiveName), '733984395e0dbbe5c046abda2dc49a5544e7e0e1e2366bba849222ae9e3a03b1') = 0;
    except
      Result := False;
    end;
end;
