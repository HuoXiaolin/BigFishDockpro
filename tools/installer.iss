#ifndef AppVersion
  #error "Use build.ps1 to supply the version from version.json"
#endif
#ifndef BundleDir
  #define BundleDir "..\dist\BigFishDockpro"
#endif
[Setup]
AppId={{EA308E7C-37E0-4CC4-858F-04342D329791}
AppName=大肥鱼Dock
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
AppPublisher=HuoXiaolin
AppPublisherURL=https://github.com/HuoXiaolin/BigFishDockpro
DefaultDirName={localappdata}\Programs\BigFishDockpro
DefaultGroupName=大肥鱼Dock
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\release
OutputBaseFilename=BigFishDockpro-Setup-x64
SetupIconFile=..\assets\dock.ico
UninstallDisplayIcon={app}\BigFishDockpro.exe
Compression=lzma2/ultra64
SolidCompression=yes
LZMANumBlockThreads=2
LicenseFile=..\LICENSE
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

Name: "taskbar"; Description: "安装 Windows 11 任务栏效果组件（离线）"; Check: SupportsTaskbarComponent

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

Source: "..\artifacts\taskbar-payload\backend\*"; Excludes: "TranslucentTB.exe,Xaml.dll,ProgramLog.dll,resources.pri,Assets"; DestDir: "{localappdata}\BigFishDock\TaskbarBackend\2026.2-flyouts-2"; Tasks: taskbar; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\artifacts\taskbar-payload\backend\*"; Excludes: "TranslucentTB.exe,Xaml.dll,ProgramLog.dll,resources.pri,Assets"; DestDir: "{app}\_internal\taskbar-payload\backend"; Check: SupportsTaskbarComponent; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\artifacts\taskbar-payload\VCLibs-x64.appx"; DestDir: "{app}\_internal\taskbar-payload"; Check: SupportsTaskbarComponent; Flags: ignoreversion
Source: "..\artifacts\taskbar-payload\WinUI-x64.appx"; DestDir: "{app}\_internal\taskbar-payload"; Check: SupportsTaskbarComponent; Flags: ignoreversion
Source: "install_taskbar_frameworks.ps1"; DestDir: "{app}\_internal\taskbar-payload"; Check: SupportsTaskbarComponent; Flags: ignoreversion

[Icons]
Name: "{group}\大肥鱼Dock"; Filename: "{app}\BigFishDockpro.exe"; IconFilename: "{app}\BigFishDockpro.exe"
Name: "{group}\卸载大肥鱼Dock"; Filename: "{uninstallexe}"
Name: "{autodesktop}\大肥鱼Dock"; Filename: "{app}\BigFishDockpro.exe"; IconFilename: "{app}\BigFishDockpro.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\BigFishDockpro.exe"; Description: "启动大肥鱼Dock"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\BigFishDockpro.exe"; Parameters: "--remove-startup"; Flags: runhidden; RunOnceId: "RemoveOwnedLogonTask"

[Code]
const
  SHCNE_UPDATEITEM = $00002000;
  SHCNF_PATHW = $0005;

procedure SHChangeNotifyPath(EventId: LongInt; Flags: Cardinal; Path: String; Other: LongInt);
  external 'SHChangeNotify@shell32.dll stdcall';

procedure NotifyIconChanged(const Path: String);
begin
  if FileExists(Path) then
    SHChangeNotifyPath(SHCNE_UPDATEITEM, SHCNF_PATHW, Path, 0);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    NotifyIconChanged(ExpandConstant('{app}\BigFishDockpro.exe'));
    NotifyIconChanged(ExpandConstant('{group}\大肥鱼Dock.lnk'));
    NotifyIconChanged(ExpandConstant('{autodesktop}\大肥鱼Dock.lnk'));
  end;
end;

function SupportsTaskbarComponent: Boolean;
var
  Version: TWindowsVersion;
begin
  GetWindowsVersionEx(Version);
  Result := IsX64OS and (Version.Major = 10) and (Version.Build >= 22000);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
  if SupportsTaskbarComponent and WizardIsTaskSelected('taskbar') then
  begin
    ExtractTemporaryFile('VCLibs-x64.appx');
    ExtractTemporaryFile('WinUI-x64.appx');
    ExtractTemporaryFile('install_taskbar_frameworks.ps1');
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
      ExpandConstant('{tmp}\install_taskbar_frameworks.ps1') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, ExitCode) or (ExitCode <> 0) then
      Result := '任务栏组件依赖安装失败。可返回取消勾选该组件后继续安装。日志：%TEMP%\BigFishDockpro-taskbar-install.log';
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  RunValue: String;
begin
  if CurUninstallStep = usUninstall then
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'BigFishDock', RunValue) then
      if Pos('"' + ExpandConstant('{app}\BigFishDockpro.exe') + '"', RunValue) = 1 then
        RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'BigFishDock');
end;
