# NeuGI MotherShip rollback for Windows (PowerShell).
# Usage: powershell -ExecutionPolicy Bypass -File rollback.ps1
#    or: double-click rollback.bat
#
# Finds a Python 3.10 or newer and hands over to installer.py.
# No administrator rights, no network. See INSTALL.md.
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path

function Find-Python {
    # Prefer the py launcher: it finds a real Python even when
    # the Microsoft Store stub shadows the python command.
    $candidates = @(
        @{ Exe = "py"; Args = @("-3") },
        @{ Exe = "python"; Args = @() },
        @{ Exe = "python3"; Args = @() }
    )
    if ($env:NEUGI_PYTHON) {
        $candidates = @(@{ Exe = $env:NEUGI_PYTHON; Args = @() }) + $candidates
    }
    foreach ($candidate in $candidates) {
        $command = Get-Command $candidate.Exe -ErrorAction SilentlyContinue
        if (-not $command) { continue }
        try {
            $probeArgs = $candidate.Args + @(
                "-c",
                "import sys; print(sys.executable); raise SystemExit(0 if sys.version_info >= (3, 10) else 1)")
            $output = & $command.Source @probeArgs 2>$null
            if ($LASTEXITCODE -eq 0 -and $output) {
                return ($output | Select-Object -First 1).Trim()
            }
        } catch {
            continue
        }
    }
    return $null
}

$Python = Find-Python
if (-not $Python) {
    Write-Host "error: Python 3.10 or newer was not found."
    Write-Host "  Install it from python.org and tick"
    Write-Host "  'Add python.exe to PATH' during setup."
    Write-Host "  The Microsoft Store python stub does not count."
    Write-Host "  Then run rollback.bat again."
    exit 2
}

$Installer = Join-Path $Here "installer.py"
if (-not (Test-Path $Installer)) {
    Write-Host "error: installer.py is missing next to rollback.ps1."
    Write-Host "  Run this from the unpacked package folder."
    Write-Host "  See INSTALL.md."
    exit 2
}

$ErrorActionPreference = "Continue"
& $Python $Installer rollback @args
exit $LASTEXITCODE
