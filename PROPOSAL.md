# Indirect effects: rebuilding a linkage model for global equities from public data

Proposal · August 2026 · Jarod van Eijsden · status: **the README's phases 0, 1
and 3–6 are built and run, phase 2 is in progress and 2b is done for industry,
phase 7 — the paper — is not started.**

*(This line has been wrong twice: it read "phases 0–6 are built and run" while
the README row it defers to says phase 2 is in progress at 60.0% of firms fully
placed, and the correction for that then read "phases 3–6", dropping three
phases the README marks done in order to fix one it does not. Naming the
exception is the fix; narrowing the range to avoid it is not. REV-012.)*

The phase numbers
in §7 below are this proposal's original plan and do NOT line up with the
README's — in particular §7 phase 3, the synchronisation ladder, is unbuilt,
and the return panel is monthly. See README.

Working repo name: `economic-linkages-global-equity`
Working title: *Borrowed Information — country affiliation, economic exposure and
cross-predictability in global equities*

---

## 0. Why this project and not another

Arrowstreet describes its own edge in one sentence, in the Macquarie fund
documentation. Expected excess return comes from two channels: **direct
effects**, "characteristics of the company itself", and **indirect effects**,
"characteristics of related companies linked according to Arrowstreet's
proprietary linkages model, common country affiliation or common sector
affiliation" — and it adds that the indirect ones are "less apparent to broader
market participants". The universe is "over 10,000 stocks" across developed,
emerging and frontier markets, including small and micro caps, and the firm
describes constant reinvestment in research aimed at reducing transaction costs.

The QR posting asks for exploratory data analysis over structured and
unstructured sources, pattern identification "in asset returns and trading
costs", data quality assessment, and empirical asset pricing.

This project rebuilds the indirect-effect channel from data anyone can obtain,
across a global universe, with the availability discipline of the previous study
applied to it — and reports what it is worth net of the cost of trading it. It is
the closest legitimate approximation to the firm's stated process that can be
built without their data, and it is mostly a data-engineering job, which is what
the role actually is.

It also finishes a sentence. The previous study asked *when did you know it*.
This one asks *whose information was it*. Both are about the distance between a
number in a database and a number a portfolio could have acted on.

---

## 1. The question

A global equity model has to assign every stock an economic identity before it
can say anything about linkage. The default identity is the listing venue:
Samsung is Korean, ASML is Dutch, Rio Tinto is British or Australian depending on
the line. That assignment then drives country factors, country-neutral
constraints, and any signal built on "common country affiliation".

Two things are wrong with it, and they pull in different directions.

**The identity is wrong.** A firm's returns respond to where it earns, not where
it is listed. This is not controversial — MSCI, FTSE Russell and S&P all sell
economic-exposure index families built on exactly this premise, and Dumas,
Gabunya and Marston (*FAJ* 2023) show domicile-based country indexes track
geographic risk poorly. What is unresolved is how much the misassignment costs a
*cross-sectional forecast*, as opposed to an index.

**The linkage is incomplete.** Common country and common sector are two edges of
a graph that has more edges than that. Menzly and Ozbas (*JF* 2010) link
industries through input-output tables and find they cross-predict. Cohen and
Frazzini (*JF* 2008) link firms through disclosed customers. Chang, Du, Lou and
Polk (*JFE* 2022) link *countries* through the trade network and find news flows
from importers to exporters, along both direct and indirect links.

**The horse race has already been run once, in the US, and this proposal used to
overclaim by not saying so.** Ali and Hirshleifer (*JFE* 2020) put roughly nine
connected-firm momentum signals - customer, geographic, industry, technology,
single-segment - against each other with the right controls and find a common
driver that subsumes most of them. That is the L1-given-L0 question, answered for
one market. Aobdia, Caskey and Ozel (*RAST* 2014), Herskovic (*JF* 2018), Gofman,
Segal and Wu (*RFS* 2020), Ozdagli and Weber, Richmond (*JF* 2019) and Barrot and
Sauvagnat (*QJE* 2016) all work the input-output channel directly. An earlier
version of this paragraph ended "nobody has assembled these into one panel, at
the firm level, globally, point-in-time, and priced the result net of costs" - a
claim that survives only through the conjunction of five qualifiers, which is the
shape of a claim that should not be made.

The honest statement is smaller and checkable: **the horse race has been run in
the US with analyst-coverage and customer links; this runs it globally, with the
production network, on public data, and reports the answer net of trading
costs.**

So: **how much of the indirect-effect channel is recoverable from public data,
which linkage layer carries it, and does any of it survive the cost of trading a
signal that is by construction high-turnover and concentrated in the small end of
the universe?**

---

## 2. What gets built

A firm-month panel over the investable global universe, carrying for every firm a
set of **linkage-implied signals** — the lagged characteristics and returns of
economically related firms, under four increasingly specific definitions of
"related" — alongside the firm's own characteristics, all resolved as of the date
they were knowable.

### The four linkage layers

| Layer | Edge definition | Source | Coverage |
|---|---|---|---|
| **L0 — affiliation** | Same listing country; same GICS sector | Compustat Global + North America | Full universe. This is the baseline Arrowstreet names explicitly, and the thing the other layers have to beat. |
| **L1 — production network** | Country-industry *i* → country-industry *j*, weighted by the input-output coefficient | OECD ICIO, 2025 edition | 80 economies + RoW, 50 activities, 1995–2022 (the small files carry 81 entries; the extended add the China and Mexico splits for 85 — verified, OBS-002), free, actively maintained. WIOD is archived and stops in 2014; it was proposed only to replicate pre-2015 literature and **was never used** — nothing in `src/` or `results/` reads it. |
| **L2 — economic exposure** | Firms sharing a revenue-geography vector, rather than a listing country | Compustat Historical Segments, `wrds_segmerged`, `STYPE='GEOSEG'` | **North-America-listed issuers only** — see §5. Applied as a firm-level re-weighting of L0 and L1 on the US arm. |
| **L3 — product similarity** | Text-based pairwise product-market similarity | Hoberg–Phillips TNIC-3, free, coverage range **unverified** — to be read from `min(year)`/`max(year)` in the downloaded file, not from the landing page (open item) | US only. Robustness layer; establishes whether the effect is about *economics* or about *co-movement in general*. |

The interesting comparison is not "does L1 work" — it does, in the literature. It
is **L1 given L0**: once a stock has already borrowed from its country and its
sector, is there anything left in the production network? That is the question a
firm running L0 already would actually ask, and it is the one the paper answers.

### The layers that make it a data project rather than a modelling project

**Point-in-time, and here it is genuinely hard.** ICIO for reference year 2022
published in November 2025 — a three-year lag, unevenly distributed across
editions, with revisions. A backtest that uses the 2025 edition throughout is
using trade weights nobody had. The store would therefore hold one row per
(edition, reference year, country-pair, industry-pair) and resolve the *vintage
available on the formation date*. **This is design, not description:**
`src/vintage/` is on the not-yet-written list in §3, all 28 reference years in
the repository today come from the 2025 edition, and README's network section
states that the ICIO side is not point-in-time and cannot be made fully so.
What exists instead is a *bound* on the exposure — `edition_revision.py`
differences the 2023 and 2025 editions and reports it. (Written in the present
tense, beside a status line saying phases 3–6 are built, this read as a
description of what is there. REV-012.) Segment data compounds it: annual, filed late,
and restated, so the same three timestamps as the previous study — fiscal period
end, announcement, database availability — apply again, and this time to a
*second firm's* disclosure rather than the subject firm's. The availability rules
would be imported from a prior study of the author's rather than rewritten.
*(This named a repository, `pit-lookahead-decomposition`, that appears nowhere
in this one and that nothing imports. A proposal may plan to reuse code; it
should not read as though it already does. REV-012.)*

**Non-synchronous trading, which can manufacture the entire result.** Lo and
MacKinlay (1990) show nonsynchronicity mechanically generates cross-autocorrelation
— exactly the pattern this study is looking for. A Tokyo close and a New York
close on the "same" day are eleven hours apart, so any cross-country lead-lag
measured on daily data is partly an artefact and the paper is worthless if this is
not handled. The design follows the literature's practical stack: local-close to
local-close returns in common currency; weekly aggregation on a fixed weekday
(Bekaert, Hodrick and Zhang, *JF* 2009, choose weekly for precisely this reason);
monthly formation windows offset 20th-to-19th following Chang, Du, Lou and Polk; a
full-week gap between signal and position; and Scholes-Williams / Dimson-adjusted
betas reported as a robustness check. If the effect only exists at daily frequency,
that is the finding, and it gets reported as such.

**Segment label normalisation, which is the unglamorous core.** `SNMS` is free
text with no controlled vocabulary — "Europe", "EMEA", "Europe & Middle East",
"International", "Foreign", "Other". A large share of firms report nothing finer
than domestic/foreign. SFAS 131, effective FY1998, changed the disclosure regime
mid-sample and geographic granularity fell for many multinationals. Rows are
restated and must be deduplicated on `DATADATE = SRCDATE`. The crosswalk from
label to ISO country weights, the ambiguity that cannot be resolved, and the
sensitivity of every downstream result to the residual "International" bucket, are
committed artefacts of the repo, not footnotes.

**Costs, because the signal is built to be expensive.** A borrowed-information
signal updates whenever *any* linked firm reports, so turnover is structurally
higher than an own-characteristic signal, and the effects in this literature
concentrate where attention is scarce — which is where spreads are wide. The
plan was effective spreads from high-low estimators (Corwin-Schultz,
Abdi-Ranaldo) plus a square-root impact term on ADV, calibrated on the US arm
against published net-of-cost estimates before being transported to markets
where none exist.

**What was built instead is narrower and is what the repository can support.**
`src/study/cost_model.py` reports a **break-even** cost — the charge per unit
of traded notional at which the mean return reaches zero — and asserts no
spread at all, because a cell is a basket of one country's firms in one
industry and this repository has no constituent-level data to blend a spread
from. Turnover is stated (16× a year); every headline is gross, and the
break-even is the number to compare a cost estimate against. `src/costs/` is
on the not-yet-written list in §3. *(This paragraph was in the present
indicative — "spreads come from", "calibrated against" — for a module that
does neither, beside a status line saying phase 6 is done. The README's phase
row carried the same overclaim in its title and is corrected too. REV-012.)*

---

## 3. What the repository will look like

*Written ahead of building it, and re-checked against the repository on 2026-08-24. **The counts below are asserted by `check_repo.py` check [8]**, because this paragraph went stale three times and being more careful was not working - DEF-055. **Present today:** `README.md`, `PROPOSAL.md`, `APPENDIX_process.md`, `LICENSE`, `src/fetch/` (11 modules), `src/linkage/` (12 modules), `src/segments/` (3 modules), `src/study/` (14 modules), `src/config.py`, `src/provenance.py`, `src/check_repo.py`, `tests/test_icio_structure.py` (116 tests) alongside `tests/mutation_sweep.py`, `tests/fuzz_crsp_flush.py`, `tests/test_provenance.py` and `tests/verify_estimators.py`, `results/` (41 artefacts) including `results/variants/`, and `exhibit_segment_geography.html`. The 41 is what check [8] counts - entries in `results/`, so the `variants/` directory counts once and the files inside it do not count at all. The by-file total is larger and is deliberately NOT written here: it is a number nothing checks, this paragraph has gone stale three times, and REV-014 found it stale a fourth time the moment a variant was added. **Not yet written:** `PAPER.md`, `src/vintage/`, `src/panel/`, `src/signals/`, `src/costs/`, and all three of the planned test files - `test_no_leakage.py`, `test_vintage.py`, `test_paper_numbers.py`. None of the four test files that exist is among them. An earlier version of this paragraph said `src/segments/` was unwritten while it held two working modules and two committed artefacts, and said two of three test files were missing when it was three of three (there are four now); REV-002 flagged this same paragraph once already and fixed half of it.*

```
README.md              verdict first, then the claim, then how to reproduce
PAPER.md               the written study
APPENDIX_process.md    process record and defect log
src/
  fetch/               the only modules allowed to touch the network or WRDS
  vintage/             ICIO edition store; as_of() resolution
  segments/            label crosswalk, dedup, SFAS 131 break handling
  linkage/             L0-L3 edge construction, one module each
  panel/               returns, currency, calendars, synchronisation
  signals/             direct and indirect characteristic construction
  costs/               spread estimators, impact, turnover accounting
  study/               the regressions and portfolio sorts
tests/
  test_no_leakage.py   truncated-data equivalence, per layer
  test_vintage.py      no ICIO edition is visible before its release date
  test_paper_numbers.py every figure the paper quotes, pinned
results/               aggregated tables, raw-input manifests, one .md probe
```

Same contract as the previous repo: no vendor bytes committed; every RAW input
carries the SHA-256 of its own bytes in a `results/manifest_raw_*.csv` and a
sidecar beside the file; and `check_repo.py` hashes every script into
`results/manifest_scripts.csv` so a result can be tied to the code that
produced it. The committed `results/*.json` are not themselves hashed — they
carry a `_provenance` block instead, which is the producing script's digest
and every input's digest, and is the stronger of the two claims. An earlier
version of this sentence said every committed table carried its own digest;
none of them does, and REV-002 had already caught one variant of it. `check_repo.py` verifies the raw manifests against
their sidecars and the script hashes against the code on disk. Two gaps this
paragraph used to describe as open are closed: DEF-046 gave the WRDS extracts
their manifest rows (`manifest_raw_wrds.csv`, 5 files;
`manifest_raw_wrds_returns.csv`, 36), and check [9] verifies a `_provenance`
block — producing script, its digest, and every input's digest — on each result
the study layer writes (DEF-046, hardened in DEF-085, DEF-088 and DEF-093).
Thirteen results predate that block and are exempt by roster; REV-012 §12 is
what that exemption cost.
The defect log is public.

---

## 4. The exhibits

Three are planned. None is built. What the README shows is the input to the
first: the geography of the segment labels themselves — before revenue can be
attributed to a country, the label has to name one, and in 2024 43% of them do
not.

1. **The misassignment chart.** For every listing country, the distribution of
   revenue actually earned there. The headline number is a single fraction: what
   share of the North American universe earns the majority of its revenue outside
   its listing country. This is the thirty-second exhibit, and it is legible to a
   recruiter who reads nothing else.
2. **The linkage ladder.** L0, then L0+L1, then L0+L1+L2, then +L3 — information
   coefficient and long-short spread at each rung, gross and net, with turnover.
   One table that answers "what did each layer add".
3. **The synchronisation ladder.** The same spread at daily, 2-day overlapping,
   weekly and monthly frequency. If the effect decays to nothing by weekly, the
   paper says so in the abstract.

---

## 5. Scope, and what this deliberately is not

**Segment data is North America only.** This was checked: Compustat Historical
Segments attaches to Compustat North America, not Global; international segment
breakdowns require Capital IQ, FactSet GeoRev or Orbis. So L2 is a **US-listed
arm**, and the paper says that in the abstract rather than in a footnote. The
global claim rests on L0 and L1, which do cover the full universe, and L2 answers
a narrower question: *given* that a country-industry linkage works, does knowing
where the firm actually earns improve it? That is still worth asking, and asking
it honestly on half the data is better than asking it dishonestly on all of it.

**No trade-flow bulk downloads.** UN Comtrade's free tier is capped at a 500-record
preview and redistribution above 100,000 original records requires a paid licence.
ICIO is the linkage source; Comtrade is not used.

**Not a strategy.** The deliverable is a measurement and a decomposition. If the
indirect channel adds nothing over common country and common sector once costs are
charged, that is the paper, and the title changes to say so.

**Not the bitemporal store.** The vintage layer here is deliberately minimal — one
resolved question, ICIO editions and segment availability — rather than the general
store in the other proposal. If both get built, this one becomes its first consumer.

---

## 6. House rules, unchanged

*A sixth was added in REV-005 and is stated in the README: **a check that cannot
fail is worse than no check, because it is reported as coverage.***

1. Report the correction that kills it, not the version that survives.
2. No lookahead — signals rebuilt on truncated data must match exactly, and here
   that test runs per linkage layer and per data vintage.
3. Costs charged, gross reported alongside, turnover stated.
4. State how many specifications were searched before quoting the best one.
5. Name every substitute for proprietary data and measure its effect.

---

## 7. Order of work

| Phase | Output | Gate |
|---|---|---|
| 0 | Universe and return panel, currency and calendar aligned; reconciliation against a published global benchmark | Reconciles, or the phase does not close |
| 1 | ICIO vintage store with `as_of()`; L0 and L1 edges | `test_vintage.py` passes |
| 2 | Segment crosswalk, dedup, SFAS 131 handling; the misassignment chart | Exhibit 1 stands alone |
| 3 | Signal construction, synchronisation ladder | Effect survives weekly, or is reported dead |
| 4 | Cost model, calibrated on US against published estimates | US costs match published magnitudes |
| 5 | The linkage ladder, inference, subperiod splits | — |
| 6 | Paper, defect log, manifests, publish | `check_repo.py` clean |

Phase 2 is the one that takes the longest and produces the exhibit people
actually look at. Phase 3 is the one that can kill the project, so it is placed
before the cost work rather than after it.

---

## References

**Ali & Hirshleifer (2020), "Shared Analyst Coverage: Unifying Momentum
Spillover Effects", *JFE* 136(3) — the closest prior work to this question, and
the paper this proposal has to be measured against.** · Chang, Du, Lou & Polk
(2022), "Ripples into Waves: Trade Networks, Economic Activity, and Asset
Prices", *JFE* 145(1) — **check the 2025 corrigendum before quoting
magnitudes**. · Cohen & Frazzini (2008), "Economic Links and Predictable
Returns", *JF* 63(4). · Menzly & Ozbas (2010), "Market Segmentation and
Cross-predictability of Returns", *JF* 65(4). · Aobdia, Caskey & Ozel (2014),
"Inter-industry Network Structure and the Cross-predictability of Earnings and
Stock Returns", *RAST* 19(3). · Herskovic (2018), "Networks in Production:
Asset Pricing Implications", *JF* 73(4). · Gofman, Segal & Wu (2020),
"Production Networks and Stock Returns", *RFS* 33(12). · Richmond (2019),
"Trade Network Centrality and Currency Risk Premia", *JF* 74(3). · Barrot &
Sauvagnat (2016), "Input Specificity and the Propagation of Idiosyncratic Shocks
in Production Networks", *QJE* 131(3). · Parsons, Sabbatucci & Titman
(2020), "Geographic Lead-Lag Effects", *RFS* 33(10). · Hoberg & Phillips (2016),
"Text-Based Network Industries and Endogenous Product Differentiation", *JPE*
124(5). · Dumas, Gabunya & Marston (2023), "Geographic Investing", *FAJ* 79(3). ·
Li, Richardson & Tuna (2014), "Macro to micro: Country exposures, firm
fundamentals and stock returns", *JAE* 58(1). · Bekaert, Hodrick & Zhang (2009),
"International Stock Return Comovements", *JF* 64(6). · Lo & MacKinlay (1990),
"An econometric analysis of nonsynchronous trading", *J. Econometrics* 45. ·
Scholes & Williams (1977), *JFE* 5(3). · Dimson (1979), *JFE* 7(2). · Forbes &
Rigobon (2002), *JF* 57(5). · Albuquerque, Ramadorai & Watugala (2015), "Trade
credit and cross-country predictable firm returns", *JFE* 115(3).
