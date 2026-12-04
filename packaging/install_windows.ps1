# Installs a built Kanzen for the current user (no admin rights), without Inno Setup:
# copies the app to %LOCALAPPDATA%\Programs\Kanzen, adds a Start menu (and optional desktop) shortcut,
# and lists it in Settings > Apps so it can be uninstalled there.
# The installed copy offers "Restart and update" whenever build_windows.bat makes a newer build.
# If the app is still installed under its old name (MangaPipeline, used by earlier private versions), that copy is removed first:
# its program folder, its shortcuts and its entry in Settings > Apps. Its settings folder is left alone;
# Kanzen copies what it needs from there the first time it starts.
#   powershell -ExecutionPolicy Bypass -File packaging\install_windows.ps1 [-Source <build folder>] [-Desktop] [-Uninstall]
# The last four parameters exist for testing against throwaway folders; leave them out normally.
param(
    [string]$Source = "$env:USERPROFILE\.kanzen\dist\Kanzen", [switch]$Desktop, [switch]$Uninstall,
    [string]$ProgramsDir = (Join-Path $env:LOCALAPPDATA "Programs"),
    [string]$StartMenuDir = [Environment]::GetFolderPath("Programs"),
    [string]$DesktopDir = [Environment]::GetFolderPath("Desktop"),
    [string]$UninstallKeys = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall"
)
$ErrorActionPreference = "Stop"
$name = "Kanzen"
$target = Join-Path $ProgramsDir $name
$startLnk = Join-Path $StartMenuDir "$name.lnk"
$deskLnk = Join-Path $DesktopDir "$name.lnk"
$regKey = Join-Path $UninstallKeys $name
$keepScript = Join-Path $env:APPDATA "$name\uninstall.ps1"     # outside the app folder, which updates replace

# Stops the copies of <exe name> that run from <folder>, and no others.
function Stop-AppIn([string]$Exe, [string]$Folder) {
    $prefix = $Folder.TrimEnd("\") + "\"
    Get-Process $Exe -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) } |
        Stop-Process -Force
}

# Removes an install made under the old name. Safe to run when there is none.
function Remove-OldInstall {
    $old = "MangaPipeline"
    $oldTarget = Join-Path $ProgramsDir $old
    $oldKey = Join-Path $UninstallKeys $old
    $oldLinks = @((Join-Path $StartMenuDir "$old.lnk"), (Join-Path $DesktopDir "$old.lnk"))
    $found = (Test-Path $oldTarget) -or (Test-Path $oldKey) -or (@($oldLinks | Where-Object { Test-Path $_ }).Count -gt 0)
    if (-not $found) { return }
    Stop-AppIn $old $oldTarget
    Start-Sleep -Milliseconds 500
    foreach ($lnk in $oldLinks) { if (Test-Path $lnk) { Remove-Item $lnk -Force } }
    if (Test-Path $oldTarget) { Remove-Item $oldTarget -Recurse -Force }
    if (Test-Path $oldKey) { Remove-Item $oldKey -Recurse -Force }
    Write-Host "Removed the old $old install (its settings folder is untouched)."
}

Stop-AppIn $name $target
Start-Sleep -Milliseconds 500
if ($Uninstall) {
    foreach ($lnk in @($startLnk, $deskLnk)) { if (Test-Path $lnk) { Remove-Item $lnk -Force } }
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
    if (Test-Path $regKey) { Remove-Item $regKey -Recurse -Force }
    Write-Host "$name removed (your settings and library are untouched)."
    exit 0
}
if (-not (Test-Path (Join-Path $Source "$name.exe"))) { throw "No build found at $Source - run build_windows.bat first." }
Remove-OldInstall
if (Test-Path $target) { Remove-Item $target -Recurse -Force }
New-Item $ProgramsDir -ItemType Directory -Force | Out-Null
Copy-Item $Source $target -Recurse

$shell = New-Object -ComObject WScript.Shell
foreach ($lnk in @($startLnk) + $(if ($Desktop) { @($deskLnk) } else { @() })) {
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = Join-Path $target "$name.exe"
    $s.WorkingDirectory = $target
    $s.Description = "Manga library, e-reader converter and reader"
    $s.Save()
}

New-Item (Split-Path $keepScript) -ItemType Directory -Force | Out-Null
Copy-Item $PSCommandPath $keepScript -Force
$build = Get-Content (Join-Path $target "build.json") -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
New-Item $regKey -Force | Out-Null
$props = @{
    DisplayName = $name; Publisher = $name; InstallLocation = $target
    DisplayVersion = $(if ($build) { $build.version } else { "" })
    DisplayIcon = (Join-Path $target "$name.exe")
    UninstallString = "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$keepScript`" -Uninstall"
}
foreach ($k in $props.Keys) { Set-ItemProperty $regKey -Name $k -Value $props[$k] }
Set-ItemProperty $regKey -Name NoModify -Value 1 -Type DWord
Set-ItemProperty $regKey -Name NoRepair -Value 1 -Type DWord
Write-Host "Installed to $target. Open it from the Start menu: $name."
