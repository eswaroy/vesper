<#
.SYNOPSIS
    Set up vesper in this folder: Python 3.12's packages in .venv, then `vesper setup`.

.DESCRIPTION
    Needs no administrator rights. Everything goes inside this folder, except Python 3.12 itself
    when it is missing and you agree to install it with winget. Nothing is sent about you: the
    packages come from PyPI and every other file from a fixed address, checked against its pinned
    SHA-256 by `vesper setup` before it is used.

    If PowerShell refuses to run scripts, run:
        powershell -ExecutionPolicy Bypass -File .\setup.ps1
    (this script never changes the machine's policy).

.PARAMETER SetupProfile
    Typed as -Profile. minimal (tools only), standard (the default: the local model sized to this machine) or full
    (adds LibreOffice and voice).

.PARAMETER Yes
    Do not ask: install Python with winget if it is missing, and fetch the plan.

.PARAMETER Plan
    Show what would be fetched and why; fetch nothing.

.PARAMETER Dev
    Also install the development tools (pytest, ruff, pre-commit).

.PARAMETER Update
    Bring an existing folder up to date: git pull (only when nothing is changed), the packages
    again, then every installed file checked against its pin.

.EXAMPLE
    .\setup.ps1
.EXAMPLE
    .\setup.ps1 -Profile minimal -Yes
#>
[CmdletBinding()]
param(
    # Not $Profile: that is PowerShell's own variable (the path of your profile script).
    [Alias('Profile')]
    [ValidateSet('minimal', 'standard', 'full')]
    [string]$SetupProfile = 'standard',
    [switch]$Yes,
    [switch]$Plan,
    [switch]$Dev,
    [switch]$Update
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$venvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'

function Say([string]$Text) { Write-Host $Text }
function Step([string]$Text) { Write-Host ''; Write-Host "== $Text" -ForegroundColor Cyan }

function Stop-Setup([string]$Text) {
    Write-Host "error: $Text" -ForegroundColor Red
    exit 1
}

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    # To the screen, never into a caller's return value (a function returns all its output).
    & $Command | Out-Host
    if ($LASTEXITCODE -ne 0) { Stop-Setup "$What failed (exit $LASTEXITCODE)" }
}

function Confirm-Step([string]$Question) {
    if ($Yes) { return $true }
    $answer = Read-Host "$Question [y/N]"
    return $answer -match '^(y|yes)$'
}

# ---------------------------------------------------------------- Python 3.12
function Find-Python312 {
    # The Python launcher (py.exe) is how Windows finds an installed Python; nothing else is used.
    $launchers = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher\py.exe'),
        (Join-Path $env:SystemRoot 'py.exe')
    )
    $found = Get-Command py -ErrorAction SilentlyContinue
    if ($found) { $launchers = @($found.Source) + $launchers }
    # A launcher with no 3.12 writes to stderr; under 'Stop' Windows PowerShell would throw on it.
    $ErrorActionPreference = 'Continue'
    foreach ($launcher in $launchers) {
        if (-not (Test-Path -LiteralPath $launcher)) { continue }
        $exe = & $launcher -3.12 -c 'import sys; print(sys.executable)' 2>$null
        if ($LASTEXITCODE -eq 0 -and $exe) { return ([string]$exe).Trim() }
    }
    $direct = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if (Test-Path -LiteralPath $direct) { return $direct }
    return Find-PythonOnPath
}

function Find-PythonOnPath {
    # A Python 3.12 on PATH with no launcher entry (a CI runner's, or one installed without the
    # launcher). Windows' own python.exe in WindowsApps is never run: it installs from the Store.
    $ErrorActionPreference = 'Continue'
    foreach ($command in @(Get-Command python -All -CommandType Application -ErrorAction SilentlyContinue)) {
        if ($command.Source -match '\\WindowsApps\\') { continue }
        $exe = & $command.Source -c 'import sys; print(sys.executable if sys.version_info[:2] == (3, 12) else "")' 2>$null
        if ($LASTEXITCODE -eq 0 -and $exe -and ([string]$exe).Trim()) { return ([string]$exe).Trim() }
    }
    return $null
}

function Get-Python312 {
    $python = Find-Python312
    if ($python) { return $python }
    Say 'Python 3.12 is not installed (vesper needs exactly 3.12).'
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        Stop-Setup ('install Python 3.12 from https://www.python.org/downloads/ ' +
            '(for you only is enough), then run .\setup.ps1 again')
    }
    if (-not (Confirm-Step 'Install Python 3.12 for you only, with winget?')) {
        Stop-Setup 'Python 3.12 is needed; install it, then run .\setup.ps1 again'
    }
    Invoke-Checked 'winget' {
        & $winget.Source install --id Python.Python.3.12 --exact --scope user --source winget `
            --accept-package-agreements --accept-source-agreements
    }
    $python = Find-Python312
    if (-not $python) {
        Stop-Setup 'Python 3.12 was installed; open a new PowerShell window and run .\setup.ps1 again'
    }
    return $python
}

# ---------------------------------------------------------------- the packages
function Install-Packages {
    $groups = @('tools', 'desktop')
    if ($SetupProfile -eq 'full') { $groups += 'voice' }
    if ($Dev) { $groups += 'dev' }
    $spec = '.[' + ($groups -join ',') + ']'
    Step "Installing vesper's packages into .venv ($spec)"
    Invoke-Checked 'pip' { & $venvPython -m pip install --disable-pip-version-check --upgrade pip }
    Invoke-Checked 'pip' { & $venvPython -m pip install --disable-pip-version-check -e $spec }
}

# ---------------------------------------------------------------- -Update
if ($Update) {
    if (-not (Test-Path -LiteralPath $venvPython)) { Stop-Setup 'nothing to update: run .\setup.ps1 first' }
    if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot '.git'))) {
        # A ZIP download has no history to pull from.
        Stop-Setup ('updating needs a git clone, and this folder is not one: ' +
            'git clone https://github.com/eswaroy/vesper.git, then .\setup.ps1 there')
    }
    $git = Join-Path $PSScriptRoot 'tools\git\cmd\git.exe'
    if (-not (Test-Path -LiteralPath $git)) {
        $command = Get-Command git -ErrorAction SilentlyContinue
        if (-not $command) { Stop-Setup 'git is not here: run .\setup.ps1 first' }
        $git = $command.Source
    }
    $changed = & $git status --porcelain --untracked-files=no
    if ($changed) {
        Stop-Setup 'files in this folder were changed; commit or put them aside first (nothing was updated)'
    }
    Step 'Fetching the latest vesper (git pull --ff-only)'
    Invoke-Checked 'git pull' { & $git pull --ff-only }
    Install-Packages
    Step 'Checking every installed file against its pin'
    & $venvPython -m vesper.cli.main setup --verify
    $code = $LASTEXITCODE
    Say ''
    Say 'If vesper ui or vesper core is running, restart it to use the new version.'
    exit $code
}

# ---------------------------------------------------------------- setup
if ([Environment]::OSVersion.Version.Build -lt 22000) {
    Write-Warning 'vesper is made for Windows 11; on this version some actions may not work.'
}

if (Test-Path -LiteralPath $venvPython) {
    $version = & $venvPython -c 'import sys; print(sys.version_info[:2] == (3, 12))'
    if ($version -ne 'True') {
        Stop-Setup '.venv is not Python 3.12; move the .venv folder aside and run .\setup.ps1 again'
    }
} else {
    $python = Get-Python312
    Step 'Creating .venv (Python 3.12, inside this folder)'
    Invoke-Checked 'venv' { & $python -m venv .venv }
}

Install-Packages

Step "vesper setup (the $SetupProfile profile)"
$arguments = @('setup', '--profile', $SetupProfile)
if ($Yes) { $arguments += '--yes' }
if ($Plan) { $arguments += '--plan' }
& $venvPython -m vesper.cli.main @arguments
$code = $LASTEXITCODE
if ($code -ne 0) { exit $code }

Say ''
Say 'Next:'
Say '  .venv\Scripts\activate'
Say '  vesper demo'
exit 0
