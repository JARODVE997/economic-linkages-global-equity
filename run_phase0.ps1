# ---------------------------------------------------------------------------
#  Phase 0 - data collection
#
#      cd <repo root>
#      .\run_phase0.ps1
#
#  The script sets its own working directory from $PSScriptRoot, so it runs
#  correctly from anywhere.
#
#  Safe to re-run: every download verifies its recorded SHA-256 and skips what
#  is already on disk. Steps 1 and 2 need no account at all.
#
#  CREDENTIALS - read this once
#  ----------------------------
#  No password appears in this script, and none ever should: this folder becomes
#  a public repository. WRDS handles it properly already.
#
#    username  resolved in this order, all of them outside version control:
#                1. -WrdsUser on the command line
#                2. the WRDS_USER environment variable
#                3. wrds_user.txt in this folder   (git-ignored)
#                4. a prompt, with the option to save to wrds_user.txt
#
#    password  never touched by this script. On the first connection the wrds
#              package prompts for it once and offers to write
#              %USERPROFILE%\_pgpass  (Windows) / ~/.pgpass, which PostgreSQL
#              reads directly. Answer yes and every later run is silent.
#              .gitignore already excludes .pgpass and pgpass.conf.
#
#              To reset it later, delete that file and reconnect.
# ---------------------------------------------------------------------------

param(
    [string]$WrdsUser = "",
    [switch]$SkipPublic,
    [switch]$SkipWrds,
    [switch]$AllIcioEditions
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$script:hadFailure = $false

function Resolve-WrdsUser {
    param([string]$Supplied)

    if (-not [string]::IsNullOrWhiteSpace($Supplied)) {
        return $Supplied.Trim()
    }
    if (-not [string]::IsNullOrWhiteSpace($env:WRDS_USER)) {
        Write-Host "    username from `$env:WRDS_USER" -ForegroundColor DarkGray
        return $env:WRDS_USER.Trim()
    }
    $userFile = Join-Path $PSScriptRoot "wrds_user.txt"
    if (Test-Path $userFile) {
        $u = (Get-Content $userFile -Raw).Trim()
        if (-not [string]::IsNullOrWhiteSpace($u)) {
            Write-Host "    username from wrds_user.txt" -ForegroundColor DarkGray
            return $u
        }
    }
    Write-Host ""
    Write-Host "    WRDS username needed (this is NOT your password)." -ForegroundColor Yellow
    $u = (Read-Host "    WRDS username").Trim()
    if ([string]::IsNullOrWhiteSpace($u)) { return "" }

    $save = Read-Host "    save it to wrds_user.txt so you are not asked again? [Y/n]"
    if ($save -eq "" -or $save -match '^[Yy]') {
        Set-Content -Path $userFile -Value $u -NoNewline -Encoding ascii
        Write-Host "    wrote wrds_user.txt (git-ignored)" -ForegroundColor DarkGray
    }
    return $u
}

Write-Host ""
Write-Host "=== Phase 0 - economic-linkages-global-equity ===" -ForegroundColor Cyan
Write-Host "repo:    $PSScriptRoot"
Write-Host "python:  $(python -c 'import sys; print(sys.executable)')"
Write-Host "version: $(python -c 'import sys; print(sys.version.split()[0])')"
Write-Host ""

# --- 0. dependencies -------------------------------------------------------
Write-Host "[0] installing dependencies" -ForegroundColor Yellow
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
# RECORDED, NOT THROWN. A `throw` under $ErrorActionPreference = "Stop" ends
# the script, and step [4] below - the credential guard, whose own comment
# calls its finding "the one finding in this script that must never be missed"
# - is BELOW it. So the two fatal steps in this file were the two that stopped
# the guard from ever running: an operator whose pip install or WRDS probe
# failed got no credential check at all, on the run most likely to have left a
# half-configured tree behind. Both are recorded now, the script continues to
# [4], and `$script:hadFailure` still makes the exit code non-zero. REV-012.
# "ok" WAS PRINTED WHETHER OR NOT IT WAS. The branch below sets
# `$hadFailure` and prints a red FAILED line, and this line then printed
# "    ok" underneath it unconditionally, so the operator saw the two
# together and had to decide which to believe. REV-012.
if ($LASTEXITCODE -ne 0) {
    Write-Host "    pip install FAILED - later steps will probably fail too, and are attempted anyway so that [4] runs" -ForegroundColor Red
    $script:hadFailure = $true
} else {
    Write-Host "    ok"
}
Write-Host ""

# --- 1. Hoberg-Phillips TNIC  (free, no account) ---------------------------
if (-not $SkipPublic) {
    Write-Host "[1] Hoberg-Phillips TNIC" -ForegroundColor Yellow
    python src\fetch\fetch_tnic.py
    if ($LASTEXITCODE -ne 0) {
        Write-Host "    fetch_tnic.py reported failures - continuing" -ForegroundColor Red
        $script:hadFailure = $true
    }
    Write-Host ""

    # --- 2. OECD ICIO  (free, no account) ----------------------------------
    Write-Host "[2] OECD ICIO" -ForegroundColor Yellow
    if ($AllIcioEditions) {
        python src\fetch\fetch_icio.py --all-editions
    } else {
        python src\fetch\fetch_icio.py --edition 2025
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "    fetch_icio.py reported failures - continuing" -ForegroundColor Red
        $script:hadFailure = $true
    }
    Write-Host ""
}

# --- 3. WRDS probe ---------------------------------------------------------
if (-not $SkipWrds) {
    Write-Host "[3] WRDS probe" -ForegroundColor Yellow
    $user = Resolve-WrdsUser -Supplied $WrdsUser

    if ([string]::IsNullOrWhiteSpace($user)) {
        Write-Host "    skipped - no username given" -ForegroundColor DarkYellow
    } else {
        # $env:APPDATA IS NULL OFF WINDOWS, and `Join-Path` with a
        # null first argument is a TERMINATING error under
        # $ErrorActionPreference = "Stop" - so this line aborted the whole
        # script on macOS and Linux, before step [4], which is the
        # credential guard the comment above step [2] says must always run.
        # The file was made non-fatal in two places for exactly that reason
        # and then aborted here anyway. README.md does say Windows, so this
        # is a degradation and not a supported path; it degrades to a note
        # now instead of a stack trace. REV-012.
        $pgpass = if ($env:APPDATA) {
            Join-Path $env:APPDATA "postgresql\pgpass.conf"
        } else { $null }
        if (-not $pgpass) {
            Write-Host ""
            Write-Host "    No %APPDATA% on this host, so pgpass.conf cannot be located." -ForegroundColor DarkGray
            Write-Host "    These runners are written for Windows PowerShell; the probe will" -ForegroundColor DarkGray
            Write-Host "    prompt for a password. Step [4] still runs." -ForegroundColor DarkGray
            Write-Host ""
        } elseif (-not (Test-Path $pgpass)) {
            Write-Host ""
            Write-Host "    No pgpass.conf found, so this connection will prompt for your" -ForegroundColor DarkGray
            Write-Host "    WRDS password. Run .\setup_pgpass.ps1 once to avoid that - it" -ForegroundColor DarkGray
            Write-Host "    stores the password where PostgreSQL reads it, outside this" -ForegroundColor DarkGray
            Write-Host "    repository, so no script ever contains it." -ForegroundColor DarkGray
            Write-Host ""
        }
        python src\fetch\probe_wrds.py --user $user
        if ($LASTEXITCODE -ne 0) {
            Write-Host "    probe_wrds.py FAILED or reported BLOCKED - see results\PROBE.md; continuing to [4]" -ForegroundColor Red
            $script:hadFailure = $true
        }
    }
}

# --- 4. guard: nothing secret may reach the repository ---------------------
Write-Host ""
Write-Host "[4] credential guard" -ForegroundColor Yellow
# THE SAME NAMES AND THE SAME TEST AS CHECK [1], because a stand-in guard that
# is weaker than the check it stands in for reports a green the check would
# not. Two ways this was weaker: the list was four names where
# `check_repo.CREDENTIAL_NAMES` has eight - `pgpass.conf.bak`, which
# setup_pgpass.ps1 itself creates, was among the missing four - and the
# .gitignore test was an UNANCHORED substring search over the whole file,
# comments included. `.gitignore` mentions `.env` and `pgpass.conf.bak` in a
# comment near the credential rules, so deleting the real rules and keeping it
# left this guard green. Anchored to a whole line now, optional leading `/`
# and trailing `/` allowed as git does. REV-012.
$credNames = @("wrds_user.txt", ".pgpass", "pgpass.conf", "pgpass.conf.bak",
               ".env", ".env.local", "secrets.json", "credentials.json")
# NO .gitignore AT ALL IS THE WORST CASE, NOT AN ERROR CASE. `Select-String
# -Path` on a missing file is a terminating error under $ErrorActionPreference
# = "Stop", so a tree with credential files and no `.gitignore` - every one of
# them exposed - aborted this guard instead of reporting eight leaks. And the
# match is case-SENSITIVE now: git is, on the platforms that matter here, and
# check [1] is, so a guard that was looser than both reported clean where they
# would not. REV-012.
$giPath = Join-Path $PSScriptRoot ".gitignore"
$gi = if (Test-Path $giPath) { Get-Content $giPath } else { @() }
$leaks = @()
foreach ($n in $credNames) {
    if (Test-Path (Join-Path $PSScriptRoot $n)) {
        $rx = "^\s*/?" + [regex]::Escape($n) + "/?\s*$"
        $ignored = @($gi | Where-Object { $_ -cmatch $rx }).Count -gt 0
        if (-not $ignored) { $leaks += $n }
    }
}
if ($leaks.Count -gt 0) {
    Write-Host "    WARNING - present but NOT git-ignored: $($leaks -join ', ')" -ForegroundColor Red
    Write-Host "    add them to .gitignore before the first commit" -ForegroundColor Red
} else {
    Write-Host "    ok - no credential file is exposed to git"
}

# FOLDED IN BEFORE THE SUMMARY, NOT AFTER IT. DEF-093 added this line to make
# "present but NOT git-ignored" reach the exit code, and put it below the
# banner - so a run whose ONLY finding was a leaked credential file printed
# "=== done ===" in cyan and then exited 1. The console said clean and the
# status said failed, which is the same split DEF-093's own comment says it
# was closing, in the fix for it. REV-012.
if ($leaks.Count -gt 0) { $script:hadFailure = $true }

Write-Host ""
if ($script:hadFailure) {
    Write-Host ""
    Write-Host "=== finished WITH FAILURES - read the output above ===" -ForegroundColor Red
} else {
    Write-Host ""
    Write-Host "=== done ===" -ForegroundColor Cyan
}
Write-Host "read:  results\PROBE.md"
Write-Host "raw:   data\raw\   (git-ignored, never committed)"
Write-Host ""

# EXIT NON-ZERO WHEN IT FAILED. `$script:hadFailure` controlled the colour of
# a message and nothing else: a failed TNIC or ICIO fetch printed "finished
# WITH FAILURES" in red and exited 0, so to anything that inspects an exit
# status - a wrapper script, CI, a `&&` chain, a person's shell prompt - it
# was indistinguishable from a clean run. Visible to a human reading the
# console is not the same as reported. The credential-guard warning is folded
# in for the same reason: "present but NOT git-ignored" is the one finding in
# this script that must never be missed. DEF-093.
if ($script:hadFailure) { exit 1 }
exit 0
