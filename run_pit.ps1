# ---------------------------------------------------------------------------
#  Phase 2b - point-in-time firm classification
#
#      .\run_pit.ps1              # survey, then extract, then verify
#      .\run_pit.ps1 -SurveyOnly  # look, do not touch
#      .\run_pit.ps1 -BuildOnly   # steps 3-8 only, no WRDS connection
#
#  -BuildOnly EXISTS BECAUSE THE REMEDIATION SEQUENCE HAS TO BE RUNNABLE.
#  Three files print `.\run_returns.ps1 -BuildOnly`, then `.\run_pit.ps1`,
#  then `.\run_study.ps1` as the way to clear a stale-panel gate failure, and the
#  other two have an offline mode (-BuildOnly, -SkipSignal) while this one
#  opened with a WRDS survey and exited 1 without an entitlement. So the
#  sequence this repository prints to itself could not be completed from the
#  extracts already on disk, which is the state every reader of that message
#  is in. The extracts are content-addressed and immutable once filed
#  (DEF-006); re-pulling them is not what clears the gate, re-running the
#  modules that read them is. REV-012.
#
#  Runnable from ANY directory: it sets its own working directory from
#  $PSScriptRoot, the same as run_phase0.ps1. That is not a convenience - a
#  fresh PowerShell window opens in the user's home, and three separate runs in
#  this project were lost to a missing `cd` before this file existed.
#
#  WHAT THIS FETCHES, and what it cannot
#  --------------------------------------
#  Compustat `company`/`g_company` are HEADER tables: today's fic, loc, naics
#  and gsector with no valid-from/valid-to, applied here to a thirty-year panel.
#  This script pulls the DATED alternatives.
#
#      industry (SIC/NAICS)  g_funda.sich / naicsh   1987 global, 1950 NA
#      GICS                  g_co_hgic               1999-06-30 onward
#      exchange, SIC (US)    crsp.stocknames         1925 onward
#
#  COUNTRY CANNOT BE FIXED. `fic` and `loc` exist on every fundamentals row and
#  exactly 0 of 62,615 firms change either value across 39 years - they are
#  back-filled with today's answer. Those columns are deliberately not
#  extracted; a file that looks point-in-time and is not would be worse than
#  none. See DEF-051.
# ---------------------------------------------------------------------------

[CmdletBinding()]
param(
    [switch]$SurveyOnly,
    [switch]$BuildOnly,
    [string]$WrdsUser
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$script = "src\fetch\fetch_pit_classification.py"
if (-not (Test-Path $script)) {
    Write-Host "cannot find $script - is $PSScriptRoot the repository root?" -ForegroundColor Red
    exit 1
}

# Tie the transcript to the code. A run whose output predates a fix looks
# exactly like a fix that did not work; this makes the two distinguishable
# without anyone having to remember when they ran it.
$hash = (Get-FileHash -Algorithm SHA256 $script).Hash.ToLower().Substring(0, 12)
Write-Host "repo:   $PSScriptRoot"
Write-Host "script: $script  sha256:$hash`n" -ForegroundColor DarkGray

$common = @()
if ($WrdsUser) { $common += @("--user", $WrdsUser) }

if ($SurveyOnly -and $BuildOnly) {
    Write-Host "-SurveyOnly and -BuildOnly are opposites; pick one." -ForegroundColor Red
    exit 1
}

if ($BuildOnly) {
    # THE TWO STEPS 3-8 ACTUALLY READ. `pit_crsp_names.csv.gz` is consumed
    # by `build_return_panel.py`, in run_returns.ps1, and by nothing in this
    # runner - so requiring it here refused the offline path over a file
    # irrelevant to it. REV-012.
    $need = @("data\raw\wrds\pit_history.csv.gz",
              "data\raw\wrds\pit_gics.csv.gz")
    $missing = @($need | Where-Object { -not (Test-Path $_) })
    if ($missing.Count -gt 0) {
        Write-Host "-BuildOnly needs the extracts already on disk, and $($missing.Count) are not:" -ForegroundColor Red
        $missing | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
        Write-Host "Run .\run_pit.ps1 without -BuildOnly (needs a WRDS entitlement)." -ForegroundColor Red
        exit 1
    }
    Write-Host "[1/8] skipped (-BuildOnly): no WRDS connection" -ForegroundColor DarkGray
    Write-Host "[2/8] skipped (-BuildOnly): the two extracts steps 3-8 read are filed" -ForegroundColor DarkGray
} else {
    Write-Host "[1/8] survey - reporting candidates, extracting nothing" -ForegroundColor Cyan
    python $script --survey @common
    if ($LASTEXITCODE -ne 0) { Write-Host "survey failed" -ForegroundColor Red; exit 1 }

    if ($SurveyOnly) {
        Write-Host "`nsurvey only. Re-run without -SurveyOnly to extract." -ForegroundColor Yellow
        exit 0
    }

    Write-Host "`n[2/8] extract" -ForegroundColor Cyan
    python $script --target history --target gics --target crsp_names @common
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`nEXTRACT FAILED - read the FAIL line above. Nothing downstream" -ForegroundColor Red
        Write-Host "should be run until it is resolved." -ForegroundColor Red
        exit 1
    }
}

Write-Host "`n[3/8] build the SIC second route" -ForegroundColor Cyan
python src\linkage\build_sic_map.py
if ($LASTEXITCODE -ne 0) { Write-Host "SIC map failed" -ForegroundColor Red; exit 1 }

Write-Host "`n[4/8] build the firm-year panel and measure the look-ahead" -ForegroundColor Cyan
python src\linkage\build_pit_panel.py
if ($LASTEXITCODE -ne 0) { Write-Host "panel build failed" -ForegroundColor Red; exit 1 }

Write-Host "`n[5/8] build the firm-year cell panel" -ForegroundColor Cyan
python src\linkage\build_cell_panel.py
if ($LASTEXITCODE -ne 0) { Write-Host "cell panel failed" -ForegroundColor Red; exit 1 }

# THE THREE ORPHAN ARTEFACTS. results/cell_map_validation.json,
# results/segment_label_landscape.json and results/universe_audit_equity.json
# are committed, are cited in the log, and were produced by no runner and by
# no documented command - a reader following the README could not reproduce
# them, and because they predate the provenance block the gate could not say
# so either. Guarded on their inputs, because the segment and universe
# extracts are phase-0 WRDS pulls that a reader may not have. DEF-093.
#
# FOUR ORPHANS, NOT THREE. results/exhibit_segment_geography.json and the
# committed exhibit_segment_geography.html are written by src\segments\
# build_exhibit.py, which no driver called either - and README.md said in as
# many words that this runner regenerated them. It read the same
# data\raw\wrds\segments.csv.gz the two scripts beside it read, so it belongs
# under the same guard and always did; DEF-093 fixed the three it happened to
# be looking at. That is REV-012 section 10's shape - a rule applied at the
# sites in front of the author - found a fourth time, in the fix for it.
# REV-012.
Write-Host "`n[6/8] segment and universe artefacts" -ForegroundColor Cyan
if (Test-Path "data\raw\wrds\segments.csv.gz") {
    python src\segments\validate_cell_map.py
    if ($LASTEXITCODE -ne 0) { Write-Host "validate_cell_map failed" -ForegroundColor Red; exit 1 }
    python src\segments\label_landscape.py
    if ($LASTEXITCODE -ne 0) { Write-Host "label_landscape failed" -ForegroundColor Red; exit 1 }
    python src\segments\build_exhibit.py
    if ($LASTEXITCODE -ne 0) { Write-Host "build_exhibit failed" -ForegroundColor Red; exit 1 }
} else {
    Write-Host "    skipped: data\raw\wrds\segments.csv.gz is not on disk" -ForegroundColor DarkGray
}

Write-Host "`n[7/8] equity universe audit" -ForegroundColor Cyan
if (Test-Path "data\raw\wrds\universe.csv.gz") {
    python src\linkage\audit_universe.py --equity-only
    if ($LASTEXITCODE -ne 0) { Write-Host "audit_universe failed" -ForegroundColor Red; exit 1 }
} else {
    Write-Host "    skipped: data\raw\wrds\universe.csv.gz is not on disk" -ForegroundColor DarkGray
}

# THE GATE IS RUN, AND IT IS NOT THIS RUNNER'S PASS MARK. This step rebuilds a
# derived panel that committed results downstream record the digest of, and it
# does not rebuild those results - the runner that does is named below. So a
# red here is the pipeline being half-run, which is the expected state at this
# point, and exiting 1 on it told a reader that the step they had just
# completed successfully had failed. It is reported, in full, and the sequence
# is stated; the hard gate belongs at the END of the sequence, in
# run_study.ps1. DEF-093.
Write-Host "`n[8/8] repository check (informational at this point)" -ForegroundColor Cyan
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
