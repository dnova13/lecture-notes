; 윈도우 설치 파일 설정 (Inno Setup). 관리자 권한 없이 사용자 폴더에 설치한다
[Setup]
AppId={{6E0B1C52-6A0C-4B57-9E7C-3D1C5A7F4E21}
AppName=Lecture Notes
AppVersion=0.2.0
DefaultDirName={autopf}\Lecture Notes
DefaultGroupName=Lecture Notes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Lecture-Notes-0.2.0-setup
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\Lecture Notes.exe

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Files]
Source: "..\dist\Lecture Notes\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Lecture Notes"; Filename: "{app}\Lecture Notes.exe"
Name: "{autodesktop}\Lecture Notes"; Filename: "{app}\Lecture Notes.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "바탕 화면에 바로 가기 만들기"

[Run]
Filename: "{app}\Lecture Notes.exe"; Description: "Lecture Notes 실행"; Flags: nowait postinstall skipifsilent
