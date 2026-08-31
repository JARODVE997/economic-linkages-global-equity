# Economic linkages in global equities

**Whether the customer channel survives the sector control depends on the
currency the returns are measured in — and that is the finding.** Once a
stock's return is explained by its own country — absorbed exactly, with a
country×month fixed effect — what its *customers* did last month predicts it
at **0.0636, t 5.26**. Absorb its *sector* the same way, with an
industry×month fixed effect alongside the country one, and in **US dollars**
the coefficient falls to **0.0243 at t 1.73** — below 1.96. Rebuild the
returns *and* the network signal in **local currency**, and on the 330,514
cell-months the two panels share it is **0.0306 at t 2.16** — above it, at
every one of seven Newey-West bandwidths.

**The currency was not the confound; it was noise hiding the signal.** A
lagged-FX story predicts the opposite: `foi_do` is a linkage-weighted basket
of foreign partners' returns, each carrying its own currency's move against
the dollar, and the country×month effect cannot absorb a *partner's* FX. So a
pure currency effect should shrink when the currency is stripped out. Holding
the sample fixed, it **grows 37%** under the two-way effect and 12% under the
country effect. The one alternative aligned with the treatment is not just
absent — it was diluting the estimate.

**What that leaves is a result on the boundary, and the paper says so.** t 1.62
and t 2.16 on identical rows, separated only by the numeraire, is not a
finding that survives or a finding that fails. It is one specification's worth
of evidence either side of a threshold, and anyone who reports only the half
they prefer is reporting a choice rather than a measurement.

*Throughout this file the threshold is **1.96**, the two-sided 5% normal
critical value, and it is stated here because until REV-013 it was not: two
passages judged a coefficient against an unstated 2.0 instead, and both
reached the opposite conclusion from the one 1.96 supports. Both are corrected
where they stand, with what they used to say.*

That is the result. This study set out to ask whether the production network
adds anything *given* country and sector; for four revisions it absorbed the
country half of L0 exactly and controlled the sector half with a single lagged
industry return, an asymmetry its own argument for the country effect ruled
out. Asked symmetrically, the answer is **not resolved at the 5% level** — and
the thing it turns on is a measurement choice nobody had varied.

**The number above was wrong twice before it was right, and both errors are in
the log rather than deleted.** The first attempt printed 0.018 (t 0.92) from a
design matrix whose columns were mislabelled; the second printed 0.046 (t 2.26)
from an iterative projection that had not converged. Each produced a plausible
coefficient, reconciled every count, and passed a green gate. What caught them
was an independent implementation written for a different purpose, and nothing
else. Three implementations now agree on 0.0243 to fifteen decimal places —
this repository's, an SVD-projection reference, and an outside replication.
See **[The control that was not symmetric](#the-control-that-was-not-symmetric)**.

**What the honest claim is.** A customer-side effect is visible once country is
absorbed, and once sector is absorbed too it sits on the 5% threshold — below
it in dollars, above it in local currency, on the same rows. The upstream channel is insignificant throughout
(-0.0159, t -0.79 under the two-way effect). The up/down asymmetry the
earlier framing called "the finding" is **β_do − β_up = 0.035, t = 1.53** — not
distinguishable from zero. What survives the sector control is concentrated in
crisis months — **+0.0090, t 0.54** outside five named crisis windows against
+0.0602, t 2.49 inside them — though the pre-observable stress proxy finds no
scaling, so *how much* of it is stress is not resolved. And the tradeable form
breaks even at **3 basis points** against 16× annual turnover, which decides
the practical question independently and says no.

**What is left, and it is not nothing.** A verified estimator stack, a
point-in-time measurement of a look-ahead most of this literature does not
make, an edition-revision bound, a data defect found by looking at the data,
and a repository that caught three errors in its own headline — one of
specification, two of implementation — plus a table in this file that
contradicted its own artefact and a coverage instrument that had been
reporting a traceback as a measurement, and published all of them. The sections
below are the working, in the order it happened, including every place the
answer moved.

Design: **[PROPOSAL.md](PROPOSAL.md)** · Defect log: **[APPENDIX_process.md](APPENDIX_process.md)** ·
Exhibit: **[what is actually in a "geographic" segment disclosure](exhibit_segment_geography.html)** — in 2024, 43% of geographic segment labels do not resolve to one country, and across all of that year's labels the Cayman Islands appear in 384 against 207 for Japan

Arrowstreet Capital describes its return model as combining *direct effects* —
"characteristics of the company itself" — with *indirect effects*,
"characteristics of related companies linked according to Arrowstreet's
proprietary linkages model, common country affiliation or common sector
affiliation". This repository asks how much of that indirect channel is
recoverable from data anyone can obtain, which definition of "related" carries
it, and whether it survives the cost of trading it.

The question is not "does the production network predict returns" — the
literature settled that. It is **the network *given* country and sector**: once a
stock has already borrowed from its country and its industry, is there anything
left? That is what a firm already running the baseline would ask.

## The result so far

### The static classification carries a measurable look-ahead, worst for survivors

`comp.company.naics` is a header field — today's answer — and this study applies
it to a 1996–2024 panel. Rebuilding the classification from the DATED sources
(`funda.naicsh`, `co_hgic`) and comparing, firm-year by firm-year:

**39,012 of 1,011,909 firm-years (3.9%) get a
different ICIO industry from the header than from the dated code.** The rate is
not flat — it is 0.9% in 2024 and 8.7% in 1996, rising nearly monotonically as
the header is applied further back (two one-year reversals, 1998 and 2003).

The mechanism is testable, and the test is sharp. Compustat freezes a dead
firm's header at its last update, so an exit's header is roughly right for the
years it was alive; a survivor's header is 2026. Splitting firm-years **at the
same calendar year**:

| | 1996 | 2004 | 2012 | 2024 | all |
|---|---|---|---|---|---|
| still updated after 2022 | **16.4%** | 14.7% | 6.8% | 1.3% | **6.2%** |
| exited earlier | 7.0% | 3.9% | 1.6% | 0.6% | **2.3%** |

Survivors are misclassified **2.7× as often**, and the gap is wider in every
earlier column than in 2024 — though not monotonically: on the ratio it peaks
in 2012 (4.3×) and on the level in 2004 (10.8pp), and 1996 is not the worst of
the four on either. That is not noise — it is measurement error correlated with survival, and
survival is correlated with returns. A signal built on the static map would be
contaminated by a variable that predicts performance by construction, worst in
the early sample where the cross-section is thinnest.

This is why the repository keeps a point-in-time layer rather than a disclaimer.

### Two independent industry classifications, and how much they disagree

Compustat records `sich` and `naicsh` on the same fiscal-year record. Mapping
each to ICIO by its own published concordance — NAICS through the Census ISIC
table, SIC through the four-hop chain `1987 SIC → NAICS 2002 → 2007 → 2012 →
2017` — gives two answers for one firm-year:

| | firm-years | |
|---|---|---|
| both routes resolve | 547,922 | |
| agree | 542,592 | **99.0%** |
| disagree | 5,330 | 1.0% |
| chance agreement | — | 7.9% |

**12.5× better than chance**, so the agreement is not an artefact of
ICIO's coarseness. This is the industry sensitivity measure the proposal
promised: two classifications of the same firm, not one table compared with
itself.

**What it does not test.** Both routes converge through the same
`NAICS 2017 → ISIC → ICIO` map, so an error there moves both answers identically
and cancels. This validates the vendor's two classifications and the SIC chain —
not the ICIO map. Stated because the headline number invites the larger claim.

### The network is mostly inside country and sector — but less so every decade

Rebuilding the OECD input-output network for 2022 — 81 economies × 50 industries
= 4,050 cells, Leontief inverse and all — and asking where the linkage weight
actually sits:

| | share of upstream linkage weight |
|---|---|
| same country as the target cell | **63.5%** |
| different country, **same industry** | 8.6% |
| different country, different industry | 27.9% |

**72.1% of direct production-network weight lies inside the space that country
and sector already span.** Counting indirect paths through the full Leontief
inverse moves the domestic share from 63.5% to **47.3%** — the network does
reach further than one hop, and that gap is the honest upper bound on what an
L1 signal can add over L0. It is not a return test, and it is a headline the
return test has to beat.

That is one year, and it is the only year the inverse has been taken for:
`total_requirements.py` is run once, for 2022, and
`results/l1_total_requirements_2025.json` holds a single record. The
twenty-eight-year series below is built by `build_edges.py` from **direct**
input-output coefficients — there is no matrix inversion in that module —
because a study that applies one year's table to a thirty-year panel is
asserting that supply chains did not move, and the direct shares are enough to
show that they did. Read the 47.3% above and the table below as two different
measurements: one year with indirect paths counted, and twenty-eight years of
the one-hop share. The space an L1 signal can occupy is **growing by a third**
on the direct measure:

| | 1995 | 2001 | 2008 | 2009 | 2015 | 2022 |
|---|---|---|---|---|---|---|
| same country | 73.0% | 70.2% | 66.7% | **69.3%** | 68.2% | 63.5% |
| foreign, same industry | 6.1% | 6.7% | 7.5% | 6.8% | 7.3% | 8.6% |
| **outside both** | **20.9%** | 23.1% | 25.8% | 23.9% | 24.5% | **27.9%** |

The residual — the only place an L1 signal can live once country and sector are
already spanned — goes from 20.9% of upstream weight to 27.9%. The trend is not
smooth, and where it breaks is the reassuring part: **2009 gives back four
years of opening in a single year** (25.8% → 23.9%, below where the series
stood in 2005), and 2020 reverses again. Those
are the two collapses in cross-border trade that everyone remembers, arriving
unprompted in a series built for a different purpose.

**What this is not.** All twenty-eight tables come from the 2025 edition, which
is the OECD's *current* reconstruction of history — not what an investor could
have read in 2009. **The network layer therefore carries a look-ahead the firm
layer no longer does, it is the largest one left in the repository, and it has
now been measured rather than assumed small: swapping the 2025 edition for the
2023 one moves a cell's linkage weights about 1.45x as much as a whole year of
real economic change does.**

The download links for the 2018, 2021 and 2023 editions are injected
client-side, so they were harvested from a rendered DOM into
`src/fetch/icio_urls.json` on 2026-08-20, with `Content-Length` read by HEAD on
2026-08-22 and each edition's release date verified against the OECD
publication pages on 2026-08-24;
`fetch_icio.py --all-editions` will **attempt** them and will fail: the file
host sits behind Cloudflare bot management and no Python client passes (see
**[Data](#data)**), so the script retries each file and exits non-zero. The
bytes have to be fetched by hand from the landing page and filed with
`ingest_icio_manual.py`. This sentence promised a download for four
revisions while a section under **[Data](#data)** said it was impossible; a reader
hits this one first. REV-013. What the full set would and would not
buy is set out in **[What is and is not point-in-time](#what-is-and-is-not-point-in-time)**
below — the short version is that it is not one download away, and two of the
three periods in the headline table below cannot be made point-in-time at all.

### The answer: the customers, not the suppliers

> **Read this section as the working, not as the answer.** Everything in this section is
> the study as it stood before REV-013 asked why *country* was absorbed by a
> fixed effect while *sector* was controlled by one lagged return. Under a
> symmetric two-way effect the coefficient in the table below is 0.0243 at
> t = 1.73 — see **[The control that was not
> symmetric](#the-control-that-was-not-symmetric)**. The numbers here are
> correct for the specification they name; the specification is the problem.

347 monthly cross-sections, 1996-02 to 2024-12. `r_c(t)` on its own lag, its
industry's lag, and the linkage-weighted lagged return of cells in **a
different country and a different industry** — the only part of the network
orthogonal to both L0 controls *in the network's index space*, which is not
the same as orthogonal to them *in return space*, and the difference is the
whole of REV-013 §10. Fama-MacBeth, Newey-West at lag 3, and the
country control is a **country×month fixed effect**: every variable demeaned
inside each country in each month, so the only variation left is between
industries inside one country in one month. 330,667 cell-months — the panel is
332,192 and a country-month with a single cell in it carries no within-group
variation, so 1,525 rows drop out of the estimate. 332,192 is the sample and
330,667 is the estimable part of it; the sample figure recurs below, and the
estimable one is in the artefact (`pooled.total_obs`) and nowhere else here.

| | pooled | 1996–2004 | 2005–2014 | 2015–2024 |
|---|---|---|---|---|
| own lag | 0.009 (1.5) | 0.018 (1.3) | 0.013 (1.2) | −0.003 (−0.3) |
| industry lag | 0.042 (5.5) | 0.012 (1.0) | 0.062 (4.8) | 0.049 (3.7) |
| L1 **upstream** (suppliers) | 0.029 (1.4) | 0.070 (1.7) | 0.007 (0.2) | 0.013 (0.4) |
| L1 **downstream** (customers) | **0.064 (5.3)** | **0.109 (5.0)** | **0.066 (3.1)** | 0.020 (1.3) |

**The downstream channel is the result.** 0.064 pooled at t = 5.3, significant
in two of the three periods, and it *strengthens* under the fixed effect rather
than weakening — the weaker specification, the lagged-country-return control
in `results/l1_given_l0.json`, gives 0.062 at t = 3.7. A
country bet mislabelled as a network effect would shrink when country is
absorbed exactly instead of proxied by one lagged number per country. This does
the opposite. News about a cell's customers predicts its return; news about its
suppliers does not, and that asymmetry is the finding. It is the direction the
customer-momentum literature would predict — an order book is visible to the
firm before it is visible in its price, a cost base less so.

**The upstream channel does not survive pooled, and the fixed effect is most
of why.** Under the weaker country control it reaches t = 2.72 in 1996–2004 —
0.1902, the largest significant upstream estimate anywhere in the study:

| L1 upstream | pooled | 1996–2004 | 2005–2014 | 2015–2024 |
|---|---|---|---|---|
| lagged country return as control | 0.049 (1.6) | **0.190 (2.7)** | 0.032 (0.8) | −0.059 (−1.6) |
| country×month fixed effect | 0.029 (1.4) | 0.070 (1.7) | 0.007 (0.2) | 0.013 (0.4) |

**It loses two thirds of its size, not just its significance** — and so does
the marginally-negative 2015–2024 coefficient, which the previous version of
this file flagged as noise and did not report.

It is not the only one, and an earlier version of this paragraph said it was.
**Six** distinct estimates of the 1996–2004 upstream coefficient clear t = 2
across the committed artefacts — 0.1902 (t 2.72), 0.1837 (2.61), 0.1791 (2.56)
and 0.1669 (2.68) under a country-lag control, and **0.1186 (2.69) and 0.1092
(2.57) under the country×month fixed effect itself**. Two of them survive the
strict control, which the replacement sentence written to fix the original
overclaim also denied, and which the same-sample decomposition below reports.
What is
left after both corrections is narrow and worth stating exactly: at the
one-month horizon this study tests, the fixed effect costs the 1996–2004
coefficient between a third and two thirds of its size, and upstream is
insignificant **pooled** in the five dollar specifications that proxy sector —
t = 1.6, 1.4, 1.4, 1.4, 1.0 — and in the two-way specification that absorbs
it, at t = −0.8. The sixth sector-proxying specification is the
local-currency country-effect arm, where `foi_up` reaches **1.94** — still
short of 1.96, and the closest it comes anywhere at the one-month horizon.

**At a two-month signal lag it is not, and no version of this section said so
until REV-012.** The decay profile runs automatically at lags of one, two and
three months and is written to every `l1_given_l0` artefact; pooled `foi_up`
clears t = 2 at lag 2 in four of the five specifications that PROXY sector (the sixth, which absorbs it, is a different question and is treated above) — 0.049
(2.11) under the country-lag control, 0.037 (2.05) under the fixed effect,
0.045 (2.23) adding `dom` and `fsi`, 0.052 (2.16) under the 0.25 stale screen —
**and 0.031 at t = 1.63 under the fifth, which is the fixed effect and the
stale screen together.** `foi_do`, which carries the study, runs the other
way: t = 3.1 to 5.3 at lag 1 and 1.0 to 2.2 at lag 2. The channels have
different timing. Downstream is a one-month effect; upstream, if it is
anything, is a two-month one — in the four specifications where it is anything.

Read that carefully rather than as a result, and the fifth specification is why.
Six specifications over one panel are not six independent tests; t ≈ 2.1 is
weak; and a coefficient that appears only at a longer horizon has exactly the
shape that non-trading and stale prices also produce. The stale-price screen
*alone* pushes the lag-2 estimate to its **largest** value (0.052, t 2.16),
which is the wrong direction for that explanation — but the same screen
**under the strict country control** takes it to t = 1.63, which is the right
direction for it. The two disagree, and the honest reading is that this result
is not robust to the one combination that would have made it convincing. It is
reported because the artefact has always contained the table and the sentence
above it was written four times without anyone reading the row underneath. The
study's claim is the one-month asymmetry it was designed around; this is a
loose end, and it is stated as one.

The downstream decay is not clean either, and is worth the same caution.
Under the fixed effect `foi_do` runs t = 5.26 → 2.20 → **3.04** across one,
two and three months. A customer channel that dips at two months and recovers
at three is not a diffusion profile, and nothing here explains it.

The tempting sentence here is *"the supplier result was a country effect"*, and
[OBS-016](APPENDIX_process.md) records it being written and then withdrawn.
Re-estimated on the smaller sample used by the decomposition below, the same
1996–2004 upstream coefficient goes 0.184 (t 2.61) → 0.119 (**t 2.69**) under
the fixed effect: cut by a third again, but still significant. The fixed effect
reliably costs this coefficient between a third and two thirds of its size;
whether anything is left afterwards depends on which cell-months are in the
sample, and the study cannot say which sample is the right one. What is not
sample-dependent is that upstream is insignificant **pooled at one month**
under every specification tried — t = 1.6, 1.4, 1.4, 1.4, 1.0 across the five
that proxy sector, and −0.8 under the one that absorbs it. At a two-month
signal lag it is not; see the decay note above.

The fixed-effect specification was asked for by a reviewer of this repository
*before* it was run, and the request is recorded in
[OBS-016](APPENDIX_process.md). A specification chosen after seeing which one
helps is not a robustness check.

**And "the channel is dead after 2014" is a sentence that depends on where
the line is drawn.** The headline table's late-period customer coefficient is
0.020 at t = 1.3, comfortably insignificant. On the restricted same-sample
comparison it is **0.037 at t = 1.97** — which *clears* 1.96, the threshold
this file uses everywhere else, by 0.014. Two earlier revisions
called that "insignificant under every specification tried" and "a hair short
of the line", and neither was true against 1.96; both were written against an
unstated 2.0. The honest statement is that the late-period estimate is
insignificant on the headline sample, marginally significant on the restricted
one, and that the difference between those two sentences is 0.01 in a
t-statistic. The death of the channel after 2014 is less clean than one row of
one table makes it look, and that was the point the earlier wording was
reaching for by the wrong route.

### Does it survive its own siblings?

`foi` is the cross-country, cross-industry component. The other two —
`dom` (same country, other industry) and `fsi` (other country, same industry) —
carry most of the network's weight and are *not* orthogonal to the L0 controls.
Adding them also shrinks the sample from 332,192 cell-months to 255,968, so the
baseline is re-estimated on the enlarged specification's exact sample and the
comparison is like for like. (332,192 is the sample; the one-way fixed effect
estimates on 330,667 of it, because 1,525 rows sit in country-months with a
single cell and carry no within-group variation. The two-way effect absorbs by
projection rather than by demeaning and needs no such drop, which is why its
row of the estimator table reports the larger number — a difference of method,
not of data.)

| foi_do (customers) | foi only | + dom + fsi |
|---|---|---|
| lagged country return as control | 0.065 (3.5) | **0.037 (2.0)** |
| country×month fixed effect | 0.069 (4.8) | **0.048 (3.2)** |

Both rows come from `src/study/same_sample_decomposition.py`, which calls the
estimator's own `build_rows` and `fama_macbeth` rather than reimplementing
either — a rule written twice agrees until the day it does not, and this
repository has already lost a diagnostic to exactly that (DEF-078).

Under the weak country control the customer channel comes out at **t =
1.9999** — above 1.96 and a ten-thousandth below 2.0. An earlier version of
this paragraph said it "lands on the two-sigma line and does not clear it",
which is true only against a 2.0 threshold that appears nowhere else in this
file; against the 1.96 used throughout, it clears. Under the strict control it
clears either way, at 3.2. Both falls are real — the components are correlated
and `foi_do` should lose something to them — but it is 43% of the coefficient
in the first row and 31% in the second, and only the second leaves a result
that does not turn on where the line is drawn.

**By period, on the same rows, the surviving result is narrower than that.**
Under the fixed effect `foi_do` holds at 0.086 (t 2.8) in 1996–2004 and falls
to 0.033 (t 1.3) in 2005–2014 — significant before the decomposition, not
after. The pooled t of 3.2 is carried by the early period. Stated here rather
than left in the JSON because a pooled number that survives while two of three
periods do not is the kind of thing a reader should not have to go looking
for.

The tempting explanation for the gap between the two rows is that `dom` was
partly doing the country-control job a single lagged country return does badly,
and taking `foi_do`'s coefficient with it. That is a mechanism, it has not been
tested, and this repository has already struck one plausible mechanism for
turning out to be wrong (OBS-015).

### Is it worth trading? Break-even: 3 basis points under the conditioning the regression uses

A coefficient is not a return. `src/study/cost_model.py` forms dollar-neutral
weights from the lagged signal, drifts them with their own returns between
rebalances, and reports the **break-even cost** — the charge per unit of
notional at which the mean return reaches zero — rather than assuming a cost
and reporting a Sharpe, because a model that picks 20 bp is reporting the 20.

| neutralisation | ann return | Sharpe | t (NW) | turnover/yr | **break-even** |
|---|---|---|---|---|---|
| raw | 4.27% | 0.91 | 4.01 | 16.1× | **27 bp** |
| country | 2.19% | 1.09 | 5.62 | 16.3× | **13 bp** |
| country + industry | 0.46% | 0.32 | 1.68 | 16.4× | **3 bp** |

**Read the last row, not the range.** For four revisions this table was
summarised as "3 to 13 basis points" and offered as a *bracket*. It is not a
bracket. The middle row neutralises country and not industry; the bottom row
neutralises both, which is the conditioning set the regression that produced
the signal actually uses once sector is absorbed rather than proxied (see
**[The control that was not symmetric](#the-control-that-was-not-symmetric)**).
The bottom row is the answer and the middle row is a looser number standing
next to it. A gross t of 1.68 and 3 bp of headroom against 16× annual turnover
is not a strategy, and this table said so before the regression did — two
estimators sharing nothing but the data reached the same verdict, and only one
of them was believed.

**And net, because a gross table is half an answer.** House rule 3 in this
repository is *costs charged, gross reported alongside, turnover stated*, and
for four rounds this section reported gross and a break-even and no net number
at all. `results/cost_model.json` carries net returns at 5, 10, 20, 30 and
50 bp for every specification and period; here they are, annualised, with a
Newey-West t on the net series itself:

| net of | raw | country | country + industry |
|---|---|---|---|
| 5 bp | 3.47% (t 3.25) | 1.38% (t 3.52) | −0.36% (t −1.32) |
| 10 bp | 2.66% (t 2.48) | 0.57% (t 1.43) | −1.18% (t −4.31) |
| 20 bp | 1.06% (t 0.98) | −1.06% (t −2.66) | −2.82% (t −10.21) |

**The country-and-industry book is negative at every cost tested**, which the
break-even of 3 bp already implied and which nothing in this section used to
state. At 5 bp — optimistic for a global cell-level book — the raw and
country-neutral versions are still positive and still significant. At 10 bp
the country-neutral one is 0.57% a year at t = 1.43, which is not a business.

**Turnover is the whole story.** 16× a year — the book is rewritten about 1.35
times a month. A monthly cell-level signal has no persistence to amortise a
trade against, and no coefficient, however significant, survives that
arithmetic with room to spare.

The country-neutral portfolio's t of 5.62 reproduces the headline regression's
5.26 — a useful check between two very different estimators — but it does not
neutralise industry, which the regression controls for. The
country-and-industry portfolio does — and so, since REV-013, does the
regression, which now absorbs industry with a fixed effect instead of proxying
it. **The two do not bracket the answer**, and calling them a bracket was the
error this section made for four revisions: the middle row conditions on
country alone and the bottom row conditions on both, and only the bottom one
matches what the regression conditions on. The tradeable form of this result
breaks even at **3 bp**. The portfolio in the middle — hedging lagged own and
industry returns rather than demeaning the signal — has not been built.

And the joint reading of phases 5 and 6 is the uncomfortable one. Country-neutral
break-even by period: **23 bp, 14 bp, 5 bp.** The channel was widest exactly when
trading it was most expensive, and by the decade when execution is cheapest it
is five basis points wide.

Every number above is a **ceiling**: no market impact, no borrow, no capacity
limit, and a cell is a basket whose true cost is a blend of its constituents',
which this repository has no data for — 26% of gross weight sits in the
smallest quartile of cells by capitalisation. See
[OBS-021](APPENDIX_process.md).

### The three alternatives, on the corrected signal

> **All three are tested against the country×month specification**, which is
> the one that carries a coefficient significant under every perturbation
> tried. Under the symmetric two-way effect the coefficient is marginal —
> t 1.73 in dollars, t 2.16 in local currency — so these three alternatives
> are tested where there is most to threaten, not where there is nothing. An
> earlier version of this note said the two-way effect left "no coefficient
> for them to threaten"; the local-currency arm made that false. See **[The
> control that was not symmetric](#the-control-that-was-not-symmetric)** and
> **[Is it a currency effect?](#is-it-a-currency-effect--the-confound-aligned-with-the-treatment)**.

**Concentration.** Each cell keeps its foreign-cross-industry weight vector;
which cells the weights point at is shuffled. Re-run *inside* the fixed effect
rather than assumed to carry over, the rewired network is flat — upstream
−0.000 (t −0.02), downstream 0.006 (t 0.6) — against the true wiring's 0.060
(t 4.8) on the same rows. Its cross-sectional dispersion is 0.023 against the
real downstream signal's 0.021, so this is a comparison of two signals and not
a comparison with a constant.

**Partner size.** The size-weighted signal over the same sources correlates
with the linkage-weighted one at **0.074** for the customer channel and 0.038
for the supplier channel. A size proxy would have produced nearly the same
series; it does not.

An earlier version of this paragraph quoted 0.036 for both. It was the supplier
number: the correlation routine only ever ran for `foi_up`, so the size-proxy
test — which this file calls the real test for that alternative — did not exist
for the channel the study reports. It does now, and the conclusion is unchanged
([DEF-085](APPENDIX_process.md)).

**Non-trading.** The stale flag now exists on both arms, so the screen finally
bites where it should. Dropping every cell-month more than a quarter stale —
36,074 of 353,006 — leaves the customer channel at **0.057 (t 3.1)** pooled and
significant in the same two periods, under the lagged-country-return control.

**Under the fixed effect the same screen was never run**, for four rounds, in a
section offering it as the answer to this alternative for a headline that *is*
the fixed effect. It has been now:

| `foi_do`, FE | pooled | 1996–2004 | 2005–2014 | 2015–2024 |
|---|---|---|---|---|
| no stale screen | 0.064 (5.3) | 0.109 (5.0) | 0.066 (3.1) | 0.020 (1.3) |
| more than ¼ stale dropped | **0.061 (4.4)** | **0.118 (4.9)** | **0.066 (2.9)** | 0.006 (0.3) |

The customer channel survives it: 0.064 → 0.061 pooled, and the first two
decades barely move. Two things get worse, and both are reported rather than
buried. 2015–2024 falls from an already-dead 0.020 (t 1.3) to **0.006 (t 0.3)**,
so whatever is left after 2014 is partly stale prices. And the two-month
upstream result below does **not** survive: `foi_up` at a two-month lag is
0.031 at t = **1.63** here, against 2.11, 2.05, 2.23 and 2.16 in the other four
specifications. The one specification that combines the strict country control
with the non-trading screen is the one where that finding fails, which is the
combination it most needed to survive.

**And one thing that was checked and came back negative.** The obvious
explanation for the up/down asymmetry — that supplier weight points at small,
thin, single-firm cells and customer weight does not — is wrong. The singleton
share of linkage weight is 14.9% upstream against 19.1% downstream in 1997 and
essentially equal after that. The up/down contrast is not explained by cell size - and per **[The asymmetry the paper claimed and never tested](#the-asymmetry-the-paper-claimed-and-never-tested)** it is not distinguishable from zero either (t 1.53). See
OBS-015.

**A number in the placebo output that is not evidence.** The equal-weight
placebo returns −0.931 at t = −3.55 upstream. Its cross-sectional dispersion is
0.0020 — nearly a global constant, and collinear with what the fixed effect has
already removed. The estimator prints the dispersion column above every placebo
regression for this reason. It is an artefact of the specification, not a
finding, and it is left in the output rather than trimmed out of it.

### The uncomfortable part

[OBS-010](APPENDIX_process.md) found that the space an L1 signal can occupy
**grew by a third** across the sample: 20.9% of linkage weight lay outside both
the country and the industry in 1995, and 27.9% by 2022. Over the same period
the predictive content of that space fell from 0.109 (t 5.0) to 0.020 (t 1.3).

The room expanded and the signal left. Three explanations were named — an
early-sample or microstructure artefact, the channel being arbitraged away, or
the cross-section growing from 809 occupied cells to 2,066 and diluting
whatever was there. **The third has now been tested and does not explain the
post-2014 death, which is the question it was raised to answer — though it is
not dead everywhere.**

`src/study/dilution_test.py` re-estimates every period on the 691 cells that
carried at least 36 of the 107 possible cell-months in 1996–2004, holding the
cross-section fixed:

| foi_do | all cells | core cells only | vs 200 size-matched random subsets |
|---|---|---|---|
| 1996–2004 | 0.109 (5.0) | 0.117 (4.6) | 88th percentile |
| 2005–2014 | 0.066 (3.1) | 0.104 (3.9) | **99th percentile** |
| 2015–2024 | 0.020 (1.3) | **0.033 (1.3)** | 77th percentile |

Every coefficient rises when the cross-section is restricted — which is why the
restriction is read against 200 random subsets **matched on cell-months**
rather than against the full sample. **The late period sits at the 77th
percentile of its own random band**: keeping the cells that carried the early
result did nothing that keeping an equally large random slice of the late panel
would not have done. **Only 2005–2014 clears the 95th percentile the decision
rule requires, at the 99th** — so by this module's own printed rule there *is*
a dilution effect in the middle decade, and this section used to open by
calling the explanation refuted outright. It is refuted where it was raised —
the late period — and supported where nobody had asked, in the decade whose
coefficient was never in doubt. With 200 draws the percentile carries about
three points of sampling error, so the 99th is a hint and not a result.

These three numbers were wrong in every earlier version of this file, and the
reason is worth stating rather than quietly fixing: the random control was
seeded through Python's built-in `hash()` of the period label, which is
randomised per process. The `--seed` flag did not fix the stream, so the
module's headline statistic moved on every run — 83.5, 77.5 and 78.5 for the
late period across three runs of the same code on the same data — while the
artefact recorded a seed that could not reproduce any of them. Under two fixed
values of `$PYTHONHASHSEED` one period moved from the 100th percentile to the
70th, which is across the decision rule. It is now seeded from `zlib.crc32`,
which is stable across processes and platforms, and the table above is
reproducible (DEF-093).

Matching on count was wrong because core cells are long-lived by construction,
so the null got 10–24% fewer observations and an unfairly wide band. A fully
disjoint control — sampling only non-core cells — turns out to be infeasible,
and that is itself informative: the core cells hold most of every period's
observations, so the complement cannot reach a matched size. Each draw
therefore overlaps the core set (92/59/50% of cell-months), which can only pull
the null toward the core estimate, making the comparison conservative — and in
the early period, where the overlap is 92%, the "random" control is very nearly
the core set itself, so that row's percentile carries little information either
way.

**The same cells stop predicting.** The core set is the friendliest sample
available — long-lived, well-populated, and the exact cells where the channel
used to work — and on it the late coefficient is 0.033 at t = 1.3 against 0.117
in the first decade. That removes dilution, and it removes the weaker version
of the small-sample story too, because the early cells are still there and
still measurable.

Two candidates were left — arbitrage, and a post-2014 regime break — and they
predict **different shapes**: arbitrage grinds a premium down as capital learns
it, so a slope; a regime change is a level shift at a date. Three decade
averages cannot tell those apart, so `src/study/break_test.py` runs a sup-Wald
break test on the **month-by-month** coefficient series, 347 observations
instead of 3, against a bootstrapped null:

| series | sup-W | p | p, unimposed null | break | before → after | best shape | break beats trend, p |
|---|---|---|---|---|---|---|---|
| all cells | 9.32 | **0.024** | 0.057 | 2016-02 | 0.087 → 0.012 | **trend** | **0.62** |
| core cells | 8.61 | **0.034** | 0.063 | 2016-02 | 0.114 → 0.016 | **constant** | 0.10 |
| shuffled control | 1.46 | 0.835 | 0.853 | — | — | constant | 0.92 |
| `foi_up` control | 5.35 | 0.262 | 0.312 | 2020-08 | — | constant | 0.29 |

**A break IS detected, and its shape still is not.** Under the imposed null the
sup-Wald p is 0.024 for all cells and 0.034 for core cells, so a level shift in
the country×month coefficient rejects at 5% on both series. The controls stay
where controls should: the shuffled series gets 0.835 and the upstream channel
0.262.

**This table said the opposite for one revision, and the error is instructive.**
It reported 0.055 and 0.056 — the *unimposed*-null p-values from before the
bootstrap was corrected, and not quite those either — and concluded that
"sup-Wald does not reject". Two sections below, the same document reported that
the p had moved *from 0.057 to 0.024*. A file that states a conclusion in one
place and refutes it in another had passed the gate's eleven checks, 116 tests and six
audit rounds, because **nothing compared a number in the prose to the number in
the artefact**. Check [8] now does, for this table among others. DEF-099.

**The shuffled control's sup-W also moved, 4.53 → 1.46, and that one is not a
correction.** `break_test.py` threads ONE random stream through all four
series and shuffles the third from wherever that stream has got to. Adding the
imposed-null bootstrap changed how many draws the first two consume, so the
permutation the control is built from is a different permutation. The control
is a control: what it asserts is that the procedure does not find a break in a
series that has none, and at p 0.835 it still does. Its exact statistic is not
a quantity this study relies on, and it would be wrong to present a number
that moves when an unrelated part of the module changes as though it were.

**What has NOT changed is the shape.** Charged for the date it searched over —
243 candidates — a step still does not beat a slope: simulating from this
series' own fitted trend, a break wins by at least the observed margin **62% of
the time**. The decline in the country×month coefficient is real, it is abrupt
enough to reject a constant, and whether it is a step or a slope is not
identified.

An earlier version of this table reported "BIC prefers break" for both
`foi_do` rows. That was an artefact: the break model was charged for one dummy
and not for its estimated date, and under that penalty a **pure linear trend is
called a break 75% of the time**. Correcting it reversed the conclusion. The
arbitrage story, which predicts a slope, is therefore not ruled out — if
anything it is now the better-fitting shape, and the regime-change story has
lost the only evidence that favoured it. See
[OBS-018](APPENDIX_process.md), [OBS-020](APPENDIX_process.md) and
[DEF-083](APPENDIX_process.md). This is the largest open question about the country×month specification; the sector-absorption result above it is the largest open question in the
study.

### The control that was not symmetric

The country control in this study is a **fixed effect**: `--country-fe` demeans
every variable within country×month, so what is left is variation *between
industries inside one country in one month*. The README argued for it plainly —
*a country bet mislabelled as a network effect would shrink when country is
absorbed exactly instead of proxied by one lagged number per country.*

That argument was never applied to the other half of L0. Sector was controlled
by `industry_lag`, one lagged global value-weighted industry return: a proxy,
not an absorption. For four revisions the study absorbed one L0 dimension
exactly and proxied the other, and reported the result as "the network given
country and sector".

`--industry-fe` applies it symmetrically — a two-way country×month **and**
industry×month fixed effect, by alternating projections. `industry_lag` is
dropped because an industry effect annihilates it exactly, which is the same
reason `country_lag` is already absent under `--country-fe`.

| specification | `foi_do` | t | `foi_up` | t | obs |
|---|---:|---:|---:|---:|---:|
| country×month (the published headline) | +0.0636 | **5.26** | +0.0285 | 1.37 | 330,667 |
| country×month + industry×month | +0.0243 | **1.73** | -0.0159 | -0.79 | 332,192 |
| … the same, in **local currency** | +0.0306 | **2.16** | -0.0044 | -0.22 | 330,514 |
| — 1996–2004 | +0.0295 | 1.00 | | | |
| — 2005–2014 | +0.0352 | 1.43 | | | |
| — 2015–2024 | +0.0088 | 0.48 | | | |

**And one perturbation not in this table takes it further down.** Dropping
capitalisation from both the returns and the signal — equal weights, the one
choice immune to every capitalisation defect in the panel — puts the two-way
`foi_do` at **+0.0109, t 0.78**. It is a diagnostic rather than a reported
specification and is not swept, for the reason given where it is reported, but
a reader looking at this table should have it: see [What the headline does not
depend on](#what-the-headline-does-not-depend-on--and-a-robustness-check-that-was-not-one).

**In dollars nothing here is significant, and that is not a bandwidth
artefact**: across the seven Newey-West lags the sweep covers, the dollar
two-way `foi_do` t-statistic ranges from **1.63 to 1.79**. In local currency
the same specification runs **2.09 to 2.18** on the same grid — above the line
at every bandwidth. The two ranges do not overlap, which is why the headline
calls the question unresolved rather than answered in either direction. An
earlier version of this paragraph read "nothing is significant anywhere",
written when the dollar arm was the only one that existed. The artefact is
`results/variants/l1_given_l0__country_fe=True__industry_fe=True.json`,
`run_study.ps1` produces it, `nw_lag_sweep.py` sweeps it, `multiple_testing.py`
counts it in the family, and check [11] requires it.

**Where the predictive content actually sits — measured, not asserted.**
`src/study/signal_decomposition.py` splits `foi_do`, within each month, into
four pieces that sum back to it exactly (reconstruction error 1.7e-16): a
grand mean, what the signal has in common with every cell in its **industry**
whatever country it is in, what it has in common with every cell in its
**country**, and the **cell-specific residual** — *this* country's chemicals
and *its* particular foreign customers, which is the only piece a
production-network claim can rest on. All three go into one cross-section,
with an intercept and no fixed effect, because a country effect would
annihilate the country piece and an industry effect the industry piece:

| piece of `foi_do` | share of its variance | coefficient | t |
|---|---:|---:|---:|
| industry component | 28.6% | +0.16898 | **6.25** |
| country component | 30.3% | +0.05966 | 0.96 |
| **cell-specific residual** | **41.1%** | +0.02123 | **1.54** |

**The cell-specific residual is the largest piece by variance and carries
none of the prediction.** It is not that the network-specific part is too
small to detect — it is the biggest of the three and its t is 1.54. What
predicts is the part common to an industry across countries, which is a global
cross-industry lead-lag — Menzly–Ozbaş, Hong–Torous–Valkanov, Cohen–Frazzini
territory — and this repository is not the first to find it.

That sentence was in this README for several hours as an assertion with
nothing behind it, taken from an audit and written down as settled. It is the
defect class this repository exists to catch, committed by the repository
itself. The module now decides it, prints its own verdict, and README quotes
the artefact rather than a memory of it.

**What the decomposition does not settle.** It is an accounting identity, not
an identification strategy: it says *where* the predicting variance sits, not
what generates it. A cell residual that had predicted would still have faced
the currency and product-market-similarity alternatives listed as open below.

**The rebuttal, and why it is not enough.** An industry×month fixed effect on
46 industries is a strong control, and if the network operates *by* moving
whole global sectors then absorbing the sector removes the mechanism rather
than the confound. That argument is real, and it is also a different paper: it
is a claim about the network moving sectors, not about the network adding
something *given* sector, which is the question this repository set out to
ask and put in its own title. Both numbers are reported, and each says what it
conditions on.

**And the study's own cost model already contained this.** `cost_model.py`
builds a `country_industry` book — alternately demeaned within country, then
within industry, the portfolio analogue of the two-way regression — and it has
a gross t of 1.68, a Sharpe of 0.32 and a break-even of 2.8 basis points, and
is negative at every cost tested. Two estimators sharing nothing but the data
agreed, and the README presented the pair as a *bracket* — "3 to 13 basis
points" — when one end of it neutralises country only and the other neutralises
both. That was not a bracket. It was the answer, next to a looser number, read
as a range.

### The asymmetry the paper claimed and never tested

The headline sentence was *the customer channel is real and the supplier
channel is not, and that asymmetry is the finding*. It was established by
printing `foi_do` at t = 5.3 beside `foi_up` at t = 1.4. A difference between
a significant coefficient and an insignificant one is not a significant
difference, and the test was never run.

The right object is the **per-month difference** β_do(t) − β_up(t), averaged
over the sample and given the same Newey-West treatment as any other
Fama-MacBeth mean. Differencing inside each cross-section matters: `foi_up`
and `foi_do` are built from the same rows, so their monthly betas move
together, and the difference of two separately-computed standard errors is not
the standard error of the difference.

It is now a field — `channel_contrasts` — written by
`src/study/estimate_l1_given_l0.py` into every artefact it produces, and check
[11] requires it of every specification. Newey-West at lag 3:

| specification | β_do − β_up | t |
|---|---:|---:|
| no fixed effect | +0.0125 | 0.43 |
| country × month | +0.0350 | 1.53 |
| country × month, with `dom` and `fsi` | +0.0236 | 0.90 |
| stale-price screen 0.25 | +0.0132 | 0.44 |
| country × month, stale-price screen 0.25 | +0.0302 | 1.24 |
| country × month **+ industry × month** | +0.0403 | 1.58 |
| country × month, Brazil excluded | +0.0381 | 1.68 |

**The asymmetry is not distinguishable from zero in any of them.** The last
row is the Brazil-excluded run, which `check_repo.py` classes as a diagnostic
rather than a reported specification; it is in the table because it is the
largest t in it, at 1.68, and leaving out the least favourable row would be
the wrong kind of tidiness. The specification the paper leads with gives
1.53. Every economic story the repository told about the split — an
order book being visible to a firm before it is visible in its price, a cost
base less so — was an explanation for a contrast the data cannot resolve.

Note what this does *not* say. It does not say the two channels are equal; a
test that fails to reject is not a demonstration of the null, and with a
standard error of about 0.023 this design would miss a true difference of
0.03 more often than not. It says the study never had the evidence for the
sentence it led with, and that the honest version of the finding is *the
customer channel is the one that predicts, and the data cannot resolve whether
it predicts better than the supplier channel.*

**And the other two channels, in the one specification that carries them.**
`channel_contrasts` is computed for every up/down pair in the design, not just
for `foi`, so the `dom`+`fsi` run also reports **+0.0047 (t 0.34)** for the
domestic channel and **+0.0249 (t 1.82)** for foreign-same-industry. The
second is the largest contrast anywhere in this repository and it is still
short of 1.96. It is quoted here for the same reason the Brazil row is in the
table above: the number that comes closest to rescuing the claim is the one a
reader is entitled to see.

Reported for the first time in REV-013; the earlier revisions printed the two
coefficients side by side and left the comparison to the reader, which is
where every version of this mistake starts. DEF-099.

### Is it a currency effect? — the confound aligned with the treatment

Every number above is in US dollars, and that is not a neutral choice. A
cell's own-country FX move is absorbed exactly by the country×month effect —
every cell in a country shares a currency, so the group mean removes it. What
is **not** absorbed is the *lagged FX moves of a cell's partner countries*,
and those are precisely what `foi_do(t−1)` is built from: a linkage-weighted
average of foreign cells' returns, each denominated in its own currency.
Customer mixes differ across industries inside a country, so that basket
differs across cells *within* a country-month and survives the fixed effect.

A pure FX-exposure story therefore predicts a positive `foi_do` with no
production-network content at all — and it predicts the *direction* too, since
a firm invoices in its customers' currency. [DEF-062](APPENDIX_process.md)
named currency "a confound aligned with the treatment" and said the switch was
built "where it can be switched and compared."

**It was switched in REV-006 and could not be compared until REV-013,** because
no downstream module could read the panel that switch wrote.
`build_cell_returns.py --numeraire local` existed and worked; the signal
builder and the estimator both opened the default panel at a fixed path. Four
revisions of the defect log described a sensitivity that was not runnable.

**The trap, and why the obvious comparison is worthless.** The local-currency
panel is not the USD panel with the currency removed — a firm with no
`ret_local` is dropped, so it holds 508,118 cell-months against 509,938. Run
the two side by side and a coefficient that moves has two explanations: the FX
content did some of the work, or the cell-months in one panel and not the
other did. `src/study/numeraire_comparison.py` intersects the two keyed builds
and re-estimates **both on the shared rows** — same cells, same months, one
difference. It is the discipline `same_sample_decomposition.py` already
applies to `dom` and `fsi`.

| `foi_do`, on the rows both fits use | USD | local currency | change | rows |
|---|---:|---:|---:|---:|
| country × month | +0.0605 (t 5.02) | +0.0679 (t 5.37) | **+12.2%** | 328,988 |
| country × month **+ industry × month** | +0.0223 (**t 1.62**) | +0.0306 (**t 2.16**) | **+37.2%** | 330,514 |

*The two row counts differ and the difference is not a typo.* 330,514
cell-months intersect the two panels; the country×month effect then drops
country-months holding a single cell, because a fixed effect with one
observation in a group annihilates it. The module records each regime's own
`usd_same_obs` rather than one `n_common` for both, and an earlier version of
this section quoted the intersection as though both fits had used it.
**The confound runs backwards.** Stripping the currency out of both the
returns and the signal makes the coefficient *larger*, not smaller, under both
controls. Whatever `foi_do` is measuring, the partner-currency basket embedded
in it was adding variance that does not predict — noise, not the signal.

**And the dispersion says the same thing, which matters because the other
perturbation in this file does not.** The within-month cross-sectional
dispersion of `foi_do` falls from 0.02061 in dollars to **0.01924** in local
currency: a *smaller* regressor spread carrying a *larger* coefficient, which
is the opposite of what adding noise to a regressor does. The equal-weighted
arm moves the other way on both — more spread, less coefficient — which is
why this section reads its result as a confound removed and that one does not
claim to know. Both numbers are `signal_dispersion` fields; neither is typed.

**And under the two-way effect it crosses the line.** 1.62 in dollars, 2.16 in
local currency, on identical rows. The bandwidth sweep says that is not an
artefact of the Newey-West lag: the local estimate is **2.09 to 2.18 across
all seven bandwidths** and the dollar estimate **1.63 to 1.79** — neither
crosses the other's range anywhere on the grid.

**What this does and does not license.** It does not license "the network
effect is real": removing one alternative leaves the others where they were,
and the product-market-similarity story ([TNIC](#what-a-referee-would-object-to-before-they-say-anything-else))
is untouched. It does not license "0.0306" as the answer either — that is one
specification, marginally over a threshold, in a family that now runs to 512
tests. What it licenses is the statement in the headline: **the two-way result
is on the boundary, and which side it falls depends on a measurement choice
that had never been varied.** A study that had reported only the dollar number
would have been reporting a choice as a finding.

`foi_up` moves the same way and stays insignificant: +0.0317 (t 1.53) in
dollars against +0.0383 (t 1.94) in local currency under the country effect,
and negative under the two-way effect in both.

Both arms, the full-sample rows and the shared-sample rows are in
`results/numeraire_comparison.json`; the module writes its own `verdict` field
so the sentences here move when the numbers do.

### Is it product-market similarity? — and 388 MB that cannot say

The standard alternative to a production-network result is that the linkage
weights proxy for **product-market similarity**: firms that trade with each
other make related things, related firms comove, and the input-output table is
picking that up. Hoberg-Phillips **TNIC** is the instrument the literature
uses — pairwise similarity scored from the text of 10-K product descriptions.

This repository fetched 388 MB of it in REV-002. **No module read a byte of it
until REV-013.**

**And the first thing reading it establishes is that it cannot answer the
question it was fetched for.** TNIC is built from 10-K filings, so it sees US
registrants. `foi_do` is by construction the *foreign, cross-industry* channel
— cells in a **different country and a different industry**. The two objects
barely intersect, and `src/study/tnic_horse_race.py` measures by how little
*before* it estimates anything:

| | |
|---|---:|
| study firms with a cell | 56,941 |
| of those, visible to TNIC-3 | **13,230** (23.2%) |
| of those covered firms, US | 12,875 (97.3%) |
| TNIC density of a **US** cell, mean | **60.3%** |
| TNIC density of a **non-US** cell, mean | **1.20%** |

*Those four rows were computed the wrong way in REV-013 and read 15,398
(27.0%), 14,987, 70.3% and 1.15%.* TNIC-3 runs 1989–2023 and contains a
self-pair for every firm in every year; the first version counted **every
gvkey anywhere in the file**, self-pairs included, against a study that starts
in 1996. That admits firms TNIC saw only in years this panel does not cover
and firms it never paired with anyone, and it inflates coverage — the
direction that makes the instrument look more able to answer the question than
it is. The module now counts a gvkey only if it appears in a **non-self pair
in a year the study uses**: 19,162 distinct gvkeys in the file, **16,214** on
that basis.

And the decisive one — every TNIC cell-pair, classified the way `foi_do`
classifies its own edges:

| TNIC cell-pair weight | share |
|---|---:|
| same country, cross industry | 66.7% |
| cross country, **same** industry | 29.8% |
| **cross country, cross industry** — the only kind `foi_do` uses | **3.5%** |

**Three and a half per cent.** A horse race between `foi_do` and a TNIC
control would be a race against a control that is nearly empty on exactly the
pairs the signal is built from. The module refuses to call such a race
decisive, and `can_test_foi_do: false` is a field in the artefact rather than
a sentence in this file.

**What TNIC can test, it does.** On the cells where its coverage is real — 46
cells in the median month, 335 months, essentially the 48 US cells — it builds
`tnic_lag`, the similarity-weighted lagged return of a cell's rivals,
normalised like every other channel here, and puts it in the same
cross-section on the **same 15,644 cell-months** with and without:

| US-covered cells, same rows | `foi_do` | `tnic_lag` |
|---|---:|---:|
| without the rival return | +0.1130 (t 2.65) | — |
| with it | +0.1121 (t 2.57) | +0.0548 (t 2.02) |
| | **−0.8%** | |

The similarity signal is **real** — t 2.02 on its own — and it takes
essentially nothing from the customer channel: eight tenths of one per cent.
Halving the coverage bar to 10% admits 1,956 more cell-months and gives the
same answer for `foi_do`, −0.4%; `tnic_lag` itself falls to +0.0436 (**t
1.62**) there, which is what a thinner coverage bar should do to a signal
measured on thinner cells and is reported rather than read as a second
result.

**Read the limits with the result.** `foi_do` is 0.113 on this subsample
against 0.064 on the full one, so US cells are a high-signal slice, not a
representative one; 46 cells in the median month is thin, and this file has a
whole section on how thin that is. And the finding is *not* "similarity does
not explain the customer effect." It is: **on the only cells where similarity
can be measured, controlling for it does not move the customer coefficient —
and on the foreign links that carry the result, no database in this repository
can measure similarity at all.** That gap is the finding rather than a caveat
on it, and it is the honest answer to a referee who asks for TNIC.

**And a second look-ahead, in the module written to answer an objection.**
The per-cell TNIC density that decides whether a cell-month's `tnic_lag`
counts as a measurement was computed once, from the file's **last** year, and
applied to every month — a whole-sample statistic deciding whether a 1998
cell-month was admissible. That is the same defect this file measures and
reports for the static industry classification, reintroduced by a robustness
check. Density is computed per year now and each month is gated on its own
year's value; the numbers above are post-fix.

The one-year lag is deliberate: a TNIC snapshot for year Y is built from 10-Ks
filed *during* Y, so applying it to months in Y would let a December filing
inform a January return. `--tnic-lag` carries it, the same convention
`build_network_signal.py` applies to ICIO.

### Is it a crisis effect?

The reading that would cost this paper most of its interest is that the
linkage weights identify nothing except which cells fell together in a handful
of stressed months — so the coefficient is an average dominated by crises and
the "network" is a proxy for global risk-on/risk-off. `by_period` does not
answer it: its three blocks are 107, 120 and 120 months long and each contains
a crisis.

`src/study/crisis_conditioning.py` answers it, and **every comparison below is
a differenced test with its own standard error, not two rows read against each
other.** That is not a stylistic choice. The section immediately above is
about a claim this study made for five revisions on exactly that evidence, and
the first version of this module made the same mistake four days later —
printing the two tables and concluding by eye. What is reported is the
coefficient on a dummy, with the standard error *of the difference*.

**The pre-observable split.** Rank each month by the cross-sectional
dispersion of cell returns in the *previous* month — a stress proxy an
investor knows at the formation date.

| quintile of *lagged* dispersion | country × month | + industry × month |
|---|---:|---:|
| Q1 (calmest) | +0.033 (t 1.16) | +0.004 (t 0.12) |
| Q2 | +0.114 (t 4.17) | +0.082 (t 2.63) |
| Q3 | +0.018 (t 0.66) | −0.019 (t −0.57) |
| Q4 | +0.044 (t 1.89) | −0.031 (t −1.29) |
| Q5 (most stressed) | +0.109 (t 4.74) | +0.084 (t 3.10) |
| **Q5 − Q1, differenced** | **+0.076 (t 2.05)** | +0.080 (t 1.76) |
| **slope per s.d., differenced** | +0.008 (t 0.78) | +0.008 (t 0.71) |

The quintile *boundaries* are full-sample order statistics, so this table
describes the sample rather than a rule that could have been run in 1998; the
slope regression carries no such problem and its t is invariant to the
standardisation.

Two things are true here at once and both are reported. The **slope** finds
nothing — but its 95% interval is [−0.012, +0.028] per standard deviation, and
Q1 to Q5 spans 2.44 standard deviations, so that interval admits a
stress-scaling of up to **+0.068 — larger than the entire pooled coefficient**.
**This design cannot distinguish "no stress effect" from "all of it is
stress."** Meanwhile the **extremes**, differenced properly, *do* differ under
the country effect (+0.076, t 2.05). The relation is non-monotone — Q2 is as
high as Q5 — which is exactly why a straight line through it finds nothing.

**The hindsight split.** Drop five named windows — Asia 1997–98, the dot-com
bust, the GFC, the euro sovereign episode, COVID; 104 of 347 months — and
re-estimate. Their dates were chosen knowing what happened, so this is *not* a
tradable rule.

| | months | country × month | + industry × month |
|---|---:|---:|---:|
| pooled | 347 | +0.0636 (t 5.26) | +0.0243 (t 1.73) |
| excluding named windows | 243 | +0.0461 (t 3.33) | **+0.0090 (t 0.54)** |
| named windows only | 104 | +0.1042 (t 4.72) | +0.0602 (t 2.49) |
| **crisis − calm, differenced** | 347 | **+0.0581 (t 2.22)** | +0.0513 (t 1.75) |
| **… holding the post-2016 era constant** | 347 | +0.0349 (t 1.21) | +0.0497 (t 1.52) |

**And here is the confound, which this repository found in its own break
test.** `break_test.json` locates a structural break in this same monthly beta
series at **2016-02** — mean 0.0867 before, 0.0116 after — and **99 of the 104
named crisis months fall before it.** A full-sample crisis contrast is
therefore substantially a contrast between the two *eras* the break test
already identified. Put the era in the regression and the crisis premium falls
from +0.058 (t 2.22) to **+0.035 (t 1.21)** and stops being significant. The
module reads the break month out of `break_test.json` rather than hard-coding
it, so if that break ever moves, this split moves with it.

**What this does and does not settle.** Under the country effect the
coefficient is genuinely larger inside the named crises, and most of that is
*when the crises fell*, not *that they were crises*. Under the two-way effect
nothing here is significant at all — including the coefficient itself outside
the crisis windows, at t 0.54. And the pre-observable interval is wide enough
that a stress effect the size of the whole result is not excluded. The honest
summary is that the crisis objection is **not sustained on this evidence and
not refuted by it**, and that what is left of the two-way estimate sits inside
the months a sceptic would name.

**The control.** `--component foi_up` runs the whole thing on the channel the
study rejects (`results/variants/crisis_conditioning__component=foi_up.json`,
runner step 18). It is null everywhere: slope t 1.34 and 0.29, crisis−calm
t 0.87 and 0.28, and the coefficient itself insignificant in every split. A
conditioning procedure that manufactured structure would have manufactured it
there too.

**A standard error that had to be got right.** Deleting 104 months in five
interior blocks leaves five splice points, and the Q5-vs-Q1 subset is two
scattered quintiles. An ordinary HAC pairs observations at *array* distance 3
rather than *calendar* distance 3 — treating months years apart as adjacent.
Every estimator in this module forms its products by calendar distance
instead. On a series with no holes the two are identical term for term, and
the module asserts that against the standard estimator on the pooled series
before it reports anything. It moves the excluding-crises t from 3.29 to 3.33
and the quintile t-statistics by up to 0.36. And the reason it is not
negligible: **stressed months cluster in time.** Q5 contains 115 pairs within
three months of each other — an unbroken run through 1998 and another through
the GFC — against 56 in Q3. The per-bin counts are in the artefact.

**One limit worth naming.** Every number in this section is computed on the
**dollar** panel, because it was written before the local-currency arm
existed. Under the two-way effect that is the specification which does *not*
clear 1.96 (t 1.73), so "what survives sits inside the crisis windows" is a
statement about the dollar arm. Whether the local-currency estimate — t 2.16
pooled — behaves the same way outside the named windows is **not answered
here**, and it is the obvious next thing to run. It is listed rather than
quietly left, because a section that reports on one arm while the headline
turns on two is exactly the asymmetry [REV-013
§10](APPENDIX_process.md) was written about.

Both splits, both controls and the contrasts are in
`results/crisis_conditioning.json`, and the module writes its own `verdict`
field so that the sentence in this file moves when the numbers do.

### What a referee would object to, before they say anything else

These are not caveats added for form. Each was raised by an audit pointed at
the estimators rather than at the prose, and each would be the first question
in a seminar. Four of them are now **closed** and two more are **answered
without being settled**, by artefacts a reader can open;
they are kept here, with what closing them cost, because a limitations section
that quietly deletes the items it fixed teaches a reader nothing about how the
rest of it should be read.

**CLOSED — the Newey-West lag was 3 everywhere and was never varied.**
`results/nw_lag_sweep.json` now varies it: every published t-statistic, at
Bartlett lags 0, 1, 3, 5, 6, 8, and the Newey-West (1994) rule
4(T/100)^(2/9) recomputed per subsample. That is **456 t-statistics** over
seven bandwidths each, across the **eight** reported specifications.

**The country-effect result does not move**: `foi_do` at the one-month horizon
over the full sample is significant at every bandwidth in the **six**
specifications that PROXY sector, |t| between 2.99 and 5.41. In the **two**
that absorb it the range is **1.63 to 2.18** — which straddles 1.96, because
those two are the dollar and local-currency arms of the specification the
headline says is unresolved. Neither crosses into the other's range anywhere
on the grid: dollar runs 1.63–1.79 and local 2.09–2.18.

`foi_up` is insignificant at every bandwidth in seven of the eight; the
exception is the local-currency country-effect arm, where it reaches **2.10**
at one lag against 1.94 at the published one. **35 verdicts** change somewhere
on the grid. Three of the 35 are full-sample
one-month cells rather than a decade, a horizon or a control — `own_lag` in
the no-fixed-effect specification, `fsi_up` in the dom+fsi one, and that
`foi_up` in the local-currency arm. An earlier version of this paragraph said
every flip was in a decade, a longer horizon or a control; adding the
local-currency arm made that false, and it is corrected rather than deleted.
The artefact lists them all, whether they help or hurt. The objection was right that the
bandwidth was unexamined; it turned out not to be load-bearing, and that
sentence is only worth writing because the check was run.

**CLOSED — the break test's two bootstraps imposed their nulls by different
rules.** `shape_pvalue` resampled residuals from the fitted trend, which
imposes the null correctly; `break_pvalue` block-bootstrapped the **raw**
coefficient series, which still contains the break, so every draw glued
together blocks from two different regimes and the reference distribution was
generated by a process that contained the thing being tested for.
`break_pvalue` now resamples the residuals of the fitted **break** model —
the same discipline its own companion had all along. The sup-Wald p-value
moves from **0.057 to 0.024**.

That is a real change to a published number, so the procedure is now measured
rather than asserted. `size_power_check` runs the whole test 400 times on data
whose answer is known. Under an AR(1) with no break it rejects **5.8%**
of the time at a nominal 5%; the old unimposed null rejected 2.5% — it
was conservative, and a conservative error is the kind that gets left in.
Against a step of the observed size the imposed null has **75%** power
against the old one's 61%. The imposed null is itself mildly
over-sized, so the observed p is also reported size-corrected against that
same simulation: **0.035**, and the old null size-corrects to
0.032 — the two agree once calibrated, which is the check on both.

**And the conclusion this does NOT change.** A break still does not beat a
trend: the shape test's p is 0.62, exactly where it was. The decline
is real and its shape is unresolved, which is what this section said before
and says now.

**And a premise that turned out to be false.** Every earlier version of
`break_test.py` justified its block bootstrap by asserting the monthly
coefficient series is "autocorrelated enough that the i.i.d. version would be
wrong anyway". Nothing had measured it. The size check now does: the
first-order autocorrelation of the no-break residuals is **-0.043**. The
bootstrap is kept, because a block bootstrap is valid whether or not there is
dependence — but it is insurance, not a correction for measured dependence,
and three places in the module that said otherwise now say this instead.

**CLOSED — the up/down asymmetry was asserted and never tested.** Five
revisions led with *the customer channel is real and the supplier channel is
not, and that asymmetry is the finding*, on the evidence of two coefficients
printed side by side. `channel_contrasts` in every `l1_given_l0` artefact now
tests it properly — the per-month difference, Newey-West on the difference —
and **it does not reach 1.96 in any of them** — 0.43 to 1.68 across the six
reported specifications and the Brazil-excluded diagnostic. The finding that survives is that `foi_do` predicts and `foi_up` does
not; the *contrast* between them is not resolvable in this data, and neither
is its absence. See [The asymmetry the paper claimed and never
tested](#the-asymmetry-the-paper-claimed-and-never-tested).

**ANSWERED AS FAR AS THE DATA ALLOWS — is it product-market similarity?**
`results/tnic_horse_race.json`. Adding a TNIC similarity-weighted rival return
moves `foi_do` by **−0.8%** on the same rows, and the rival return is itself
significant (t 2.02) — so the alternative is real and does not compete. But
only **3.5%** of TNIC's cell-pair weight is cross-country *and*
cross-industry, which is the only kind of pair `foi_do` uses, so this tests
the objection on US cells and **not** on the foreign links that carry the
result. Listed as answered-as-far-as-possible rather than closed, because the
honest statement is that the instrument does not reach. See [Is it
product-market similarity?](#is-it-product-market-similarity--and-388-mb-that-cannot-say).

**CLOSED — is the effect just a currency exposure?** The single alternative
aligned with the treatment, and the one this repository's own defect log had
been describing as testable-but-untested for four revisions. Rebuilding the
returns *and* the signal in local currency and re-estimating on the rows both
fits share, the coefficient **grows** — 12.2% under the country effect (on
328,988 shared cell-months) and 37.2% under the two-way one (on 330,514) — and
crosses 1.96 under the latter. The two counts differ because the country
effect drops singleton country-months from both arms; the module writes each
regime's own `usd_same_obs`, and quoting one figure for both was this file
reading a `n_common` that neither fit used. The FX component
was noise, not the signal. See [Is it a currency
effect?](#is-it-a-currency-effect--the-confound-aligned-with-the-treatment).

**ANSWERED, NOT CLOSED — is it just a crisis effect?**
`results/crisis_conditioning.json` runs both splits, every comparison
differenced. The effect *is* larger inside the named crisis windows (+0.058,
t 2.22 under the country effect) — but 99 of those 104 months precede the
2016-02 break this repository's own `break_test.json` found, and holding the
era constant drops the crisis premium to +0.035 (t 1.21). The pre-observable
stress proxy finds no slope (t 0.78), and its interval is wide enough to admit
a stress effect larger than the whole result, so the null is not established
either. Under the two-way effect nothing here is significant, the coefficient
included (t 0.54 outside the windows). **This one is listed as answered rather
than closed because the honest answer is that the data does not resolve it.** See [Is it a
crisis effect?](#is-it-a-crisis-effect).

**The dilution control has almost no power in the period that carries the
result.** Core cells hold 59,489 of 64,577 cell-months in 1996–2004, so each
"random" draw is 92% of that period and the band it produces is close to the
full-sample estimate. `mean_overlap_with_core: 0.921` is in the artefact and the
module prints it. The test is honest about being weak there; it is still weak
there, and 1996–2004 is where the customer channel is largest.

**The specification a reader opens first is not the one the study reports.**
`results/l1_given_l0.json` is the lagged-country-return specification; the
headline is `results/variants/l1_given_l0__country_fe=True.json`. The control
each was estimated under is recorded inside the file (`country_fe`) rather than
inferred, which fixes the ambiguity and not the naming.

**And a class of defect nothing here can catch.** Every control in this
repository answers *is what is written true?* Not one answers *is what is
missing important?* Three of the findings above were exactly that — a
stale-price sensitivity never run for the headline control, a coverage curve
drawn for the channel the study rejects rather than the one it reports, and a
cost section with no net return in it — and all three passed the gate,
the test suite, the mutation sweep and the rule-deletion sweep for four rounds.
The counts are in **The controls** below and are checked rather than typed. See
[REV-012 §13](APPENDIX_process.md).

### What the headline does not depend on — and a robustness check that was not one

`panel_forensics.py` found Brazilian capitalisations wrong by a factor of
order 100 before 2016-06, and this file has carried a sensitivity for it ever
since: `--exclude-country BRA`, which moves the country-effect coefficient
from 0.0636 (t 5.26) to 0.0646 (t 5.33).

**That check did not remove the defect from the channel the forensics names.**
The disclosure says the error "inflates the VALUE-WEIGHTED industry control".
`--exclude-country` filters the cell and country portfolios — and it cannot
filter the industry ones, because those are pooled *across* countries inside
`build_cell_returns.py` and reach the estimator as one number per
industry-month. So under `--country-fe`, where `industry_lag` is a regressor,
the Brazil-excluded run still carried Brazilian weights in its sector control.
The estimator now prints that when the flag is used, and records
`exclusion.leaves` in the artefact — nested rather than three sibling keys,
because three would have taken that artefact one past check [2]'s
roster-shape limit.

**Under the two-way effect that leak closes. A larger one stays open, and
this file said otherwise for a revision.** The design half is true:
`L0_PREFIX[(country_fe=True, industry_fe=True)]` is `["own_lag"]`, so there is
no `industry_lag` for a cross-country value weight to enter. What was written
here — *the exclusion is complete* — does not follow from it, and it is wrong
in the direction that flatters the check.

`--exclude-country` filters the **left-hand side**. It never reaches the
**regressor**. `foi_up` and `foi_do` are read from `network_signal.csv.gz`,
which `build_network_signal.py` builds once over the whole panel and which has
no exclusion flag at all — so every surviving cell's linked return still
sources from the excluded country's cells, in every specification, under every
combination of flags in the estimator. Excluding Brazil removes Brazilian
cells from the thing being explained and leaves Brazilian returns inside the
thing doing the explaining.

**And the residue is not obviously second-order,** because this repository's
own measurement rules out the reading that would make it so. Brazil's share of
world capitalisation *declines* across the sample rather than sitting flat and
stepping, so the defect is in a shrinking subset of securities rather than
uniform across the country — which means it does **not** cancel inside a
value-weighted cell average, and that average is exactly what produces the
`ret_vw` of every Brazilian source cell feeding `foi_do`. The same measurement
that ruled out a single rescaling repair rules out assuming the leak is small.

So the sensitivity answers a narrower question than the heading claimed:
*what happens when the damaged cells stop being the dependent variable?* The
coefficient does not fall in either column — 0.0636 → 0.0646 under the country
effect, 0.0243 → 0.0265 under the two-way one. It does not answer whether
those cells matter as **sources**, and nothing in this module can — the test for that is
an exclusion inside the signal build, which is not implemented and is not
claimed. `exclusion.leaves` in the artefact now carries the signal entry
**unconditionally**; the version that emitted `[]` under `--industry-fe` was
certified by the gate as a disclosure, which is what a disclosure check does
when the thing it reads is written by the same belief it is meant to test.

**And the assumption-free test is to stop using capitalisation at all.** The
panel carries an equal-weighted return beside the value-weighted one, and
until REV-013 nothing had ever estimated on it. Equal weights are immune to
*every* capitalisation defect in the panel at once — the Brazilian units
error, the 3,708 cap-return identity violations, the tiny per-firm caps.

**REV-013 published that test and did not run it.** `--weighting ew` selected
`ret_ew` for the **left-hand side** and left the regressor pointing at
`network_signal.csv.gz`, which is built from **value-weighted** source
returns. The equal-weighted arm regressed an equal-weighted dependent variable
on a value-weighted signal, and this file called the result proof that the
finding "uses no capitalisation." Two of its three words were wrong. The
numbers it published — **+0.0512 (t 4.41)** and **+0.0214 (t 1.58)** — are
withdrawn, and are printed here rather than deleted.

`build_network_signal.py` has taken `--weighting` all along and routes its
output through the same variant-path function, so the file that was needed
existed to be asked for and nothing asked. It has now been built
(`network_signal__weighting=ew.csv.gz`, 1,086,312 cell-months), and both arms
re-estimated with equal weights on **both** sides:

| `foi_do` | country × month | **+ industry × month** |
|---|---:|---:|
| value-weighted (headline) | +0.0636 (t 5.26) | +0.0243 (t 1.73) |
| **equal-weighted, both sides** | +0.0375 (**t 3.04**) | +0.0109 (**t 0.78**) |
| Brazil excluded | +0.0646 (t 5.33) | +0.0265 (t 1.87) |
| local currency | +0.0679 (t 5.37) | +0.0306 (t 2.16) |

*Each row is its own full sample, so read the columns as four answers to the
same question rather than as differences on fixed rows.* The equal-weighted
rows are one observation from the headline's; the local-currency rows are
about 1,700 short, and the same-rows version of that comparison — the one that
holds the sample fixed — is in [Is it a currency
effect?](#is-it-a-currency-effect--the-confound-aligned-with-the-treatment).

**This is a real sensitivity, and the defective run had hidden it.** Removing
capitalisation from both sides costs the country-effect coefficient 41% of its
size and takes t from 5.26 to 3.04. Under the two-way effect it takes the
estimate to **0.0109, t 0.78** — not a boundary case, an absence. The
perturbation is like-for-like rather than a change of sample: 330,668 against
330,667 observations under the country effect and 332,193 against 332,192
under the two-way one, one row apart in each.

**Two readings, and this study cannot separate them.** One: value weights are
loading the result onto large firms, and a capitalisation-free estimate is the
honest one, in which case the two-way column was never significant. Two: the
equal-weighted signal is a noisier measurement of the same network — small
firms trade less synchronously and carry more idiosyncratic return — and
classical errors-in-variables attenuates a coefficient toward zero while
*raising* the regressor's observed variance. The within-month cross-sectional
dispersion of `foi_do` moves from **0.02061** value-weighted to **0.02127**
equal-weighted — which is the direction attenuation predicts, and therefore
evidence for neither reading. Treating the gap as pure classical noise implies
a reliability ratio near 0.94, which would move 0.0636 to about 0.0597 —
roughly a seventh of the
observed fall to 0.0375 — but that arithmetic assumes the two signals are one
object measured twice, and they are not: equal weights are a different
estimand, not a noisy copy. **The reading is left open because the data does
not close it** — but the currency perturbation, whose dispersion moves the
*other* way, shows that "the dispersion moved, so it is attenuation" is not
available as a general excuse.

**What this does to the straddle.** The previous version of this section said
four perturbations of the two-way estimate landed within 0.6 of each other,
two on each side of 1.96. They do not. They run **0.78, 1.73, 1.87, 2.16** —
a spread of 1.4, with the capitalisation-free arm well below the line and the
currency-free arm above it. The conclusion the headline draws is unchanged and
is drawn more strongly: the question is **not resolved at the 5% level**, and
the two measurement choices nobody had varied move it in opposite directions.

`foi_up` still moves qualitatively: insignificant throughout under value
weights (t 1.37 under the country effect), it reaches **+0.0347, t 2.20**
equal-weighted. A supplier channel visible only when large firms stop
dominating the average is a different claim from the one this study makes, and
it is not made here — one specification, and the two-way column puts `foi_up`
at −0.0161 (t −0.89).

**These four runs are diagnostics, not reported specifications**, and are not
in the bandwidth sweep. They exist to show what the headline does *not* depend
on — and, in the equal-weighted case, what it does. The specification they
perturb is swept; sweeping a demonstration of instability would be measuring
the stability of an instability. The reason is written into both rosters that
carry them.

### A defect in the data, found by looking at the data

Every control in this repository until REV-013 asked *is what is written
true?* — do the hashes match, do the counts agree, does the code do what its
comment says. **Not one of them looked at a number and asked whether it could
occur.** The first time anyone did, the answer was no.

**Brazil holds 84.6% of world equity market capitalisation in 1997-07.**
Brazilian country capitalisation peaks at $93.6 trillion — larger than
world GDP at the time — and the median Brazilian firm carries a $333bn
valuation for eighteen years before dropping by two orders of magnitude in
2016-06. It is a units defect in the vendor extract, most consistent with
per-1,000-share quoting, and it had passed the eleven gate checks that then
existed, 116 tests, 39
mutations and a rule-deletion sweep, because none of those instruments looks
at a value and asks whether it is possible.

**What it damages.** Value weights. Brazil holds more than half the weight in
6.5% of industry-months, so `industry_lag` — an L0 control — is substantially
the Brazilian stock market in the first half of the sample, and its
coefficient is understated. The measured size of the 2016 step is inflated
relative to an equal-weighted computation.

**What it does not damage, and this is a committed artefact rather than a
claim.** `results/variants/l1_given_l0__country_fe=True__exclude_country=BRA.json`
is the headline specification with every Brazilian cell dropped:

| | `foi_do` | t | `foi_up` | t | observations |
|---|---:|---:|---:|---:|---:|
| headline as published | 0.06356 | 5.26 | 0.02853 | 1.37 | 330,667 |
| Brazil excluded | 0.06463 | 5.33 | 0.02650 | 1.27 | 324,334 |

The result is very slightly **stronger** without the corrupted data. The
customer channel does not depend on the defect, and neither does the sign of
anything this study reports.

**The instrument is now standing.** `src/study/panel_forensics.py` runs as a
step of `run_study.ps1` and computes quantities with a knowable range —
country shares of world capitalisation, returns at or below −100%, negative
capitalisations, frozen cells, capitalisation/return identity violations,
component shares above one, fully-stale cell-months. It has three verdicts:
an **impossible** value fails with no acceptable count; a value in the
`DISCLOSED` roster is reported with the consequence written beside it; and
anything **undeclared**, or disclosed but *grown* past its recorded bound,
fails. The next units error, in the next vendor refresh, cannot pass the way
this one did.

**What it still cannot do.** It checks values against ranges a person wrote
down. A defect that produces plausible numbers is invisible to it — and the
Brazilian capitalisations were individually plausible for eighteen years,
because $333bn is a large company and not an impossible one. What made this
findable was the *ratio* to the rest of the panel, which is why most of the
checks are relative rather than absolute. That is a real limit, not a
formality.

**And one number in that roster comes from disagreement.** The independent
forensic pass that first raised the capitalisation/return identity violations
reported 630 of them and a 3.2× concentration in December. Re-measured under
the definition `panel_forensics.py` states — adjacent months, constant firm
count, a discrepancy above a factor of two — the count is 3,708 and
December's share is 8.6% against the 8.3% a flat calendar gives, which is
nothing. **Neither of the audit's two numbers survived.** The roster quotes
this module and writes the definition down precisely because two passes
disagreed, and the disagreement is recorded rather than resolved by picking
the more convenient number.

### How many tests were run before this one was reported

A t of 5.3 selected out of several hundred is not a t of 5.3 that was the only
test run, and until `results/multiple_testing.json` existed this README gave no
way to tell which it was.

The **primary test is named**: `foi_do`, one-month horizon, full sample,
coverage screen 0.25, under the country × month fixed effect. It was **not**
preregistered — nothing here was, and the fixed effect became the headline in
[OBS-016](APPENDIX_process.md) partly in response to what the data said. So the
family it was chosen from is enumerated instead, at five nested definitions,
and the headline p-value is reported against every one:

| family | tests | raw p | Holm p | BH q |
|---|---:|---:|---:|---:|
| F1 the primary test alone | 1 | 1.4e-07 | 1.4e-07 | 1.4e-07 |
| F2 the headline row of every specification | 16 | 1.4e-07 | 2.3e-06 | 1.1e-06 |
| F3 + every decade and horizon estimated | 96 | 1.4e-07 | 1.4e-05 | 6.9e-06 |
| F4 + the coverage-screen grid | 160 | 1.4e-07 | 2.3e-05 | 1.1e-05 |
| F5 + placebo channels and L0 controls | 512 | 1.4e-07 | 6.9e-05 | 2.5e-06 |

Holm is far too conservative here — these tests share almost all their data, so
charging 512 independent shots is charging for something that did not happen.
A **Romano-Wolf stepdown** with a block bootstrap over months, applied jointly
to all **62 hypotheses** that share one month set, is the calibrated
companion: the primary's adjusted p is **≤ 0.0005**, which is the resolution
floor of 2000 draws rather than a measurement. **25 of the 62** are
significant raw, **20** after adjustment.

**The two bracket rather than agree**, deliberately. Romano-Wolf is tighter but
runs on the narrower family — a stepdown needs one shared month set, which
excludes the decades and the longer horizons, and those are the marginal cells.
Holm over F5 runs on everything and over-charges. Clearing both is clearing the
bracket instead of one convenient point in it.

**What no family here contains, and this is the real limit.** Every family
above is a family of tests that were *computed*. The larger degrees of freedom
were never tests at all: the cell as the unit of observation, value weighting,
the two-firm minimum, total rather than direct requirements, the 2025 ICIO
edition, 1996 as the start. Each was settled once, by argument recorded in
[APPENDIX_process.md](APPENDIX_process.md), and no correction on this page
charges for any of them. This bounds the visible, countable kind of selection
only; the other kind is bounded by the process log and the reader's judgement
of it.

### The estimators, computed a second time by a different route

Six audit rounds all had the same shape — one reader, reading the same object.
That cannot find a wrong *formula*, because a wrong formula reads exactly like
a right one. `tests/verify_estimators.py` is the instrument that can, and it
reports **20 passing, 0 failing** at three declared levels of
independence:

- **third party** — `statsmodels` computes the fixed-effect regression, the
  HAC standard error, the HAC *regression* behind every contrast in the crisis
  module, and the Holm and Benjamini-Hochberg corrections. If it is absent
  those legs print SKIP, never PASS — and for four days one of them printed
  FAIL instead, because the three-state handling had been applied to the
  cross-check loop and the leg that could skip was added to the other one.
  A machine without `statsmodels` got a red build and an artefact saying 18
  passing against this file's 20. Both loops carry it now.
- **a different route, same author** — the fixed effect by country *dummies*
  rather than within-group demeaning (Frisch-Waugh-Lovell says they must
  agree); sup-Wald by prefix sums rather than 243 slices; Newey-West by
  `np.correlate`; the break-even straight from the emitted monthly rows.
- **known answers** — data generated with a truth chosen in advance. A planted
  slope recovered through the fixed effect, and again through the *two-way*
  effect; the *same* data without each one contaminated, so both controls are
  shown to be load-bearing; a planted break located; Newey-West at lag 0 equal
  to the closed-form i.i.d. standard error; and the crisis module's
  calendar-distance HAC shown both to *equal* the ordinary estimator on a
  series with no holes and to *differ* from it once a hole is cut — a
  correction that never differs from what it corrects is not doing anything.

The headline regression agrees with the third-party route to **5.6e-17** on the
coefficients and **6.2e-15** on the t-statistics, over the same 347 months and
the same 330,667 observations. The 11 known-answer cases need no data at all,
so they run inside the gate-enforced test suite on any clean clone.

**These three numbers used to be 14, 0 and "six", and two of them were
wrong** — the artefact said 17 and 8 — because a count written into prose
drifts and nothing was reading it. That is DEF-055's finding, applied one
document over, four rounds later, and it was not an isolated case: the same
audit found the break-test table reporting pre-correction p-values *two
sections above* a paragraph giving the corrected one, and a withdrawn
coefficient quoted as current four sections from where it was withdrawn.

**Check [8] now reads a roster of numbers straight out of this file's prose
and compares each to the artefact field it came from** — the count is printed
by the command, not written down here, because it has already drifted twice
(19 to 23 to 28) as arms were added — the three estimator
counts, the imposed-null p-value in all four rows of the break-test table
plus the unimposed one for the row the study leads with, both headline
coefficients and their t-statistics, six of the crisis section's load-bearing
cells, and the channel contrast. It does **not** yet read that table's sup-W
statistics, break dates, before→after means or shape p-values: those appear
in the regexes only as literal anchors, so a change to one of them makes the
pattern stop matching, which fails — but it is a weaker guarantee than a
comparison, and the difference is stated rather than left to be assumed. A claim reworded into a shape the pattern cannot parse *fails*
rather than silently dropping out of the count, because that is how the
inventory paragraph stopped being checked in REV-012. The roster is
`DOCUMENTED_NUMBERS` in `src/check_repo.py`; extending it is one line per
number.

**What that buys, and what it does not.** Agreement between two implementations
rules out a coding error in one of them. It does not rule out both being wrong
in the same way — only the known-answer cases test that, and only for the
properties they plant.

## Where it is

| Phase | Output | State |
|---|---|---|
| 0 | Raw data acquired, hashed, manifested | **done for what is acquired.** ICIO, TNIC, the Census concordance and both WRDS extracts are hashed and manifested — the WRDS pair only since DEF-046, which found the two largest inputs had no provenance record at all while this row claimed otherwise. The return panel is built and manifested (36 hashed WRDS extracts). |
| 1 | ICIO parsed and structurally validated | **done** — all 28 reference years (1995–2022) pass both accounting identities and the tail statistic; the direct edge list is built for **every one of them**, and the Leontief inverse for 2022 only (OBS-010) |
| 2 | Firm → cell map; segment crosswalk; the misassignment exhibit | **in progress** — 60.0% of firms fully placed, 2,208 of 4,000 firm-cells occupied, exhibit built. The SIC route is done and is reported in phase 2b. |
| 2b | Point-in-time firm classification; SIC second route; firm-YEAR cell panel | **done for industry.** Dated NAICS/SIC and GICS extracted; look-ahead measured at 3.9% of firm-years, 2.7× worse for survivors; SIC second route built, 99.0% agreement vs 7.9% chance; firm-year cell panel replaces the one-cell-forever map. **Country is not recoverable at any date** (see below). |
| 3 | Monthly return panel, two vendors, one numeraire | **built and run** — 12.1m firm-months. Compustat Global chained from `prccd/ajexdi x trfd`, CRSP for the US, `exrt_dly` for the numeraire, Shumway delisting correction, three data screens calibrated on seven sampled years (DEF-063 to DEF-065) |
| 4 | The L1 signal, decomposed | **built and run** — computed from the full 4,050 × 4,050 requirement matrix rather than the top-50 edge list, which holds only 64% of the one component the study is about (DEF-067) |
| 5 | L1 given L0 | **run, and run under a country×month fixed effect** — and 0.024 (t 1.73) in US dollars under a symmetric country×month + industry×month effect, against 0.031 (t 2.16) in local currency on the same rows, see *The control that was not symmetric* and *Is it a currency effect?* — — downstream 0.064 (t 5.3) pooled, significant in two periods of three, and it survives adding `dom` and `fsi` on the same cell-months (0.048, t 3.2). Upstream survives only in the first decade and only on some samples: 0.190 (t 2.7) in 1996–2004 falls to 0.070 (t 1.7) when country-month is absorbed pooled, while on the decomposition's restricted sample the same coefficient is still 0.119 (t 2.69) under the fixed effect. It is insignificant POOLED AT ONE MONTH under every specification tried, and clears t = 2 pooled at a two-month signal lag in four of the five sector-proxying specifications — not in the fifth, which is the fixed effect and the stale-price screen together (t 1.63). See OBS-014, OBS-016 and REV-012 |
| 6 | Cost model: break-even cost, not an assumed spread | **done** — the tradeable portfolio turns over **16× a year**, which puts the break-even cost at **3 bp** under the conditioning the regression uses, 13 bp if only country is neutralised. By 2015–2024 it is 5 bp. See OBS-021 |
| 7 | Paper | not started |

### The cross-section is much thinner than one number suggests

With the industry assignment now per year, occupancy can be counted per year —
and it moves a great deal:

| | 1996 | 2008 | 2016 | 2024 |
|---|---|---|---|---|
| firms placed in a cell | 15,144 | 36,065 | 45,857 | 50,382 |
| cells occupied (of 4,000) | 809 | 1,857 | 2,017 | 2,066 |
| of those, holding one firm | 37% | 25% | 24% | 23% |

Occupancy rises from **20% to 52%** across the sample. Only
**1,568 of 4,000 cells (39%)** ever hold two or more firms for six years or
more — and that is an upper bound on where a cross-sectional signal can live,
not the answer: intersecting it with the cells that actually have a return
series leaves **1,386** (`usable_cells_with_returns`), which is the figure the
study is really run on. A study quoting one occupancy figure for 1996–2024 is
averaging over a 2.6× change in the thing that determines its own power.

Two caveats on the occupancy row itself. A firm's classification is carried
forward to every later year with no upper bound, so a firm whose last vendor
record is 2003 still counts as occupying its cell in 2024; the occupancy series
therefore accumulates firms that have stopped filing. And occupancy is measured
on the firm-cell map, not on firms with returns — which is the same gap the
1,568-versus-1,386 line above makes explicit.

**The country half of each cell is still static** and cannot be otherwise —
`fic` and `loc` are back-filled. And where no dated industry exists, the header
value is **not** substituted: it sits in a separate `industry_static` column,
because silently reintroducing the value this phase removed — whose error is
2.7× larger for survivors — would defeat the file it lives in.

Two different grids are counted here and the difference is not a typo. The ICIO
matrix is **81 × 50 = 4,050** cells, because ICIO models 80 economies plus a
single Rest-of-World row. The firm grid is **80 × 50 = 4,000**, because ROW is
one undifferentiated cell and a linkage signal cannot say anything about a firm
placed in it — those firms are counted and excluded, not pooled.

## What is and is not point-in-time

The ICIO side is **not** point-in-time today, and — this is the part that took a
browser session to establish — it cannot be made fully point-in-time at all.
The firm side was not point-in-time either, and the survey below establishes
exactly how much of *that* can be fixed. It is most of it.

**The network vintages that exist.** OECD still hosts four editions, and the
URLs, expected byte counts and release dates are captured in
`src/fetch/icio_urls.json`:

| edition | released | reference years | industries |
|---|---|---|---|
| 2018 | 2018-12 | **2005–2015** | **36** |
| 2021 | 2021-11 | 1995–2018 | 45 |
| 2023 | 2023-11-14 | 1995–2020 | 45 |
| 2025 | 2025-11 | 1995–2022 | **50** |

Two things follow, and neither is a download problem.

**The oldest edition OECD still hosts was released in December 2018, so for
most of the sample there is no obtainable vintage to resolve to.** Earlier
editions were published; they are not on the server, and an edition nobody
hosts is not a vintage anyone can use. Every formation date in 1996–2004 and
2005–2014 — the two periods where this study finds anything — must therefore
use a network published after the fact.
The most that can be done for them is to substitute the *oldest* edition and
report the result as a sensitivity, and the oldest edition starts in 2005, so
1996–2004 cannot be given even that. The look-ahead in the early result is
structural, not an unfinished chore.

**And the vintages are not the same grid.** 36, 45, 45 and 50 industries: the
firm→cell map, the 4,000-cell grid, the occupancy counts and every number in
this file are 50-industry objects. Running the 2021 vintage means rebuilding the
concordance onto a 45-industry grid and re-estimating; the results would be a
different study's, not a robustness column beside these. That is a real piece of
work and it is not started.

**And the revision that can be measured is not small.** The narrower question
the look-ahead actually threatens — whether OECD's revisions between editions
move a linkage weight materially — is answerable without touching this study's
grid, by differencing two editions on their overlap.
`src/linkage/edition_revision.py` does it for 2023 against 2025 on reference
years 2011–2015, aggregating 2025's 50 activities onto 2023's 45 and keeping
the 76 economies and 3,420 cells both model explicitly.

Per cell, the total-variation distance between its foreign-cross-industry
weight vectors — the share of its linkage weight that would sit on different
partners:

| | median TV | 90th pct |
|---|---|---|
| 2023 edition vs 2025 edition, **same reference year** | **0.195** | 0.40–0.50 |
| one year apart, **same edition** | **0.134** | — |
| **ratio** | **1.45** | |

About a fifth of a cell's cross-border cross-industry weight lands on
different partners depending on which edition you hold — and **that is nearly
half again as much as a whole year of actual economic change moves it.** The
comfortable result was available and did not happen: below 1, the look-ahead
would have been second-order against an approximation the study already
tolerates, since it applies annual tables to monthly returns. It is not below 1.

This is a statement about **weights, not coefficients.** It does not say the
customer result would change under an older edition — a signal is a weighted
average of returns, and this repository's own flat placebo is a standing
demonstration that a very different weighting can produce a near-identical
series. Testing the coefficient means rebuilding the concordance on the
45-industry grid, which is the different study described above. See
[OBS-019](APPENDIX_process.md).

`fetch_universe.py` reads `comp.company` and `comp.g_company`. Those are header
tables — one row per firm, today's `fic`, `loc`, `naics` and `gsector`, no
`indfrom`/`indthru` — applied here to a 1995–2022 panel. Two things make that
worse than ordinary staleness: the error is **correlated with survival** (a dead
firm's header is frozen near its last active year and is roughly right; a
survivor's is 2026 and is wrong for 1995), and the repository's own no-lookahead
rule **cannot detect it**, because truncating the return panel does not truncate
a header field. The control would pass on the leak.

| field | dated source | from | verdict |
|---|---|---|---|
| industry — SIC, NAICS | `g_funda.sich` / `naicsh` | 1987 (global), 1950 (NA) | **available** — 14–27% of firms change code over their life |
| industry — GICS | `g_co_hgic`, `indfrom`/`indthru` | 1999-06-30 | **available**, 64,036 gvkeys. GICS did not exist earlier |
| exchange, SIC (US only) | `crsp.stocknames` | 1925 | **available** |
| **country — incorporation, HQ** | none found | — | **NOT AVAILABLE AT ANY DATE** |

Extracted: 1,418,453 dated firm-years of NAICS/SIC across both Compustat arms
(75.4% of the universe), 131,054 dated GICS intervals (80.1%), and CRSP's dated
names back to 1925. The measured consequence is in **The result so far** above.

**The country row is the finding, and the evidence is a zero.** `fic` and `loc`
exist on every row of `g_funda`, and **exactly 0 of 62,615 gvkeys change either
value across 39 years** — 0 of 47,200 across 76 in `funda`. A perfect zero is
more informative than any small number would have been: real
country-of-incorporation data must show redomiciliations, and the 1997–2016
inversion wave alone moved dozens of large firms. The column is today's value
stamped onto every historical row.

So the 456 firms tagged `incorporation_hq_elsewhere` cannot be dated. `fic` says
`IRL` for 1995 as confidently as for 2025. Those columns are deliberately **not**
extracted — a file that looks point-in-time and is not would be worse than no
file, because the study would carry a look-ahead while believing it had removed
one.

What remains for country is detection rather than lookup: segment revenue
geography, and the inversion tag. What remains uncovered regardless is
**1996 to mid-1999 for GICS**, because the classification did not exist.

```powershell
python src\fetch\fetch_pit_classification.py --survey   # look before extracting
python src\fetch\fetch_pit_classification.py            # then extract
```

Run `--survey` first, always. It reports, per column, how many firms ever change
value — the test for a dated table whose columns are back-filled. That check
found the country result above, and separately found that `funda` returns two to
three rows per firm-year unless filtered, which would have inflated every
downstream count silently.

## Data

| Layer | Source | Account | How |
|---|---|---|---|
| L0 affiliation | Compustat Global + North America | WRDS | `probe_wrds.py`, then `fetch_universe.py` |
| L1 production network | OECD ICIO, 4 editions | none | **manual browser download** — see below |
| L2 revenue exposure | Compustat Historical Segments (`compseg`) | WRDS | `fetch_segments.py` |
| L3 product similarity | Hoberg-Phillips TNIC | none | `fetch_tnic.py` |
| industry crosswalk | US Census ISIC Rev.4 ↔ NAICS 2017 | none | `fetch_concordance.py` |

**The OECD zips cannot be fetched programmatically.** The file host sits behind
Cloudflare bot management, which fingerprints the TLS and HTTP/2 handshake rather
than the request headers, so no Python client passes — verified across nine
client profiles including HTTP/2 and curl (DEF-002c). Defeating it would mean
impersonating a browser's TLS fingerprint to get past a control the publisher
chose to apply, so this repository does not. Download the five files for an
edition from the [OECD page](https://www.oecd.org/en/data/datasets/inter-country-input-output-tables.html),
one edition at a time, then file them:

```powershell
python src\fetch\ingest_icio_manual.py --edition 2025
```

That hashes each file, files it by edition and writes the manifest. It checks the
byte count against a recorded `Content-Length` **where one is recorded** — the
five SML zips of the 2021, 2023 and 2025 editions — and tests every `.zip` for
archive integrity. The readmes, the annex, the `_EXT` blocks and the whole 2018
edition have no recorded size and are filed on structure alone; the script says
so per file rather than implying a check it did not perform.

No vendor bytes are committed. WRDS terms prohibit redistribution and the panel
is far too large regardless; the fetch scripts are what gets committed. Raw
extracts under `data/raw/` are immutable — a filed file is never overwritten,
including by the downloader that filed it, and corrections happen in a later,
re-runnable stage so a wrong transformation is replayed rather than patched in
place.

## Running it

Windows and PowerShell for the runners; the Python is portable. Tested on
CPython 3.13.

**Dependencies first, and this line was missing until REV-013.** It lived only
inside `run_phase0.ps1`, which is the Windows runner — so a reader taking the
README at its word that "the Python is portable" had no install step, and the
first consequence was check [7] declining to run for want of `pyflakes` while
the gate still printed a summary. Nothing said so.

```powershell
cd <your clone>
python -m pip install -r requirements.txt   # or: py -m pip install -r ...
.\setup_pgpass.ps1        # once, if you have WRDS. Prompts for the password.
.\run_phase0.ps1          # dependencies, TNIC, ICIO attempt, WRDS probe

# the OECD zips cannot be fetched by a script - see Data, above. Download them
# from the landing page, then file and hash them:
python src\fetch\ingest_icio_manual.py --edition 2025

# the concordances and the firm universe. Neither is in run_phase0.ps1.
# build_industry_map.py exits with the fetch command to run; apply_cell_map.py
# raises FileNotFoundError from pandas instead - a worse message for the same
# condition, recorded rather than smoothed over. REV-013.
python src\fetch\fetch_concordance.py
python src\fetch\fetch_universe.py

python src\linkage\icio_structure.py --edition 2025 --all-years
python src\linkage\build_edges.py --edition 2025 --years 1995-2022 --skip-existing
python src\linkage\total_requirements.py --edition 2025 --year 2022
python src\linkage\build_industry_map.py
python src\linkage\apply_cell_map.py
python src\fetch\fetch_segments.py
python src\segments\build_exhibit.py
.\run_pit.ps1             # point-in-time classification, firm-year cell panel
.\run_returns.ps1         # monthly return panel, two vendors, one numeraire
.\run_study.ps1           # cell portfolios, network signal, L1 given L0
python tests\test_icio_structure.py
python src\check_repo.py          # run before every commit
```

`run_study.ps1` is thirty-four steps and runs every REV-013 and REV-014
module among them.
They are listed separately here because each is also a standalone command,
each writes an artefact check [11] requires, and earlier versions of this
block omitted them — so following the README exactly could not make the
README's own gate green, which is the defect DEF-089 is named for and which
this file committed twice in REV-013 and **three more times in REV-014**. That
is why the gate now owns it: **check [12]** reads each artefact's own recorded
script and arguments and requires a runner command that produces exactly it, so
a number this file quotes and no command regenerates fails the build rather
than waiting for a reader to notice:

```powershell
python src\study\panel_forensics.py     # impossible values in the panels
python src\study\signal_decomposition.py  # where the prediction sits
python src\study\crisis_conditioning.py  # is it a crisis effect?
python src\study\crisis_conditioning.py --component foi_up  # the control
python src\study\build_cell_returns.py --numeraire local
python src\study\build_network_signal.py --numeraire local
python src\study\estimate_l1_given_l0.py --country-fe --numeraire local
python src\study\estimate_l1_given_l0.py --country-fe --industry-fe --numeraire local
python src\study\numeraire_comparison.py  # USD vs local, same rows
python src\study\build_network_signal.py --weighting ew
python src\study\estimate_l1_given_l0.py --country-fe --weighting ew
python src\study\estimate_l1_given_l0.py --country-fe --industry-fe --weighting ew
python src\study\estimate_l1_given_l0.py --country-fe --exclude-country BRA
python src\study\estimate_l1_given_l0.py --country-fe --industry-fe --exclude-country BRA
python src\study\tnic_horse_race.py  # product-market similarity
python src\study\tnic_horse_race.py --min-density 0.10
python src\study\estimate_l1_given_l0.py --country-fe --industry-fe
python src\study\nw_lag_sweep.py       # every t-statistic at seven bandwidths
python src\study\multiple_testing.py   # the family, adjusted and raw
python tests\verify_estimators.py       # the estimators, computed twice
python tests\verify_estimators.py --quick   # the half that needs no data

# Without a WRDS entitlement, the two drivers that pull from it take an
# offline form that runs everything downstream of extracts already filed:
.\run_pit.ps1 -BuildOnly
.\run_returns.ps1 -BuildOnly
```

**`--years`, not `--year`.** The edge list and the occupancy series cover all
28 reference years, and `run_study.ps1` reports how many are on disk —
as a note, not a refusal, because nothing downstream of it reads them
(REV-012 §13). An earlier version of this block built a single year — every command was
individually valid and the sequence could not reproduce the artefacts, which
is precisely what check [10] does not check (it verifies that a flag exists,
not that a run is sufficient).

The headline table is the fixed-effect specification, which is not the
default — the default keeps the lagged country return as the control so that
the two can be compared:

```powershell
python src\study\estimate_l1_given_l0.py --country-fe
python src\study\estimate_l1_given_l0.py --country-fe --include dom --include fsi --no-placebo
python src\study\estimate_l1_given_l0.py --max-stale 0.25
python src\study\estimate_l1_given_l0.py --country-fe --max-stale 0.25
python src\study\same_sample_decomposition.py
python src\study\dilution_test.py
python src\study\break_test.py
python src\study\cost_model.py
python src\study\cost_model.py --component foi_up
python src\linkage\edition_revision.py
```

Any non-default flag writes to `results/variants/<name>__<tag>.json` instead of
overwriting the headline artefact. That is not tidiness: a sensitivity run
originally replaced `results/l1_given_l0.json` in place, which would have made
the headline number silently become whichever specification was run last
(DEF-072).

### The gate is green, and it says what it still cannot check

`check_repo.py` reports one failure per committed result whose producing code
changed and has not been re-run. That is the failure this repository produces
most often, and it produced it twice in REV-012 alone — once for four results
whose modules `REV-009` through `REV-012` had rewritten, of the shape

```
FAIL  return_panel.json:      written by a DIFFERENT VERSION of build_return_panel.py
FAIL  portfolio_month.json:   ... build_cell_returns.py
FAIL  network_signal.json:    ... build_network_signal.py
FAIL  icio_revision_bound.json: ... edition_revision.py
```

and once more, an hour later, for `dilution_test.json` after a *comment* in
`dilution_test.py` was corrected — the check hashes the file, not the code
path, so editing a docstring makes it say the result was produced by a
different version, which is exactly true and exactly what it should say. Both
were cleared by re-running the producing scripts. Every result in `results/`
**that carries a `_provenance` block** now names a script whose hash still
matches `manifest_scripts.csv`.
Thirteen do not carry one — they predate the block, they are rostered by name
in `LEGACY_RESULTS` inside `check_repo.py`, and check [9] only counts how many
of them are on disk, which it reports as `13 result(s) predate the provenance
block` rather than as green. It does not fail if one goes missing — deleting a
rostered artefact prints `12 of 13` and still exits zero. Nothing in this repository can say
which code version produced those thirteen, and re-running the pipeline does
not change that. *This paragraph said "every other result … is current" until
REV-012, which is a claim about exactly the files the gate is telling the
reader it cannot check.* The four above needed the raw WRDS extracts or the
ICIO archives, and `data/` is git-ignored, so clearing them meant a machine
with the entitlement. The first of the four had been standing on purpose since
DEF-086 and is the reason this section exists:

**And five numbers in this file come from a run, not from an artefact.**
Check [8] compares every rostered prose number to the artefact field it came
from
(see [The estimators, computed a second time by a different
route](#the-estimators-computed-a-second-time-by-a-different-route)). These
five cannot be compared to anything, because no committed artefact carries
them — they are printed by a module and were transcribed:

- the stale-price screen's drop count, **36,074 of 353,006** — the
  *coefficient* it leads to is in
  `results/variants/l1_given_l0__max_stale=0.25.json`; the count is not;
- the singleton share of linkage weight, **14.9% upstream against 19.1%
  downstream in 1997** — `cell_panel.json` carries a singleton *count*, not a
  weight share;
- the median Brazilian firm's **$333bn** valuation and the **6.5%** of
  industry-months where Brazil holds more than half the weight —
  `panel_forensics.json` carries the 84.6% share, the $93.6tn peak and the
  2016-06 date, and neither of these;
- the point-in-time survey's percentages in *What is and is not
  point-in-time* — `fetch_pit_classification.py --survey` prints them and
  writes no artefact;
- **"three implementations agree to fifteen decimal places"** — two of the
  three are in `estimator_verification.json`; the outside replication is not
  in this repository at all.

They are listed rather than rostered because rostering them means having the
modules write them out first, which is a larger change than a round on its way
to a publish should make. **An audit that reports only what it fixed teaches a
reader that the rest was checked.**

*This list was seven for about an hour.* REV-014 compared the value-weighted
and equal-weighted signals' cross-sectional dispersion in the
capitalisation-free section above, reading both numbers off a printed table —
in the round whose subject is claims a repository's code does not support. The
argument for leaving them unrostered is the one directly above, and it did not
survive being applied to a number written during the round that names the
practice. `estimate_l1_given_l0.py` writes `signal_dispersion` into every
artefact now and check [8] reads both cells back.

Four screen defects in the return-panel builder were fixed in
[DEF-086](APPENDIX_process.md) — chief among them an adjustment-factor screen
that could only ever see an *upward* artefact, leaving its −99.98% mirror
unflagged. Fixing the builder meant the committed panel had been produced by
different code, and check [9] refused to let that pass silently.

**Clearing it took the full three-driver sequence** in *Regenerating the
artefacts* below, on an account with WRDS access. An earlier version of this
paragraph said `.\run_returns.ps1` then `.\run_study.ps1` was enough; it was
not, for two reasons DEF-093 sets out — four artefacts under `results/variants/`
that no driver produced, and a gzip header that changed every panel's digest on
every run. Both are fixed, and the sequence below is the one that works. The
failure was left standing rather than suppressed until it could be cleared
properly: the alternative is a result whose provenance no longer matches its
code, which is the one thing that check exists to prevent.

## The controls

`check_repo.py` turns this repository's own claims into assertions: no credential
content in any committable file *name or body*, no vendor bytes outside `data/`,
no vendor data dictionary inside a committed JSON, every directory this scan
skips because its contents must never be published also named in `.gitignore`,
every raw manifest
agreeing with its sidecars, every script hash **matching** `manifest_scripts.csv`,
every test file passing under a timeout, every DEF/OBS/REV number cited
anywhere in the repository resolving to an entry in the defect log, every module
parsing under pyflakes, every documented count matching what is on disk, every
published result naming a script whose hash still matches, every command this
repository tells a reader to run accepting the flags it is shown with, and
every committed specification reporting every quantity the study reports for a
specification, and every committed artefact being produced by a command some
runner contains. **Twelve** checks; it exits non-zero on any failure.

It is a smoke detector, not a lock. It defends against accidents and drift -
a credential pasted into a note, a vendor extract left in the tree, a
manifest that stopped matching - which is the class every failure this
repository has actually had belongs to. A reviewer defeated its
vendor-roster rule ten ways in twenty minutes, and `check_repo.py` says so
in its own docstring rather than implying a coverage it does not have.

`python src\check_repo.py --self-test` plants a known violation for every
rule it can reach, across every function that owns one — the twelve `main()`
calls plus the one check [8] delegates to — and asserts that each produces
a finding the clean tree does not. **The count is printed by the command and is
not written down here**, on this repository's own rule that a number which
must be hand-maintained will drift: it went 83 → 89 → 90 → 92 inside a single
afternoon of REV-013, and was wrong in this paragraph at three of those four
moments. Where a count *is* written down, check [8] reads it back out of the
artefact — see [The estimators, computed a second time by a different
route](#the-estimators-computed-a-second-time-by-a-different-route). Five requirements, each added after the previous one was defeated:

- **Differential.** The first version asserted only that *some* finding
  appeared, and a pre-existing false positive made four cases read as caught
  while the planted violation went unnoticed.
- **Named.** Cases require the message to name the planted object. A stub that
  flagged every non-`.md` file passed 11 of the then-14 cases by reacting
  indiscriminately, and 9 of them survived the negative control alone.
- **Controlled.** Every case also runs the check against a third tree
  carrying a *benign* new file. A check that fires on that has proved nothing
  by firing on the plant.
- **Attributed.** Every case also asserts a fragment of the *specific*
  message its rule emits. Naming the file is not attribution: two cases were
  being satisfied by a neighbouring rule that happened to name the same file,
  so the rule each was named for could be deleted with the suite still green.
- **Shaped.** A plant has to have the shape of the rule under test, not just
  trip it. Seven of the fourteen credential rules had no case of their own,
  and the two commonest password shapes could be replaced with never-matching
  regexes while the suite still passed — because the case named "unquoted
  password assignment" plants `PGPASSWORD=…`, which the *pgpass* rule also
  matches, and had pinned its assertion to that neighbour (DEF-093).

That the suite is load-bearing is measured, not asserted. Neutering every
check yields `MISSED` on every case, and each `fail()` site inside them was
deleted in turn to see whether the suite would still pass: the first sweep
found **36 of 60 rules deletable**, which is what the twenty-seven cases added
in DEF-091 were written against, and a second pass left six. The sweep was then
not re-run for four rounds while the file grew. REV-012 re-ran it three times.
The first run found **10 of 68**, of which two were untested for a reason
that was not the toolchain — check [7]'s pyflakes finding itself, and check
[4]'s `--update` refusal — and both were given cases and re-measured
individually. The roster of deletable sites below is REV-012's, and it is
seven environment paths (git unrunnable in two places, two files the
filesystem refuses to read, an empty hashing glob, a test that exceeds the
timeout, pyflakes not importable) plus one summary line whose per-file
counterpart is tested. REV-013 raised the site count from 69 to 77 — check
[11] added eight rules and the enumeration's blind spot had been hiding
them — and reported **76 of 77 caught, 1 deletable**.

**That number was a traceback, seventy-six times.** REV-013 also made the
sweep affordable by running only the deleted rule's own check —
`--self-test-check <name>` — and that flag filtered its case list on
`fn.__name__`. One case wraps its check in `functools.partial`, which has no
`__name__`, so the filter raised `AttributeError` for *every* check name and
exited 1. **The sweep reads any non-zero exit as "the suite noticed."** So all
76 owned sites were scored caught by a run that had executed no planted case
at all; the one site reported deletable is the single `fail()` outside any
`check_*` function, which takes the full-suite path and therefore actually
ran.

Three guards missed it. The equivalence check compares the fast and slow
paths' *return codes*, and a crash and a catch are both non-zero — it printed
"agreed on all 6" every time. The exit-2 rule for "no case exercises this
check" sits *below* the crash and never executed. And the first crash detector
read `stdout`, where a traceback never goes. All three are fixed: a crashed
run is a distinct state, reported as CRASHED, counted as NOT MEASURED, and the
sweep exits non-zero rather than printing a number. The equivalence guard now
also refuses if any of its twelve verification runs crashed, because two
crashes agreeing is not an equivalence. [REV-013 §13](APPENDIX_process.md).

**The first honest measurement was worse than the number it replaced: 72 of 86
caught, 14 deletable, 0 not measured, 0 crashed.** The gap is not new rules
going untested — it is the old figure having measured nothing. Ten of the
fourteen are the toolchain and roster-authoring paths listed in
`check_repo.py` and named there one by one. **The other four were all in check
[11]**, the newest check: every rule that fires when an artefact the roster
*names* has gone missing — a diagnostic file, a specification's artefact, a
cross-artefact, and an exemption whose specification is gone. A roster
pointing at files that are not there is precisely what check [11] exists to
prevent, and it was the half of the check nothing exercised.

Four cases were written against those and the gate re-swept: **76 of 86
caught, 10 deletable, 0 not measured, 0 crashed.** REV-014 added check [12]
with four rules and check [2] with a fifth, and the sweep on the tree that
ships is **80 of 90 caught, 10 deletable, 0 not measured, 0 crashed** — every
one of the new rules caught, and the deletable list unchanged. The ten are exactly the
list `check_repo.py` names — seven paths this suite cannot stage without
breaking the process running it (git unrunnable in two places — the tracked
scan and the history scan — two files a filesystem refuses to read, an empty
hashing glob, a test that exceeds the timeout, and pyflakes not importable),
one summary line whose per-file counterpart is tested, and two guards against a mistake in the `DOCUMENTED_NUMBERS` roster
itself, which lives in `check_repo.py` and so cannot be planted into a copied
tree.

*And the enumeration itself has now had to be fixed twice, in successive
rounds, and both times the instrument was misreporting the thing it exists to
measure.*

First: `sweep_gate` found its sites with a regex over the raw source, so it
counted the characters `fail(` **inside comments** — two comments describing
what does and does not reach a `fail()` line became two extra "deletable
rules" that were unfailable by construction. The count read 71 and the
deletable count read 10. It walks `tokenize` output now, so a comment, a
docstring and a string literal are all invisible to it. **The instrument that
measures how much of the gate is untested had counted the gate's own
documentation, and reported the gate as weaker than it is.**

Second, in REV-013: it enumerated sites only up to `def self_test`, a
positional cut whose real purpose was to exclude the one `def fail(msg):`
inside `main()`. A position was standing in for a property. The moment check
[11] was added below `self_test`, its **eight rules became invisible** and the
sweep kept printing 69 and calling it the whole gate — DEF-098's own finding,
one round later, in the same file. The cut is gone; a site is excluded if the
token before it is `def`, which holds wherever anyone puts the next check.

Third and fourth, both introduced and caught inside REV-013 itself, both in
the speed optimisation. One full `--self-test` per deleted rule is six
minutes; at 86 sites that is nine hours, which is a measurement nobody would
wait for, so the sweep runs only the deleted rule's own check. The first
version *exited 1* when no case exercised the named check, and any non-zero
exit reads as "the suite noticed" — so every rule of a check with no planted
case was reported as caught by a suite that had run nothing. It printed **77
of 77**. It exits 2 now. And the version that fixed that then **crashed on
every invocation** and was read as a catch 76 times, which is the story three
paragraphs up.

**A fifth, on the first run after the crash was fixed.** The sweep attributes
each rule to the nearest enclosing `check_*` function and asks for that one.
The nine cases written for check [8]'s new `DOCUMENTED_NUMBERS` rules were
registered against `check_inventory`, which *calls* the function those rules
live in — so the shortcut found no case and said NOT MEASURED while the full
suite caught it. **The equivalence guard refused to report, and it was
right.** That guard had never fired before, because until the crash was fixed
every disagreement it might have found was hidden behind two identical
non-zero exits. All twelve checks were then audited: every one has cases
registered against the function that owns its rules.

Five times an instrument built to measure coverage has misreported it, and
three of those inside the round that built the instrument. **The code that
measures a control is code, and nothing was measuring it.** The deletable
sites are listed by name and by reason in `check_repo.py`, in a comment
inside the case list, because an untested rule nobody has written down is
indistinguishable
from one nobody has found — and four rounds of reasoning about that list did
not find the two the measurement found in nine minutes. **The sweep is the number to ask this repository for; the
case count is not** (DEF-088, DEF-090, DEF-091, DEF-093).

The same question was then asked of the *test* suite, and the answer was much
worse: 138 semantic mutations of the modules `tests/test_icio_structure.py`
imports, **67 of them survived**. Thirty-four tests have since been added
(82 → 116) — nine of them against the worst of those survivors, the rest
against defects the review rounds since have found — and most of the survivors
remain open; the measurement, and what it does and does not cover, is
[DEF-094](APPENDIX_process.md).

**What is committed, and what is not.** `tests/mutation_sweep.py --target
tests` applies a **hand-written list of 39 mutations** — one per element a
reader of the module would call load-bearing — and reports what the suite fails
to notice. A mutation whose anchor has drifted out of the source is counted and
is a failure, because a shrinking list that still summarises as "N of N" is a
coverage claim rounding itself down — and REV-013 collected one: rewriting the
fixed-effect demeaning to support the two-way specification moved the line one
mutation was anchored to, and the sweep reported **38 of 39 caught, 0
survived, 1 NOT MEASURED** rather than 38 of 38. The anchor was moved to the
new code and the list is 39 of 39 again.

`--target gate` deletes each `fail()` site in `check_repo.py` in turn and
reports what `--self-test` fails to notice. It prints the site count from a
live enumeration rather than from a number written down here — which is the
only reason anyone noticed that the enumeration had a blind spot in it (see
above) — and **the number to read is the one the command prints, not the one
in this paragraph**, which has been wrong twice: once from a stale count and
once from a traceback. As of REV-013's re-sweep it is a measurement rather
than an assertion, and every deletable site is named by line and by reason in
`check_repo.py` itself.

**Zero not-measured is the number to read there.** It means every function
that owns a `fail()` rule has at least one planted violation of its own, so no
rule was scored by a suite that had run nothing. That is **thirteen**
functions, not twelve: `main()` calls twelve checks, and check [8] calls a
thirteenth, `check_documented_numbers`, which owns nine rules of its own. The
distinction is not pedantry — registering that extra one's cases against its
*caller* is exactly the defect the equivalence guard caught (above), and
counting only the checks `main()` names was the habit that made it easy to
miss. It is printed because the first
version of the shortcut that made this measurement affordable got that
wrong — see above.

`python tests\test_provenance.py` is the third, and it is the one this round
added. Check [9] verifies that a provenance block's inputs are unchanged; it
resolves each one by the KEY the block records, and nothing tested how that key
is chosen. `provenance.record` promoted a colliding basename to a path, and
asked *"does this basename collide on the disk I am writing from?"* — a
question about the writer's machine, answered by check [9] on the reader's.
This repository is computed on in a container holding one ICIO edition and
checked on a machine holding two, so three committed artefacts recorded
`2011-2015_SML.zip` unambiguously in the container and ambiguously everywhere
else. Raw inputs are now keyed by repo-relative path unconditionally, and the
five cases assert it; **case 4 records one input twice, with and without a
colliding sibling on disk, and requires the same key both times.** Three of the
five fail against the previous rule.

`python tests\fuzz_crsp_flush.py` is the fourth: 500 seeded random CRSP
link-succession fixtures through the return panel's deferred flush, asserting
its ordering rule and its four counters as invariants rather than reporting a
count. It replaces a "500-case fuzz" that was run once and quoted.

The mutation and rule-sweep numbers are the re-derivable ones. **The 138 and
the 67 are not**:
that sweep was ad hoc, its mutation list was never written down, and no
committed command reproduces it. It stays as a report, labelled as one. *An
earlier version of this paragraph said "both numbers in this section are
re-derivable rather than reported", which is the claim this whole section
exists to stop being made — corrected REV-012.*

The suite exists because an independent audit found the gate was the weakest
control in the repository: two of its five checks could not fail, one of them
because it *rewrote* the artefact it was auditing. A check that cannot fail is
worse than no check, because it is reported as coverage.

`icio_structure.py` exits non-zero if any year fails, so it can gate a pipeline.
`apply_cell_map.py` gates on industry coverage and on the GICS contradiction rate,
and refuses to pass when the cross-check ran on too few firms — a rate of zero
computed over zero firms was previously indistinguishable from a clean bill.

### Regenerating the artefacts

`REV-009` through `REV-012` changed code that produces committed results —
`build_return_panel.py`, `build_cell_returns.py`, `build_network_signal.py`,
`dilution_test.py`, `build_pit_panel.py`, `build_cell_panel.py`,
`label_landscape.py` and `edition_revision.py`.
The gate said exactly which files were affected and why for the five that
carry a `_provenance` block; the other three are roster-exempt and it could
say nothing about them, which is REV-012 §12. Running the three drivers in
order regenerates all of them, and `run_study.ps1` exits non-zero if anything
is still red afterwards:

```powershell
.\run_returns.ps1 -BuildOnly     # returns_monthly, then return_panel.json
.\run_pit.ps1 -BuildOnly         # pit, cell and segment artefacts
.\run_study.ps1                  # panels, signal, the edition bound,
                                 # every result and every variant
```

**Every number in this README is post-rebuild, and `DEF-095` moved the ones
downstream of the return panel.** DEF-095 recovers the delisting month for US
securities whose CCM link closes mid-month — the firm's last and worst month,
dropped before the delisting return could be applied, so the US arm carried the
same survivorship bias upward in the exit month that the non-US arm is
documented to carry. `delist_dlret` rose from 1,650 to **12,874**, and the
11,538 recovered months took the CRSP arm from 1,856,589 rows to
**1,868,127**; the cell portfolios, the signal, the regressions and the cost
model all moved with them. What did not happen is what the pre-rebuild version
of this paragraph predicted. The exit months do come in lower, but the headline
coefficients were not flattered by their absence: pooled downstream under the
fixed effect went 0.062 (t 5.15) → **0.064 (t 5.26)** across the rebuild, and
the country-neutral break-even 13.2 → **13.5 bp**. The recovered months are
0.6% of the US arm; the panel absorbed them, and on the headline number the
correction ran the other way.

**What DEF-095 did not close, stated because the counter exists and nothing
quoted it.** `delist_month_filtered` is **6,064** in `results/return_panel.json`
— delisting events whose monthly observation exists and still did not reach
the panel, dropped by the common-share or link screens rather than by the
day-exact lookup DEF-095 fixed. That is a little over half as many again as the
11,538 recovered. The counter was added by DEF-096 precisely so the residual
would be visible, and then no document quoted its value for two rounds. It is
not obviously wrong — a delisting in a share class this study excludes should
not enter — but nothing here has checked how many of the 6,064 are that, and
until something does, the US arm's survivorship correction is *more* complete
than it was and not demonstrably complete. The network, occupancy and point-in-time numbers
are not downstream of the panel and did not move.

**Thirteen artefacts sit outside what the gate can report on**, because they
predate the `_provenance` block and are on the `LEGACY_RESULTS` roster. Check
[9] verifies that a result still names the inputs on disk; for these it can
verify nothing, so whether what is committed matches the code that writes it
is unreportable by construction. **REV-012 read four of them by hand and four
of the four were behind their own code** — two by changes REV-012 itself made
and never re-ran, one by a change two rounds old, one by a rename:

| artefact | what the committed copy was missing |
|---|---|
| `pit_panel.json` | the corrected coverage denominator — `no_pit_code` is 51.0% of a panel it is not part of, and 33.8% of the gvkey-year grid; the grid was not in the file |
| `cell_panel.json` | the uncounted-join counter: 90,370 firm-years whose gvkey has no row in `firm_cells.csv.gz` |
| `segment_label_landscape.json` | case-insensitive label matching — Cayman 3,436 → 3,440, Japan 3,883 → 3,884 |
| `universe_audit_equity.json` | a renamed ROW-contributor key |

Two more, `cell_map_validation.json` and `exhibit_segment_geography.json`,
were checked the same way and were current. **No number in this README moved**
— the drift was in keys and in the fourth significant figure — and the gate
was green throughout, which is the point. `.\run_pit.ps1` regenerates all six
(REV-012 added `build_exhibit.py` to it; it had been in the README's list of
what that runner rebuilds and in no runner), and they have now been
regenerated. The roster's limit is not something a re-run clears: it is a
standing invitation to this exact drift, and the only control over it is
somebody deciding to look.

The gate is green because the pipeline was re-run on an account with the WRDS
entitlement, not because anything was suppressed. Quoting numbers whose
provenance no longer matches their code is the one thing this repository's
central check exists to prevent, and the thirteen artefacts it cannot check are
still named rather than counted as passing.

Two smaller changes, for completeness:

- **Per-cell domestic-share percentiles** in `l1_edge_summary_*.json` no longer
  count cells that buy and sell nothing as a measured 0%. No published number
  depends on them; the matrix totals the signal uses are unchanged.
- **Derived `.csv.gz` panels are written with `mtime=0`**, so their digests
  become a function of their content rather than of the clock. Every writer
  does this; a file only picks it up when it is next written, and REV-012
  found three that had not been. **All six are normalised now**, so every
  digest a `_provenance` block records is a function of content and the whole
  phase-2 chain reproduces to the byte from the raw universe extract. See
  REV-012 §12.

### Publishing it

Not yet a git repository. The sequence, in order, because two of the steps
cannot be undone after a push:

```powershell
# 1. Rotate the WRDS password FIRST. It was pasted in plaintext during
#    development. Rotation does not un-publish a username, which is why the
#    GitHub handle is out of the user-agent and the account's character class
#    is out of the defect log - see REV-008.

# 2. Empty _to_delete\. It holds superseded vendor bytes. It is git-ignored,
#    so this is belt and braces, but it is over a gigabyte of material that
#    must not reach a public remote by any route.

# 3. Confirm the tree is clean, and that the username appears nowhere.
#    Note what this does NOT cover: the documented `-WrdsUser <name>` form
#    puts the username into PSReadLine's plaintext ConsoleHost_history.txt,
#    which is outside this repository and outside the gate. Nothing here can
#    reach it; check it by hand, or use $env:WRDS_USER instead.
#    AND NOTE WHERE THE NAME COMES FROM. `wrds_user.txt` is git-ignored, so
#    on any clone but the author's these two commands read a file that is
#    not there. The same resolution order every script uses is written out
#    here so the checklist runs somewhere else.
$u = if ($env:WRDS_USER) { $env:WRDS_USER.Trim() }
     elseif (Test-Path wrds_user.txt) { (Get-Content wrds_user.txt -Raw).Trim() }
     else { (Read-Host "WRDS username").Trim() }
python src\check_repo.py
Get-ChildItem -Recurse -File -Exclude *.zip,*.gz |
    Where-Object { $_.FullName -notmatch '\\(data|_to_delete)\\' } |
    Select-String -Pattern $u -List

# 4. Initialise. .gitattributes MUST be in place before the first `git add`
#    (DEF-087): git normalises line endings on checkout by default, and this
#    repository content-addresses its own source, so a clone that gets
#    normalised bytes fails check [4] on a tree that passes in place. Measured
#    on a real clone at the time: 11 of the then-50 manifest rows. `* -text`
#    is the fix, and blobs already stored under the old attributes stay
#    normalised until the index is rebuilt.
git init
git add -A
git status --short          # nothing under data/ or _to_delete/ may appear
git commit -m "Economic linkages in global equities"

# 5. Before any push, check the HISTORY as well as the tree - scrubbing a
#    working file does not remove a value from a commit.
git log --all -S$u --oneline
```

Only after step 5 comes back empty is this safe to push. Cloning it and
running `python src\check_repo.py` on the clone is worth doing once: that is
the only place DEF-087 was visible, and it is the first thing a reader does.

### Credentials

No password appears in any script here, and none should — this is a public repo.
The WRDS username resolves from `-WrdsUser`/`--user`, then `$env:WRDS_USER`,
then a git-ignored `wrds_user.txt` — in every script, which REV-012 §14 found
was not true of two of them: `check_repo.resolve_username` read the file first
under a docstring saying it matched the fetch scripts, and `setup_pgpass.ps1`
was then made to match *it*. On a machine with both set to different names
that writes one username into `pgpass.conf`, sends another, and scans the
repository for a third. All four agree now. The password is handled by PostgreSQL's own
`pgpass.conf`, written once by `setup_pgpass.ps1` from a non-echoing prompt and
stored outside the repository.

**Nothing derived from the username is committed either.** An earlier version
recorded a truncated SHA-256 and called it a fingerprint; a reviewer recovered
the username from it in under eight seconds, because a WRDS username is six
characters over a known alphabet and the repository documented exactly what had
been hashed. A truncated digest of a low-entropy secret is the secret with extra
steps. See DEF-022 — including the sequel, where the entry written to explain
the removal quoted the digest verbatim and a second reviewer recovered the
username from *that*. `check_repo.py` now has a pattern for it.

One reconstruction path remains and is not closable by editing: `PROPOSAL.md`
carries a byline, and a name plus an institution is often enough to guess a
WRDS username without any hash at all. *(An earlier version of this sentence
also said the polite User-Agent carries a GitHub handle. It does not — the
handle was removed from `POLITE_UA` in REV-008, which step 1 of the publishing
checklist above says explicitly. Corrected REV-011 — whose correction pointed
at "the paragraph forty-seven lines above", true when written and off by
eleven lines by the time anyone checked it. A cross-reference by line count is
a claim about a file's layout, and this file is edited every round; it names
the step now. REV-012.)* Both are
legitimately public. **The mitigation is rotating the WRDS password before this
repository is published**, not deleting them.

## The validation gate

A misread input-output table does not raise. It silently produces plausible
coefficients. So `icio_structure.py` checks two identities and then checks the
tail:

- **Row** — a sector's total output equals intermediate use plus final demand.
- **Column** — an intermediate column's total equals inputs plus taxes plus
  value added.

Only the second depends on the intermediate/final-demand boundary, which is what
defines the coefficient matrix. The row identity sums both blocks, whose union is
every column, so it is invariant to where that boundary falls — it will pass a
table whose split is completely wrong. `tests/test_icio_structure.py` builds
exactly that table and asserts the gate rejects it, and a second test breaks the
column identity on a structurally perfect table so that the *wiring* is proved
rather than assumed.

Both tolerances are **signed**, because a misparse drops a systematic fraction of
every row while publication rounding is symmetric noise. Getting that wrong twice
is DEF-007 and DEF-008.

Both are also **medians**, and a median is a majority vote. Mutation testing
showed the gate accepting 49% of rows short by 10%, and fifty of 4,050 rows
halved, with no failure recorded — the exact shape of a block misalignment. So a
third, **tail** statistic was added: an entry off by more than 0.5% *and* by more
than fifty times the table's own median residual is a failure, with zero
tolerance. The 0.5% is measured, not chosen — across all 28 reference years the
largest such residual is 8.65e-04, and zero entries clear both conditions.
*(The zero is in the artefact — `n_outliers` is 0 for every one of the 28
years on both identities. The 8.65e-04 is not: it was measured when the
tolerance was calibrated and is recorded in `icio_structure.py`'s own
comment, and no committed file carries a per-entry maximum to re-derive it
from. Said, because this file's rule is that a number a reader cannot check
is labelled as one. REV-012.)*
Between them the two statistics cover a defect that touches every entry a little
and a defect that touches few entries a lot; neither can do the other's job, and
the gap between them is stated as a limit rather than papered over.

## House rules

1. Report the correction that kills it, not the version that survives.
2. No lookahead — signals rebuilt on truncated data must match exactly, per
   linkage layer *and per data vintage*. **This control cannot see a header
   field**, so it does not cover firm classification; see above.
3. Costs charged, gross reported alongside, turnover stated.
4. State how many specifications were searched before quoting the best.
5. Name every substitute for proprietary data and measure its effect.
6. A check that cannot fail is worse than no check. Every gate carries a stated
   failure mode and, where practical, a test that plants one.

## Citations

**Data used and not redistributed.** Compustat (including Compustat Global) and
the CRSP US Stock Database are licensed through Wharton Research Data Services;
neither the raw extracts nor any vendor record appears in this repository, and
reproducing the study requires an entitlement of your own.

- S&P Global Market Intelligence, *Compustat North America* and *Compustat Global*, accessed via WRDS, 2026.
- Center for Research in Security Prices, LLC, *CRSP US Stock Database*, University of Chicago Booth School of Business, accessed via WRDS, 2026.
- Wharton Research Data Services, University of Pennsylvania — data access platform.

OECD (2025), *OECD Inter-Country Input-Output Database*, http://oe.cd/icio ·
US Census Bureau, *ISIC Revision 4 to 2017 NAICS concordance*,
https://www.census.gov/naics/?68967 ·
Hoberg, G. and G. Phillips (2016), "Text-Based Network Industries and Endogenous
Product Differentiation", *JPE* 124(5).
