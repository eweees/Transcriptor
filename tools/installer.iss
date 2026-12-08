[Setup]
AppId=TranscriptionStudio
AppName=Transcriptor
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
Name: "{autoprograms}\Transcriptor"; Filename: "{app}\TranscriptionStudio.exe"; WorkingDir: "{app}"
