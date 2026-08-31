"""
Monthly firm returns, from two incompatible sources, in one numeraire.

What this file turns into what
------------------------------
    comp.g_secd month-ends  ->  prccd / ajexdi x trfd, chained
    crsp.msf                ->  `ret`, which is already a total return
    comp.exrt_dly           ->  the numeraire
    crsp.msedelist          ->  the return the panel would otherwise not have
    crsp.ccmxpf_lnkhist     ->  permno -> gvkey, because everything else here
                                is keyed on gvkey

Output is ONE row per gvkey-month with both `ret_local` and `ret_usd`, plus the
currency and the flags that say which of the two is meaningful.

Five things that silently corrupt a return, and what is done about each
-----------------------------------------------------------------------
1. A GAP. If the previous observation is not the immediately preceding month,
   the ratio of two prices is a multi-month return wearing a one-month label.
   Chained only across adjacent months; anything else is NULL with `gap`.

2. A CURRENCY CHANGE. `curcdd` changes under a security 0.1-1% of the time.
   The local ratio across the change is a exchange-rate artefact. `ret_local`
   is NULL with `curchg`; `ret_usd` is still computed, because both legs are
   converted before the ratio is taken - which is the entire reason the USD
   series is built from converted levels rather than from `ret_local` times an
   FX return.

3. THE DELISTING MONTH. Compustat Global simply stops. CRSP has `dlret`, and
   where it is missing on a performance-related code the Shumway (1997) -30%
   is applied under `--delist shumway` (the default). `--delist dlret` uses
   only what CRSP recorded; `--delist none` uses neither. The affected rows
   carry `dlstcd` so the choice can be reversed downstream, and the global arm
   HAS no such correction available - that asymmetry is a limitation of the
   study, stated, not a bug to be patched over.

4. A VENDOR UNIT CHANGE. A Chilean security whose price is 2.0 for fourteen
   months and 2,000,000,000.0 for the next ten produces one return of
   +99,999,999,900% and twenty-three of exactly zero. Three screens: the
   Ince-Porter (2006) reversal pair, an adjustment-factor test for level
   shifts that never reverse, and a hard implausibility ceiling calibrated on
   seven sampled years. The reversal and ceiling screens run on BOTH arms -
   this study compares across countries, so a screen applied to one side of
   that comparison and not the other is a measurement difference aligned with
   the treatment. (The reversal screen fires 0 times on CRSP against 42 in two
   years of the global arm, which is a finding about the two vendors and not a
   reason to have skipped it. The adjustment-factor screen is Compustat-only
   because CRSP has no `ajexdi` to go wrong.) Every screened value is FLAGGED
   as well as nulled and `--screen none` recovers all of them, so the cost of
   screening is measurable rather than arguable.

5. MULTIPLE SHARE CLASSES. 5,228 global firms (7.3%) have more than one
   primary issue. One row per issue would weight those firms two to eight
   times in any cross-section. They are value-weighted by LAGGED market cap
   into a single firm return (`--multiclass largest` takes the biggest class
   instead), and `n_issues` records where it happened.

The FX direction is DISCOVERED, not assumed
--------------------------------------------
`comp.exrt_dly` can be published either as (fromcurd=BASE, tocurd=X) or as
(fromcurd=X, tocurd='USD'), and the two give reciprocal answers. Guessing wrong
inverts every non-USD return in the panel and nothing downstream would look
wrong - the series would still be a plausible-looking return.

So the loader reads the structure, decides which shape it has, and then CHECKS
the decision against known magnitudes (JPY is worth about a cent, GBP about a
dollar and a half). A failed anchor is a hard exit, not a warning. See DEF-063.

Usage
-----
    .\\py.ps1 src\\linkage\\build_return_panel.py
    .\\py.ps1 src\\linkage\\build_return_panel.py --to 2000      # quick pass
    .\\py.ps1 src\\linkage\\build_return_panel.py --delist dlret
    .\\py.ps1 src\\linkage\\build_return_panel.py --screen none
"""

from __future__ import annotations

import argparse
import csv
import gzip
import os
import sys
from collections import Counter, defaultdict
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
import provenance                             # noqa: E402

RET_DIR = os.path.join(config.RAW_DIR, "wrds", "returns")
UNIVERSE = os.path.join(config.RAW_DIR, "wrds", "universe.csv.gz")
CRSP_NAMES = os.path.join(config.RAW_DIR, "wrds", "pit_crsp_names.csv.gz")
CELLS = os.path.join(config.DATA_DIR, "derived", "firm_cell_year.csv.gz")
OUT = os.path.join(config.DATA_DIR, "derived", "returns_monthly.csv.gz")

# Shumway (1997), "The Delisting Bias in CRSP Data", JF 52(1). Performance
# related delisting codes whose delisting return CRSP did not record.
SHUMWAY_RETURN = -0.30
SHUMWAY_CODES = frozenset([500] + list(range(520, 585)))

# CRSP share codes for ordinary common equity. First digit 1 = ordinary common
# shares; second digit 0 = "not further defined", 1 = "need not be further
# defined". 12 is ordinary common of a company INCORPORATED OUTSIDE THE US and
# is deliberately excluded, along with ADRs, closed-end funds, REITs, units and
# certificates. (An earlier comment here described 11 as the
# incorporated-outside-the-US code. It is 12, and the error mattered: it hid
# the fact that a cross-listed foreign firm can be excluded from the US arm
# while its foreign listing is separately suppressed as CRSP-covered. See
# DEF-074.)
COMMON_SHRCD = frozenset(["10", "11"])

# A month with fewer than this many firm-months of returns in a cell cannot
# support a cross-sectional signal; mirrors build_cell_panel.py so the coverage
# trade is measured on the same definition it is being compared against.
MIN_YEARS_REPORTED = 6
MIN_MONTHS_IN_YEAR = 6

# Known magnitudes, in USD per unit, used ONLY to verify that the FX table was
# read in the direction it was actually published in. Wide enough to hold over
# any month in the sample; narrow enough that a reciprocal fails all of them.
# How far apart the two legs of a cross rate may be quoted before the cross is
# refused. Both legs are each pair's own last quote in the month.
FX_LEG_DAYS = 7

FX_ANCHORS = {"JPY": (0.002, 0.020), "GBP": (0.90, 2.40),
              "EUR": (0.70, 1.80), "CHF": (0.40, 1.80),
              "CAD": (0.50, 1.20), "AUD": (0.40, 1.30)}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def mi(datestr):
    """'1998-07-31' -> a month index. Adjacency is (b - a) == 1, always."""
    return int(datestr[:4]) * 12 + int(datestr[5:7]) - 1


def mlabel(m):
    return f"{m // 12:04d}-{m % 12 + 1:02d}"


def f(x):
    if x is None or x == "":
        return None
    try:
        v = float(x)
    except ValueError:
        return None
    return None if v != v else v


def _dayspan(a, b):
    """Calendar days between two ISO dates."""
    return (date(int(a[:4]), int(a[5:7]), int(a[8:10]))
            - date(int(b[:4]), int(b[5:7]), int(b[8:10]))).days


def opengz(p):
    return gzip.open(p, "rt", encoding="utf-8", newline="")


def ikey(x):
    """A join key that survives pandas.

    `crsp.msf.permno` arrives as `10000`. `ccmxpf_lnkhist.lpermno` arrives as
    `10000.0`, because that column has nulls, so pandas typed the whole column
    float before `to_csv` wrote it. String-equal on the two matches NOTHING,
    and the failure presents as a coverage statistic - "87,669 rows with no
    gvkey" - rather than as an error. See DEF-064.
    """
    x = (x or "").strip()
    if not x:
        return ""
    try:
        return str(int(float(x)))
    except ValueError:
        return x


# ---------------------------------------------------------------------------
# FX
# ---------------------------------------------------------------------------

def load_fx(path, verbose=True):
    """USD per one unit of each currency, at each month end.

    Returns (rates, meta). `rates[(cur, month_index)]` is a float.
    """
    # month -> currency -> (last day seen, rate as published)
    raw = defaultdict(dict)
    froms, tos = Counter(), Counter()
    n = 0
    with opengz(path) as fh:
        for d in csv.DictReader(fh):
            r = f(d.get("exratd"))
            if r is None or r <= 0:
                continue
            fr, to, day = d["fromcurd"], d["tocurd"], d["datadate"]
            froms[fr] += 1
            tos[to] += 1
            n += 1
            m = mi(day)
            slot = raw[m]
            # Month END, and the SAME end for every pair. Keeping the latest
            # day per pair independently lets `usd_per_base` and `x_per_base`
            # come from different calendar days when one series thins out -
            # immaterial in an ordinary month, exactly wrong in a currency's
            # last quoted month or at a redenomination.
            prev = slot.get((fr, to))
            if prev is None or day > prev[0]:
                slot[(fr, to)] = (day, r)
    if verbose:
        print(f"  {n:,} rate observations, {len(raw):,} months")
        print(f"  fromcurd: {len(froms)} distinct, top {froms.most_common(3)}")
        print(f"  tocurd:   {len(tos)} distinct, top {tos.most_common(3)}")

    # WHICH SHAPE IS THIS TABLE? The two possibilities give reciprocal answers.
    if len(froms) == 1 and len(tos) > 1:
        base, shape = next(iter(froms)), "base_to_x"
    elif len(tos) == 1 and len(froms) > 1:
        base, shape = next(iter(tos)), "x_to_base"
        if base != "USD":
            # This branch stores `exratd` DIRECTLY as USD-per-X, which is only
            # true when the single quote currency is USD. If the vendor ever
            # ships a single-quote table based on sterling - the base the
            # published table already uses on the other side - every rate would
            # be a GBP rate labelled USD, and the anchors CANNOT see it: with
            # GBP-per-unit values all six of them pass (JPY 0.0052, GBP 1.00,
            # EUR 0.85, CHF 0.88, CAD 0.58, AUD 0.52). The guard whose whole
            # purpose is to make a mislabelled numeraire impossible would not
            # have fired. See DEF-074.
            sys.exit(f"comp.exrt_dly has a single quote currency and it is "
                     f"{base}, not USD. This branch reads `exratd` as "
                     f"USD-per-unit, which would be wrong by the USD/{base} "
                     f"rate on every series, and the magnitude anchors cannot "
                     f"detect it. Convert through {base} explicitly before "
                     f"using this table.")
    else:
        sys.exit(f"cannot tell which side of comp.exrt_dly is the base: "
                 f"{len(froms)} fromcurd values and {len(tos)} tocurd values. "
                 f"Inspect the table before this file computes a single "
                 f"return - a reciprocal here inverts every non-USD series "
                 f"in the panel and nothing downstream would look wrong.")
    if verbose:
        print(f"  shape: {shape}, base {base}")

    rates = {}
    stale_leg = no_usd_month = nonpositive_rate = 0
    for m, slot in raw.items():
        if shape == "base_to_x":
            # published: units of X per one BASE. USD per X = (USD per BASE) /
            # (X per BASE).
            per = {to: (d_, v) for (fr, to), (d_, v) in slot.items()}
            per.setdefault(base, (None, 1.0))
            # COUNTED. A month with no USD quote drops the FX row for EVERY
            # currency in that month, and did so in silence - the loudest
            # possible consequence behind the quietest possible statement.
            # REV-008.
            if "USD" not in per:
                no_usd_month += 1
                continue
            usd_day, usd_per_base = per["USD"]
            for cur, (d_, x_per_base) in per.items():
                # THIS BRANCH CANNOT FIRE ON THE COMMITTED PIPELINE, and the
                # counter it feeds is published as a measurement. Every
                # `exratd <= 0` is dropped as the FX file is read, and the only
                # value injected afterwards is the 1.0 for the base currency
                # itself, so `nonpositive_rates: 0` in return_panel.json is
                # zero by construction rather than by evidence - the shape this
                # log has named four times (`duplicate_gvkey_months`,
                # `delist_no_monthly_row`, `crsp_deferred_month_ambiguous`,
                # and now this). It is KEPT rather than deleted because it is
                # the last line of defence if the read-side filter is ever
                # relaxed, and it is labelled here so nobody reads the zero as
                # a finding. REV-012.
                if x_per_base <= 0:
                    nonpositive_rate += 1
                    continue
                # The two legs are each that pair's own last quote in the
                # month, which is right when both trade to month end and wrong
                # when one series stops - a currency's final quoted month, or a
                # redenomination. Requiring a single shared month-end for every
                # pair would be cleaner and costs 1.9% of currency-months
                # (measured); a tolerance costs none and catches the case that
                # matters.
                if d_ and usd_day and abs(_dayspan(d_, usd_day)) > FX_LEG_DAYS:
                    stale_leg += 1
                    continue
                rates[(cur, m)] = usd_per_base / x_per_base
        else:
            per = {fr: v for (fr, to), (_, v) in slot.items()}
            for cur, v in per.items():
                rates[(cur, m)] = v
            rates[(base, m)] = 1.0
        rates[("USD", m)] = rates.get(("USD", m), 1.0)

    # DOES THE DECISION SURVIVE CONTACT WITH A KNOWN NUMBER? A reciprocal
    # passes every structural check and fails all of these.
    checked = []
    for cur, (lo, hi) in sorted(FX_ANCHORS.items()):
        vals = [v for (c, _), v in rates.items() if c == cur]
        if not vals:
            continue
        med = sorted(vals)[len(vals) // 2]
        ok = lo <= med <= hi
        checked.append((cur, med, ok))
        if verbose:
            print(f"  anchor {cur}  median {med:.6g} USD "
                  f"({'ok' if ok else 'OUT OF RANGE ' + f'[{lo}, {hi}]'})")
    if not checked:
        sys.exit("none of the anchor currencies is in the FX table, so the "
                 "direction cannot be verified. Refusing to convert.")
    bad = [c for c, _, ok in checked if not ok]
    if bad:
        sys.exit(f"FX direction check FAILED for {bad}. The table was read as "
                 f"'{shape}' with base {base}; the resulting USD values are "
                 f"not the right order of magnitude, which means the table is "
                 f"published the other way round or in a third shape. DO NOT "
                 f"use this panel until it is resolved - see DEF-063.")
    if verbose and stale_leg:
        print(f"  {stale_leg:,} currency-months skipped: the two legs' last "
              f"quotes are more than {FX_LEG_DAYS} days apart")
    if verbose and no_usd_month:
        print(f"  {no_usd_month:,} month(s) had NO USD quote, so every "
              f"currency in them was dropped")
    if verbose and nonpositive_rate:
        print(f"  {nonpositive_rate:,} currency-months had a non-positive "
              f"quoted rate")
    meta = {"observations": n, "shape": shape, "base": base,
            "legs_too_far_apart": stale_leg,
            "months_without_usd_quote": no_usd_month,
            "nonpositive_rates": nonpositive_rate,
            "currencies": len({c for c, _ in rates}),
            "months": len(raw),
            "anchors": {c: round(v, 8) for c, v, _ in checked}}
    return rates, meta


# ---------------------------------------------------------------------------
# universe: which issues are the firm
# ---------------------------------------------------------------------------

def load_primary(path=None, verbose=True):
    """(gvkey, iid) pairs that stand for the firm, and on what basis.

    `epf == 'Y'` is the rule the rest of this repository already uses for the
    primary issue (apply_cell_map.py, audit_universe.py, validate_cell_map.py),
    so it is the rule here. It is a PROXY for `g_security.prirow`, which is not
    in the extract. `secstat` is deliberately NOT used: it records whether the
    issue is active TODAY, so filtering on it would drop every dead firm and
    the survivorship bias would be introduced by the universe filter itself.
    """
    by_gvkey = defaultdict(list)
    with opengz(path or UNIVERSE) as fh:
        for d in csv.DictReader(fh):
            if d.get("arm") != "global" or d.get("tpci") != "0":
                continue
            by_gvkey[d["gvkey"]].append((d["iid"], d.get("epf", "")))
    primary, basis = {}, Counter()
    for g, issues in by_gvkey.items():
        epf = [i for i, e in issues if e.upper() == "Y"]
        if epf:
            primary[g] = set(epf)
            basis["epf"] += 1
        else:
            # LABELLED, not silent. A firm with no earnings-participation flag
            # still has common equity; dropping it would be a coverage choice
            # made invisibly inside a helper.
            primary[g] = {i for i, _ in issues}
            basis["no_epf_all_common"] += 1
    if verbose:
        print(f"  {len(primary):,} global firms, "
              f"{sum(len(v) for v in primary.values()):,} primary issues")
        for k, v in basis.most_common():
            print(f"    {k:<24}{v:>8,} firms")
        multi = sum(1 for v in primary.values() if len(v) > 1)
        print(f"    {multi:,} firms have more than one primary issue "
              f"({multi / max(len(primary), 1):.1%}) - value weighted")
    return primary, dict(basis)


# ---------------------------------------------------------------------------
# the global arm
# ---------------------------------------------------------------------------

def global_years(y0, y1):
    for y in range(y0, y1 + 1):
        p = os.path.join(RET_DIR, f"monthly_glb_{y}.csv.gz")
        if os.path.exists(p):
            yield y, p


def merged_global(y0, y1):
    """Every year of a firm, together, without loading a year into memory.

    The first version walked the year files one at a time, which put each
    firm's history in 32 disconnected pieces. That is fine for a return - the
    chain only needs the previous month, and a carry dictionary supplies it -
    and useless for anything that needs to look FORWARD, which the Ince-Porter
    reversal screen does.

    Every year file is sorted by (gvkey, iid, month), because that is what the
    server's `DISTINCT ON` had to order by. So a k-way merge on `gvkey` yields
    complete firm histories with at most one firm resident at a time, and the
    output becomes gvkey-sorted as a side effect, which every downstream join
    wants anyway.
    """
    handles, readers = [], []
    for _, path in global_years(y0, y1):
        fh = opengz(path)
        handles.append(fh)
        r = csv.DictReader(fh)
        first = next(r, None)
        if first is not None:
            readers.append({"row": first, "it": r, "last": "", "path": path})
    try:
        emitted = set()
        while readers:
            g = min(s["row"]["gvkey"] for s in readers)
            rows = []
            for s in readers:
                while s["row"] is not None and s["row"]["gvkey"] == g:
                    rows.append(s["row"])
                    nxt = next(s["it"], None)
                    if nxt is not None and nxt["gvkey"] < s["row"]["gvkey"]:
                        # the merge is only correct on sorted inputs, and an
                        # unsorted input would silently split firms in half
                        sys.exit(
                            f"{os.path.basename(s['path'])} is not sorted by "
                            f"gvkey ({s['row']['gvkey']} then {nxt['gvkey']}). "
                            f"The k-way merge in merged_global() assumes the "
                            f"server ordering and would split firms across "
                            f"iterations. Do not use this panel.")
                    s["row"] = nxt
            readers = [s for s in readers if s["row"] is not None]
            if g in emitted:
                sys.exit(f"gvkey {g} was yielded twice by the merge.")
            emitted.add(g)
            yield g, rows
    finally:
        for fh in handles:
            fh.close()


def emit_firm_month(g, month, per_iid, mode, out, stats):
    """Collapse one firm's share classes into one row."""
    every = list(per_iid.values())
    recs = [r for r in every if r["ret_usd"] is not None
            or r["ret_local"] is not None]
    if not recs:
        recs = every
    if len(every) > 1:
        stats["multiclass_firm_months"] += 1
    if mode == "largest" or len(recs) == 1:
        pick = max(recs, key=lambda r: (r["w"] or 0.0, r["iid"]))
        ret_l, ret_u = pick["ret_local"], pick["ret_usd"]
        cur = pick["cur"]
    else:
        # value weight on LAGGED cap. A class with no lagged cap cannot be
        # weighted; if none has one, fall back to equal weight and say so.
        wts = [(r, r["w"]) for r in recs if r["w"] and r["w"] > 0]
        if not wts:
            wts = [(r, 1.0) for r in recs]
            stats["multiclass_equal_weight"] += 1

        def blend(field):
            num = sum(w * r[field] for r, w in wts if r[field] is not None)
            den = sum(w for r, w in wts if r[field] is not None)
            return num / den if den else None

        ret_l, ret_u = blend("ret_local"), blend("ret_usd")
        curs = {r["cur"] for r in recs if r["cur"]}
        cur = curs.pop() if len(curs) == 1 else "MIX"
        if cur == "MIX":
            ret_l = None
    # DESCRIBE THE FIRM, NOT THE SURVIVORS. `n_issues`, the capitalisations
    # and the flag union used to be computed over `recs` - the classes whose
    # return survived the screens. A firm whose 90%-of-cap class was nulled
    # emitted a row reading `n_issues=1`, a market cap an order of magnitude
    # too small, and no flags at all: a clean single-class firm-month, with no
    # trace that most of the firm had been screened away. It also made market
    # cap jump between months purely as classes entered and left. See DEF-074.
    mcap = sum(r["mcap"] for r in every if r["mcap"] is not None) or None
    # THE WEIGHT MATCHES THE RETURN. `mktcap_usd` is the whole firm, because
    # that is what the row is about; `mktcap_usd_lag` is the portfolio weight,
    # and it must cover the classes whose return this row actually reports. A
    # firm whose 90%-of-cap class was screened away otherwise enters its cell
    # portfolio at ten times the weight of the return it contributes.
    lag = sum(r["w"] for r in recs if r["w"] is not None) or None
    allflags = sorted({x for r in every for x in r["flags"].split("|") if x})
    if len(recs) < len(every):
        allflags.append("partial_classes")
        stats["partial_classes"] += 1
    out.writerow({
        "gvkey": g, "month": mlabel(month), "source": "glb",
        "currency": cur or "", "n_issues": len(every),
        "ret_local": "" if ret_l is None else f"{ret_l:.8g}",
        "ret_usd": "" if ret_u is None else f"{ret_u:.8g}",
        "mktcap_usd": "" if mcap is None else f"{mcap:.8g}",
        "mktcap_usd_lag": "" if lag is None else f"{lag:.8g}",
        "dlstcd": "", "flags": "|".join(allflags),
    })
    stats["rows_glb"] += 1
    if ret_u is not None:
        stats["with_ret_usd"] += 1


def run_global(y0, y1, primary, fx, out, stats, crsp_months=None,
               screen="ince_porter", verbose=True):
    """`crsp_months` maps gvkey -> the set of month indices the US arm EMITTED.

    It used to be the CCM link's date spans, which is a different set in two
    ways that both lose data. A gvkey whose US listing is a share code the
    filter excludes - 12, ordinary common incorporated outside the US, or an
    ADR - was counted `crsp_not_common` and written nowhere, while its foreign
    listing was counted `skip_crsp_covers` and also written nowhere: the firm
    had no returns at all, split across two innocuous counters. And a link
    ending mid-month put that whole month inside the span while the day-level
    lookup rejected the msf row, losing every link's final month. See DEF-074.
    """
    crsp_months = crsp_months or {}
    n_firms = 0
    for g, rows in merged_global(y0, y1):
        pri = primary.get(g)
        if not pri:
            stats["skip_not_primary"] += len(rows)
            continue
        # A firm CRSP already covers is not taken twice. The overlap is real:
        # US-incorporated firms appear in `g_secd` through their foreign
        # listings, and 108 duplicate gvkey-months showed up in a two-year
        # pre-flight. Suppression is by MONTH, not by firm, because a link is
        # dated - a firm that leaves US listing in 2008 keeps its global
        # history from 2009 on.
        covered = crsp_months.get(g)
        by_iid = defaultdict(list)
        for d in rows:
            if d["iid"] not in pri:
                stats["skip_not_primary"] += 1
                continue
            by_iid[d["iid"]].append(d)
        if not by_iid:
            continue
        n_firms += 1
        buf = defaultdict(dict)
        for iid, rs in by_iid.items():
            rs.sort(key=lambda d: d["datadate"])
            carry = {}
            recs = []
            for d in rs:
                rec = one_security_month(d, carry, fx, stats)
                if rec is not None:
                    recs.append(rec)
            apply_screens(recs, stats, screen)
            for rec in recs:
                if covered and rec["m"] in covered:
                    stats["skip_crsp_covers"] += 1
                    continue
                buf[rec["m"]][iid] = rec
        for m in sorted(buf):
            emit_firm_month(g, m, buf[m], stats["_mode"], out, stats)
        if verbose and n_firms % 20000 == 0:
            print(f"    {n_firms:,} firms, {stats['rows_glb']:,} firm-months")
    if verbose:
        print(f"    {n_firms:,} firms, {stats['rows_glb']:,} firm-months")


# A return above this is reported but never deleted on its own: a microcap
# that goes from 0.001 to 0.295 really did rise 294x and the panel should not
# quietly decide otherwise.
EXTREME = 3.00
# Ince & Porter (2006). If two adjacent months multiply back to roughly
# nothing and one of them is enormous, the pair is a data error and a
# reversal, not a round trip anyone could have traded.
REVERSAL_PROD = 0.50
# A return driven by the ADJUSTMENT FACTOR rather than by the price. gvkey
# 244677 (ILS) has `ajexdi` fall from 69.05 to 0.0138 between two months - a
# factor of 5,000 - while its price moves 1.299 to 0.303. The implied return
# is +116,528% and it does NOT reverse, so the Ince-Porter screen never sees
# it. The discriminator is that the PRICE barely moved.
ADJ_ARTEFACT_PX = 2.00
# The downward mirror of EXTREME. A return is bounded below by -1, so the
# upward threshold (+300%) has no negative counterpart on the same scale; -0.90
# is the level at which a monthly equity return stops being a plausible move
# and starts being an adjustment-factor artefact. Deliberately NOT -0.99: real
# -95% months exist, and the test additionally requires the price to have
# barely moved AND the adjustment factor to have jumped by 50x.
ADJ_ARTEFACT_DOWN = 0.90
# ...and the adjustment factor must itself have moved by more than any real
# corporate action. A 5-for-1 split moves `ajexdi` by 5; gvkey 244677's
# artefact moves it by 5,000.
ADJ_JUMP = 50.0
# A hard implausibility ceiling, calibrated rather than chosen. Over seven
# sampled years (1995, 2000, 2005, 2010, 2015, 2020, 2024) the global arm
# produces 9,274 monthly returns above +100%. 327 of them exceed +1000%, and in
# almost every one the PRICE RATIO equals one plus the return to six decimal
# places - which is to say the price changed scale and nothing else did. Four
# exceed +1,000,000%, including a Chilean security whose price goes from 2.0 to
# 2,000,000,000.0 and stays there, having not traded in either of the two years
# around it. Above this line the population is vendor unit changes with a
# handful of real returns mixed in; below it, the reverse. Flagged always,
# nulled only under the default screen, and counted in the summary either way.
MAX_PLAUSIBLE = 9.00


def apply_screens(recs, stats, mode):
    """Flag, then optionally null. Never both silently.

    ORDER MATTERS, and the first version got it wrong. It nulled implausible
    records in the first pass and then ran the pair test, which reads
    `ret_local` and skips a record whose value is already None. So for a price
    that goes 0.11 -> 2012.50 -> 0.12, the +1,829,400% up-leg was killed and
    its -99.99% partner was never examined: it landed in the panel with no
    flag at all. The pair test now runs on a SNAPSHOT taken before any kill,
    and every kill is applied last.

    A second consequence of the same mistake: the ceiling is one-sided by
    construction, since a return is bounded below by -1 and can never be more
    negative than -100%. Nothing here can flag a large negative artefact on its
    own; only the pair test reaches those, which is exactly why it must not be
    starved of its partner.

    `mode == "none"` flags and keeps every number, so the screen can be turned
    off and the difference measured rather than argued about.
    """
    def add(rec, flag):
        fl = [x for x in rec["flags"].split("|") if x]
        if flag not in fl:
            fl.append(flag)
            rec["flags"] = "|".join(fl)

    # the value each record had BEFORE any screen touched it
    snap = [(r["ret_local"] if r["ret_local"] is not None else r["ret_usd"])
            for r in recs]
    kills = set()

    for i, (r, v) in enumerate(zip(recs, snap)):
        if v is None:
            continue
        if abs(v) > EXTREME:
            add(r, "extreme")
            stats["extreme"] += 1
        if abs(v) > MAX_PLAUSIBLE:
            add(r, "implausible")
            stats["implausible"] += 1
            kills.add(i)
            # NO `continue`. A record can be both implausible and an
            # adjustment artefact, and skipping the second test hid it in
            # `--screen none` - the one mode that exists so the cost of each
            # screen can be measured separately.
        # An adjustment-factor artefact needs the ADJUSTMENT to have moved, not
        # merely the return to be large while the price is not. The first
        # version tested only the price ratio, which a split also moves: a
        # stock that genuinely returns +350% while doing a 5-for-1 split has
        # pxr = 0.9 and was nulled. Splits cluster after run-ups, so that trims
        # the right tail exactly where real extreme returns live.
        #
        # SYMMETRIC. This tested `v > EXTREME`, so it could only ever see an
        # UPWARD artefact. The mirror is a real and common shape - an
        # adjustment factor that moves the wrong way turns a flat month into
        # roughly -99.98%, which is far too small in magnitude for the
        # MAX_PLAUSIBLE ceiling (that bites at |v| > 9) and is bounded below
        # by -1 so it can never reach it. The paragraph above says as much:
        # "nothing here can flag a large negative artefact on its own; only
        # the pair test reaches those". The pair test needs a PARTNER month,
        # so a one-sided artefact at the start or end of a listing, or with a
        # gap beside it, had nothing looking at it at all. A large move in
        # either direction against an unmoved price and a jumped adjustment
        # factor is the same defect. REV-008.
        big = (v > EXTREME) or (v < -ADJ_ARTEFACT_DOWN)
        if (big and r["pxr"] is not None
                and r["pxr"] < ADJ_ARTEFACT_PX
                and r["ajr"] is not None
                and not (1.0 / ADJ_JUMP <= r["ajr"] <= ADJ_JUMP)):
            add(r, "adj_artefact")
            stats["adj_artefact"] += 1
            kills.add(i)

    hits = set()
    for i in range(len(recs) - 1):
        a_, b_ = recs[i], recs[i + 1]
        ra, rb = snap[i], snap[i + 1]
        if b_["m"] - a_["m"] != 1 or ra is None or rb is None:
            continue
        if max(ra, rb) < EXTREME:
            continue
        if (1.0 + ra) * (1.0 + rb) - 1.0 < REVERSAL_PROD:
            hits.add(i)
            hits.add(i + 1)
    for i in hits:
        add(recs[i], "reversal")
    # counted as DISTINCT records, not as two per pair: a record belonging to
    # two overlapping pairs was counted twice under `--screen none`, where
    # nothing is nulled, so the counter and the flag population disagreed in
    # precisely the mode used to measure the screen's cost.
    stats["reversal"] += len(hits)

    if mode != "none":
        for i in kills | hits:
            recs[i]["ret_local"] = None
            recs[i]["ret_usd"] = None


def one_security_month(d, carry, fx, stats):
    g, iid = d["gvkey"], d["iid"]
    m = mi(d["datadate"])
    px, aj, tr = f(d.get("prccd")), f(d.get("ajexdi")), f(d.get("trfd"))
    cur = (d.get("curcdd") or "").strip()
    flags = []
    if px is None or px <= 0 or aj is None or aj == 0:
        stats["skip_no_price"] += 1
        return None
    tr_missing = tr is None
    if tr_missing:
        # a price return is NOT a total return; the row stays, labelled, and
        # the level is built without the dividend factor so the gap is visible
        # rather than imputed as 1.0 forever.
        tr = 1.0
        flags.append("no_trfd")
        stats["no_trfd"] += 1
    tri_l = px / aj * tr
    rate = fx.get((cur, m))
    tri_u = tri_l * rate if rate else None
    if rate is None:
        flags.append("no_fx")
        stats["no_fx"] += 1

    cshoc = f(d.get("cshoc"))
    mcap = (cshoc * px * rate) if (cshoc and rate) else None

    prev = carry.get((g, iid))
    ret_l = ret_u = pxr = ajr = None
    if prev is not None:
        if m - prev["m"] != 1:
            flags.append("gap")
            stats["gap"] += 1
        elif prev["tr_missing"] != tr_missing:
            # `trfd` appearing or disappearing changes what the LEVEL means.
            # Dividing a total-return level by a price-only level returns the
            # cumulative dividend factor, not a return - a flat-priced security
            # with trfd 1.85 -> null -> 1.85 yields -45.9% then +85.0%, and
            # neither month is extreme enough for any screen to see it.
            # Measured across 1996-2024: this happens 0 times, so the guard
            # costs nothing and closes the case rather than relying on that.
            flags.append("trfd_break")
            stats["trfd_break"] += 1
        else:
            if prev["px"]:
                pxr = px / prev["px"]
            if prev["aj"]:
                ajr = aj / prev["aj"]
            if prev["cur"] != cur:
                flags.append("curchg")
                stats["curchg"] += 1
            elif prev["tri_l"] and prev["tri_l"] > 0:
                ret_l = tri_l / prev["tri_l"] - 1.0
            if pxr == 1.0:
                # the price did not move at all. Compustat Global carries the
                # last price for a security that did not trade, so a zero
                # return here can be a real flat month or no month at all -
                # 8.3% of the panel, which is far too large to leave unlabelled
                flags.append("stale")
                stats["stale"] += 1
            if tri_u is not None and prev["tri_u"]:
                ret_u = tri_u / prev["tri_u"] - 1.0
    else:
        flags.append("first")
    carry[(g, iid)] = {"m": m, "tri_l": tri_l, "tri_u": tri_u, "cur": cur,
                       "mcap": mcap, "px": px, "aj": aj,
                       "tr_missing": tr_missing}
    return {"m": m, "iid": iid, "ret_local": ret_l, "ret_usd": ret_u,
            "cur": cur, "mcap": mcap, "pxr": pxr, "ajr": ajr,
            "w": (prev or {}).get("mcap"), "flags": "|".join(flags)}


# ---------------------------------------------------------------------------
# the US arm
# ---------------------------------------------------------------------------

def load_intervals(path, key, start, end, value, keep=None):
    out = defaultdict(list)
    with opengz(path) as fh:
        for d in csv.DictReader(fh):
            if keep and not keep(d):
                continue
            out[ikey(d[key])].append((d[start] or "0000-00-00",
                                      d[end] or "9999-12-31",
                                      tuple(d[v] for v in value)))
    for v in out.values():
        v.sort()
    return out


def _match(intervals, key, day):
    """The interval covering `day`, as `(end, value)`, or None.

    THE END DATE IS RETURNED because `run_crsp` has to break ties between two
    permnos claiming one gvkey-month, and the interval that closed latest is
    the one in force when trading stopped - the criterion REV-011's flush
    comment stated and its sort key did not implement. `lookup` and
    `lookup_month` are the value-only wrappers, and both delegate here so the
    day test cannot drift between the version that reports an end date and the
    version that does not. REV-012.
    """
    for a, b, v in intervals.get(key, ()):
        if a <= day <= b:
            return (b, v)
    return None


def _match_month(intervals, key, day):
    """`_match`, widened to the MONTH `day` falls in. See `lookup_month`."""
    m = _match(intervals, key, day)
    if m is not None:
        return m
    m0 = day[:8] + "01"
    best = None
    for a, b, v in intervals.get(key, ()):
        if a <= day and b >= m0 and (best is None or b > best[0]):
            best = (b, v)
    return best


def _desc(s):
    """A sort key that orders `s` DESCENDING inside an ascending tuple key.

    The strings this is applied to are fixed-width `YYYY-MM-DD` dates, defaults
    included (`load_intervals` writes "0000-00-00" and "9999-12-31"), so
    negating the code points reverses the order exactly. That is the same
    assumption every date comparison in this module already makes - `a <= day
    <= b` is a string comparison - so this is no weaker than `lookup`.
    """
    return tuple(-ord(c) for c in s)


def lookup(intervals, key, day):
    m = _match(intervals, key, day)
    return m[1] if m is not None else None


def lookup_month(intervals, key, day):
    """`lookup`, for an observation that stands for a MONTH rather than a day.

    THE DELISTING MONTH WAS BEING DROPPED, AND THE COUNTER BUILT TO CATCH IT
    COULD NOT. CRSP's monthly file dates an observation at the month end, while
    `ccmxpf_lnkhist.linkenddt` and `stocknames.nameenddt` close on the
    DELISTING date. For a security that delists mid-month the day-level test
    `a <= day <= b` is false for the month-end date, so the whole row was
    `continue`d as `crsp_no_gvkey` or `crsp_no_shrcd` before `crsp_return()`
    ran - and the delisting return went with it. That is the firm's worst
    month, removed from the panel, in the one arm this repository claims is
    corrected for it: `results/return_panel.json` says the non-US arm is
    "survivorship-biased upward in the exit month" and this made the US arm
    biased the same way.

    `run_global`'s own docstring already records the mechanism from the real
    extract - "a link ending mid-month put that whole month inside the span
    while the day-level lookup rejected the msf row, losing every link's final
    month" - and DEF-074 changed which set is used for cross-arm SUPPRESSION
    without changing the row loss. For a US-only firm with no Compustat Global
    listing the month is lost from both arms.

    The diagnostic could not see it either. `delist_no_monthly_row` counts
    permnos not in `seen_permnos`, and `seen_permnos.add(p)` happens BEFORE
    both filters, so a permno whose delisting month was dropped is still
    "seen". It read 0 in the published run and would read 0 under any size of
    this defect. It now counts events whose month produced no EMITTED row,
    which is the question its name asks.

    An interval that overlaps the month is in force for that month. A row is
    still matched by the day test first, so nothing that worked changes; only
    the final month, which had no match at all, now resolves - to the interval
    ending latest inside the month, which is the one in force when trading
    stopped.

    THE FALLBACK IS NOT SAFE TO APPLY UNCONDITIONALLY, and the first version
    of this fix applied it unconditionally. A gvkey's primary CCM link handing
    over from one permno to another mid-month is the ordinary succession
    pattern: permno A's link closes 03-15, permno B's opens 03-16, neither
    overlaps, both are LU/P, both are common equity. Under a blanket fallback
    A resolves by overlap and B resolves by day, the arm writes TWO rows for
    one gvkey-month, and `run_crsp`'s duplicate guard `sys.exit`s the whole
    build - inside the open output file, leaving a valid-gzip, US-only,
    duplicate-bearing panel on disk with no JSON beside it. A fix for a
    survivorship bias that aborts the pipeline on a common link pattern is
    worse than the bias.

    So `run_crsp` DEFERS every row this fallback resolves: it is written at the
    end, and only if no other permno claimed that gvkey-month by the strict day
    test. When a gvkey continues under a successor permno, the successor's row
    IS the firm's month and the predecessor's would be a double count.

    REV-010 also gated the fallback on the permno having a DELISTING dated in
    that month, on the reasoning that this is the case the fix exists for. That
    gate was wrong and REV-011 removes it. The deferral alone prevents the
    abort - a 500-case fuzz over CCM-realistic link successions produced ZERO
    duplicate aborts with the fallback ungated - while the gate silently
    reinstated DEF-095's row loss for every mid-month link close that carries
    no `msedelist` record, which is what happens when a gvkey simply stops
    being linked. Measured on the same fuzz: **232 gvkey-months** the gated
    build drops and the ungated one recovers. And the test written to justify
    the gate passed with the gate removed, which is how it survived a round.
    DEF-095, REV-010, corrected in REV-011. The body moved to `_match_month`
    in REV-012, unchanged, so that `run_crsp` can also read the end date of the
    interval this picks; the behaviour of this function is what it was.
    """
    m = _match_month(intervals, key, day)
    return m[1] if m is not None else None


LINK_KEEP = (lambda d: (d["linktype"] in ("LU", "LC")
                        and d["linkprim"] in ("P", "C") and d["lpermno"]))


def load_link():
    """The CCM link, twice: keyed by permno, and as gvkey month spans.

    The spans view is now used only to size the link in the run log.
    Suppression moved to the set of gvkey-months the US arm actually EMITS
    (DEF-074), because the link table is not that set: a share code the filter
    excludes, or a link ending mid-month, leaves a month inside the span that
    CRSP never wrote, and the firm lost it from both arms.
    """
    link = load_intervals(os.path.join(RET_DIR, "ccm_link.csv.gz"), "lpermno",
                          "linkdt", "linkenddt", ["gvkey"], keep=LINK_KEEP)
    spans = defaultdict(list)
    for _, rows in link.items():
        for a, b, (gv,) in rows:
            spans[gv].append((mi(a), mi(min(b, "9999-12-01"))))
    return link, dict(spans)


CRSP_MISSING = frozenset((-66.0, -77.0, -88.0, -99.0))


def _cret(x):
    """A CRSP return, with the special missing-value codes removed.

    CRSP encodes "no valid price" as -66, -77, -88 or -99 in some vintages.
    This extract contains none of them - checked, 0 of 5,153,763 cells - but
    `f()` would pass them straight through, `--screen none` would write -66.0
    into the panel as a return, and `crsp_reversals` would compute
    (1+r)(1+r') on them and poison the neighbour's pair test in BOTH screen
    modes. The guard costs one comparison.
    """
    v = f(x)
    if v is None or v in CRSP_MISSING or v < -1.0:
        return None
    return v


def crsp_return(d, dl, delist):
    """The month's return, delisting included. Shared by both CRSP passes so
    the screen sees the same number the panel writes."""
    r = _cret(d.get("ret"))
    flags, code = [], ""
    ev = dl.get(ikey(d["permno"]))
    if ev and ev[0][:7] == d["date"][:7] and delist != "none":
        code = ev[1]
        dret = _cret(ev[2])
        if dret is None and delist == "shumway" and \
                _icode(code) in SHUMWAY_CODES:
            dret = SHUMWAY_RETURN
            flags.append("delist_shumway")
        elif dret is not None:
            flags.append("delist")
        if dret is not None:
            r = (1.0 + r) * (1.0 + dret) - 1.0 if r is not None else dret
    return r, code, flags


def crsp_reversals(y0, y1, dl, delist, verbose=True):
    """The Ince-Porter pair test on the US arm too.

    `crsp.msf` does not arrive grouped by permno - 5,410 permno blocks are
    interrupted - so the pair test needs the series assembled first, which is
    why this is a separate pass rather than a line in the writing loop.

    Screening only the non-US arm would have been cheaper and wrong: this study
    compares across countries, so a screen applied to one side of that
    comparison and not the other is a measurement difference aligned with the
    treatment. It fires far less often here, which is the finding, not the
    reason to skip it.
    """
    series = defaultdict(list)
    lo, hi = f"{y0}-01-01", f"{y1}-12-31"
    with opengz(os.path.join(RET_DIR, "crsp.csv.gz")) as fh:
        for d in csv.DictReader(fh):
            if d["date"] < lo or d["date"] > hi:
                continue
            r, _, _ = crsp_return(d, dl, delist)
            if r is not None:
                series[ikey(d["permno"])].append((mi(d["date"]), r))
    hits = set()
    for p, rs in series.items():
        rs.sort()
        for (ma, ra), (mb, rb) in zip(rs, rs[1:]):
            if mb - ma != 1 or max(ra, rb) < EXTREME:
                continue
            if (1.0 + ra) * (1.0 + rb) - 1.0 < REVERSAL_PROD:
                hits.add((p, ma))
                hits.add((p, mb))
    if verbose:
        print(f"  reversal screen: {len(hits):,} of "
              f"{sum(len(v) for v in series.values()):,} US security-months")
    return hits


# THE PER-SCREEN TALLIES OF A ROW NOBODY KNEW WOULD BE WRITTEN. A deferred
# row is counted through `stale`, `extreme`, `implausible`, `reversal`,
# `crsp_no_ret` and the two delisting counters as it is built, and only later
# found to be superseded or outranked and dropped. Those counters exist to be
# COMPARED against the global arm's, where nothing is deferred, so an
# over-count on the US side is a difference between arms that no screen
# caused. `with_ret_usd` was already deferred correctly - it is incremented at
# the flush, not in the loop - and these were not. REV-012.
# KEYED BY THE FLAG, NOT BY THE COUNTER. `crsp_return` returns the flag
# "delist" and the writing loop files it under `delist_dlret`; the two names
# are different and a map keyed by the counter name would silently miss it.
SCREEN_COUNTER = {
    "stale": "stale", "extreme": "extreme", "implausible": "implausible",
    "reversal": "reversal", "no_ret": "crsp_no_ret",
    "delist_shumway": "delist_shumway", "delist": "delist_dlret",
}


def _uncount(row, stats):
    """Give back the tallies of a deferred row that was never written."""
    for fl in row["flags"].split("|"):
        if fl in SCREEN_COUNTER:
            stats[SCREEN_COUNTER[fl]] -= 1


def run_crsp(y0, y1, fx, out, stats, delist, shrcd_filter, link=None,
             screen="ince_porter", verbose=True, emitted=None):
    dup_examples = {}
    if link is None:
        link = load_intervals(os.path.join(RET_DIR, "ccm_link.csv.gz"),
                              "lpermno", "linkdt", "linkenddt", ["gvkey"],
                              keep=LINK_KEEP)
    names = load_intervals(os.path.join(config.RAW_DIR, "wrds",
                                        "pit_crsp_names.csv.gz"),
                           "permno", "namedt", "nameenddt", ["shrcd"])
    dl = {}
    with opengz(os.path.join(RET_DIR, "crsp_delist.csv.gz")) as fh:
        for d in csv.DictReader(fh):
            dl[ikey(d["permno"])] = (d["dlstdt"], d["dlstcd"],
                                     f(d.get("dlret")))
    if verbose:
        print(f"  {len(link):,} linked permnos, {len(names):,} in stocknames, "
              f"{len(dl):,} delisting events")

    reversals = crsp_reversals(y0, y1, dl, delist, verbose) \
        if screen != "none" else set()

    lo, hi = f"{y0}-01-01", f"{y1}-12-31"
    seen_permnos = set()
    emitted_months = set()      # (permno, YYYY-MM) that reached the output
    strict_claimed = set()      # (gvkey, YYYY-MM) resolved by the DAY test
    deferred = []               # overlap-resolved months, held back
    amb_examples = {}           # gvkey-months two deferred rows both claim
    msf_months = set()          # (permno, YYYY-MM) present in crsp.csv.gz
    with opengz(os.path.join(RET_DIR, "crsp.csv.gz")) as fh:
        for d in csv.DictReader(fh):
            day = d["date"]
            if day < lo or day > hi:
                stats["crsp_out_of_window"] += 1
                continue
            p = ikey(d["permno"])
            seen_permnos.add(p)
            msf_months.add((p, day[:7]))
            # THE STRICT TEST FIRST, ALWAYS; the month-overlap fallback only
            # when it fails, and every row it resolves is DEFERRED. See
            # lookup_month - REV-010 for the deferral, REV-011 for why the
            # fallback is no longer gated on a delisting record.
            ev = dl.get(p)
            delisting_here = bool(ev and ev[0][:7] == day[:7])
            m = _match(link, p, day)
            deferred_row = False
            if m is None:
                m = _match_month(link, p, day)
                if m is None:
                    stats["crsp_no_gvkey"] += 1
                    continue
                deferred_row = True
            # WHEN THIS PERMNO'S COVERAGE ENDED: the EARLIER of the two
            # intervals a row needs. The CCM link and the share-code span must
            # BOTH hold, so the permno stops being an observation at whichever
            # closes first. It ranks this row against another permno's claim on
            # the same gvkey-month at the flush below and plays no part in
            # whether the row is written.
            #
            # REV-012 first wrote the LINK's close here unconditionally, and a
            # row is deferred by EITHER interval. A row deferred by
            # `stocknames` alone carries a link that is still open, so its
            # close was the month end or `9999-12-31` and it outranked every
            # link-deferred row automatically: the permno whose coverage
            # stopped on the 5th beat the one that traded to the 25th, and the
            # loss was filed as a decision. Two such rows tied at `9999-12-31`
            # and printed as an ambiguity "whose links closed mid-month on the
            # SAME date", where neither link had closed at all. The suite could
            # not see it because every CRSP fixture set `linkenddt` equal to
            # `nameenddt`. Found by the REV-012 audit of REV-012.
            row_close, gv = m
            if shrcd_filter:
                scm = _match(names, p, day)
                if scm is None:
                    scm = _match_month(names, p, day)
                    if scm is not None:
                        deferred_row = True
                if scm is None:
                    stats["crsp_no_shrcd"] += 1
                    continue
                name_close, sc = scm
                row_close = min(row_close, name_close)
                if ikey(sc[0]) not in COMMON_SHRCD:
                    stats["crsp_not_common"] += 1
                    continue
            r, code, flags = crsp_return(d, dl, delist)
            for fl in flags:
                stats["delist_shumway" if fl == "delist_shumway"
                      else "delist_dlret"] += 1
            # A STALE month on the US side too. Without this the `stale` flag
            # existed only on Compustat Global rows, so `--max-stale` dropped
            # non-US cell-months and never a US one - a screen aligned with the
            # country dimension the study compares across, which is the DEF-060
            # error in a new place. `retx` is the price-only return, so
            # `retx == 0` is the exact analogue of the global arm's `pxr == 1`.
            rx0 = f(d.get("retx"))
            if rx0 == 0.0:
                flags.append("stale")
                stats["stale"] += 1
            if r is not None:
                if abs(r) > EXTREME:
                    flags.append("extreme")
                    stats["extreme"] += 1
                # `if`, NOT `elif`. A record can be BOTH implausible and one
                # leg of a reversal pair, and the global arm's `apply_screens`
                # carries an explicit "NO `continue`" comment for exactly that
                # reason. This arm used `elif`, so a record that was both was
                # counted once here and twice there - and the two counters
                # exist to be COMPARED, as the per-screen cost of the US and
                # non-US arms. The screen's effect was identical either way;
                # the diagnostic built to measure it was not. REV-008.
                if abs(r) > MAX_PLAUSIBLE:
                    flags.append("implausible")
                    stats["implausible"] += 1
                    if screen != "none":
                        r = None
                if (p, mi(day)) in reversals:
                    flags.append("reversal")
                    stats["reversal"] += 1
                    if screen != "none":
                        r = None
            if r is None:
                flags.append("no_ret")
                stats["crsp_no_ret"] += 1
            px, sh = f(d.get("prc")), f(d.get("shrout"))
            mcap = abs(px) * sh * 1000.0 if (px and sh) else None
            # Start-of-month cap, which is what a portfolio weight has to be:
            # weighting by the cap a month PRODUCED puts the outcome in its own
            # weight. The global arm carries the previous month's value
            # directly; CRSP rows do not arrive grouped by permno, so it is
            # backed out of `retx` - the price-only return - which is exact
            # whenever the share count did not move inside the month. One
            # quantity, two derivations, both stated.
            rx = f(d.get("retx"))
            mcap_lag = (mcap / (1.0 + rx)
                        if (mcap and rx is not None and rx > -1.0) else None)
            row = {
                "gvkey": gv[0], "month": day[:7], "source": "crsp",
                "currency": "USD", "n_issues": 1,
                "ret_local": "" if r is None else f"{r:.8g}",
                "ret_usd": "" if r is None else f"{r:.8g}",
                "mktcap_usd": "" if mcap is None else f"{mcap:.8g}",
                "mktcap_usd_lag": ("" if mcap_lag is None
                                   else f"{mcap_lag:.8g}"),
                "dlstcd": code, "flags": "|".join(flags),
            }
            if deferred_row:
                # Resolved only by the month-overlap fallback. Held back until
                # every strict match is known, because a successor permno may
                # claim this gvkey-month by the day test and its row is the
                # firm's month. See lookup_month, REV-010.
                deferred.append((gv[0], day[:7], p, row, delisting_here,
                                 row_close))
                continue
            strict_claimed.add((gv[0], day[:7]))
            out.writerow(row)
            stats["rows_crsp"] += 1
            emitted_months.add((p, day[:7]))
            if emitted is not None:
                # A SET ABSORBS THE DUPLICATE IT SHOULD REPORT. Two permnos
                # can link to one gvkey in one month - a share-class pair, or
                # a link whose LINKDT range overlaps its successor - and both
                # then write a row into the panel for the same firm-month. The
                # global arm has an explicit duplicate check; this arm recorded
                # the month in a set, so the second row was absorbed silently
                # and the cell portfolio counted the firm twice. REV-008.
                mth = mi(day)
                seen_m = emitted.setdefault(gv[0], set())
                if mth in seen_m:
                    stats["crsp_duplicate_gvkey_month"] += 1
                    dup_examples.setdefault((gv[0], mth), []).append(p)
                seen_m.add(mth)
            if r is not None:
                stats["with_ret_usd"] += 1

    # THE DEFERRED DELISTING MONTHS, now that every strict claim is known.
    # A gvkey-month a successor permno already claimed by the day test is that
    # successor's month; writing the predecessor's delisting row beside it
    # would double the firm's weight in its cell portfolio, which is precisely
    # what the duplicate guard below exists to stop. REV-010.
    # ORDERED, NOT FILE-ORDERED. Two deferred rows can land on one
    # gvkey-month - a dual-class firm whose permnos both close mid-month - and
    # the first version resolved that by whichever appeared first in
    # `crsp.csv.gz`: the same firm-month came out -0.415 or -0.68 depending on
    # row order, silently, because the loser was filed as
    # `..._superseded`, a counter whose comment says it means "a successor
    # claimed it by the day test". A delisting row is the better claim than a
    # bare link close, and after that the permno whose COVERAGE ended latest is
    # the one in force when trading stopped; permno breaks the remaining tie so
    # the result does not depend on file order at all. A genuine ambiguity - two
    # deferred rows with the same standing - is reported rather than absorbed.
    # REV-011.
    # THE CLOSE-DATE LEVEL WAS DOCUMENTED AND NOT IMPLEMENTED. The sort key
    # went straight from the delisting flag to the permno, so the sentence
    # above described a rule under which the winner was in fact decided by
    # permno NUMBER - an arbitrary criterion the comment specifically claims is
    # only the last resort. `_desc` puts the later close first; `row_close` is
    # carried from the loop for exactly this. REV-012.
    deferred.sort(key=lambda t: (t[1], t[0], not t[4], _desc(t[5]), t[2]))
    seen_deferred = {}
    for gvk, mth_s, p, row, was_delist, close in deferred:
        # `strict_claimed` FIRST, and nothing is added to it here. REV-011
        # added each written key to that set, which is the set the next
        # iteration tests first - so the ambiguity branch below could never
        # run, a genuine two-permno collision was filed as `superseded`, and
        # `crsp_deferred_month_ambiguous` was zero by construction rather than
        # by evidence. `seen_deferred` is what guards deferred against
        # deferred, and it always did. REV-012.
        if (gvk, mth_s) in strict_claimed:
            stats["crsp_delist_month_superseded"] += 1
            _uncount(row, stats)
            continue
        prev = seen_deferred.get((gvk, mth_s))
        if prev is not None:
            # OUTRANKED IS NOT AMBIGUOUS. The sort resolves most collisions on
            # stated criteria - a delisting row beats a bare link close, then
            # the later end of coverage beats the earlier - and a row that lost
            # on one of those was decided, not guessed. Only a row tied on BOTH
            # falls through to permno order, and that is the case worth
            # printing.
            if prev[1:] == (was_delist, close):
                stats["crsp_deferred_month_ambiguous"] += 1
                amb_examples.setdefault((gvk, mth_s), [prev[0]]).append(p)
            else:
                stats["crsp_deferred_month_outranked"] += 1
            _uncount(row, stats)
            continue
        seen_deferred[(gvk, mth_s)] = (p, was_delist, close)
        out.writerow(row)
        stats["rows_crsp"] += 1
        stats["crsp_delist_month_recovered"] += 1
        emitted_months.add((p, mth_s))
        if emitted is not None:
            mth = mi(mth_s + "-01")
            seen_m = emitted.setdefault(gvk, set())
            if mth in seen_m:
                stats["crsp_duplicate_gvkey_month"] += 1
                dup_examples.setdefault((gvk, mth), []).append(p)
            seen_m.add(mth)
        if row["ret_usd"] != "":
            stats["with_ret_usd"] += 1

    # A delisting whose month has no msf row: the firm's last return is
    # missing entirely, not merely uncorrected. Counted, not invented - a row
    # emitted here would have no price, no cap and no link check.
    # Only meaningful when a delisting return is being applied at all: with
    # `--delist none` nothing is consumed, so every event would be counted as
    # an orphan and the number would say the opposite of what it means.
    if delist != "none":
        # "no monthly row" must mean NO ROW. `used_delist` only holds permnos
        # that survived the link and share-code joins, so an event whose permno
        # has an msf row that was dropped as non-common equity was being
        # counted here - and non-common equity delists constantly, so the
        # counter was dominated by rows that exist.
        # TWO DIFFERENT QUESTIONS, AND ONE COUNTER HAD BEEN ANSWERING BOTH
        # BADLY. The original counted permnos absent from `used_delist`, which
        # is post-filter, so non-common-equity delistings dominated it; DEF-095
        # moved it to `emitted_months`, which is ALSO post-filter and
        # reintroduced exactly that - the comment above it said so while the
        # code did the opposite.
        #
        #   `delist_no_monthly_row`  - CRSP records the delisting and there is
        #                              no monthly observation at all. The
        #                              firm's last return is missing from the
        #                              source, not from this arm.
        #   `delist_month_filtered`  - the observation EXISTS and did not reach
        #                              the panel, because the link, the share
        #                              code or a successor permno took it.
        #                              This is the one DEF-095 is about, and it
        #                              is the one that must fall.
        #
        # `msf_months` is built before any filter, which is what "no row"
        # requires. REV-010.
        rel = [(p, day) for p, (day, code, dret) in dl.items()
               if lo <= day <= hi
               and (dret is not None
                    or (delist == "shumway" and _icode(code) in SHUMWAY_CODES))]
        stats["delist_no_monthly_row"] = sum(
            1 for p, day in rel if (p, day[:7]) not in msf_months)
        stats["delist_month_filtered"] = sum(
            1 for p, day in rel
            if (p, day[:7]) in msf_months and (p, day[:7]) not in emitted_months)

    # COMPUTED ABOVE THE PRINT, WHICH IS WHERE IT HAD NOT BEEN. The loop below
    # skips a counter that is not in `stats` yet, and REV-010 put the two lines
    # that create `delist_no_monthly_row` and `delist_month_filtered` AFTER
    # it - so the two counters the whole DEF-095/REV-010 argument rests on
    # were the only two that never printed, and the block looked like it was
    # working because the other three did. REV-012.
    if verbose:
        if stats.get("crsp_deferred_month_ambiguous"):
            ex = list(amb_examples.items())[:3]
            print(f"  {stats['crsp_deferred_month_ambiguous']:,} "
                  f"gvkey-month(s) claimed by TWO permnos whose coverage "
                  f"ended mid-month on the SAME date with the same delisting "
                  f"standing, and which no strict match superseded - the "
                  f"lower permno wins, deterministically, and the others are "
                  f"dropped:")
            for (g, m), ps in ex:
                print(f"      {g} {m}: permnos {sorted(set(ps))}")
        for k in ("crsp_delist_month_recovered",
                  "crsp_delist_month_superseded",
                  "crsp_deferred_month_outranked",
                  "crsp_deferred_month_ambiguous", "delist_month_filtered",
                  "delist_no_monthly_row"):
            if k in stats:
                print(f"  {k:<32}{stats[k]:>12,}")

    if stats.get("crsp_duplicate_gvkey_month"):
        ex = list(dup_examples.items())[:3]
        sys.exit(
            f"{stats['crsp_duplicate_gvkey_month']:,} CRSP firm-months were "
            f"emitted TWICE for the same gvkey - two permnos linked to one "
            f"gvkey in one month. Every one of them enters its cell portfolio "
            f"with double weight.\n"
            f"  examples (gvkey, month, permnos): "
            + "; ".join(f"{g} {m} {sorted(set(v))}" for (g, m), v in ex)
            + "\n  The CCM link filter (linktype LU/LC, linkprim P/C) is "
              "supposed to make this impossible; if it is firing, the filter "
              "or the link window is wrong. Fix it rather than de-duplicating "
              "downstream.")

    # A JOIN THAT MATCHES ALMOST NOTHING IS A BUG. Without this the DEF-064
    # key-type mismatch printed "crsp_no_gvkey 87,669" and carried on to write
    # a panel with no US arm at all - and 810,943 global rows still looked like
    # a successful run. (REV-011 inserted a print between this comment and the
    # guard it describes; put back in REV-012.)
    in_window = stats["rows_crsp"] + stats["crsp_no_gvkey"] + \
        stats["crsp_no_shrcd"] + stats["crsp_not_common"]
    if in_window and stats["rows_crsp"] / in_window < 0.30:
        sys.exit(f"only {stats['rows_crsp']:,} of {in_window:,} in-window CRSP "
                 f"security-months survived the link and share-code joins "
                 f"({stats['rows_crsp'] / in_window:.1%}). That is a broken "
                 f"join, not a coverage result: "
                 f"{stats['crsp_no_gvkey']:,} found no gvkey, "
                 f"{stats['crsp_no_shrcd']:,} no share code, "
                 f"{stats['crsp_not_common']:,} were not common equity. "
                 f"Check the key types on both sides before trusting any "
                 f"number this script prints. See DEF-064.")


def _icode(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return -1


# ---------------------------------------------------------------------------
# what the restriction costs: OBS-008
# ---------------------------------------------------------------------------

def coverage_trade(months_by_firm_year, verbose=True):
    """How much of the cell map survives the requirement of having returns.

    build_cell_panel.py reported 1,568 of 4,000 cells holding >=2 firms for
    >=6 years. That count is over firms that have a CELL. A firm with no
    return series cannot enter a cross-section whatever its cell says, so the
    honest denominator is the intersection, and it is smaller.
    """
    if not os.path.exists(CELLS):
        return {"skipped": f"missing {os.path.basename(CELLS)}"}
    cells_all, cells_ret = defaultdict(Counter), defaultdict(Counter)
    firm_years = 0
    with opengz(CELLS) as fh:
        for d in csv.DictReader(fh):
            cell = d["cell"]
            if not cell:
                continue
            y = int(d["year"])
            firm_years += 1
            cells_all[y][cell] += 1
            if months_by_firm_year.get((d["gvkey"], y), 0) >= MIN_MONTHS_IN_YEAR:
                cells_ret[y][cell] += 1

    def usable(by_year):
        p = Counter()
        for y, c in by_year.items():
            for cell, n in c.items():
                if n >= 2:
                    p[cell] += 1
        return sum(1 for v in p.values() if v >= MIN_YEARS_REPORTED)

    u_all, u_ret = usable(cells_all), usable(cells_ret)
    placed_all = sum(sum(c.values()) for c in cells_all.values())
    placed_ret = sum(sum(c.values()) for c in cells_ret.values())
    if verbose:
        print("\nTHE COVERAGE TRADE (OBS-008)")
        print(f"  firm-years with a cell            {placed_all:>10,}")
        print(f"  ...and >={MIN_MONTHS_IN_YEAR} months of return  "
              f"{placed_ret:>10,}"
              f"{placed_ret / max(placed_all, 1):>8.1%}")
        print(f"  usable cells (>=2 firms, >={MIN_YEARS_REPORTED}y)"
              f"     {u_all:>10,}")
        print(f"  ...with returns                   {u_ret:>10,}"
              f"{u_ret / max(u_all, 1):>8.1%}")
        print("  <- the cross-section can only live in the second number")
    return {"firm_years_with_cell": placed_all,
            "firm_years_with_cell_and_returns": placed_ret,
            "usable_cells_cell_map_only": u_all,
            "usable_cells_with_returns": u_ret,
            "min_months_in_year": MIN_MONTHS_IN_YEAR,
            "min_years": MIN_YEARS_REPORTED}


# ---------------------------------------------------------------------------

FIELDS = ["gvkey", "month", "source", "currency", "n_issues", "ret_local",
          "ret_usd", "mktcap_usd", "mktcap_usd_lag", "dlstcd", "flags"]


class Tally:
    """A writer that counts while it writes.

    The first version re-read the finished panel to count months per firm-year
    and to look for a gvkey-month written by both arms. The second of those
    needs a key per output row - eleven million tuples, several gigabytes -
    to answer a question whose answer should be zero. Counting at the point of
    writing costs one set of the LINKED gvkeys' global months instead, which
    is the only place a duplicate can come from.
    """

    def __init__(self, writer, covered):
        self.w = writer
        # `covered` is the gvkey -> month-set the US arm emitted, which the
        # global arm suppresses against. Testing membership in it costs
        # NOTHING beyond a dict we already hold. The previous version kept its
        # own two sets over every linked row - ~3.5m gvkey-months, about a
        # gigabyte - to answer a question this dict already answers, in a
        # class whose own docstring exists to explain avoiding exactly that.
        # DEAD, AND SAID TO BE DEAD. Nothing reads `self.covered`: the rule it
        # was kept for - "was this gvkey-month written by both arms?" - was a
        # test that could only ever answer zero, because both arms key on the
        # gvkey each of them WROTE, and it was replaced by the
        # `rows_year > 12` count below. The field and the twelve lines above
        # it were left in place describing a comparison the class no longer
        # makes, which is a reader taking dead state for live state in the
        # module whose log entry is about exactly that. Kept, because the dict
        # costs nothing and the reasoning above is the record of why the
        # cheaper test was chosen; labelled, so nobody looks for the reader.
        # REV-012.
        self.covered = covered
        self.months = Counter()
        self.rows_year = Counter()
        self.by_source = {}
        self.dups = 0
        self.dup_examples = []

    def writerow(self, r):
        self.w.writerow(r)
        if r["ret_usd"] != "":
            self.months[(r["gvkey"], int(r["month"][:4]))] += 1
        # THE OLD DUPLICATE COUNTER COULD NOT FAIL, and it was published as a
        # measurement. It asked whether a global row landed on a month in
        # `self.covered` - the same dict, tested with the same predicate, that
        # `run_global` uses to SKIP those rows. The suppression happens first,
        # so the count was identically zero by construction, and
        # `results/return_panel.json` reported `duplicate_gvkey_months: 0` as
        # if CRSP and Compustat Global had been checked against each other. In
        # particular it could no longer detect the failure `ikey()` exists for
        # (DEF-064): a key-space mismatch between the gvkey the global arm
        # writes and the gvkey read out of `ccm_link` makes `covered.get()`
        # miss, which is exactly when a duplicate WOULD be emitted - and the
        # test would still say zero, because it misses in both places.
        #
        # `self.months` already counts rows-with-a-return per gvkey-YEAR, and
        # a calendar year has twelve months. More than twelve is a duplicate,
        # whatever produced it and whichever arm it came from - a real
        # invariant, checked on the output, costing nothing beyond a Counter
        # this class already keeps. DEF-093.
        # ALL ROWS, not only those with a return. A gvkey-year written twice
        # where one leg carries no return is still a duplicate month, and
        # counting only returns missed it. REV-010.
        self.rows_year[(r["gvkey"], int(r["month"][:4]))] += 1
        self.by_source.setdefault(r["source"], set()).add(r["gvkey"])
        if self.rows_year[(r["gvkey"], int(r["month"][:4]))] > 12:
            self.dups += 1
            if len(self.dup_examples) < 5:
                self.dup_examples.append(f"{r['gvkey']} {r['month']} ({r['source']})")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--from", dest="y0", type=int,
                    default=int(config.RETURN_START[:4]))
    ap.add_argument("--to", dest="y1", type=int,
                    default=int(config.STUDY_END[:4]))
    ap.add_argument("--delist", choices=["shumway", "dlret", "none"],
                    default="shumway")
    ap.add_argument("--multiclass", choices=["vw", "largest"], default="vw")
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. Recorded as skipped - see src/provenance.py.")
    ap.add_argument("--screen", choices=["ince_porter", "none"],
                    default="ince_porter",
                    help="`none` keeps every computed return and only flags "
                         "it, so the cost of the screen can be measured.")
    ap.add_argument("--no-shrcd-filter", action="store_true",
                    help="keep ADRs, funds, REITs and units. Off by default.")
    ap.add_argument("--arm", choices=["glb", "crsp"], action="append")
    args = ap.parse_args()

    # The DERIVED panel is routed by the variant tag as well as the JSON, so a
    # sensitivity run cannot silently replace the file every downstream module
    # reads. See provenance.variant_data_path - DEF-093.
    tag, variant = provenance.variant_tag(ap, args, ignore={"no_hash", "user"})
    out_path = provenance.variant_data_path(OUT, tag)
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print(f"  -> {os.path.relpath(out_path, config.HERE)} and "
              f"results/variants/, so neither default artefact is replaced.")
        print("  -> downstream modules still read the DEFAULT panel.")

    fxp = os.path.join(RET_DIR, "fx.csv.gz")
    need = [fxp, UNIVERSE, os.path.join(RET_DIR, "crsp.csv.gz")]
    for p in need:
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\py.ps1 src\\fetch\\fetch_returns.py --arm crsp")

    print("[1] FX")
    fx, fxmeta = load_fx(fxp)
    print("\n[2] universe")
    primary, pbasis = load_primary()
    link, _spans = load_link()
    print(f"  CCM link names {len(_spans):,} gvkeys; suppression uses the "
          f"months the US arm actually emits, not the link spans (DEF-074)")

    arms = args.arm or ["glb", "crsp"]
    stats = Counter()
    stats["_mode"] = args.multiclass
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with config.open_gz_write(out_path) as fh:
        raw = csv.DictWriter(fh, fieldnames=FIELDS)
        raw.writeheader()
        emitted = {}
        w = Tally(raw, emitted)
        # THE US ARM RUNS FIRST. The global arm has to know which gvkey-months
        # CRSP actually emitted before it can decide what to suppress, and the
        # link table is not that set (DEF-074).
        if "crsp" in arms:
            print(f"\n[3] US arm (CRSP) {args.y0}-{args.y1}")
            run_crsp(args.y0, args.y1, fx, w, stats, args.delist,
                     not args.no_shrcd_filter, link=link,
                     screen=args.screen, emitted=emitted)
            print(f"    covers {len(emitted):,} gvkeys, "
                  f"{sum(len(v) for v in emitted.values()):,} gvkey-months")
        if "glb" in arms:
            print(f"\n[4] global arm {args.y0}-{args.y1}")
            run_global(args.y0, args.y1, primary, fx, w, stats,
                       crsp_months=emitted, screen=args.screen)

    total = stats["rows_glb"] + stats["rows_crsp"]
    print(f"\nPANEL  {total:,} firm-months "
          f"({stats['rows_glb']:,} global + {stats['rows_crsp']:,} US)")
    print(f"  with a USD return   {stats['with_ret_usd']:,} "
          f"({stats['with_ret_usd'] / max(total, 1):.1%})")
    for k in ("gap", "curchg", "trfd_break", "stale", "extreme", "implausible",
              "reversal", "adj_artefact", "partial_classes",
              "skip_crsp_covers", "no_trfd", "no_fx", "multiclass_firm_months",
              "multiclass_equal_weight", "delist_dlret", "delist_shumway",
              "delist_no_monthly_row", "crsp_no_gvkey", "crsp_not_common",
              "crsp_no_shrcd", "crsp_no_ret", "crsp_duplicate_gvkey_month",
              "skip_no_price",
              "skip_not_primary", "crsp_out_of_window"):
        if stats[k]:
            print(f"  {k:<26}{stats[k]:>12,}")

    months, n_dup = w.months, w.dups
    over = sorted((v, k) for k, v in w.rows_year.items() if v > 12)[-3:]
    # THE KEY-SPACE CHECK THE DUPLICATE COUNTER STILL COULD NOT MAKE. Both the
    # old counter and its replacement key on the gvkey each arm WROTE, so a
    # DEF-064-style mismatch - one arm emitting "1234" where the other emits
    # "001234" - splits the panel into two disjoint firm universes and every
    # per-gvkey test reads clean, because nothing ever compares one arm's keys
    # with the other's. Two arms that share no gvkey at all is not a data
    # fact; it is a key-space fact. REV-010.
    ks = w.by_source
    # ONLY WHEN BOTH ARMS ARE BIG ENOUGH FOR AN EMPTY INTERSECTION TO BE
    # EVIDENCE. `run_global` suppresses by gvkey-month, so a gvkey reaches the
    # global set only where CRSP did not cover it: on a two-year smoke run the
    # two universes can legitimately fail to touch, and a fatal exit there
    # would abort a documented quick pass on a data fact. Below the threshold
    # it is reported and not fatal. REV-011.
    KEYSPACE_MIN = 1000
    if len(ks) > 1 and not set.intersection(*ks.values()) \
            and min(len(v) for v in ks.values()) < KEYSPACE_MIN:
        print(f"  NOTE: the two arms share no gvkey, but the smaller wrote "
              f"only {min(len(v) for v in ks.values()):,} of them - too few "
              f"for an empty intersection to mean anything. Not treated as a "
              f"key-space mismatch on a window this short.")
    elif len(ks) > 1 and not set.intersection(*ks.values()):
        sys.exit(
            f"the two arms share NO gvkey: {len(ks.get('crsp', ()))} from CRSP "
            f"and {len(ks.get('glb', ()))} from Compustat Global, intersection "
            f"empty. That is a key-space mismatch (DEF-064), not a universe "
            f"fact - every cross-arm test in this module is keyed on gvkey and "
            f"all of them read clean under it. Check `ikey()` and the gvkey "
            f"column of both extracts.")
    # WHAT THIS TEST DOES AND DOES NOT SEE. It counts gvkey-YEARS holding more
    # than twelve rows, so it catches a duplicated month only in a year that is
    # otherwise full. A firm with six reporting months and one duplicate is
    # seven rows and invisible to it. The old message read "the same
    # gvkey-month written twice; the cross-arm suppression did not hold",
    # which claims a completeness the test does not have - it replaced
    # `duplicate_gvkey_months`, a counter that was zero by construction, and
    # inherited its sentence. The artefact field name has always been honest
    # (`gvkey_year_rows_over_twelve`); this line is now too. REV-012.
    print(f"\n  gvkey-year rows beyond the twelve a year has: {n_dup:,}"
          + ("  <- at least one gvkey-month written twice in a year that is "
             "otherwise full; the cross-arm suppression did not hold. A "
             "duplicate inside a SPARSE gvkey-year is under this threshold "
             "and is not counted here" if n_dup else
             "  (none - which bounds duplication in FULL gvkey-years only)"))
    if over:
        for v, k in reversed(over):
            print(f"      {k[0]} {k[1]}: {v} rows written")
        for ex in w.dup_examples:
            print(f"      first offending rows: {ex}")

    trade = coverage_trade(months)

    summ = {
        "rows": total, "rows_global": stats["rows_glb"],
        "rows_crsp": stats["rows_crsp"],
        "with_usd_return": stats["with_ret_usd"],
        "window": [args.y0, args.y1],
        "delist_convention": args.delist,
        "multiclass_convention": args.multiclass,
        "screen": args.screen,
        "shrcd_filter": (not args.no_shrcd_filter) and sorted(COMMON_SHRCD),
        "fx": fxmeta,
        "primary_issue_basis": pbasis,
        # RENAMED, because the old name described a measurement that was not
        # being made. This counts rows-with-a-return beyond twelve in a
        # gvkey-year, which is a duplicate month however it arose. DEF-093.
        "gvkey_year_rows_over_twelve": n_dup,
        "counts": {k: v for k, v in stats.items() if not k.startswith("_")},
        "coverage_trade": trade,
        "limitation": ("Compustat Global has no delisting return. The US arm "
                       "is corrected via CRSP; the rest of the world is not, "
                       "so non-US returns are survivorship-biased upward in "
                       "the exit month and the bias is one-directional."),
    }
    # CELLS is OPTIONAL and is now declared so. This module is DESIGNED to run
    # without the cell map - the coverage-trade measurement skips itself and
    # says so, and a panel built before the map exists is a legitimate
    # artefact. Passing it as required meant check [9]'s missing-input rule
    # would have failed the gate for exactly that legitimate run, which is the
    # case `optional` was added for and which no caller ever used. REV-008.
    # DECLARE WHAT WAS READ, NOT WHAT WAS CONVENIENT. This list named five
    # files. The module also reads the 32 `monthly_glb_{year}.csv.gz` extracts
    # - 149 MB, the whole Compustat Global arm, 10.2m of the panel's 12.1m
    # rows - and `crsp_delist.csv.gz`, which the default `--delist shumway`
    # convention cannot run without. Check [9] verifies only the inputs a
    # block NAMES, so those thirty-three files sat outside every control in
    # this repository: swapping one `monthly_glb` extract for a truncated or
    # wrong-vintage copy changed `rows_global`, every non-US return and every
    # downstream cell portfolio, and the gate stayed green. Undeclared is
    # unverified, which is the DEF-079 shape one level up. DEF-093.
    #
    # NOT FILTERED BY `os.path.exists`. `provenance.record` writes an absent
    # input as `{"missing": true, "optional": false}` and check [9] fails on
    # exactly that - so pre-filtering the list deleted the signal, and a
    # truncated extract directory would produce a panel missing a whole year
    # of the arm that supplies 10.2m of its 12.1m rows, with a clean
    # provenance block and a green gate. That is the same "undeclared is
    # unverified" shape this block was added to close, one line further in.
    # `global_years` skips an absent year silently; the record must not.
    # REV-010.
    glb = [os.path.join(RET_DIR, f"monthly_glb_{y}.csv.gz")
           for y in range(args.y0, args.y1 + 1)]
    delistp = os.path.join(RET_DIR, "crsp_delist.csv.gz")
    summ["_provenance"] = provenance.record(
        os.path.abspath(__file__),
        [fxp, UNIVERSE, os.path.join(RET_DIR, "crsp.csv.gz"),
         os.path.join(RET_DIR, "ccm_link.csv.gz"), delistp, CELLS] + glb,
        do_hash=not args.no_hash, optional=(CELLS,))
    summ["variant"] = variant or None
    # Variants live in a SUBDIRECTORY. `results/` is counted by
    # check [8], so writing them beside the headline artefacts would
    # break that check on every sensitivity run and train a reader
    # to skim its output - which is the failure this repository
    # keeps logging. A directory counts as one entry however many
    # variants accumulate inside it.
    if tag:
        d = os.path.join(config.RESULTS_DIR, "variants")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "return_panel__" + tag + ".json")
    else:
        p = os.path.join(config.RESULTS_DIR, "return_panel.json")
    config.write_json(summ, p, indent=2)
    print(f"\nwrote {os.path.basename(p)} and "
          f"data/derived/{os.path.basename(out_path)}")


if __name__ == "__main__":
    main()
