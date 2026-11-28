; Inno Setup script - compiled by CI (iscc). Installs per-user, no admin rights needed.
[Setup]
AppName=PDF & Image Toolbox Professional
AppVersion=2.0.0
AppPublisher=PDF Image Toolbox
DefaultDirName={autopf}\PDF Image Toolbox Professional
DefaultGroupName=PDF Image Toolbox Professional
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\installer
OutputBaseFilename=PDF_Image_Toolbox_Professional_Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\PDF_Image_Toolbox_Professional.exe
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\PDF_Image_Toolbox_Professional\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\PDF & Image Toolbox Professional"; Filename: "{app}\PDF_Image_Toolbox_Professional.exe"
Name: "{autodesktop}\PDF & Image Toolbox Professional"; Filename: "{app}\PDF_Image_Toolbox_Professional.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Run]
Filename: "{app}\PDF_Image_Toolbox_Professional.exe"; Description: "Launch now"; Flags: nowait postinstall skipifsilent
