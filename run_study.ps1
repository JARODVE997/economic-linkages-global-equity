# ---------------------------------------------------------------------------
#  Phase 4 - the question, run
#
#      .\run_study.ps1                 # portfolios -> signal -> estimate -> variants
#      .\run_study.ps1 -SkipSignal     # re-estimate from the panels already on disk
#
#  No WRDS session. Everything this needs is already on disk:
#      data/derived/returns_monthly.csv.gz     .\run_returns.ps1 -BuildOnly
#      data/derived/firm_cell_year.csv.gz      .\run_pit.ps1
#      data/derived/l1_edges_2025_<year>...    build_edges.py --years 1995-2022
#
#  WHAT IT ESTIMATES
#  -----------------
#  A Fama-MacBeth cross-sectional regression at the CELL level:
#
#      r_c(t) ~ r_c(t-1) + r_country(t-1) + r_industry(t-1)
#                        + L1_foi_upstream(t-1) + L1_foi_downstream(t-1)
#
#  `L1_foi` is the linkage-weighted return of cells in a DIFFERENT country AND
#  a different industry - the only part of the production network orthogonal to
#  both L0 controls by construction, and the smallest: 20.9% of upstream weight
#  in 1995, 27.9% in 2022 (OBS-010).
#
#  The two `foi` coefficients are the paper. Everything else is a control that
#  has to be there for them to mean anything.
# ---------------------------------------------------------------------------

[CmdletBinding()]
param(
    [switch]$SkipSignal,
    [int]$IcioLag = 1
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Step($n, $total, $text, $script, $rest) {
    $h = (Get-FileHash -Algorithm SHA256 $script).Hash.ToLower().Substring(0, 12)
    Write-Host "`n[$n/$total] $text" -ForegroundColor Cyan
    Write-Host "        $script  sha256:$h" -ForegroundColor DarkGray
    python $script @rest
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`nFAILED at step $n. Nothing downstream should be run." -ForegroundColor Red
        exit 1
    }
}

$need = @(
    "data\derived\returns_monthly.csv.gz",
    "data\derived\firm_cell_year.csv.gz"
)
foreach ($f in $need) {
    if (-not (Test-Path $f)) {
        Write-Host "missing $f" -ForegroundColor Red
        Write-Host "run .\run_returns.ps1 -BuildOnly and .\run_pit.ps1 -BuildOnly first" -ForegroundColor Red
        exit 1
    }
}
# 28, not 20. The README says this runner "refuses to start until they are on
# disk", meaning all 28 reference years; the gate was 20, so an eight-year-short
# build passed and the sentence describing the fix overstated it. DEF-089.
#
# AND NOT ZERO BYTES, AND NOT THE WRONG ARTEFACT. Two further defects in this
# gate, both found by running it against a rig of 28 `touch`ed files:
#
#   1. It counted `l1_edges_*.csv.gz`, which NOTHING downstream reads - the
#      only reference to them outside build_edges.py is a docstring saying an
#      earlier version summed them. Step 2 actually needs the ICIO edition
#      archives under data/raw/icio/. The gate was protecting a write-only
#      artefact.
#   2. `-gt 0` on the file COUNT passed on empty files, and the repair command
#      it prints - `build_edges.py --skip-existing` - tests only
#      `os.path.exists`, so an interrupted edge build satisfied this gate
#      permanently and the one command offered could never clear it.
#
# Both are checked now: the archives are what step 2 reads, and the edge files
# are checked for a non-zero length if they are present at all. DEF-093.
#
# THE ARCHIVES, NOT THE CACHE. DEF-093 wrote "the cache years are what step 2
# reads" and this gate accepted 28 cached reference years with NO zips at all.
# `build_network_signal.py` calls `load_intermediate`, which opens the edition
# archive on every call and has no cache path in it - so that state passed the
# gate and aborted inside step 2. The `.npy` cache is written only by
# `total_requirements.py --prepare` and read only by `edition_revision.py` at
# step 20; it is reported below because step 20 needs it, not because step 2
# does. REV-012.
$edges = @(Get-ChildItem "data\derived\l1_edges_2025_*.csv.gz" -ErrorAction SilentlyContinue)
$emptyEdges = @($edges | Where-Object { $_.Length -eq 0 })
$cacheYears = @(Get-ChildItem "data\derived\cache\icio_2025_*_labels.json" -ErrorAction SilentlyContinue).Count
$zips = @(Get-ChildItem "data\raw\icio\2025\*.zip" -ErrorAction SilentlyContinue).Count
if ($zips -eq 0) {
    Write-Host "step 2 reads the ICIO edition archives and there are none under data\raw\icio\2025." -ForegroundColor Red
    Write-Host "  parsed cache years: $cacheYears - step 2 does not read those; step 20 does." -ForegroundColor Red
    Write-Host "  .\py.ps1 src\fetch\fetch_icio.py" -ForegroundColor Red
    exit 1
}
if ($emptyEdges.Count -gt 0) {
    Write-Host "$($emptyEdges.Count) of the $($edges.Count) edge files are ZERO BYTES - an interrupted build." -ForegroundColor Red
    Write-Host "  --skip-existing will NOT rebuild them; delete them first:" -ForegroundColor Red
    Write-Host "  Remove-Item data\derived\l1_edges_2025_*.csv.gz" -ForegroundColor Red
    Write-Host "  .\py.ps1 src\linkage\build_edges.py --years 1995-2022" -ForegroundColor Red
    exit 1
}
# COUNTED AND REPORTED, NOT REQUIRED. This was a hard exit on fewer than 28
# edge files, five lines below a comment stating that NOTHING downstream
# READS them - `grep -rn l1_edges src/` finds `build_edges.py`, which writes
# them, and one docstring in `build_network_signal.py` that mentions them. So
# a reader holding both derived panels and the ICIO archives - everything the
# twenty-one steps actually consume - could not start the study layer at all. The gate that DEF-093 rewrote to stop
# protecting a write-only artefact still refused to run without it. Reported
# now, because an incomplete edge build is worth knowing about, and not
# fatal, because nothing here depends on it. REV-012.
if ($edges.Count -lt 28) {
    Write-Host "note: $($edges.Count) of 28 ICIO edge years on disk. Nothing in this" -ForegroundColor Yellow
    Write-Host "runner reads them - they are an exhibit artefact - so this is not fatal." -ForegroundColor Yellow
    Write-Host "  .\py.ps1 src\linkage\build_edges.py --years 1995-2022 --skip-existing" -ForegroundColor Yellow
}
Write-Host "repo:  $PSScriptRoot"
Write-Host "edges: $($edges.Count) reference years on disk, $zips ICIO archive(s), $cacheYears cached ICIO years"

# -SkipSignal SKIPS STEP 1 TOO, and used not to. Rebuilding the portfolio
# panel while leaving the signal built from the OLD panel is the one state
# this runner must never produce: results/network_signal.json then records an
# input digest for a file that no longer exists on disk. The switch is
# documented as "re-estimate without rebuilding the signal", and the signal is
# a function of the panel. DEF-093.
if ($SkipSignal) {
    Write-Host "`n[1/34] skipped (-SkipSignal): the signal is a function of this panel" -ForegroundColor DarkGray
    Write-Host "[2/34] skipped (-SkipSignal)" -ForegroundColor DarkGray
} else {
    Step 1 34 "portfolios: cell, country and industry months" `
         "src\study\build_cell_returns.py" @()
    Step 2 34 "the L1 signal, decomposed three ways" `
         "src\study\build_network_signal.py" @("--icio-lag", "$IcioLag")
}

# -IcioLag IS A SIGNAL-ONLY SENSITIVITY AND THIS RUNNER NOW SAYS SO.
# `build_network_signal.py` routes a non-default lag to
# `network_signal__icio_lag=N.csv.gz` - deliberately, so a sensitivity
# cannot replace the panel every downstream module reads (DEF-093) - and
# prints "downstream modules still read the DEFAULT panel". None of the
# study modules takes `--icio-lag` at all. So `.\run_study.ps1 -IcioLag 4`
# built a second signal and then re-estimated the entire study on the FIRST
# one, printing a full run of green steps, and the operator had asked for a
# four-year lag. A switch whose name promises something the twenty-one steps
# below cannot deliver is worse than no switch: it stops after step 2 now,
# and says what it wrote and what to do with it. REV-012.
# AND IT DOES NOT CLAIM STEP 2 RAN WHEN -SkipSignal SKIPPED IT. The first
# version of this block printed "Step 2 wrote <two paths>" unconditionally,
# so `-SkipSignal -IcioLag 4` named two files that do not exist and exited 0.
# A message added to stop a switch from lying was the next thing to lie.
# REV-012.
if ($IcioLag -ne 1) {
    Write-Host "`n-IcioLag $IcioLag is a SIGNAL sensitivity and this runner stops here." -ForegroundColor Yellow
    if ($SkipSignal) {
        Write-Host "  -SkipSignal skipped step 2, so NOTHING was written for this lag." -ForegroundColor Yellow
        Write-Host "  Re-run without -SkipSignal to build it." -ForegroundColor Yellow
    } else {
        Write-Host "  Step 2 wrote data\derived\network_signal__icio_lag=$IcioLag.csv.gz and" -ForegroundColor Yellow
        Write-Host "  results\variants\network_signal__icio_lag=$IcioLag.json. It did NOT touch" -ForegroundColor Yellow
        Write-Host "  the default panel." -ForegroundColor Yellow
    }
    Write-Host "  No study module accepts --icio-lag, so steps 3-14 would have" -ForegroundColor Yellow
    Write-Host "  re-estimated everything on the DEFAULT signal and reported it as though" -ForegroundColor Yellow
    Write-Host "  the lag had applied." -ForegroundColor Yellow
    Write-Host "  Run .\run_study.ps1 with no -IcioLag to refresh the committed results." -ForegroundColor Yellow
    if ($SkipSignal) { exit 1 }
    exit 0
}

Step 3 34 "L1 given L0" "src\study\estimate_l1_given_l0.py" @()

# EVERY ARTEFACT THAT READS THE TWO PANELS. Nine committed results name
# portfolio_month.csv.gz or network_signal.csv.gz as an input; this runner
# rebuilt two of them, so re-running it after a panel rebuild left SEVEN
# results whose recorded input hashes no longer matched - and DEF-086 told a
# reader that running it would turn the gate green. An artefact no runner
# regenerates is an artefact that goes stale in silence; that is this
# repository's own recurring finding, and it was sitting in the remediation
# instruction. DEF-089.
Step 4 34 "same-sample decomposition" `
     "src\study\same_sample_decomposition.py" @()
Step 5 34 "dilution test" "src\study\dilution_test.py" @()
Step 6 34 "break test" "src\study\break_test.py" @()
Step 7 34 "cost model" "src\study\cost_model.py" @()

# THE VARIANTS ARE ARTEFACTS TOO. Five committed files under results/variants/
# name the same two panels as inputs, and no driver produced any of them: the
# remediation the README prints for a stale panel took the gate from one red
# to eight. They are sensitivities, not the headline, and that is precisely
# why nothing regenerated them - which is DEF-089's own finding, one directory
# down. `--no-placebo` did not appear in any documented command either, so the
# third of these could not be reproduced from the repository at all. DEF-093.
Step 8 34 "variant: country x month fixed effect" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe")
Step 9 34 "variant: FE with dom and fsi, no placebo" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--include", "dom", "--include", "fsi", "--no-placebo")
Step 10 34 "variant: stale-price screen at 0.25" `
     "src\study\estimate_l1_given_l0.py" @("--max-stale", "0.25")

# AND THE SAME SCREEN UNDER THE HEADLINE CONTROL. The stale-price
# sensitivity existed only for the country-lag specification, so the one
# robustness check that addresses the non-trading alternative was run on a
# specification the README does not headline - and README.md offered its
# result as the answer to that alternative for a headline that IS the fixed
# effect. A sensitivity for a specification nobody reports is not a
# sensitivity for the one they do. REV-012.
Step 11 34 "variant: stale-price screen at 0.25, under the fixed effect" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--max-stale", "0.25")
Step 12 34 "variant: cost model on the foi_up control" `
     "src\study\cost_model.py" @("--component", "foi_up")

# THE EDITION-REVISION BOUND. `edition_revision.py` writes
# results/icio_revision_bound.json, is cited in the README's headline network
# paragraph, and was produced by NO driver - so REV-009's own fix to it left a
# result that the three documented commands could not regenerate, and
# run_study.ps1 exits non-zero on exactly that. DEF-093's finding, one round
# later, on a file the same round changed. Guarded, because it needs the 2023
# edition archives as well as the 2025 ones. REV-011.
# AND BOTH EDITIONS' PARSED CACHES, NOT ONE OF THEM. `edition_revision.py`
# calls `load()` for the fine edition AND the coarse one at every year in its
# window, and `load()` has no zip fallback: it prints a
# `total_requirements.py --prepare` command and exits 1. REV-011 checked the
# 2025 half only, under a comment claiming step 2 populates that cache "on its
# way past" - step 2 is `build_network_signal.py`, which reads the edition
# ARCHIVES and never touches that cache at all. The only `np.save` of an ICIO
# matrix in this repository is in `total_requirements.py`, and nothing here
# runs it for the 2023 edition - so the guard was green in the one state it
# exists to catch, and the driver aborted on its second-to-last step exactly
# as before. REV-012.
# AND BOTH EDITIONS' ZIPS. `edition_revision.py` records the ZIP that produced
# each cached matrix as its provenance root - deliberately, because a `.npy`
# cache has no provenance of its own - and `find_member` has no fallback: it
# exits rather than record a derived intermediate. The preflight at the top of
# this file used to accept 28 cached years with NO 2025 zips at all, and the
# preflight above now exits 1 on that state - so `$zips -gt 0` in the guard
# below can never be false, and the skip message can never print `2025: 0`.
# Kept as a belt-and-braces read of the same variable rather than removed,
# and said to be redundant rather than left to look load-bearing. REV-012.
$revZips = @(Get-ChildItem "data\raw\icio\2023\*.zip" -ErrorAction SilentlyContinue).Count
$cache25 = @(Get-ChildItem "data\derived\cache\icio_2025_201[1-5]_Z.npy" -ErrorAction SilentlyContinue).Count
$cache23 = @(Get-ChildItem "data\derived\cache\icio_2023_201[1-5]_Z.npy" -ErrorAction SilentlyContinue).Count
# THE PANELS THEMSELVES. Every other control in this repository asks whether
# what is WRITTEN is true - do the hashes match, do the counts agree. None of
# them looks at a NUMBER and asks whether it could occur, and the first time
# anyone did, Brazil turned out to hold 84.6% of world equity capitalisation
# in 1997. This step is that question, standing: impossible values fail, a
# disclosed defect that has GROWN fails, and a finding nobody declared fails.
# REV-013.
Step 13 34 "forensics: impossible and degenerate values in the panels" `
     "src\study\panel_forensics.py" @()

# AND THE SENSITIVITY THE FORENSICS MADE NECESSARY. A defect in the value
# weights is only a threat to the result if the result moves when it is
# removed. It does not - foi_do goes from 0.0636 (t 5.26) to 0.0646 (t 5.33) -
# and that sentence is a committed artefact rather than a claim. REV-013.
Step 14 34 "variant: the headline with Brazil excluded" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--exclude-country", "BRA")

# THE SPECIFICATION THE README NOW LEADS WITH, and for four hours it was
# produced by hand and by no runner - so following the README exactly could
# not regenerate the study's own headline, which is the defect DEF-089 is
# named for and which this file has now committed twice. REV-013.
Step 15 34 "variant: sector absorbed the same way country is" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--industry-fe")

# AND THE SAME EXCLUSION UNDER THE TWO-WAY EFFECT. That artefact is quoted in
# README (t 1.87), rostered in COVERAGE_REPO, and until REV-014 was produced by
# no step in this file - the third instance of DEF-089 found in one round, all
# three in the sections written to answer the round before. A number a reader
# cannot regenerate is a number they have to take on trust, which is the one
# thing this repository is trying not to ask of anyone. REV-014.
Step 16 34 "variant: Brazil excluded, sector absorbed too" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--industry-fe", "--exclude-country", "BRA")

# WHERE THE PREDICTIVE CONTENT SITS. The two-way effect above says the
# coefficient does not survive; this says why, by splitting the signal into
# its industry-common, country-common and cell-specific pieces and putting all
# three in one cross-section. README.md carried that explanation as an
# assertion for several hours with nothing behind it - the defect class this
# repository exists to catch, committed by the repository. It is a number now.
# REV-013.
Step 17 34 "decomposition: where the predictive content sits" `
     "src\study\signal_decomposition.py" @()

# AND WHETHER ANY OF IT IS JUST A CRISIS. The decomposition above says WHERE
# the predictive content sits in the cross-section; it says nothing about
# WHEN. A coefficient averaged over 347 months can be an average of two
# regimes, and the reading that costs this paper most of its interest - that
# the linkage weights only identify which cells fell together in a handful of
# stressed months - had never been tested. `by_period` splits the sample into
# three nine-year blocks, and every one of them contains a crisis. This step
# runs two splits: quintiles of LAGGED cross-sectional dispersion, which an
# investor knows at the formation date, and the named crisis windows, which
# are hindsight and are labelled as such in the artefact. Reporting only the
# second would be the flattering choice and the less honest one. REV-013.
Step 18 34 "conditioning: is the effect a crisis effect?" `
     "src\study\crisis_conditioning.py" @()

# AND THE SAME CONDITIONING ON THE CHANNEL THE STUDY REJECTS. The module's
# own help text advertises `--component foi_up` as its control, and for one
# draft nothing ran it - an advertised control that does not exist is worse
# than no control, because a reader has been told one was run. A conditioning
# procedure elaborate enough to find structure in foi_do is elaborate enough
# to manufacture it, and this is the cell that would say so. REV-013.
Step 19 34 "conditioning: the same splits on the foi_up control" `
     "src\study\crisis_conditioning.py" @("--component", "foi_up")

# THE CONFOUND ALIGNED WITH THE TREATMENT. Everything above is in USD. The
# country x month effect absorbs a cell's OWN currency move exactly; it does
# not absorb the LAGGED moves of its PARTNER currencies, which is what
# foi_do(t-1) is built from, and those differ across industries inside a
# country because customer mixes do. DEF-062 named currency as a confound
# aligned with the treatment and said the switch was built "where it can be
# switched and compared". It was switched in build_cell_returns.py in REV-006
# and could not be compared until REV-013, because no downstream module could
# read the panel it wrote. These four steps are that comparison.
Step 20 34 "local currency: the cell panel" `
     "src\study\build_cell_returns.py" @("--numeraire", "local")
Step 21 34 "local currency: the network signal" `
     "src\study\build_network_signal.py" @("--numeraire", "local")
Step 22 34 "local currency: under the country effect" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--numeraire", "local")
Step 23 34 "local currency: under the two-way effect" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--industry-fe", "--numeraire", "local")

# AND THE COMPARISON ITSELF, ON THE ROWS BOTH PANELS SHARE. The local panel is
# not the USD panel with the currency removed - a firm with no ret_local is
# dropped - so running the two side by side confounds the numeraire with the
# sample. This intersects the two keyed builds and re-estimates both on the
# shared cell-months, which is the discipline same_sample_decomposition.py
# already applies to dom and fsi. REV-013.
Step 24 34 "numeraire: USD against local on the same cell-months" `
     "src\study\numeraire_comparison.py" @()

# THE CAPITALISATION-FREE ARM, WHICH WAS PUBLISHED BEFORE IT WAS RUNNABLE.
# REV-013 quoted an equal-weighted table in README and APPENDIX and added no
# step for it, so following this file exactly could not regenerate it - DEF-089
# one round after DEF-089, in the section written to answer the round before.
# It was also not the test it claimed: `--weighting ew` picked `ret_ew` for the
# left-hand side while the regressor stayed value-weighted, because the
# estimator keyed its input paths on the numeraire alone. The signal build below
# is what makes the arm capitalisation-free on BOTH sides, and it has to run
# first. REV-014.
Step 25 34 "capitalisation-free: the network signal, equal-weighted" `
     "src\study\build_network_signal.py" @("--weighting", "ew")
Step 26 34 "capitalisation-free: under the country effect" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--weighting", "ew")
Step 27 34 "capitalisation-free: under the two-way effect" `
     "src\study\estimate_l1_given_l0.py" @("--country-fe", "--industry-fe", "--weighting", "ew")

# THE PRODUCT-MARKET-SIMILARITY ALTERNATIVE, AND THE LIMIT OF THE DATA THAT
# WAS FETCHED TO TEST IT. 388 MB of Hoberg-Phillips TNIC was downloaded in
# REV-002 and read by nothing until REV-013. It measures similarity between
# firms that file 10-Ks - US registrants - while `foi_do` is by construction
# the FOREIGN, cross-industry channel. This step measures the overlap before
# it estimates anything, and says so in the artefact: 3.5% of TNIC cell-pair
# weight falls on the kind of pair foi_do is built from. The race it CAN run
# is on the cells where TNIC has coverage, and that is what it reports.
Step 28 34 "similarity: the TNIC horse race, and what TNIC cannot reach" `
     "src\study\tnic_horse_race.py" @()

# AND AT A LOWER COVERAGE BAR. The default requires a quarter of a cell's
# firms to be visible to TNIC before its similarity signal counts as a
# measurement. Halving that admits 1,838 more cell-months and is the obvious
# thing a reader would ask for. REV-013.
Step 29 34 "similarity: the same race at a 10% coverage bar" `
     "src\study\tnic_horse_race.py" @("--min-density", "0.10")

# THE BANDWIDTH UNDER EVERY PUBLISHED T-STATISTIC. Three is the Bartlett lag
# every significance claim in this repository is computed at, it was never
# varied, and nothing checked what happens if it is. The sweep runs after the
# variants because it reads the five committed l1_given_l0 artefacts off disk
# and REFUSES if any of them is absent from its own SPECS list - a
# specification that is reported and not swept is a t-statistic with an
# unexamined free parameter under it. REV-013.
Step 30 34 "bandwidth: every t-statistic over seven Newey-West lags" `
     "src\study\nw_lag_sweep.py" @()

# AND HOW MANY TESTS WERE RUN BEFORE THE REPORTED ONE. Five specifications,
# three horizons, four subsamples, a five-point coverage grid and three
# placebos are several hundred chances for something to clear 1.96. This step
# names the primary test, enumerates the family at five nested definitions,
# and reports Holm, Benjamini-Hochberg and a Romano-Wolf stepdown beside the
# raw p-values. It imports its specification list FROM nw_lag_sweep.py, so it
# must run after it. REV-013.
Step 31 34 "multiplicity: the family, adjusted and raw" `
     "src\study\multiple_testing.py" @()

# THE ESTIMATORS, VERIFIED AGAINST A SECOND IMPLEMENTATION. An artefact no
# runner regenerates is an artefact that goes stale in silence - this
# repository's own finding, three times over - so the verification that the
# numeric core is right runs in the same sequence as the numbers it verifies,
# and exits non-zero if any leg disagrees. It needs both derived panels and
# nothing else. REV-013.
Step 32 34 "estimators, verified against a second implementation" `
     "tests\verify_estimators.py" @()

Write-Host "`n[33/34] ICIO edition-revision bound" -ForegroundColor Cyan
if ($revZips -gt 0 -and $zips -gt 0 -and $cache25 -ge 5 -and $cache23 -ge 5) {
    python src\linkage\edition_revision.py
    if ($LASTEXITCODE -ne 0) { Write-Host "edition_revision failed" -ForegroundColor Red; exit 1 }
} else {
    Write-Host "    skipped: needs the ICIO archives for BOTH editions (2023: $revZips, 2025: $zips)," -ForegroundColor DarkGray
    Write-Host "    and BOTH editions parsed for 2011-2015 (2025: $cache25 of 5, 2023: $cache23 of 5)." -ForegroundColor DarkGray
    Write-Host '    Nothing else in this pipeline writes the 2023 cache:' -ForegroundColor DarkGray
    Write-Host '      2011..2015 | % { .\py.ps1 src\linkage\total_requirements.py --edition 2025 --year $_ --prepare }' -ForegroundColor DarkGray
    Write-Host '      2011..2015 | % { .\py.ps1 src\linkage\total_requirements.py --edition 2023 --year $_ --prepare }' -ForegroundColor DarkGray
    Write-Host "    results\icio_revision_bound.json will stay red until this runs." -ForegroundColor DarkGray
}

Write-Host "`n[34/34] repository check" -ForegroundColor Cyan
python src\check_repo.py
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host "`ndone." -ForegroundColor Green
