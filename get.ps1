# NeuGI MotherShip one-line install for Windows (PowerShell).
#
#   irm https://raw.githubusercontent.com/neugi-lab/mothership/main/get.ps1 | iex
#
# What this does, in order, with no administrator rights:
#   1. downloads the pinned release zip and its .sha256
#      sidecar over HTTPS from the project release page;
#   2. verifies the zip SHA-256 against the sidecar, and
#      against $env:NEUGI_EXPECTED_SHA256 too when you set
#      it (the sidecar proves the download is intact;
#      pinning the hash from a second channel proves it is
#      the release you meant);
#   3. unpacks into a temporary folder and runs the package
#      installer, which stages a per-user copy under
#      %LOCALAPPDATA%, verifies every file against
#      SHA256SUMS, writes the neugi-mothership launcher,
#      adds it to your user PATH, and runs doctor;
#   4. runs the offline keyless demo as a smoke test
#      (skip with $env:NEUGI_SKIP_SMOKE = "1");
#   5. opens the desktop shell in its own console window
#      so you land in the app (skip with
#      $env:NEUGI_NO_OPEN = "1"; also skipped in CI and
#      when output is redirected, so automation never
#      hangs). The installer also put a shortcut in your
#      Start Menu (unsigned; opt out with
#      $env:NEUGI_NO_SHORTCUT = "1").
#
# Re-running is safe: the installer is idempotent and keeps
# a rollback checkpoint. Your data folder is never touched.
# Uninstall later with uninstall.bat from the installed
# copy under %LOCALAPPDATA%\NeuGI\MotherShip\app\0.11.2-beta
# (data kept unless --purge-data).
#
# Overrides: NEUGI_VERSION (default v0.11.2-beta), NEUGI_REPO
# (default neugi-lab/mothership), NEUGI_BASE_URL (release
# download base, for mirrors), NEUGI_EXPECTED_SHA256,
# NEUGI_SKIP_SMOKE=1, NEUGI_NO_OPEN=1, NEUGI_NO_SHORTCUT=1.
#
# The package is unsigned, so Windows SmartScreen may warn
# on first run of downloaded files. That warning is about
# the missing code-signing certificate, not a detection;
# the SHA-256 check above is the integrity proof here.
$ErrorActionPreference = "Stop"
# Older Windows PowerShell defaults can miss TLS 1.2, which
# GitHub requires.
[Net.ServicePointManager]::SecurityProtocol =
    [Net.ServicePointManager]::SecurityProtocol -bor
    [Net.SecurityProtocolType]::Tls12

$Version = if ($env:NEUGI_VERSION) { $env:NEUGI_VERSION } else { "v0.11.2-beta" }
$Repo = if ($env:NEUGI_REPO) { $env:NEUGI_REPO } else { "neugi-lab/mothership" }
$Base = if ($env:NEUGI_BASE_URL) { $env:NEUGI_BASE_URL }
        else { "https://github.com/$Repo/releases/download/$Version" }
$Archive = "mothership-$Version-windows.zip"

function Fail($Message) {
    # throw, never exit: this script is documented as
    # irm ... | iex, so it runs in the caller's runspace
    # and exit would terminate the user's whole
    # PowerShell host, not just the installer. A throw
    # still fails loudly, runs the finally cleanup below,
    # and leaves the host alive at its prompt.
    throw "error: $Message"
}

# UTF-8 stdio/file IO for every Python child below,
# regardless of console code page (cp1252 crash class).
# Saved here, restored in the finally: irm | iex runs in
# the caller's host and must not leak env into it.
$SavedPythonUtf8 = $env:PYTHONUTF8
$env:PYTHONUTF8 = "1"
$Tmp = Join-Path ([IO.Path]::GetTempPath()) `
    ("neugi-mothership-get-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Tmp | Out-Null
try {
    Write-Host "NeuGI MotherShip $Version`: downloading $Archive"
    try {
        Invoke-WebRequest -Uri "$Base/$Archive" `
            -OutFile (Join-Path $Tmp $Archive) -UseBasicParsing
        Invoke-WebRequest -Uri "$Base/$Archive.sha256" `
            -OutFile (Join-Path $Tmp "$Archive.sha256") -UseBasicParsing
    } catch {
        Fail "download failed from $Base (check the version and your network): $($_.Exception.Message)"
    }
    $Actual = (Get-FileHash -Algorithm SHA256 `
        -Path (Join-Path $Tmp $Archive)).Hash.ToLowerInvariant()
    $Expected = ((Get-Content (Join-Path $Tmp "$Archive.sha256") `
        -TotalCount 1) -split "\s+")[0].ToLowerInvariant()
    if (-not $Expected) {
        Fail "checksum sidecar was empty. Refusing to install."
    }
    if ($Actual -ne $Expected) {
        Fail "SHA-256 mismatch: archive $Actual, sidecar $Expected. Nothing was installed."
    }
    if ($env:NEUGI_EXPECTED_SHA256 -and
        $Actual -ne $env:NEUGI_EXPECTED_SHA256.ToLowerInvariant()) {
        Fail "SHA-256 $Actual does not match your pinned NEUGI_EXPECTED_SHA256. Nothing was installed."
    }
    Write-Host "SHA-256 verified: $Actual"

    $Pkg = Join-Path $Tmp "pkg"
    Expand-Archive -Path (Join-Path $Tmp $Archive) `
        -DestinationPath $Pkg -Force
    if (-not (Test-Path (Join-Path $Pkg "install.ps1"))) {
        $Nested = Get-ChildItem -Path $Pkg -Directory |
            Where-Object {
                Test-Path (Join-Path $_.FullName "install.ps1")
            } | Select-Object -First 1
        if ($Nested) { $Pkg = $Nested.FullName }
    }
    if (-not (Test-Path (Join-Path $Pkg "install.ps1"))) {
        Fail "install.ps1 was not found inside $Archive. Nothing was installed."
    }

    $InstallerArgs = @()
    if ($env:NEUGI_NO_SHORTCUT -eq "1") {
        $InstallerArgs += "--no-shortcut"
    }
    & powershell -NoProfile -ExecutionPolicy Bypass `
        -File (Join-Path $Pkg "install.ps1") @InstallerArgs
    if ($LASTEXITCODE -ne 0) {
        Fail "installer failed with exit code $LASTEXITCODE. Nothing more was run."
    }

    $Launcher = Join-Path $env:LOCALAPPDATA `
        "NeuGI\MotherShip\bin\neugi-mothership.cmd"
    if ($env:NEUGI_SKIP_SMOKE -ne "1" -and (Test-Path $Launcher)) {
        Write-Host "Smoke test (offline, no key): neugi-mothership demo"
        & $Launcher demo | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Fail "installed, but the offline demo smoke test failed. Run: $Launcher doctor"
        }
        Write-Host "Smoke test passed."
    }
    Write-Host "Done. Open a new terminal, then:"
    Write-Host "  neugi-mothership desktop  # desktop shell window"
    Write-Host "  neugi-mothership doctor   # health check"
    Write-Host "  neugi-mothership app      # local app in your browser"
    Write-Host "  neugi-mothership demo     # offline demo, no key"
    # Auto-open the desktop shell in its own console: a human
    # running the one-liner lands in the app; automation never
    # hangs. Guards: NEUGI_NO_OPEN=1, CI=true/1, redirected
    # output. Start-Process detaches, so this host (irm | iex)
    # stays alive and returns to its prompt.
    $AutoOpen = $true
    if ($env:NEUGI_NO_OPEN -eq "1") { $AutoOpen = $false }
    if ($env:CI -eq "true" -or $env:CI -eq "1") {
        $AutoOpen = $false
    }
    if ([Console]::IsOutputRedirected) { $AutoOpen = $false }
    if ($AutoOpen -and (Test-Path $Launcher)) {
        Write-Host "Opening the desktop shell (NEUGI_NO_OPEN=1 skips this)..."
        try {
            Start-Process -FilePath $Launcher `
                -ArgumentList "desktop"
        } catch {
            Write-Host "note: desktop shell did not auto-open; run: $Launcher desktop"
        }
    }
} finally {
    if ($null -eq $SavedPythonUtf8) {
        Remove-Item Env:PYTHONUTF8 -ErrorAction SilentlyContinue
    } else { $env:PYTHONUTF8 = $SavedPythonUtf8 }
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}
