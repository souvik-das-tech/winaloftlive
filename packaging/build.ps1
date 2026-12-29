# Builds dist\WinAloftLive\WinAloftLive.exe and dist\WinAloftLive-Setup-<version>.exe.
param([switch]$NoInstaller)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Invoke-Step([string]$What, [scriptblock]$Command) {
    Write-Host "== $What"
    & $Command
    if ($LASTEXITCODE) { throw "$What failed with code $LASTEXITCODE." }
}

Invoke-Step 'Packages' { uv sync --locked --group build --quiet }
Invoke-Step 'App' {
    uv run --no-sync pyinstaller packaging\winaloftlive.spec --noconfirm --log-level ERROR --distpath dist --workpath build
}
$app = Join-Path $root 'dist\WinAloftLive'
Invoke-Step 'Licenses' { uv run --no-sync python packaging\collect_licenses.py "$app\licenses" }
Copy-Item LICENSE.md, THIRD_PARTY_NOTICES.md -Destination $app

Write-Host '== Self-test'
$report = Join-Path $root 'build\self-test.json'
Remove-Item $report -ErrorAction SilentlyContinue
$test = Start-Process "$app\WinAloftLive.exe" -ArgumentList '--self-test', "`"$report`"" -PassThru
if (-not $test.WaitForExit(90000)) { $test.Kill(); throw 'The self-test did not end.' }
Get-Content $report -Encoding UTF8
if ($test.ExitCode) { throw 'The self-test failed.' }
if ($NoInstaller) { return }

$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Install Inno Setup 6 first: winget install JRSoftware.InnoSetup' }
$version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
Invoke-Step 'Installer' { & $iscc /Qp "/DVersion=$version" packaging\installer.iss }
$setup = Join-Path $root "dist\WinAloftLive-Setup-$version.exe"
$hash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$setup.sha256", "$hash  $(Split-Path -Leaf $setup)`n")
Write-Host "Done: $setup"
