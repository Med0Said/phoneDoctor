# Build PhoneDoctor with PyInstaller.
#   .\build.ps1              build dist\PhoneDoctor\PhoneDoctor.exe
#   .\build.ps1 -BundleAdb   also download Google's platform-tools and bundle adb
param([switch]$BundleAdb)
$ErrorActionPreference = "Stop"
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --quiet "pyinstaller>=6.6"
if ($BundleAdb -and -not (Test-Path ".\platform-tools\adb.exe")) {
    $zip = "$env:TEMP\platform-tools-latest-windows.zip"
    Invoke-WebRequest "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" -OutFile $zip
    Expand-Archive $zip -DestinationPath . -Force
    Remove-Item $zip
}
& $py -m PyInstaller --noconfirm --clean phonedoctor.spec
Write-Host "Built: dist\PhoneDoctor\PhoneDoctor.exe"
