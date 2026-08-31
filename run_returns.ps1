# ---------------------------------------------------------------------------
#  Phase 3 - the return panel
#
#      .\run_returns.ps1              # survey, extract what is missing, build
#      .\run_returns.ps1 -SurveyOnly  # look, do not touch
#      .\run_returns.ps1 -BuildOnly   # skip WRDS entirely, rebuild from disk
#
#  Runnable from ANY directory - $PSScriptRoot sets the working directory. Six
#  separate runs in this project were lost to a missing `cd` before the runners
#  did this.
#
#  WHAT COMES FROM WHERE, and why it is not one source
#  ----------------------------------------------------
#      non-US returns   comp.g_secd     prccd / ajexdi x trfd, chained
#      US returns       crsp.msf        `ret`, already a total return
#      US delistings    crsp.msedelist  the return the panel would not have
#      the numeraire    comp.exrt_dly   local prices are in 40 currencies
#      the key          crsp.ccmxpf_lnkhist   permno -> gvkey
#
#  Compustat North America is NOT used for returns: `trfd` is null on 52.3% of
#  common-equity security-months and the gap is worst on the small and OTC
#  venues where this study expects its effect to live (DEF-060).
# ---------------------------------------------------------------------------

[CmdletBinding()]
param(
    [switch]$SurveyOnly,
    [switch]$BuildOnly,
    [string]$WrdsUser
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Stamp($path) {
    $h = (Get-FileHash -Algorithm SHA256 $path).Hash.ToLower().Substring(0, 12)
    Write-Host "script: $path  sha256:$h" -ForegroundColor DarkGray
}

$fetch = "src\fetch\fetch_returns.py"
$build = "src\linkage\build_return_panel.py"
foreach ($s in @($fetch, $build)) {
    if (-not (Test-Path $s)) {
        Write-Host "cannot find $s - is $PSScriptRoot the repository root?" -ForegroundColor Red
        exit 1
    }
}
Write-Host "repo:   $PSScriptRoot"
Stamp $fetch
Stamp $build
Write-Host ""

$common = @()
if ($WrdsUser) { $common += @("--user", $WrdsUser) }

if (-not $BuildOnly) {
    Write-Host "[1/3] survey - null rates, currency changes, month-end collapse" -ForegroundColor Cyan
    python $fetch --survey @common
    if ($LASTEXITCODE -ne 0) { Write-Host "survey failed" -ForegroundColor Red; exit 1 }

    if ($SurveyOnly) {
        Write-Host "`nsurvey only. Re-run without -SurveyOnly to extract." -ForegroundColor Yellow
        exit 0
    }

    Write-Host "`n[2/3] extract - years already on disk are skipped" -ForegroundColor Cyan
    python $fetch @common
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`nEXTRACT FAILED - read the FAIL line above." -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "[1/3] skipped (-BuildOnly): no WRDS session" -ForegroundColor DarkGray
    Write-Host "[2/3] skipped (-BuildOnly)" -ForegroundColor DarkGray
}

Write-Host "`n[3/3] build the firm-month panel" -ForegroundColor Cyan
python $build
if ($LASTEXITCODE -ne 0) { Write-Host "panel build failed" -ForegroundColor Red; exit 1 }


# THE GATE IS RUN, AND IT IS NOT THIS RUNNER'S PASS MARK. This step rebuilds a
# derived panel that committed results downstream record the digest of, and it
# does not rebuild those results - the runner that does is named below. So a
# red here is the pipeline being half-run, which is the expected state at this
# point, and exiting 1 on it told a reader that the step they had just
# completed successfully had failed. It is reported, in full, and the sequence
# is stated; the hard gate belongs at the END of the sequence, in
# run_study.ps1. DEF-093.
Write-Host "`nrepository check (informational at this point)" -ForegroundColor Cyan
python src\check_repo.py
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "The gate is RED, and at this point in the sequence that is expected:" -ForegroundColor Yellow
    Write-Host "  this runner rebuilt a panel that results downstream were computed from." -ForegroundColor Yellow
    Write-Host "  Finish the sequence and the gate is the pass mark for all of it:" -ForegroundColor Yellow
    Write-Host "      .\run_returns.ps1 -BuildOnly" -ForegroundColor Yellow
    Write-Host "      .\run_pit.ps1 -BuildOnly" -ForegroundColor Yellow
    Write-Host "      .\run_study.ps1        <- this one exits non-zero if anything is still red" -ForegroundColor Yellow
    Write-Host ""
}

Write-Host "`ndone." -ForegroundColor Green
# AND SAY SO IN THE EXIT CODE. The gate above is deliberately informational
# here - the sequence is not finished - but this script ended with `python
# src\check_repo.py` as its last native command, so `$LASTEXITCODE`, and the
# process exit code under `pwsh -File`, carried the gate's red straight out to
# whatever ran this. The printed text said "at this point that is expected"
# and the status said failure: the same "visible to a human is not the same as
# reported" split DEF-093 fixed in run_phase0.ps1, in the opposite direction.
# REV-012.
exit 0
