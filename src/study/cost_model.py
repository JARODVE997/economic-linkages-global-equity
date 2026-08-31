"""Phase 6. Is the customer channel worth trading, and at what cost level?

The study establishes that `foi_do` predicts. A coefficient is not a return,
and a monthly cell-level signal is not a strategy: what decides whether the
channel is worth anything is the ratio of what it earns to what it costs to
keep the position aligned with it.

**This module does not assert a cost.** It reports the BREAK-EVEN cost - the
per-unit-notional charge at which the strategy's mean return reaches zero -
because that number is a property of the signal rather than of an assumption,
and a reader with their own cost estimate can compare against it directly. A
model that picks 20 bps and reports a Sharpe is reporting the 20.

For calibration rather than for use: Frazzini, Israel and Moskowitz (2018),
"Trading Costs", measure USD 1.7 trillion of live institutional execution
across 21 developed equity markets over 19 years and find realised costs an
order of magnitude below the estimates the academic literature had been using.
The direction of that finding matters here - a break-even that looks marginal
against textbook spread estimates may be comfortable against executed ones -
and no single number from it is quoted, because the right comparison is a range
and the reader's range is better than mine.

The portfolio
-------------
Each month `t`, weights are formed from the signal at `t-1`, held through `t`,
and earn the cell's cap-weighted return `ret_vw`:

    z = neutralise(signal)          demeaned, see below
    w = z / sum |z|                 dollar-neutral, gross notional 1

Gross notional is normalised to 1 rather than to 2, so every number below is
"per unit of capital deployed" and the cost has the same denominator as the
return. Sum w = 0 by construction.

Three neutralisations are run, because the study's claim is conditional:

    raw               cross-sectionally demeaned only
    country           demeaned within country-month - matches the headline
                      fixed-effect specification, and is the constraint a
                      global manager would impose anyway
    country_industry  alternately demeaned within country and within industry
                      until both are flat, which is the tradeable form of
                      "L1 given L0"

Turnover, stated precisely because the convention is where these numbers go
wrong
--------------------------------------------------------------------------
A position held through month `t` drifts with its own return before the next
rebalance:

    w_drift = w(t) (1 + r(t)) / sum |w(t) (1 + r(t))|

and the notional traded at the rebalance is `sum |w(t+1) - w_drift|`. That is
ONE-WAY notional per unit of gross exposure: a full liquidation and
re-establishment of the book is 2.0, not 1.0. Costs are charged on it directly,
so a quoted cost of `c` means `c` per unit bought or sold. A cell that leaves
the universe is traded out in full - it enters the sum with weight zero rather
than being dropped, which is the difference between a turnover figure and a
flattering one.

    break-even c* = mean(gross monthly return) / mean(notional traded)

What this is not
----------------
There is no market-impact term, no borrow cost, no capacity limit and no
per-name spread: a cell is a basket of a country's firms in an industry, and
its real cost is a cap-weighted blend of its constituents' costs, which this
repository has no data for. So `c*` is a CEILING on tradeability - the strategy
cannot be better than this - and the size diagnostics below say how much of the
book sits in cells small enough for that ceiling to be optimistic.

Usage
-----
    python src/study/cost_model.py
    python src/study/cost_model.py --neutralise country --min-cap-pct 25
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import os
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import config                                    # noqa: E402
import provenance                                # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "estimate_l1_given_l0", os.path.join(HERE, "estimate_l1_given_l0.py"))
est = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(est)

PERIODS = ((1996, 2004), (2005, 2014), (2015, 2024))
NEUTRAL = ("raw", "country", "country_industry")


# The residual group mean `neutralise` is allowed to leave behind, and where
# the ones it does not are collected. Read and cleared by `run_backtest`,
# once per neutralisation mode. REV-012.
NEUTRALITY_TOL = 1e-9
NONCONVERGED = []


def neutralise(cells, sig, mode, iters=30, tol=1e-12):
    """Demeaned signal, by `mode`.

    `country_industry` alternates: demean within country, then within
    industry, and repeat. One pass of each is NOT enough - removing industry
    means reintroduces country means - and a single sequential pass leaves a
    country tilt that the portfolio would then trade. Iterating to a fixed
    point is four lines and removes the argument.
    """
    keys = list(cells)
    z = np.array([sig[k] for k in keys], dtype=np.float64)
    if mode == "raw":
        return keys, z - z.mean()
    cc = [k.split("_", 1)[0] for k in keys]
    ii = [k.split("_", 1)[1] for k in keys]
    groups = [cc] if mode == "country" else [cc, ii]
    # NON-CONVERGENCE IS REPORTED, NOT SWALLOWED. The loop breaks on a fixed
    # point and otherwise falls out of `range(iters)` with no signal at all,
    # so a book this function called "country + industry neutral" could carry
    # an unremoved tilt and nothing said so - a control reporting a property
    # it had not established, which is the class this repository logs most
    # often. The residual group means are checked after the loop and the
    # caller is told. It has never fired on the committed panel; that is the
    # reason to keep the check, not to omit it. REV-012.
    for _ in range(iters):
        before = z.copy()
        for g in groups:
            sums, counts = defaultdict(float), defaultdict(int)
            for v, k in zip(z, g):
                sums[k] += v
                counts[k] += 1
            z = np.array([v - sums[k] / counts[k] for v, k in zip(z, g)])
        if np.max(np.abs(z - before)) < tol:
            break
    else:
        worst = 0.0
        for g in groups:
            sums, counts = defaultdict(float), defaultdict(int)
            for v, k in zip(z, g):
                sums[k] += v
                counts[k] += 1
            worst = max(worst, max(abs(sums[k] / counts[k]) for k in sums))
        if worst > NEUTRALITY_TOL:
            NONCONVERGED.append(worst)
    return keys, z


def weights(keys, z):
    s = np.abs(z).sum()
    if s <= 0:
        return {}
    return {k: float(v / s) for k, v in zip(keys, z)}


def run_backtest(months, sig_by_month, ret_by_month, cap_by_month, mode,
                 min_cap_pct):
    """(month, gross return, notional traded, diagnostics) per month."""
    out = []
    held = {}
    stats_nosize = [0]
    skipped, skipped_unwound, no_book = [0], [0.0], [0]
    for m in months:
        prev = est.prev_month(m)
        sig = sig_by_month.get(prev, {})
        ret = ret_by_month.get(m, {})
        # WHAT WAS INVESTABLE AT THE REBALANCE. The universe is cells that had
        # BOTH a signal and a portfolio return at t-1 - both observable then.
        # Two wrong versions preceded this one. Filtering on `c in ret`
        # (month-t returns) conditioned the book on month-t data and dropped
        # cells that stopped reporting DURING the month instead of holding and
        # unwinding them: a one-signed upward bias. Taking every cell with a
        # signal was worse in the other direction - `load_portfolios` drops
        # cells holding fewer than two firms, so roughly a third of signal
        # cell-months were never investable at all, and holding them at weight
        # earning zero models a position no one could have taken. It halved
        # the reported return, which looked like conservatism and was an
        # error. REV-008.
        prev_ret = ret_by_month.get(prev, {})
        # THE UNIVERSE IS WHAT WAS KNOWN AT THE REBALANCE. Filtering on
        # `c in ret` conditions the month-t book on month-t data: a cell that
        # stops reporting DURING the month is dropped from the book rather
        # than held and unwound, so the position that would have carried the
        # bad month never appears. The bias is one-signed and upward. A cell
        # with a signal but no realised return is now HELD at its weight and
        # earns 0.0 for the month - the honest stand-in for "no price" - and
        # is unwound at the next rebalance like anything else. REV-008.
        universe = [c for c in sig if c in prev_ret]
        if min_cap_pct > 0:
            # THE SIZE SCREEN PUT THE MONTH-t CONDITIONING BACK, three lines
            # under two comments explaining why it had been taken out.
            # `cap_by_month[m][c]` exists only if the cell has a row in
            # `portfolio_month.csv.gz` for month m, and build_cell_returns
            # writes one only when a constituent firm had a month-m RETURN -
            # so `caps.get(c)` is a month-t reporting indicator, and
            # `have = [c for c in universe if caps.get(c)]` dropped exactly
            # the cells that stop reporting DURING the month. Small on this
            # panel (44 of 342,541 universe cell-months, ~0.7 bp/yr on the
            # gross return) and reachable only through `--min-cap-pct`, which
            # no committed artefact uses - but it is a look-ahead offered to a
            # reader as a sensitivity, and it will not stay small on a panel
            # with more delistings. The cap LEVEL at m is start-of-month and
            # is fine; it is the existence test that leaks. A cell with no
            # month-m row keeps last month's capitalisation, and a cell with
            # neither passes the screen rather than vanishing from the book.
            # DEF-093.
            caps = cap_by_month.get(m, {})
            caps_prev = cap_by_month.get(prev, {})
            capv = {}
            for c in universe:
                v = caps.get(c) or caps_prev.get(c)
                if v:
                    capv[c] = v
            if universe:
                # A CELL WITH NO MEASURABLE SIZE IS DROPPED, NOT WAVED
                # THROUGH. The first version excluded unmeasurable cells from
                # the percentile denominator AND retained them
                # (`capv.get(c, cut) >= cut`), so `--min-cap-pct 50` over a
                # universe half of which had no cap held 30 of 40 cells rather
                # than 20: the screen did not drop the fraction its own name
                # promises, and the cells it waved through were precisely the
                # ones it targets - `build_cell_returns` writes an empty
                # `cap_usd_lag` exactly when the cell's total lagged weight is
                # zero. Dropping them is not a look-ahead: a cell with no
                # capitalisation at the rebalance, in either month, was not
                # investable then. Counted, so the cost is visible. REV-010.
                #
                # RANKED WITH THE WHOLE UNIVERSE, NOT AGAINST THE MEASURABLE
                # SUBSET. Taking the percentile over `capv` alone and THEN
                # dropping the unmeasurable cells removed them twice: a
                # universe half of which had no cap lost 75% of itself at
                # `--min-cap-pct 50`, not 50%. An unmeasurable cell is the
                # smallest cell there is - `build_cell_returns` writes an
                # empty `cap_usd_lag` exactly when the cell's lagged weight is
                # zero - so it ranks below every positive cap and the
                # percentile is taken over the universe as a whole. The flag
                # then drops the fraction its name promises, whatever share of
                # the universe is unmeasurable. REV-011.
                # BY RANK, NOT BY VALUE. A value percentile is degenerate
                # when the bottom of the distribution is a tie - and it is,
                # because every unmeasurable cell carries the same sentinel:
                # at `--min-cap-pct 25` over a universe half of which is
                # unmeasurable the 25th percentile IS the sentinel, `>= cut`
                # keeps every one of them, and the screen drops nothing. A
                # rank cut drops exactly the smallest `min_cap_pct` per cent
                # whatever the ties, and sorting on (cap, cell) makes it
                # independent of dict order. REV-011.
                order = sorted(universe, key=lambda c: (capv.get(c, -1.0), c))
                k = int(round(len(order) * min_cap_pct / 100.0))
                stats_nosize[0] += sum(1 for c in order[:k] if c not in capv)
                universe = order[k:]
        # A SKIPPED MONTH USED TO LEAVE THE BOOK IN PLACE, UNDRIFTED AND
        # UNPRICED. `continue` here jumped past the drift, the return and the
        # cost, so the next month the loop processed measured `traded` against
        # a book one or more months stale - a position held through a month
        # the backtest simply did not exist for, earning nothing and paying
        # nothing.
        #
        # A skip with a book open is now a LIQUIDATION MONTH: the held
        # positions earn their realised returns, the whole book is traded out,
        # and the row goes into `out` like any other - so the return is booked
        # and the notional is charged through `traded`, which is what
        # `summarise` and `net_at` read. An earlier version of this fix
        # counted the unwound notional into a side counter and printed that it
        # had been "charged for", which it had not been: nothing outside `out`
        # reaches the break-even or any net figure.
        #
        # AND THE FIRST MONTH IS NOT A SKIP. 1996-01 has no t-1 signal, so it
        # can never form a book; it is the start of the sample, not a gap in
        # it. The comment here used to say "all 347 months survive on the
        # committed panel", read off the artefact's own survivor count - the
        # panel holds 348 and this branch fires on the first of them every
        # run. Counting that as a skipped month would put a false diagnostic
        # on every green run. REV-012.
        def _degenerate(had_book):
            """Book out and price a month that cannot be rebalanced."""
            if not had_book:
                return None
            g = sum(v * ret.get(c, 0.0) for c, v in sorted(had_book.items()))
            tr = sum(abs(v) for v in had_book.values())
            return {"month": m, "gross": g, "traded": tr, "n": 0,
                    "small_share": 0.0}

        if len(universe) < 30:
            row = _degenerate(held)
            if row is not None:
                out.append(row)
                skipped_unwound[0] += row["traded"]
                skipped[0] += 1
            else:
                no_book[0] += 1
            held = {}
            continue
        keys, z = neutralise(universe, sig, mode)
        w = weights(keys, z)
        if not w:
            row = _degenerate(held)
            if row is not None:
                out.append(row)
                skipped_unwound[0] += row["traded"]
                skipped[0] += 1
            else:
                no_book[0] += 1
            held = {}
            continue
        # SORTED. Summing over a set of strings makes the addition order
        # depend on hash randomisation, so the result moved at the ULP between
        # processes and a byte-comparison of cost_model.json could never pass.
        # DEF-088.
        traded = sum(abs(w.get(c, 0.0) - held.get(c, 0.0))
                     for c in sorted(set(w) | set(held)))
        # `.get(c, 0.0)`: a held cell with no return this month earns
        # nothing rather than being silently absent from the book.
        gross = sum(w[c] * ret.get(c, 0.0) for c in sorted(w))
        # `cap_usd_lag` AT MONTH m is already the capitalisation month m
        # STARTED with (see build_cell_returns.py), which is exactly what is
        # known at the rebalance. Reading it at `prev` made it two months
        # stale. Not a look-ahead - it erred safe - but wrong. REV-008.
        caps = cap_by_month.get(m, {})
        capsp = cap_by_month.get(prev, {})
        small = 0.0
        if caps or capsp:
            def _cap(c):
                return caps.get(c) or capsp.get(c)
            vals = [_cap(c) for c in w if _cap(c)]
            if vals:
                q1 = np.percentile(vals, 25)
                small = sum(abs(wi) for c, wi in w.items()
                            if _cap(c) and _cap(c) <= q1)
        out.append({"month": m, "gross": gross, "traded": traded,
                    "n": len(w), "small_share": small})
        # drift the book with its own returns before the next rebalance
        drifted = {c: wi * (1.0 + ret.get(c, 0.0)) for c, wi in w.items()}
        s = sum(abs(v) for v in drifted.values())
        held = {c: v / s for c, v in drifted.items()} if s > 0 else {}
    if stats_nosize[0]:
        print(f"    --min-cap-pct dropped {stats_nosize[0]:,} cell-months with "
              f"no capitalisation in either month (REV-010)")
    if no_book[0]:
        print(f"    {no_book[0]:,} month(s) had no lagged signal and no book "
              f"to hold - the start of the sample, not a gap in it (REV-012)")
    if skipped[0]:
        print(f"    {skipped[0]:,} month(s) could not be rebalanced with a "
              f"book open; each was booked out at its realised return and "
              f"{skipped_unwound[0]:.2f} units of notional charged through "
              f"`traded` (REV-012)")
    nonconv = {"months": len(NONCONVERGED),
               "worst_residual_group_mean": (max(NONCONVERGED)
                                             if NONCONVERGED else 0.0)}
    if NONCONVERGED:
        print(f"    NEUTRALISATION DID NOT CONVERGE in "
              f"{len(NONCONVERGED):,} month(s); worst residual group mean "
              f"{max(NONCONVERGED):.2e}. The book called `{mode}`-neutral "
              f"carries a tilt that large. (REV-012)")
        NONCONVERGED.clear()
    return out, {"months_no_book": no_book[0],
                 "months_liquidated": skipped[0],
                 "notional_liquidated": round(skipped_unwound[0], 6),
                 "neutralisation_nonconverged": nonconv}


def summarise(rows, label, nw_lag=3):
    if len(rows) < 24:
        return None
    g = np.array([r["gross"] for r in rows])
    tr = np.array([r["traded"] for r in rows])
    mu, sd = float(g.mean()), float(g.std(ddof=1))
    # NEWEY-WEST, like the rest of the study. An i.i.d. standard error here
    # was not comparable to the NW(3) t-statistics the regression reports, and
    # the `country_industry` row sits at 1.68 - close enough to the line that
    # the choice of estimator decides which side of it the number lands on.
    # REV-008.
    nw = est.newey_west(g, nw_lag)
    t = (mu / nw) if nw and nw == nw else float("nan")
    be = (mu / tr.mean()) if tr.mean() > 0 else float("nan")
    return {"label": label, "months": len(rows), "nw_lag": nw_lag,
            "gross_mean_monthly": mu,
            "gross_ann_return": mu * 12,
            "gross_ann_vol": sd * math.sqrt(12),
            "gross_sharpe": (mu * 12) / (sd * math.sqrt(12)) if sd > 0 else None,
            "t_stat": t,
            "mean_traded_notional": float(tr.mean()),
            "ann_turnover_x": float(tr.mean()) * 12,
            "breakeven_cost_bps": be * 1e4,
            "mean_cells": float(np.mean([r["n"] for r in rows])),
            "weight_in_smallest_quartile":
                float(np.mean([r["small_share"] for r in rows]))}


def net_at(rows, bps, nw_lag=3):
    """A NEWEY-WEST t ON THE NET SERIES, not only on the gross one.

    `summarise` reports a NW t for the gross return and this function reported
    a mean and an i.i.d. Sharpe, so nothing in the artefact said whether the
    net return at any cost level was distinguishable from zero. That is the
    number a reader actually wants: the break-even is where the mean crosses,
    and the interesting question beside it is whether the mean was ever far
    enough from zero for the crossing to mean anything. The specification this
    module's own docstring calls "the tradeable form" has a GROSS t of 1.68,
    so the net t at any positive cost is below that by construction - saying
    so is the point. Same estimator and same lag as everywhere else in the
    study, so the numbers are comparable. REV-012.
    """
    g = np.array([r["gross"] for r in rows])
    tr = np.array([r["traded"] for r in rows])
    n = g - (bps / 1e4) * tr
    sd = n.std(ddof=1)
    nw = est.newey_west(n, nw_lag)
    return {"ann_return": float(n.mean() * 12),
            "sharpe": float((n.mean() * 12) / (sd * math.sqrt(12)))
            if sd > 0 else None,
            "t_stat": float(n.mean() / nw) if nw and nw == nw else None,
            "nw_lag": nw_lag}


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--component", default="foi_do",
                    help="the signal traded. foi_do is the study's result; "
                         "foi_up is reported as a control because the study "
                         "concludes it is noise, and a cost model that makes "
                         "noise look tradeable is broken.")
    ap.add_argument("--neutralise", choices=list(NEUTRAL) + ["all"],
                    default="all")
    ap.add_argument("--nw-lag", type=int, default=3,
                    help="Newey-West lag for the portfolio t-statistic, "
                         "matching the regression's default.")
    ap.add_argument("--min-cap-pct", type=float, default=0.0,
                    help="drop the smallest this%% of cells by lagged "
                         "capitalisation each month.")
    ap.add_argument("--costs", type=float, nargs="*",
                    default=[5, 10, 20, 30, 50])
    ap.add_argument("--no-hash", action="store_true")
    args = ap.parse_args()

    for p in (est.PORTF, est.SIGNAL):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")

    cell, _, _, _, _ = est.load_portfolios(args.weighting, args.min_firms)
    sig = est.load_signal(["foi"], args.min_coverage, placebo=False)[0]

    ret_by_month, sig_by_month = defaultdict(dict), defaultdict(dict)
    for (c, m), v in cell.items():
        ret_by_month[m][c] = v
    for (c, m), d in sig.items():
        if args.component in d:
            sig_by_month[m][c] = d[args.component]
    cap_by_month = defaultdict(dict)
    import csv as _csv
    import gzip as _gzip
    with _gzip.open(est.PORTF, "rt", encoding="utf-8", newline="") as fh:
        for r in _csv.DictReader(fh):
            if r.get("level") != "cell":
                continue
            try:
                cap_by_month[r["month"]][r["key"]] = float(r["cap_usd_lag"])
            except (TypeError, ValueError):
                pass

    months = sorted(ret_by_month)
    modes = list(NEUTRAL) if args.neutralise == "all" else [args.neutralise]
    res = {"component": args.component, "weighting": args.weighting,
           "min_firms": args.min_firms, "min_coverage": args.min_coverage,
           "min_cap_pct": args.min_cap_pct, "costs_bps": args.costs,
           "gross_notional": 1.0,
           "turnover_convention": ("one-way notional traded per unit of gross "
                                   "exposure; a full liquidation and "
                                   "re-establishment is 2.0"),
           "by_neutralisation": {}}

    print(f"signal: {args.component}   gross notional 1.0 (dollar-neutral)")
    hdr = (f"  {'neutralise':<18}{'mths':>5}{'ann ret':>9}{'ann vol':>9}"
           f"{'SR':>7}{'t':>7}{'turn/yr':>9}{'breakeven':>11}")
    print(hdr)
    for mode in modes:
        rows, diag = run_backtest(months, sig_by_month, ret_by_month,
                                  cap_by_month, mode, args.min_cap_pct)
        s = summarise(rows, mode, args.nw_lag)
        if not s:
            print(f"  {mode:<18} too few months")
            continue
        # `args.nw_lag`, NOT the default. `net_at` takes the lag and was
        # called without it, so under `--nw-lag 6` the artefact recorded a
        # gross t at lag 6 and every net t at lag 3, in a file whose own
        # docstring says the net t uses "the same lag as everywhere else in
        # the study". A default that silently diverges from the flag is the
        # DEF-078 shape - one rule, two places, nothing comparing them.
        # REV-012.
        s["net"] = {str(b): net_at(rows, b, args.nw_lag) for b in args.costs}
        # WHAT THE BACKTEST DROPPED, IN THE ARTEFACT AND NOT ONLY ON STDOUT.
        # `months` in this file is the count of rows that made it, so a reader
        # of the JSON could not tell that the panel held one more. REV-012.
        s["months_available"] = len(months)
        s["diagnostics"] = diag
        s["by_period"] = {}
        for lo, hi in PERIODS:
            sub = [r for r in rows if lo <= int(r["month"][:4]) <= hi]
            p = summarise(sub, f"{lo}-{hi}", args.nw_lag)
            if p:
                p["net"] = {str(b): net_at(sub, b, args.nw_lag)
                            for b in args.costs}
                s["by_period"][f"{lo}-{hi}"] = p
        res["by_neutralisation"][mode] = s
        print(f"  {mode:<18}{s['months']:>5}{s['gross_ann_return']:>8.2%}"
              f"{s['gross_ann_vol']:>9.2%}{s['gross_sharpe']:>7.2f}"
              f"{s['t_stat']:>7.2f}{s['ann_turnover_x']:>9.2f}"
              f"{s['breakeven_cost_bps']:>10.0f}b")
        print("      net Sharpe at "
              + "  ".join(f"{b:g}bp {s['net'][str(b)]['sharpe']:>5.2f}"
                          for b in args.costs))
        print(f"      mean cells {s['mean_cells']:.0f}, "
              f"{s['weight_in_smallest_quartile']:.1%} of gross weight in the "
              f"smallest quartile of cells by cap")
        for k, p in s["by_period"].items():
            print(f"      {k}  ann {p['gross_ann_return']:>7.2%}  "
                  f"SR {p['gross_sharpe']:>5.2f}  "
                  f"breakeven {p['breakeven_cost_bps']:>4.0f}bp")

    res["note"] = ("break-even is a CEILING: no market impact, no borrow, no "
                   "capacity limit, and a cell's true cost is a cap-weighted "
                   "blend of its constituents' costs, which this repository "
                   "has no data for.")
    res["_provenance"] = provenance.record(
        os.path.abspath(__file__), [est.PORTF, est.SIGNAL],
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("cost_model", ap, args)
    res["variant"] = variant
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not "
              "replaced.")
    config.write_json(res, path, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")


if __name__ == "__main__":
    main()
