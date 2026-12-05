# Build the LocalMind Windows installer (run on Windows from the repository root):
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Needs: uv, Node.js 20+, Inno Setup 6 (iscc on PATH or in its default folder).
# Output: dist\LocalMind-Setup-<version>.exe and its SHA-256 in dist\LocalMind-Setup-<version>.exe.sha256
param(
  # Overrides the installer version (CI builds a second, newer installer to test upgrades).
  [string]$Version = "",
  # Reuse the existing PyInstaller output and only build the installer.
  [switch]$InstallerOnly
)
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

# One version everywhere: the app's __version__.
if (-not $Version) {
  $Version = (Select-String -Path "backend\src\localmind\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
}
Write-Host "Building LocalMind $Version"

if (-not $InstallerOnly) {
  Push-Location frontend
  npm ci
  npm run build
  Pop-Location

  Push-Location backend
  uv sync --frozen --group build
  uv run --no-sync pyinstaller ..\packaging\windows\LocalMind.spec --noconfirm --clean `
    --distpath ..\dist --workpath ..\build\pyinstaller
  Pop-Location
}

$Iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $Iscc) { $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
& $Iscc "/DAppVersion=$Version" "/DDistDir=$Root\dist\LocalMind" "/DOutputDir=$Root\dist" `
  packaging\windows\LocalMind.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }

$Installer = "dist\LocalMind-Setup-$Version.exe"
$Hash = (Get-FileHash $Installer -Algorithm SHA256).Hash.ToLower()
"$Hash  LocalMind-Setup-$Version.exe" | Out-File -Encoding ascii "$Installer.sha256"
Write-Host "Built $Installer ($Hash)"
