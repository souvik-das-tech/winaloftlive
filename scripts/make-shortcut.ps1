# Puts a WinAloftLive shortcut on the Desktop and in the Start menu.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Run 'uv sync --no-dev' in $root first." }
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in 'Desktop', 'Programs') {
    $path = Join-Path ([Environment]::GetFolderPath($folder)) 'WinAloftLive.lnk'
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $python
    $link.Arguments = '-m winaloftlive'
    $link.WorkingDirectory = $root
    $link.IconLocation = Join-Path $root 'src\winaloftlive\assets\icon.ico'
    $link.Description = 'Talk or type to your PC'
    $link.Save()
    Write-Output $path
}
