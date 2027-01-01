#define AppVersion "1.2.0"
[Setup]
AppId=com.qaesholding.downloads
AppName=QaesDownloader
AppVersion={#AppVersion}
AppPublisher=QAES
AppPublisherURL=https://github.com/qaesholding
AppSupportURL=https://github.com/qaesholding/qaes-downloader/issues
AppUpdatesURL=https://github.com/qaesholding/qaes-downloader/releases/latest
VersionInfoCompany=QAES
VersionInfoDescription=QaesDownloader · Hecho por QAES
VersionInfoProductName=QaesDownloader
VersionInfoVersion={#AppVersion}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DefaultDirName={localappdata}\Programs\QaesDownloader
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableWelcomePage=no
DisableFinishedPage=yes
OutputDir=..\dist
OutputBaseFilename=QaesDownloader-Windows-x64
SetupIconFile=..\assets\qaes.ico
UninstallDisplayIcon={app}\QaesDownloader.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Messages]
WelcomeLabel1=Instala QaesDownloader
WelcomeLabel2=Hecho por QAES%n%nDescarga video en MP4 y audio en MP3 gratis. El instalador creará accesos en el menú Inicio y en tu escritorio.
ButtonNext=Instalar

[Files]
Source: "..\dist\QaesDownloader\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\build\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView

[Icons]
Name: "{userprograms}\QaesDownloader"; Filename: "{app}\QaesDownloader.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\QaesDownloader"; Filename: "{app}\QaesDownloader.exe"; WorkingDir: "{app}"

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; Check: NeedsWebView; StatusMsg: "Preparando la interfaz de Windows…"
Filename: "{app}\QaesDownloader.exe"; Flags: nowait skipifsilent

[Code]
function NeedsWebView: Boolean;
var
  Key, Version: String;
begin
  Key := 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := not ((RegQueryStringValue(HKLM32, Key, 'pv', Version) or
                  RegQueryStringValue(HKCU, Key, 'pv', Version)) and
                  (Version <> '') and (Version <> '0.0.0.0'));
end;
