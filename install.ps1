# Installs the newest tubectx for this Windows user:
#   irm https://raw.githubusercontent.com/lohanidamodar/tubectx/main/install.ps1 | iex
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$name = "tubectx-windows-x64.exe"
$base = if ($env:TUBECTX_DOWNLOAD_URL) { $env:TUBECTX_DOWNLOAD_URL }
    else { "https://github.com/lohanidamodar/tubectx/releases/latest/download" }
$folder = Join-Path $env:LOCALAPPDATA "Programs\tubectx"
New-Item -ItemType Directory -Force $folder | Out-Null
$new = Join-Path $folder "tubectx.new.exe"
Invoke-WebRequest "$base/$name" -OutFile $new -UseBasicParsing
$sums = (Invoke-WebRequest "$base/SHA256SUMS.txt" -UseBasicParsing).Content
if ($sums -is [byte[]]) { $sums = [Text.Encoding]::UTF8.GetString($sums) }
$line = $sums -split "`n" | Where-Object { $_.Trim().EndsWith($name) }
if (-not $line -or ($line.Trim() -split "\s+")[0] -ne (Get-FileHash $new -Algorithm SHA256).Hash) {
    Remove-Item $new
    throw "The download has the wrong checksum, so nothing was installed."
}
Move-Item -Force $new (Join-Path $folder "tubectx.exe")
$path = [Environment]::GetEnvironmentVariable("Path", "User")
if (($path -split ";") -notcontains $folder) {
    [Environment]::SetEnvironmentVariable("Path", "$path;$folder".TrimStart(";"), "User")
}
if (($env:Path -split ";") -notcontains $folder) { $env:Path += ";$folder" }
Write-Host "Installed $(& (Join-Path $folder 'tubectx.exe') --version) in $folder"
Write-Host "Open a new terminal to use it everywhere."
