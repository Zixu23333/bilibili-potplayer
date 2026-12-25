[Setup]
AppName=BiliLivePotPlayer
AppVersion=1.0.0
AppPublisher=Codex
AppCopyright=Copyright (C) 2026 Codex
DefaultDirName={autopf}\BiliLivePotPlayer
DefaultGroupName=BiliLivePotPlayer
OutputDir=dist_installer
OutputBaseFilename=BiliLivePotPlayer-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=no
DisableDirPage=no
UninstallDisplayIcon={app}\BiliLivePotPlayer.exe
SetupIconFile=app.ico
VersionInfoVersion=1.0.0.0
VersionInfoDescription=BiliLivePotPlayer
VersionInfoTextVersion=1.0.0

[Files]
Source: "dist\BiliLivePotPlayer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "app.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "version.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\BiliLivePotPlayer"; Filename: "{app}\BiliLivePotPlayer.exe"
Name: "{autodesktop}\BiliLivePotPlayer"; Filename: "{app}\BiliLivePotPlayer.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面图标"; GroupDescription: "附加任务"; Flags: checkedonce

[Run]
Filename: "{app}\BiliLivePotPlayer.exe"; Description: "运行 BiliLivePotPlayer"; Flags: nowait postinstall skipifsilent
