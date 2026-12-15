[Setup]
AppId=StenographLocal
AppName=СтеноГраф
AppVersion=0.5.0
DefaultDirName={localappdata}\Programs\Stenograph
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=..\dist
OutputBaseFilename=Stenograph-Setup-x64
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\Stenograph.exe
CloseApplications=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "..\dist\Stenograph\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\СтеноГраф"; Filename: "{app}\Stenograph.exe"
Name: "{userdesktop}\СтеноГраф"; Filename: "{app}\Stenograph.exe"

[Run]
Filename: "{app}\Stenograph.exe"; Description: "Запустить СтеноГраф"; Flags: postinstall nowait skipifsilent
