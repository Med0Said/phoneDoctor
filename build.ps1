# Build PhoneDoctor for Windows.
#   .\build.ps1                         dist\PhoneDoctor\PhoneDoctor.exe (folder build)
#   .\build.ps1 -BundleAdb              also download Google's platform-tools and bundle adb
#   .\build.ps1 -BundleAdb -Installer   also build dist\PhoneDoctor-Setup-<version>.exe (needs Inno Setup 6)
param([switch]$BundleAdb, [switch]$Installer)
# Native tools (pip, PyInstaller) log to stderr; Windows PowerShell 5.1 would treat that as a
# fatal error under "Stop", so check exit codes instead.
$ErrorActionPreference = "Continue"
$py = ".\.venv\Scripts\python.exe"
$version = (Select-String -Path "phonedoctor\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value

& $py -m pip install --quiet --disable-pip-version-check "pyinstaller>=6.6" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not install PyInstaller" }
if (-not (Test-Path "assets\phonedoctor.ico")) { & $py tools\make_icon.py }
if ($BundleAdb -and -not (Test-Path ".\platform-tools\adb.exe")) {
    $zip = Join-Path $env:TEMP "platform-tools-latest-windows.zip"
    Write-Host "Downloading Android platform-tools from dl.google.com..."
    Invoke-WebRequest "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" -OutFile $zip -ErrorAction Stop
    Expand-Archive $zip -DestinationPath . -Force -ErrorAction Stop
    Remove-Item $zip
}
& $py -m PyInstaller --noconfirm --clean --log-level WARN phonedoctor.spec 2>&1 | ForEach-Object { "$_" }
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Write-Host "Built: dist\PhoneDoctor\PhoneDoctor.exe"

if ($Installer) {
    $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
              "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
              "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { throw "Inno Setup 6 not found. Install it: winget install JRSoftware.InnoSetup" }
    & $iscc /Q "/DAppVersion=$version" "installer\phonedoctor.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
    Write-Host "Built: dist\PhoneDoctor-Setup-$version.exe"
}
