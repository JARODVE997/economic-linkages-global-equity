"""
The question, run: does the production network predict returns GIVEN country
and sector?

One month-by-month cross-sectional regression, Fama-MacBeth (1973), at the CELL
level - country x industry, which is the unit the network actually links:

    r_c(t) = a(t) + b1 r_c(t-1) + b2 r_country(c, t-1) + b3 r_industry(c, t-1)
                  + b4 L1_foi_up(c, t-1) + b5 L1_foi_dn(c, t-1) + e

`L1_foi` is the linkage-weighted return of cells in a DIFFERENT country AND a
different industry (see `build_network_signal.py`). It is the only part of the
network orthogonal to both L0 controls by construction. **b4 and b5 are the
whole paper.** Everything else in this file exists to make them interpretable.

Why the cell level and not the firm level
------------------------------------------
The signal is a property of the cell; every firm in a cell gets the same value.
Running it on 400,000 firm-months would inflate the apparent sample by the
number of firms per cell without adding one independent observation about the
network, and the t-statistic would grow accordingly. The firm level is a
robustness check on exposure, not the test - `--level firm` runs it and the
standard errors are clustered by cell for exactly this reason.

What the specification is protecting against
---------------------------------------------
1. **The L1 signal being a country bet.** `L1_dom` - same country, other
   industry - carries most of the network's weight, and it is not in the
   baseline specification. `--include dom` adds it. If b4 only survives when
   `dom` is excluded, the channel is a country bet.

2. **The L1 signal being a sector bet.** Same argument, `L1_fsi`.

3. **Thin cells.** A cell-month with one firm is one stock, not a portfolio.
   `--min-firms` (default 2) drops them, and the count dropped is reported.

4. **Unobserved suppliers.** A signal built on 20% of a cell's linkage weight
   is a different object from one built on 90%. `--min-coverage` screens on
   `w_cov_foi`, default 0.25, and the estimate is reported across a grid of
   thresholds rather than at one.

5. **The early sample.** In 1996, 809 of 4,000 cells are occupied. Pooling
   1996-2024 averages over a fivefold change in the cross-section, so the
   estimate is reported by decade as well as pooled.

Standard errors
---------------
Fama-MacBeth with Newey-West on the time series of monthly coefficients, lag 3
by default. Plain FM standard errors assume the monthly estimates are
independent; monthly return signals are not, and the correction usually widens
the interval rather than narrowing it, which is the direction that matters.

Usage
-----
    python src/study/estimate_l1_given_l0.py
    python src/study/estimate_l1_given_l0.py --include dom --include fsi
    python src/study/estimate_l1_given_l0.py --min-coverage 0.5
"""

from __future__ import annotations

import argparse
import csv
import gzip
import math
import os
import sys
from collections import Counter, defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
import provenance                             # noqa: E402

DERIVED = os.path.join(config.DATA_DIR, "derived")
PORTF = os.path.join(DERIVED, "portfolio_month.csv.gz")
SIGNAL = os.path.join(DERIVED, "network_signal.csv.gz")


def opengz(p):
    return gzip.open(p, "rt", encoding="utf-8", newline="")


def prev_month(m):
    y, mm = int(m[:4]), int(m[5:7])
    return f"{y - 1:04d}-12" if mm == 1 else f"{y:04d}-{mm - 1:02d}"


def load_portfolios(weighting, min_firms, max_stale=1.0, path=None):
    """`path` defaults to the committed USD panel. It is a parameter rather
    than a module constant because the local-currency sensitivity has to read
    a different file, and the alternative - swapping the file underneath the
    default path - is the exact move DEF-072/DEF-080/DEF-093 were logged for.
    REV-013."""
    col = "ret_vw" if weighting == "vw" else "ret_ew"
    cell, country, industry = {}, {}, {}
    dropped = stale_dropped = 0
    with opengz(path or PORTF) as fh:
        for d in csv.DictReader(fh):
            if not d[col]:
                continue
            key, m, v = d["key"], d["month"], float(d[col])
            if d["level"] == "cell":
                n = int(d["n_firms"])
                if n < min_firms:
                    dropped += 1
                    continue
                # A cell whose constituents mostly did not trade has a return
                # that is an artefact of non-trading, and cross-autocorrelation
                # between such portfolios is a microstructure result wearing an
                # economics label. Screenable, and reported either way.
                if max_stale < 1.0 and n:
                    if int(d.get("n_stale") or 0) / n > max_stale:
                        stale_dropped += 1
                        continue
                cell[(key, m)] = v
            elif d["level"] == "country":
                country[(key, m)] = v
            elif d["level"] == "industry":
                industry[(key, m)] = v
    return cell, country, industry, dropped, stale_dropped


def load_signal(components, min_cov, placebo=False, path=None):
    """(cell, month) -> {name: value}, one entry per direction x component.

    With `placebo`, the equal-weight version of each component is loaded
    alongside under a `flat_` prefix. Its coverage screen is the weighted one's,
    deliberately: the two have to be computed over the same rows or the horse
    race between them is a comparison of samples rather than of signals.
    """
    out = defaultdict(dict)
    thin = 0
    with opengz(path or SIGNAL) as fh:
        for d in csv.DictReader(fh):
            k = (d["cell"], d["month"])
            for c in components:
                v, cov = d.get(f"ret_{c}"), d.get(f"w_cov_{c}")
                if not v or not cov:
                    continue
                if float(cov) < min_cov:
                    thin += 1
                    continue
                suffix = d["direction"][:2]
                out[k][f"{c}_{suffix}"] = float(v)
                if placebo:
                    fv = d.get(f"retf_{c}")
                    if fv:
                        out[k][f"flat_{c}_{suffix}"] = float(fv)
                    pv = d.get(f"retp_{c}")
                    if pv:
                        out[k][f"perm_{c}_{suffix}"] = float(pv)
                    cv = d.get(f"retc_{c}")
                    if cv:
                        out[k][f"capw_{c}_{suffix}"] = float(cv)
    return out, thin


def newey_west(x, lag):
    """Standard error of the mean of a serially correlated series."""
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    if n < 3:
        return float("nan")
    e = x - x.mean()
    s = float(e @ e) / n
    for L in range(1, min(lag, n - 1) + 1):
        w = 1.0 - L / (lag + 1.0)
        s += 2.0 * w * float(e[L:] @ e[:-L]) / n
    return math.sqrt(max(s, 0.0) / n)


def _demean(Y, X, groups, min_group=2):
    """Within-group demean Y and X, dropping groups too small to carry it.

    A group of one has no within variation: demeaning it produces a row of
    exact zeros, which is not an observation, and keeping it inflates every
    count this module reports without adding a degree of freedom.
    """
    idx = defaultdict(list)
    for i, g in enumerate(groups):
        idx[g].append(i)
    keep = [i for g in idx.values() if len(g) >= min_group for i in g]
    if not keep:
        return None, None, None
    Y, X = Y[keep], X[keep]
    groups = [groups[i] for i in keep]
    idx = defaultdict(list)
    for i, g in enumerate(groups):
        idx[g].append(i)
    for ii in idx.values():
        Y[ii] -= Y[ii].mean()
        X[ii] -= X[ii].mean(axis=0)
    return Y, X, keep


def fama_macbeth(rows, names, lag, min_obs, country_fe=False,
                 return_betas=False, industry_fe=False):
    """rows: (month, y, xvector) or (month, y, xvector, country).

    `country_fe` demeans y and X within each (country, month) group before the
    cross-sectional regression - country x month fixed effects, absorbing
    everything common to a country in a month. It is the definitive answer to
    "is the foreign cross-industry signal just a country bet", because after it
    the only variation left is BETWEEN INDUSTRIES INSIDE ONE COUNTRY IN ONE
    MONTH. `country_lag` must be omitted from `names` when it is on: it is
    constant within the group and demeaning annihilates it, leaving a singular
    design matrix and no estimate at all. No intercept is added for the same
    reason. Groups with one cell carry no within variation and are dropped.
    """
    if industry_fe and not country_fe:
        raise ValueError(
            "industry_fe requires country_fe: build_rows only carries the "
            "industry label on the fixed-effect build, and an industry effect "
            "without a country effect is not a specification this study "
            "reports.")
    by_month = defaultdict(list)
    for r in rows:
        by_month[r[0]].append((r[1], r[2]) + tuple(r[3:]))
    coefs, months, ns = [], [], []
    thin = rank_deficient = 0
    for m in sorted(by_month):
        obs = by_month[m]
        if len(obs) < min_obs:
            thin += 1
            continue
        if country_fe:
            Y = np.array([o[0] for o in obs], dtype=np.float64)
            X = np.array([o[1] for o in obs], dtype=np.float64)
            cg = [o[2] for o in obs]
            ig = [o[3] for o in obs] if industry_fe else None
            if industry_fe:
                # ABSORBED BY PROJECTION ONTO THE DUMMY SPAN.
                #
                # Both dummy blocks are built and an orthonormal basis of
                # their column space is taken; Y and X are residualised
                # against it. That is the two-way within transformation,
                # exactly, at whatever rank the design has - and a two-way
                # design IS rank deficient, by one per connected component of
                # the country-industry graph, which is more than one here.
                # Working from a basis means this code never has to know that
                # number.
                #
                # WHY IT EXISTS. Every revision before REV-013 absorbed
                # COUNTRY exactly and controlled SECTOR with one lagged global
                # industry return, and the README's own argument for the
                # country effect - that a bet mislabelled as a network effect
                # shrinks when the dimension is absorbed instead of proxied -
                # was never applied to the other L0 dimension.
                #
                # AND IT HAS BEEN WRONG THREE TIMES, each way invisible from
                # inside this module. Alternating projections with a fixed
                # twenty sweeps had not converged: `foi_do` came out 0.0459
                # (t 2.26) against a true 0.0243 (t 1.73), twice too large and
                # the difference between clearing 1.96 and not. Iterating
                # those sweeps to a tolerance needed thousands per month,
                # because the angle between the two subspaces here is small.
                # Solving the full dummy design directly was exact and
                # unrunnably slow. Every one of them produced a plausible
                # coefficient, reconciled every count, and looked normal in
                # the artefact.
                #
                # WHAT THAT COSTS THIS MODULE'S USUAL DEFENCE. The reference
                # in tests/verify_estimators.py reaches this fit by the same
                # family of method, so for the two-way path the cross-check is
                # of implementation rather than of algorithm - weaker than the
                # country-only path, where demeaning and dummy regression are
                # genuinely different routes. Independence here comes instead
                # from statsmodels, which is not this author's code, and from
                # the planted-truth case that recovers a known slope under
                # both effects to 1e-9. Stated rather than left to a reader.
                # REV-013.
                cl = sorted(set(cg))
                il = sorted(set(ig))
                ci = {c: k for k, c in enumerate(cl)}
                ii = {g: k for k, g in enumerate(il)}
                rr = np.arange(len(Y))
                D = np.zeros((len(Y), len(cl) + len(il)), dtype=np.float64)
                D[rr, [ci[c] for c in cg]] = 1.0
                D[rr, [len(cl) + ii[g] for g in ig]] = 1.0
                U, sv, _vt = np.linalg.svd(D, full_matrices=False)
                U = U[:, sv > (sv.max() * 1e-10)] if sv.size else U
                Y = Y - U @ (U.T @ Y)
                X = X - U @ (U.T @ X)
            else:
                Y, X, _k = _demean(Y, X, cg)
            if Y is None or not len(Y):
                thin += 1
                continue
            if len(Y) < min_obs:
                thin += 1
                continue
        else:
            Y = np.array([o[0] for o in obs], dtype=np.float64)
            X = np.array([o[1] for o in obs], dtype=np.float64)
            X = np.column_stack([np.ones(len(X)), X])
        if np.linalg.matrix_rank(X) < X.shape[1]:
            # Two regressors that are the same column. Skipping is right;
            # reporting it as "too few observations" is not, and the first
            # version did exactly that - a smoke test with a duplicated
            # direction produced 11,759 usable rows and the message "no month
            # had enough observations", which sent the reader after the wrong
            # problem.
            rank_deficient += 1
            continue
        beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
        coefs.append(beta)
        months.append(m)
        ns.append(len(Y))
    if not coefs:
        return {"empty": True, "months_too_thin": thin,
                "months_rank_deficient": rank_deficient}
    C = np.array(coefs)
    out = []
    for i, nm in enumerate(names if country_fe else ["intercept"] + names):
        col = C[:, i]
        mu = float(col.mean())
        se = newey_west(col, lag)
        out.append({"name": nm, "mean": mu, "se": se,
                    "t": (mu / se) if se and se == se else float("nan")})
    res = {"coefs": out, "months": len(coefs), "first": months[0],
           "last": months[-1], "median_cross_section": int(np.median(ns)),
           "total_obs": int(sum(ns)), "months_too_thin": thin,
           "months_rank_deficient": rank_deficient}
    # THE MONTHLY BETAS, ON REQUEST ONLY. `newey_west` above is a function of
    # this matrix and nothing else, so a study of how the standard error
    # depends on the Bartlett bandwidth does not need to re-run 347 cross
    # sections per bandwidth - it needs these columns once. Off by default so
    # that no committed artefact grows 347 x k numbers it never reads, and so
    # that every existing caller's dict is byte-identical to what it was.
    # REV-013.
    if return_betas:
        res["betas"] = [[float(v) for v in row] for row in C]
        res["beta_months"] = list(months)
    return res


def report(title, res):
    print(f"\n{title}")
    if res is None or res.get("empty"):
        thin = (res or {}).get("months_too_thin", 0)
        rank = (res or {}).get("months_rank_deficient", 0)
        if rank:
            print(f"  NOTHING ESTIMATED: {rank} month(s) had perfectly "
                  f"collinear regressors - two of the columns are the same "
                  f"series. {thin} month(s) were too thin.")
        else:
            print(f"  NOTHING ESTIMATED: {thin} month(s) had fewer than the "
                  f"minimum cross-section and none had more.")
        return
    print(f"  {res['months']} monthly cross-sections, {res['first']} to "
          f"{res['last']}, median {res['median_cross_section']} cells, "
          f"{res['total_obs']:,} cell-months")
    print(f"    {'coefficient':<18}{'mean':>12}{'NW se':>11}{'t':>8}")
    for c in res["coefs"]:
        star = ""
        if c["t"] == c["t"]:
            star = "  ***" if abs(c["t"]) > 2.58 else \
                   "  **" if abs(c["t"]) > 1.96 else \
                   "  *" if abs(c["t"]) > 1.65 else ""
        print(f"    {c['name']:<18}{c['mean']:>12.5f}{c['se']:>11.5f}"
              f"{c['t']:>8.2f}{star}")


# THE ASYMMETRY THE PAPER CLAIMED AND NEVER TESTED.
#
# The economics that motivates a downstream-vs-upstream split is directional:
# a customer's shock reaches a supplier through cancelled orders, a supplier's
# shock reaches a customer through input prices, and the two need not travel
# at the same speed. README asserted the split mattered. What was ever
# reported was two coefficients and two t-statistics - which is not a test
# that they differ. Two estimates can both clear 2 and be statistically
# indistinguishable from each other, and with `foi_up` and `foi_do` built from
# the same rows their monthly betas are correlated, so the difference of two
# separately-computed standard errors is not the standard error of the
# difference.
#
# The right object is the per-month difference b_do(t) - b_up(t), averaged
# and given the same Newey-West treatment as any other Fama-MacBeth mean.
# That construction differences the two inside each cross-section, so whatever
# common monthly variation they share cancels before the time-series average
# is taken, and the correlation is handled rather than assumed away.
# REV-013 / DEF-099.
def channel_contrasts(res, lag):
    """do minus up, per component, as a per-month difference. None if the
    fit carries no monthly betas (return_betas was not requested) or if the
    design has no matched _up/_do pair."""
    if not res or res.get("empty") or "betas" not in res:
        return None
    B = np.array(res["betas"], dtype=np.float64)
    cols = [c["name"] for c in res["coefs"]]
    out = {}
    for nm in cols:
        if not nm.endswith("_up"):
            continue
        base = nm[:-3]
        do = base + "_do"
        if do not in cols:
            continue
        col = B[:, cols.index(do)] - B[:, cols.index(nm)]
        mu = float(col.mean())
        se = newey_west(col, lag)
        out[base] = {"mean_do_minus_up": mu, "se": se,
                     "t": (mu / se) if se and se == se and se > 0
                          else float("nan"),
                     "months": int(col.size)}
    return out or None


def report_contrasts(contrasts):
    print("\nCHANNEL ASYMMETRY  per-month (downstream - upstream), "
          "Newey-West on the difference")
    if not contrasts:
        # NAMING THE ACTUAL CAUSE. There are two, and an earlier version of
        # this line asserted the first whichever had happened - the same
        # class of misleading diagnostic `fama_macbeth` was fixed for, where
        # a rank-deficient month was reported as "too few observations".
        print("  NOT COMPUTED: either the fit carries no monthly betas "
              "(return_betas was not requested) or the design has no matched "
              "_up/_do pair to difference.")
        return
    print(f"    {'component':<18}{'do - up':>12}{'NW se':>11}{'t':>8}")
    for k, v in contrasts.items():
        star = ""
        if v["t"] == v["t"]:
            star = "  ***" if abs(v["t"]) > 2.58 else \
                   "  **" if abs(v["t"]) > 1.96 else \
                   "  *" if abs(v["t"]) > 1.65 else ""
        print(f"    {k:<18}{v['mean_do_minus_up']:>12.5f}{v['se']:>11.5f}"
              f"{v['t']:>8.2f}{star}")


def _correlations(sig, bases=("foi_up", "foi_do")):
    """Within-month cross-sectional correlation of each placebo with the real
    signal, PER DIRECTION, aligned by cell.

    This is the statistic that says what a placebo regression can and cannot
    establish. An **orthogonal** regressor cannot take another's coefficient -
    that is arithmetic, not evidence. What the regressions DO establish is
    that each placebo has no predictive power of its own while the true wiring
    does. And for the size placebo the correlation is itself the test: if the
    input-output weights were standing in for partner size, the two signals
    would be nearly identical.

    TWO DEFECTS THIS REPLACES, both of which made the printed table narrower
    than it looked (DEF-085):

    1. **Only `foi_up` was ever computed.** The base defaulted to `foi_up`,
       cell-months lacking it were skipped, and any name whose per-month list
       length differed from `foi_up`'s was dropped. Upstream and downstream
       pass the coverage screen on DIFFERENT cell-months, so every `*_foi_do`
       name was dropped in essentially every month - the printed table showed
       `-` for all of them. The size-placebo test therefore did not exist for
       `foi_do`, which is the coefficient this study reports, defends, and
       trades in `cost_model.py`. The 0.036 quoted for it was `foi_up`'s.
    2. **Pairs were aligned by POSITION in a list**, not by cell. Two names
       whose lists happened to be the same length were correlated
       element-by-element in dict-iteration order, which is not a guarantee
       that element k refers to the same cell in both. The length guard hid
       this by dropping the mismatched cases rather than aligning them.

    Now: one pass per direction, each placebo compared against the real signal
    of ITS OWN direction, on the cells the two actually share.
    """
    by = defaultdict(lambda: defaultdict(dict))
    for (c, m), d in sig.items():
        for nm, v in d.items():
            by[m][nm][c] = v
    out = {}
    names = {nm for m in by for nm in by[m]}
    for nm in sorted(names):
        # MATCH THE DIRECTION SUFFIX, and only against a base of the same
        # COMPONENT. `nm.endswith(b[-3:])` matched on "_up"/"_do" alone, so
        # under --include dom --include fsi the `dom_up` and `fsi_up` signals
        # were correlated against `foi_up` and printed under a heading reading
        # "corr with real, same direction". No shipped number is affected -
        # the include variant runs --no-placebo - but it is the same labelling
        # hazard DEF-085 was opened to fix. DEF-088.
        base = next((b for b in bases
                     if nm.endswith(b[-3:]) and nm.split("_")[-2:] ==
                     b.split("_")), None)
        if base is None or nm == base:
            out[nm] = 1.0 if nm in bases else None
            continue
        rs = []
        for m, d in by.items():
            if nm not in d or base not in d:
                continue
            common = sorted(set(d[nm]) & set(d[base]))
            if len(common) < 50:
                continue
            x = np.array([d[base][c] for c in common])
            y = np.array([d[nm][c] for c in common])
            if x.std() == 0 or y.std() == 0:
                continue
            rs.append(float(np.corrcoef(x, y)[0, 1]))
        out[nm] = float(np.mean(rs)) if rs else None
    return {k: v for k, v in out.items() if v is not None}


def _dispersion(sig):
    """Within-month cross-sectional standard deviation of each signal."""
    by = defaultdict(lambda: defaultdict(list))
    for (_, m), d in sig.items():
        for nm, v in d.items():
            by[nm][m].append(v)
    out = {}
    for nm, months in by.items():
        sds = [float(np.std(v)) for v in months.values() if len(v) > 30]
        if sds:
            out[nm] = float(np.mean(sds))
    return out


def shift(m, k):
    for _ in range(k):
        m = prev_month(m)
    return m


# The L0 controls each fixed effect leaves in the design, in the order
# `build_rows` assembles them. A caller's `names` MUST begin with the right
# prefix, and it is checked rather than assumed - see the guard below.
L0_PREFIX = {
    (False, False): ["own_lag", "country_lag", "industry_lag"],
    (True, False): ["own_lag", "industry_lag"],
    (True, True): ["own_lag"],
}


def build_rows(cell, country, industry, sig, names, signal_lag=1,
               country_fe=False, keyed=False, industry_fe=False):
    """One observation per cell-month with every regressor present at t-1.

    Listwise: a cell-month missing any regressor is dropped rather than filled,
    because filling a missing NETWORK signal with zero is asserting the network
    was flat, which is the null this regression is supposed to be able to
    reject.

    `keyed` returns `{(cell, month): row}` instead of a list. Adding regressors
    also shrinks the sample, so a coefficient that falls when `dom` and `fsi`
    are added may be answering a question about sample composition rather than
    about the controls; intersecting two keyed builds and re-estimating the
    baseline on the intersection separates them. It is a parameter here rather
    than a second row-builder in another module because a rule implemented
    twice is one edit away from disagreeing with itself - which is exactly how
    DEF-078 happened.
    """
    if industry_fe and not country_fe:
        sys.exit("build_rows: industry_fe requires country_fe. The industry "
                 "label is only carried on the fixed-effect build.")
    want = L0_PREFIX[(bool(country_fe), bool(industry_fe))]
    # THE PREFIX IS CHECKED, NOT ASSUMED, AND THIS GUARD IS WHY.
    #
    # `base` below is assembled POSITIONALLY from the fixed-effect flags, and
    # `extra` is read from `names[len(base):]`. A caller that passed a `names`
    # list whose head did not match got a design matrix silently shifted
    # against its own labels: REV-013 built the two-way specification with
    # `["own_lag", "foi_up", "foi_do"]`, `base` supplied
    # `[own_lag, industry_lag]` anyway, and the column reported as `foi_up`
    # was `industry_lag` - a regressor an industry fixed effect annihilates
    # exactly. The estimate that reached README.md as the study's new headline
    # came out of that matrix. It was caught by a second implementation
    # written for a different purpose, four hours later, and by nothing else:
    # every count reconciled, the gate was green, and 116 tests passed.
    #
    # DEF-078 is the same defect one function along - a label list zipped
    # against a value list of a different length. It cost two rounds then. The
    # answer both times is that a positional assumption has to be an assertion.
    # REV-013.
    if list(names[:len(want)]) != want:
        sys.exit(
            f"build_rows: with country_fe={bool(country_fe)} and "
            f"industry_fe={bool(industry_fe)} the design carries {want} as "
            f"its first {len(want)} column(s), and `names` begins "
            f"{list(names[:len(want)])}.\n"
            f"  Every column after those is read from the signal by the name "
            f"at the same position, so the returned matrix would be labelled "
            f"wrong and nothing downstream could tell.")
    rows, drop = {} if keyed else [], Counter()
    for (c, m), y in cell.items():
        p = prev_month(m)
        cc, ii = c.split("_", 1)
        # country_lag is constant within a country-month, so a country fixed
        # effect absorbs it exactly; carrying it would make the design matrix
        # singular after demeaning.
        # `industry_lag` is dropped under an industry fixed effect for the
        # same reason `country_lag` is dropped under a country one: the
        # effect absorbs it exactly and carrying it makes the design singular
        # after demeaning.
        base = ([cell.get((c, p))] if industry_fe
                else [cell.get((c, p)), industry.get((ii, p))] if country_fe
                else [cell.get((c, p)), country.get((cc, p)),
                      industry.get((ii, p))])
        if any(v is None for v in base):
            drop["no_lagged_l0"] += 1
            continue
        # The L0 controls stay at t-1 whatever `signal_lag` is. Moving both
        # would test a different question - whether anything at t-k predicts -
        # rather than whether THIS signal survives a skipped month.
        s = sig.get((c, shift(m, signal_lag)), {})
        k = len(want)
        extra = [s.get(n) for n in names[k:]]
        if any(v is None for v in extra):
            drop["no_lagged_signal"] += 1
            # WHICH regressor. Listwise deletion on five names reports one
            # number, and a signal file built for a single direction drops
            # every row for a reason the count cannot express - the run then
            # says "no month had enough observations" and leaves the reader to
            # guess. Naming the column costs a counter.
            # `k`, not a literal 3. Under --country-fe `extra` starts at
            # names[2] because country_lag is not a regressor, and zipping
            # against names[3:] silently shifted every label by one - the
            # counter then blamed foi_do for foi_up's missing values and
            # dropped the last name entirely (DEF-078).
            for nm, v in zip(names[k:], extra):
                if v is None:
                    drop[f"missing:{nm}"] += 1
            continue
        # THE INDUSTRY CODE RIDES ALONG under the fixed-effect build. A
        # referee's first question about this design is why COUNTRY is
        # absorbed exactly while SECTOR is controlled by one lagged number,
        # and the honest answer needed an industry x month fixed effect - so
        # the group label has to reach `fama_macbeth`. It is a fifth field
        # rather than a second row-builder, because a rule implemented twice
        # is one edit away from disagreeing with itself. REV-013.
        row = ((m, y, base + extra, cc, ii) if country_fe
               else (m, y, base + extra))
        if keyed:
            rows[(c, m)] = row
        else:
            rows.append(row)
    return rows, drop


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    # THE NUMERAIRE, AND THE CONFOUND IT EXISTS FOR.
    #
    # Everything is in USD. The country x month fixed effect absorbs a cell's
    # OWN country's FX move at t exactly. It does not absorb the LAGGED FX
    # moves of its PARTNER countries, which is what `foi_do(t-1)` is built
    # from - and those vary across industries within a country, because
    # customer-country mixes do. So `foi_do` contains a lagged
    # partner-currency basket return, and a pure FX-exposure story predicts a
    # positive coefficient with no production-network content at all. It even
    # predicts the direction, since a firm invoices in its customers'
    # currency.
    #
    # DEF-062 called currency "a confound aligned with the treatment" and said
    # the switch was built "where it can be switched and compared". It was
    # switched in `build_cell_returns.py` and never compared, because neither
    # this module nor `build_network_signal.py` could read the panel that
    # switch wrote. Four revisions carried a sensitivity that was not
    # runnable. REV-013.
    ap.add_argument("--numeraire", choices=["usd", "local"], default="usd",
                    help="which return column the CELL PANEL and the NETWORK "
                         "SIGNAL were built from. `local` reads the variant "
                         "files written by build_cell_returns.py and "
                         "build_network_signal.py under --numeraire local, "
                         "and refuses if either is absent.")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. Recorded as skipped - see src/provenance.py.")
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--include", action="append", choices=["dom", "fsi"],
                    help="add the components that are NOT orthogonal to the "
                         "L0 controls. If foi only survives without them, the "
                         "channel is a country or sector bet.")
    ap.add_argument("--nw-lag", type=int, default=3)
    ap.add_argument("--country-fe", action="store_true",
                    help="demean within country-month. The strictest possible "
                         "country control: the only variation left is between "
                         "INDUSTRIES INSIDE ONE COUNTRY IN ONE MONTH, which is "
                         "what the study claims to be measuring. `country_lag` "
                         "is dropped because the fixed effect absorbs it.")
    ap.add_argument("--max-stale", type=float, default=1.0,
                    help="drop cell-months where more than this share of "
                         "constituent firm-months carried a stale price. 1.0 "
                         "keeps everything and is the default, so the screen "
                         "is a reported sensitivity rather than a silent one.")
    ap.add_argument("--signal-lag", type=int, default=1,
                    help="months between the signal and the return. 1 is the "
                         "test; 2 and 3 are run automatically as the decay "
                         "profile and reported.")
    ap.add_argument("--no-placebo", action="store_true",
                    help="skip the equal-weight horse race. It is the test "
                         "that separates a network result from `lagged "
                         "foreign returns predict returns`, so it is on by "
                         "default.")
    ap.add_argument("--industry-fe", action="store_true",
                    help="ALSO demean within industry-month, by alternating "
                         "projections - a two-way country x month AND "
                         "industry x month fixed effect. Requires "
                         "--country-fe. `industry_lag` is dropped because the "
                         "effect absorbs it exactly, the same way "
                         "`country_lag` is dropped under --country-fe. This "
                         "is the specification that applies the README's own "
                         "argument for the country control to the OTHER L0 "
                         "dimension, and it is the one under which the "
                         "headline coefficient does not survive. REV-013.")
    ap.add_argument("--exclude-country", action="append", default=None,
                    metavar="ISO3",
                    help="drop every cell in this country, repeatable. Exists "
                         "for one reason: src/study/panel_forensics.py found "
                         "that Brazilian capitalisations are wrong by a "
                         "factor of order 100 before 2016-06, so `--exclude-"
                         "country BRA` is the sensitivity that says whether "
                         "the result depends on the defect. It does not - see "
                         "README.md. REV-013.")
    ap.add_argument("--min-cells", type=int, default=30,
                    help="months with fewer cross-sectional observations are "
                         "skipped; the count is reported. Under --country-fe "
                         "it counts ROWS AFTER demeaning, not effective "
                         "observations: each country-month group has spent "
                         "one degree of freedom, so a month of 40 cells "
                         "spread over 20 two-cell countries clears a screen "
                         "of 30 with about 20 effective. It does not bias the "
                         "Fama-MacBeth standard error, which comes from the "
                         "monthly betas, but the number is not what the word "
                         "'observations' suggests. REV-012.")
    args = ap.parse_args()

    # BOTH INPUTS RESOLVED BY THE SAME TAG, and this is the reason the flag
    # is a numeraire and not two path arguments. A run that read a
    # local-currency PANEL beside a USD SIGNAL would be a mixture no artefact
    # could describe, and it is the mistake a --portfolio/--signal pair makes
    # easy. One flag cannot produce it.
    # EVERY CONSTRUCTION CHOICE THAT HAS A PANEL BEHIND IT, RESOLVED THE
    # SAME WAY - and `--weighting` is one, which is how this went wrong.
    #
    # The first version resolved the numeraire only, under a comment claiming
    # one flag could not produce a panel/signal mixture. It could, through the
    # OTHER flag: `--weighting ew` selected `ret_ew` from the cell panel and
    # left `signal` pointing at the value-weighted network file, so the
    # equal-weighted runs regressed an equal-weighted left-hand side on a
    # VALUE-WEIGHTED regressor - and README published them as proof that the
    # result "uses no capitalisation". `build_network_signal.py` takes
    # `--weighting` and routes its output through this same function, so the
    # file existed to be asked for and nothing asked.
    #
    # THE TWO INPUTS ARE KEYED BY DIFFERENT SETS OF CHOICES, and the repair
    # for the mixture above briefly forgot it.
    #
    # `build_cell_returns.py` takes `--numeraire` and NOT `--weighting`: it
    # writes `ret_vw` and `ret_ew` as two COLUMNS of one panel, and
    # `--weighting` picks a column. So there is no
    # `portfolio_month__weighting=ew.csv.gz` and there never can be.
    # `build_network_signal.py` takes BOTH, because the weighting changes the
    # source returns the matrix is applied to and therefore the file.
    #
    # Keying the panel by the union tag asked for a file that cannot exist
    # and printed `build_cell_returns.py --weighting ew` - a flag that module
    # does not accept - as the instruction for producing it. A fix for an
    # over-narrow key that over-corrected into an impossible one, caught by
    # running it rather than by reading it. REV-014.
    ntag_panel = (f"numeraire={args.numeraire}"
                  if args.numeraire != "usd" else "")
    parts = []
    if args.numeraire != "usd":
        parts.append(f"numeraire={args.numeraire}")
    if args.weighting != "vw":
        parts.append(f"weighting={args.weighting}")
    ntag = "__".join(sorted(parts))
    portf = provenance.variant_data_path(PORTF, ntag_panel)
    signal = provenance.variant_data_path(SIGNAL, ntag)
    for p, cmd, flags in (
            (portf, "src\\study\\build_cell_returns.py",
             (f" --numeraire {args.numeraire}"
              if args.numeraire != "usd" else "")),
            (signal, "src\\study\\build_network_signal.py",
             ((f" --numeraire {args.numeraire}"
               if args.numeraire != "usd" else "")
              + (f" --weighting {args.weighting}"
                 if args.weighting != "vw" else "")))):
        if not os.path.exists(p):
            sys.exit(
                f"missing {os.path.relpath(p, config.HERE)}\n"
                + ("run: .\\run_study.ps1" if not ntag else
                   f"run: .\\py.ps1 {cmd}{flags}"))
    if ntag:
        print(f"panel  {os.path.relpath(portf, config.HERE)}")
        print(f"signal {os.path.relpath(signal, config.HERE)}")

    comps = ["foi"] + list(args.include or [])
    cell, country, industry, thin_cells, stale_cells = load_portfolios(
        args.weighting, args.min_firms, args.max_stale, path=portf)
    dropped_cells = 0
    if args.exclude_country:
        bad = {c.upper() for c in args.exclude_country}
        before = len(cell)
        cell = {k: v for k, v in cell.items()
                if k[0].split("_", 1)[0] not in bad}
        country = {k: v for k, v in country.items() if k[0] not in bad}
        dropped_cells = before - len(cell)
        print(f"excluding {', '.join(sorted(bad))}: "
              f"{dropped_cells:,} cell-months dropped")
        # WHAT THIS FLAG DOES NOT REACH, SAID OUT LOUD.
        #
        # It filters `cell` and `country`. It cannot filter `industry`,
        # because the industry portfolios are pooled ACROSS countries by
        # value weight inside build_cell_returns.py and reach this module as
        # one number per industry-month - there is no country to remove from
        # them here.
        #
        # That matters because it is the exact channel this repository's own
        # forensics says the Brazilian capitalisation defect flows through:
        # "It inflates the VALUE-WEIGHTED industry control." So under
        # --country-fe, where `industry_lag` IS a regressor, the
        # Brazil-excluded run still carries the defect in its sector control,
        # and four revisions quoted it as though it did not.
        #
        # Under --industry-fe the design carries no `industry_lag` at all
        # (see L0_PREFIX), so THAT leak closes there. It is not the only one
        # - see the paragraph below, which is the reason this one no longer
        # ends with the word "complete". The artefact records which controls
        # the flag reached rather than leaving a reader to work it out from
        # the flags. REV-013, corrected REV-014.
        # AND THE ONE THAT MATTERS MOST, WHICH THE FIRST VERSION MISSED.
        #
        # `foi_do` is the ICIO-weighted return of cells in a DIFFERENT
        # country. Every excluded cell is therefore still a SOURCE in every
        # surviving cell's signal - the network file is built once over the
        # whole panel by build_network_signal.py, which has no exclusion
        # flag. So this filter removes the country from the left-hand side
        # and from two controls and leaves it inside THE REGRESSOR THE STUDY
        # IS ABOUT.
        #
        # The first version of this disclosure said the exclusion was
        # "complete" under --industry-fe, because it reasoned only about
        # `industry_lag`. That is the same defect it was written to document,
        # one variable along, committed by the documentation. REV-013.
        print("  NOTE: this removes the country from the cell and country "
              "portfolios only.")
        print("        The NETWORK SIGNAL is built once over the whole "
              "panel, so excluded cells")
        print("        remain SOURCES in every surviving cell's foi_up and "
              "foi_do. Removing them")
        print("        there needs a rebuild, not a flag here.")
        if not args.industry_fe:
            print("        `industry_lag` also still contains the excluded "
                  "country: the industry")
            print("        portfolios are pooled across countries before "
                  "this module sees them.")
    sig, thin_cov = load_signal(comps, args.min_coverage,
                                placebo=not args.no_placebo, path=signal)
    have_placebo = any(k.startswith(("flat_", "perm_", "capw_"))
                       for v in sig.values() for k in v)
    print(f"cell-months          {len(cell):,}  "
          f"({thin_cells:,} dropped for <{args.min_firms} firms"
          + (f", {stale_cells:,} for stale share >{args.max_stale:.0%}"
             if args.max_stale < 1.0 else "") + ")")
    print(f"signal cell-months   {len(sig):,}  "
          f"({thin_cov:,} component values dropped for coverage "
          f"<{args.min_coverage:.0%})")

    if args.industry_fe and not args.country_fe:
        sys.exit("--industry-fe requires --country-fe. build_rows only "
                 "carries the industry label on the fixed-effect build, and "
                 "an industry effect without a country effect is not a "
                 "specification this study reports.")
    # `industry_lag` is constant within an industry-month, so an industry
    # fixed effect annihilates it and leaves a singular design - exactly the
    # reason `country_lag` is already absent under --country-fe.
    names = (["own_lag"] if args.industry_fe
             else ["own_lag", "industry_lag"] if args.country_fe
             else ["own_lag", "country_lag", "industry_lag"])
    for c in comps:
        names += [f"{c}_up", f"{c}_do"]
    rows, drop = build_rows(cell, country, industry, sig, names,
                            args.signal_lag, args.country_fe,
                            industry_fe=args.industry_fe)
    print(f"usable observations  {len(rows):,}")
    for k, v in drop.most_common():
        print(f"  dropped {k:<24}{v:>10,}")
    if not rows:
        sys.exit("every cell-month was dropped, so nothing was estimated. The "
                 "`missing:` counters above name the regressor responsible - "
                 "a signal file built for one direction only will do this.")

    res = fama_macbeth(rows, names, args.nw_lag, args.min_cells,
                       args.country_fe, return_betas=True,
                       industry_fe=args.industry_fe)
    report("FAMA-MACBETH, cell level, all years", res)
    contrasts = channel_contrasts(res, args.nw_lag)
    report_contrasts(contrasts)
    # The monthly betas were requested for the contrast and are not part of
    # the reported fit. Dropping them here keeps every committed artefact the
    # size it was: `pooled` is written verbatim into the JSON.
    res.pop("betas", None)
    res.pop("beta_months", None)

    # BY DECADE. 809 cells are occupied in 1996 and 2,066 in 2024, and the
    # residual space the signal lives in grows by a third over the same period
    # (OBS-010). A pooled estimate averages over both.
    decades = {}
    for lo, hi in ((1996, 2004), (2005, 2014), (2015, 2024)):
        sub = [r for r in rows if lo <= int(r[0][:4]) <= hi]
        d = fama_macbeth(sub, names, args.nw_lag, args.min_cells,
                         args.country_fe, industry_fe=args.industry_fe)
        decades[f"{lo}-{hi}"] = d
        report(f"  {lo}-{hi}", d)

    # DECAY. A signal that dies between t-1 and t-2 is a different animal from
    # one that fades over a quarter: the first is consistent with non-trading
    # and bid-ask bounce, the second with information diffusing through a
    # supply chain. Neither is proved by this table, but a claim about slow
    # diffusion that dies immediately is refuted by it.
    decay = {}
    print("\nDECAY  months between the signal and the return "
          "(L0 controls stay at t-1)")
    print(f"  {'lag':<6}{'obs':>10}{'foi_up':>11}{'t':>7}"
          f"{'foi_do':>11}{'t':>7}")
    for L in (1, 2, 3):
        rl, _ = build_rows(cell, country, industry, sig, names, L,
                           args.country_fe, industry_fe=args.industry_fe)
        dl_ = fama_macbeth(rl, names, args.nw_lag, args.min_cells,
                           args.country_fe, industry_fe=args.industry_fe)
        if not dl_ or dl_.get("empty"):
            continue
        g = {c["name"]: c for c in dl_["coefs"]}
        decay[str(L)] = {k: {"mean": g[k]["mean"], "t": g[k]["t"]}
                         for k in ("foi_up", "foi_do")}
        print(f"  {L:<6}{dl_['total_obs']:>10,}{g['foi_up']['mean']:>11.5f}"
              f"{g['foi_up']['t']:>7.2f}{g['foi_do']['mean']:>11.5f}"
              f"{g['foi_do']['t']:>7.2f}")

    # THE PLACEBOS, and the reason they are two regressions and not one.
    #
    # A regressor with almost no cross-sectional variation is collinear with
    # the intercept, and putting it beside a well-identified one inflates every
    # standard error in the equation. The flat signal is exactly that: averaged
    # over ~860 source cells it is nearly a global constant (the `n_foi`
    # column: mean 861 upstream, 855 downstream, max 1,223 - "~1,700" was
    # wrong in both files, DEF-093). Run jointly with
    # the permutation placebo it produced coefficients of -1.19 and +0.50 on a
    # ten-month sample and moved the terms of interest, which is an artefact of
    # the specification rather than a finding about anything.
    #
    # So they run separately, and the dispersion of each signal is printed
    # first, because it is what decides whether a null on it means anything.
    placebo = {}
    # COMPUTED WHETHER OR NOT THE PLACEBOS RUN, AND WRITTEN TO THE ARTEFACT.
    #
    # REV-014 compared the value-weighted and equal-weighted signals'
    # cross-sectional dispersion in README, to say whether the equal-weighted
    # coefficient's fall could be attenuation. Both numbers were read off a
    # PRINTED table and typed in - the sixth and seventh entries in this
    # file's own list of numbers that come from a run rather than an artefact,
    # added by the round whose subject is claims their code does not support.
    # It is a field now, and check [8] reads it back. REV-014.
    disp = _dispersion(sig)
    if have_placebo:
        print("\nSIGNAL DISPERSION  within-month cross-sectional sd")
        print("  (a regressor with no cross-sectional variation cannot be "
              "identified;")
        print("   a null on one is not evidence of anything)")
        corr = _correlations(sig)
        print(f"    {'signal':<16}{'sd':>10}"
              f"{'corr with real, same direction':>32}")
        for nm in sorted(disp):
            note = "  <- nearly a constant" if disp[nm] < 0.005 else ""
            c = corr.get(nm)
            cs = f"{c:>32.3f}" if c is not None else f"{'-':>32}"
            print(f"    {nm:<16}{disp[nm]:>10.5f}{cs}{note}")
        print("  READ THE SECOND COLUMN FIRST. A placebo ORTHOGONAL to the "
              "real signal")
        print("  cannot take its coefficient - that is arithmetic, not "
              "evidence. What")
        print("  the regressions below establish is that each placebo has no "
              "predictive")
        print("  power OF ITS OWN while the true wiring does. For the size "
              "placebo the")
        print("  correlation is itself the test: if the linkage weights were "
              "standing in")
        print("  for partner size, the two signals would be nearly "
              "identical.")

        for label, pre, blurb in (
                ("randomly rewired", "perm",
                 "each target keeps its own weight VECTOR; the partners it "
                 "points at are shuffled. Same concentration, random network. "
                 "Establishes that predictability is specific to the TRUE "
                 "edges, not a property of network-shaped weightings in "
                 "general."),
                ("weighted by partner SIZE", "capw",
                 "same sources, weighted by each partner's start-of-month "
                 "capitalisation instead of its input-output share. The "
                 "verdict is in the CORRELATION above, not in this table: a "
                 "size proxy would produce nearly the same series."),
                ("equal weighted", "flat",
                 "same sources, every weight set to 1. Weak by construction - "
                 "see the dispersion above.")):
            pn = names + [f"{pre}_foi_{d}" for d in ("up", "do")]
            if not any(n in v for v in sig.values() for n in pn[len(names):]):
                print(f"\nPLACEBO  {label}: NOT PRESENT in the signal file, "
                      f"so it was not run.")
                continue
            rp, _ = build_rows(cell, country, industry, sig, pn,
                               args.signal_lag, args.country_fe,
                               industry_fe=args.industry_fe)
            rp2 = fama_macbeth(rp, pn, args.nw_lag, args.min_cells,
                               args.country_fe, industry_fe=args.industry_fe)
            report(f"PLACEBO  linkage-weighted vs {label}", rp2)
            print(f"  {blurb}")
            if rp2 and not rp2.get("empty"):
                placebo[pre] = {c["name"]: {"mean": c["mean"], "t": c["t"]}
                                for c in rp2["coefs"]}
        placebo["dispersion"] = disp
    else:
        print("\nPLACEBOS NOT RUN: network_signal.csv.gz carries no `retf_*` "
              "or `retp_*`\n  columns, so it predates DEF-070 and neither "
              "comparison exists. Without\n  them the coefficient above "
              "cannot be told apart from a concentration\n  effect. Rebuild: "
              "python src/study/build_network_signal.py")

    # COVERAGE SENSITIVITY. The screen is a research choice; show the curve.
    #
    # BOTH CHANNELS, NOT ONLY THE ONE THAT FAILS. This grid extracted
    # `foi_up` alone for four rounds, so the one screen README.md calls "a
    # research choice; show the curve" was curved for the coefficient this
    # study concludes is noise, and NOT for `foi_do` - the coefficient the
    # same file's `_correlations` docstring calls "the coefficient this study
    # reports, defends, and trades in cost_model.py". A sensitivity that omits
    # the headline is not a sensitivity for it. Both are recorded now, and the
    # old single-channel shape is kept under its own key so nothing that read
    # `coverage_sensitivity[mc]["mean"]` silently changes meaning. REV-012.
    grid = {}
    print("\nSENSITIVITY to the weight-coverage screen")
    print(f"  {'min w_cov':<12}{'obs':>10}{'foi_up':>12}{'t':>8}"
          f"{'foi_do':>12}{'t':>8}")
    for mc in (0.0, 0.10, 0.25, 0.50, 0.75):
        s2, _ = load_signal(comps, mc, path=signal)
        r2, _ = build_rows(cell, country, industry, s2, names,
                           args.signal_lag, args.country_fe,
                           industry_fe=args.industry_fe)
        d2 = fama_macbeth(r2, names, args.nw_lag, args.min_cells,
                          args.country_fe, industry_fe=args.industry_fe)
        if not d2 or d2.get("empty"):
            continue
        by = {c["name"]: c for c in d2["coefs"]}
        k = by.get("foi_up")
        kd = by.get("foi_do")
        # EITHER CHANNEL KEEPS THE ROW. The first version of this dual-channel
        # grid still dropped the whole row when `foi_up` was missing, which
        # would have deleted `foi_do`'s point for the absence of the
        # coefficient this change exists to stop privileging. REV-012.
        if k is None and kd is None:
            continue
        row = {"obs": d2["total_obs"],
               "foi_up": ({"mean": k["mean"], "t": k["t"]}
                          if k is not None else None),
               "foi_do": ({"mean": kd["mean"], "t": kd["t"]}
                          if kd is not None else None)}
        # `mean`/`t` at the top level are `foi_up`, kept so nothing that read
        # this grid before REV-012 changes meaning under it. Absent when
        # `foi_up` is.
        if k is not None:
            row["mean"], row["t"] = k["mean"], k["t"]
        grid[f"{mc}"] = row
        print(f"  {mc:<12.2f}{d2['total_obs']:>10,}"
              + (f"{k['mean']:>12.5f}{k['t']:>8.2f}" if k is not None
                 else f"{'-':>12}{'-':>8}")
              + (f"{kd['mean']:>12.5f}{kd['t']:>8.2f}" if kd is not None
                 else f"{'-':>12}{'-':>8}"))

    summ = {"level": "cell", "weighting": args.weighting,
            "min_firms": args.min_firms, "min_coverage": args.min_coverage,
            "components": comps, "nw_lag": args.nw_lag,
            "min_cells_per_month": args.min_cells,
            "observations": len(rows), "dropped": dict(drop),
            "signal_lag": args.signal_lag, "max_stale": args.max_stale,
            "numeraire": args.numeraire,
            # THE CONTROL THIS FILE WAS ESTIMATED UNDER, recorded like every
            # other varied parameter. `country_fe` appeared in no artefact
            # except as `variant: {"country_fe": true}` inside the variant
            # file, so the headline's control had to be INFERRED from the
            # presence of `country_lag` and `intercept` in `pooled.coefs` -
            # while `same_sample_decomposition.json` reports a
            # `country_month_fe` regime and `dilution_test.json` estimates
            # everything under the fixed effect. Three artefacts, two
            # different controls, one of them unstated. DEF-093.
            "country_fe": bool(args.country_fe),
            "industry_fe": bool(args.industry_fe),
            # THE EXCLUSION, AND ITS REACH, AS ONE OBJECT.
            #
            # Three sibling keys would have been the obvious shape and would
            # have taken this artefact to 26 identifier-like keys at the top
            # level, one past MAX_COLUMN_LIST - and check [2] would have
            # called it a committed vendor field dictionary. It was right to:
            # it cannot tell a roster of column names from a roster of
            # parameters by looking, and this file HAS grown a key or two
            # every round. Nesting is the fix, not an exemption.
            "exclusion": {
                "countries": sorted(
                    {c.upper() for c in (args.exclude_country or [])}) or None,
                "reaches": (
                    None if not args.exclude_country else
                    ["cell", "country",
                     "industry (this design carries no industry_lag)"]
                    if args.industry_fe else ["cell", "country"]),
                # NEVER EMPTY WHILE A COUNTRY IS EXCLUDED. The signal entry
                # below is unconditional: no combination of flags in this
                # module removes an excluded country from foi_up/foi_do,
                # because the network file is built upstream over the whole
                # panel. An earlier version emitted [] under --industry-fe
                # and the gate certified that as a disclosure. REV-013.
                "leaves": (
                    None if not args.exclude_country else
                    ["foi_up and foi_do, whose sources are every cell in "
                     "every OTHER country - the excluded cells included. The "
                     "network signal is built once, upstream, by "
                     "build_network_signal.py, which has no exclusion flag, "
                     "so this is not reachable from here at all"]
                    + ([] if args.industry_fe else
                       ["industry_lag, which is pooled across countries by "
                        "value weight in build_cell_returns.py and cannot "
                        "be filtered here - the channel panel_forensics.py "
                        "names for the Brazilian capitalisation "
                        "defect"]))},
            "pooled": res, "by_period": decades,
            # Two coefficients reported side by side are not a test that they
            # differ. This is that test. REV-013 / DEF-099.
            "channel_contrasts": contrasts,
            "decay": decay,
            "placebos": placebo or None,
            "signal_correlations": _correlations(sig) if have_placebo else None,
            # The real signals' dispersion is always meaningful; the placebo
            # rows only exist when the placebos were built.
            "signal_dispersion": disp,
            "coverage_sensitivity": grid,
            "note": ("foi_up and foi_do are the coefficients the study is "
                     "about: the linkage-weighted return of cells in a "
                     "different country AND a different industry, which is "
                     "the only part of the network orthogonal to both L0 "
                     "controls by construction.")}
    summ["_provenance"] = provenance.record(
        os.path.abspath(__file__), [portf, signal],
        do_hash=not args.no_hash)
    tag, variant = provenance.variant_tag(ap, args,
                                          ignore={"no_hash", "user"})
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not replaced.")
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
        p = os.path.join(d, "l1_given_l0__" + tag + ".json")
    else:
        p = os.path.join(config.RESULTS_DIR, "l1_given_l0.json")
    config.write_json(summ, p, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
