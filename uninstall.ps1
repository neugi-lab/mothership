# NeuGI MotherShip uninstall for Windows (PowerShell).
# Usage: powershell -ExecutionPolicy Bypass -File uninstall.ps1
#    or: double-click uninstall.bat
#
# Finds a Python 3.10 or newer and hands over to installer.py,
# which does the real work. No administrator rights, no
# network, no dependencies beyond the Python standard library.
# See INSTALL.md.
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
    Write-Host "  Then run uninstall.bat again."
    exit 2
}

$Installer = Join-Path $Here "installer.py"
if (-not (Test-Path $Installer)) {
    Write-Host "error: installer.py is missing next to uninstall.ps1."
    Write-Host "  Run this from the unpacked package folder."
    Write-Host "  See INSTALL.md."
    exit 2
}

# Continue, not Stop: the installer reports its own errors
# and exit code; PowerShell must not turn its stderr into
# a terminating error before the code is read.
$ErrorActionPreference = "Continue"
& $Python $Installer uninstall @args
exit $LASTEXITCODE
