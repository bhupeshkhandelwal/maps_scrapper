; Inno Setup script -> MapsScraper-Setup.exe (built by the GitHub Actions workflow)
[Setup]
AppName=Maps Scraper
AppVersion=1.0.0
AppPublisher=Maps Scraper
DefaultDirName={autopf}\MapsScraper
DefaultGroupName=Maps Scraper
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=MapsScraper-Setup
Compression=lzma2
SolidCompression=yes
DisableProgramGroupPage=yes
UninstallDisplayName=Maps Scraper

[Files]
Source: "dist\MapsScraper\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Maps Scraper"; Filename: "{app}\MapsScraper.exe"
Name: "{autodesktop}\Maps Scraper"; Filename: "{app}\MapsScraper.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Run]
Filename: "{app}\MapsScraper.exe"; Description: "Start Maps Scraper"; Flags: nowait postinstall skipifsilent
