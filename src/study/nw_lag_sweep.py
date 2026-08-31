"""How much of a published t-statistic is the Bartlett bandwidth?

Every t-statistic this study reports is a Fama-MacBeth mean divided by a
Newey-West standard error at a Bartlett lag of THREE. Three is a convention.
It was not chosen by any rule stated in this repository, it was not varied,
and until this module existed a reader had no way to find out whether the
paper's verdicts survive a different one. That is a free parameter sitting
underneath every significance claim in the README, which is exactly the shape
of thing this repository keeps finding when it points a check at itself.

What is swept
-------------
Lags 0, 1, 3, 5, 6, 8, and the Newey-West (1994) deterministic bandwidth
`floor(4 * (T/100)^(2/9))`, recomputed for each subsample from that
subsample's own T - so the decades get a smaller bandwidth than the full
sample, which is the whole point of a rule that scales with T.

Lag 0 is not a Newey-West estimate at all: with no lag terms the sum is
`gamma_0 / n`, the ordinary standard error of a mean, computed with the
population variance (this module's `newey_west` divides by n, not n-1). It is
in the grid as the no-correction floor, not as a candidate specification.

What is NOT swept, and why the sweep is cheap
---------------------------------------------
The COEFFICIENTS do not move. A Fama-MacBeth point estimate is the mean of
the monthly cross-sectional betas; the Bartlett bandwidth enters only the
standard error of that mean. So this module runs each specification's cross
sections ONCE, keeps the 347 x k matrix of monthly betas (`return_betas`,
added to the estimator for this purpose), and recomputes only `newey_west`
per bandwidth. Twenty-one bandwidth-subsample combinations per specification
cost one estimation, not twenty-one.

The same fact is why the DECADES are subsets rather than re-fits.
`fama_macbeth` fits each month independently - the thin-month screen and the
rank check are both per-month - so a decade's monthly betas are the full
sample's betas restricted to those months, exactly. That equality is asserted
against a genuine re-fit once per run rather than assumed, because a shortcut
that is obviously right is how DEF-083 got written.

What the answer is used for
---------------------------
One number: does any verdict the README states at the 5% level change sign of
its own conclusion anywhere on the grid? The artefact lists every flip it
finds, and lists them whether they help or hurt.

Usage
-----
    python src/study/nw_lag_sweep.py
    python src/study/nw_lag_sweep.py --lags 0,1,2,3,4,6,12
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import config                                    # noqa: E402
import provenance                                # noqa: E402


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


est = _load("estimate_l1_given_l0")

CRIT = 1.96
DECADES = (("1996-2004", 1996, 2004),
           ("2005-2014", 2005, 2014),
           ("2015-2024", 2015, 2024))

# THE FIVE COMMITTED SPECIFICATIONS, BY THE FLAGS THAT PRODUCE THEM. These are
# `run_study.ps1` steps 3 and 8-11, and the labels are the artefact stems, so
# a reader can put each row of this sweep next to the file whose t-statistics
# it is testing. A specification that is reported and not swept would be a
# t-statistic with an unexamined bandwidth under it, which is the defect this
# module was written to close - so the list is checked against
# `results/` at the end of the run rather than trusted.
SPECS = [
    {"label": "base", "artefact": "l1_given_l0.json",
     "country_fe": False, "max_stale": 1.0, "components": ["foi"],
     "placebo": True,
     "flags": []},
    {"label": "fe", "artefact": "variants/l1_given_l0__country_fe=True.json",
     "country_fe": True, "max_stale": 1.0, "components": ["foi"],
     "placebo": True,
     "flags": ["--country-fe"]},
    {"label": "fe_dom_fsi_noplacebo",
     "artefact": "variants/l1_given_l0__country_fe=True__include=dom,fsi"
                 "__no_placebo=True.json",
     "country_fe": True, "max_stale": 1.0,
     "components": ["foi", "dom", "fsi"], "placebo": False,
     "flags": ["--country-fe", "--include", "dom", "--include", "fsi",
               "--no-placebo"]},
    {"label": "stale025",
     "artefact": "variants/l1_given_l0__max_stale=0.25.json",
     "country_fe": False, "max_stale": 0.25, "components": ["foi"],
     "placebo": True,
     "flags": ["--max-stale", "0.25"]},
    {"label": "fe_stale025",
     "artefact": "variants/l1_given_l0__country_fe=True__max_stale=0.25.json",
     "country_fe": True, "max_stale": 0.25, "components": ["foi"],
     "placebo": True,
     "flags": ["--country-fe", "--max-stale", "0.25"]},
    # THE TWO-WAY SPECIFICATION, added in REV-013 and now the one the README
    # leads with. It absorbs sector the same way country has always been
    # absorbed, and under it the headline coefficient is 0.0243 at t 1.73 in
    # US DOLLARS - below every conventional threshold - and 0.0306 at t 2.16
    # in local currency, above them. Both arms are swept below, which is the
    # only reason anyone can say the gap is not a bandwidth artefact. (0.018 at t 0.92 was the FIRST
    # number this specification produced, and it was wrong: `build_rows`
    # was mislabelling the design's leading columns, so the coefficient
    # printed as `foi_up` was `industry_lag`. DEF-099. The corrected figure
    # is the one above, and it is read from the artefact, not from here.)
    # A null result needs its bandwidth swept exactly as much as a positive
    # one does - more, if anything, because "it does not survive" is a claim
    # too.
    {"label": "fe_industry_fe",
     "artefact": "variants/l1_given_l0__country_fe=True__industry_fe=True.json",
     "country_fe": True, "industry_fe": True, "max_stale": 1.0,
     "components": ["foi"], "placebo": True,
     "flags": ["--country-fe", "--industry-fe"]},
    # THE LOCAL-CURRENCY ARM, AND IT NEEDS SWEEPING MORE THAN ANY ROW ABOVE.
    # Under the two-way effect the local-currency coefficient is t 2.16 -
    # 0.20 above the threshold this study uses. A claim that close to the
    # line, resting on a bandwidth nobody varied, is the exact object this
    # module was built for. REV-013.
    {"label": "fe_local",
     "artefact": "variants/l1_given_l0__country_fe=True__numeraire=local.json",
     "country_fe": True, "max_stale": 1.0, "components": ["foi"],
     "placebo": True, "numeraire": "local",
     "flags": ["--country-fe", "--numeraire", "local"]},
    {"label": "fe_industry_fe_local",
     "artefact": "variants/l1_given_l0__country_fe=True__industry_fe=True"
                 "__numeraire=local.json",
     "country_fe": True, "industry_fe": True, "max_stale": 1.0,
     "components": ["foi"], "placebo": True, "numeraire": "local",
     "flags": ["--country-fe", "--industry-fe", "--numeraire", "local"]},
]


def auto_lag(T):
    """Newey-West (1994) deterministic bandwidth, floor(4 (T/100)^(2/9)).

    Deterministic, not the plug-in: the plug-in estimates the bandwidth from
    the data's own autocovariances, which would make the reported bandwidth a
    second estimated quantity and this sweep a sweep over one number. The
    point here is to bracket the convention, not to replace it with another
    one nobody checked.
    """
    return int(math.floor(4.0 * (max(T, 1) / 100.0) ** (2.0 / 9.0)))


def names_for(spec):
    # `industry_lag` is constant within an industry-month, so an industry
    # fixed effect annihilates it - the same reason `country_lag` is absent
    # under a country fixed effect.
    names = (["own_lag"] if spec.get("industry_fe")
             else ["own_lag", "industry_lag"] if spec["country_fe"]
             else ["own_lag", "country_lag", "industry_lag"])
    for c in spec["components"]:
        names += [f"{c}_up", f"{c}_do"]
    return names


def sweep_column(col, lags, T_for_auto=None):
    """se and t at every bandwidth, for one column of monthly betas."""
    col = np.asarray(col, dtype=np.float64)
    mu = float(col.mean())
    T = len(col)
    out = {}
    for L in lags:
        se = est.newey_west(col, L)
        out[str(L)] = {"se": float(se),
                       "t": (mu / se) if se and se == se else float("nan")}
    aL = auto_lag(T if T_for_auto is None else T_for_auto)
    se = est.newey_west(col, aL)
    out["auto"] = {"lag": aL, "se": float(se),
                   "t": (mu / se) if se and se == se else float("nan")}
    ts = [v["t"] for v in out.values() if v["t"] == v["t"]]
    ses = [v["se"] for v in out.values() if v["se"] == v["se"] and v["se"] > 0]
    sig = {k: (abs(v["t"]) >= CRIT) for k, v in out.items()
           if v["t"] == v["t"]}
    return {"mean": mu, "months": T, "by_lag": out,
            "t_min": min(ts, key=abs) if ts else float("nan"),
            "t_max": max(ts, key=abs) if ts else float("nan"),
            "se_ratio": (max(ses) / min(ses)) if ses else float("nan"),
            "significant_at_default": sig.get("3"),
            "verdict_stable": (len(set(sig.values())) <= 1) if sig else None,
            "verdict_by_lag": sig}


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--weighting", choices=["vw", "ew"], default="vw")
    ap.add_argument("--min-firms", type=int, default=2)
    ap.add_argument("--min-coverage", type=float, default=0.25)
    ap.add_argument("--min-cells", type=int, default=30)
    ap.add_argument("--lags", default="0,1,3,5,6,8",
                    help="comma-separated Bartlett lags. The default brackets "
                         "the convention of 3 on both sides and includes 0, "
                         "which is the no-correction floor and not a "
                         "Newey-West estimate at all.")
    ap.add_argument("--signal-lags", default="1,2,3",
                    help="signal-to-return horizons to sweep. The README "
                         "states a verdict at horizon 2 for every "
                         "specification, so 2 is swept for every "
                         "specification.")
    ap.add_argument("--no-hash", action="store_true",
                    help="skip input hashing in the provenance block. "
                         "Recorded as skipped - see src/provenance.py.")
    args = ap.parse_args()

    try:
        lags = [int(x) for x in args.lags.split(",") if x.strip() != ""]
        siglags = [int(x) for x in args.signal_lags.split(",")
                   if x.strip() != ""]
    except ValueError:
        sys.exit(f"--lags and --signal-lags take comma-separated integers; "
                 f"got --lags {args.lags!r} --signal-lags {args.signal_lags!r}")
    if any(L < 0 for L in lags):
        sys.exit("a Bartlett lag cannot be negative.")
    if any(L < 1 for L in siglags):
        sys.exit("a signal lag below 1 would put the signal at or after the "
                 "return it predicts, which is the look-ahead this study "
                 "spends OBS-019 avoiding.")
    if 3 not in lags:
        sys.exit("the default bandwidth 3 must be in --lags: every published "
                 "t-statistic is computed at it, and the sweep reports every "
                 "other bandwidth as a departure from it.")

    # EVERY PANEL ANY SPECIFICATION NEEDS, not just the default pair. A
    # local-currency row whose panel is absent would otherwise fail deep
    # inside the sweep, after minutes of work, with a bare FileNotFoundError.
    need = {est.PORTF, est.SIGNAL}
    for _s in SPECS:
        if _s.get("numeraire", "usd") != "usd":
            t = f"numeraire={_s['numeraire']}"
            need.add(provenance.variant_data_path(est.PORTF, t))
            need.add(provenance.variant_data_path(est.SIGNAL, t))
    for p in sorted(need):
        if not os.path.exists(p):
            sys.exit(f"missing {os.path.relpath(p, config.HERE)}\n"
                     f"run: .\\run_study.ps1")

    # LOAD EACH PANEL ONCE PER DISTINCT ARGUMENT SET, NOT ONCE PER ROW OF THE
    # SWEEP. The signal file is 80 MB gzipped and takes nine seconds; the five
    # specifications need two readings of it, not five.
    port_cache, sig_cache = {}, {}

    # THE NUMERAIRE IS PART OF THE CACHE KEY, and forgetting that would be a
    # silent disaster rather than a crash: a local-currency specification
    # served the cached USD panel would sweep the wrong data under the right
    # label and report bandwidth stability for a t-statistic it never
    # computed. REV-013.
    def _paths(numeraire):
        # THE SAME TAG THE ESTIMATOR BUILDS, including `--weighting`. This
        # module sweeps `args.weighting` as a run-level constant so today the
        # weighting half is always empty; it is here so that the day a
        # weighting spec joins SPECS, the sweep reads the panel that
        # specification was estimated on rather than the value-weighted one.
        # The estimator learned that lesson the expensive way. REV-013.
        parts = []
        if numeraire != "usd":
            parts.append(f"numeraire={numeraire}")
        if args.weighting != "vw":
            parts.append(f"weighting={args.weighting}")
        tag = "__".join(sorted(parts))
        return (provenance.variant_data_path(est.PORTF, tag),
                provenance.variant_data_path(est.SIGNAL, tag))

    def portfolios(max_stale, numeraire="usd"):
        key = (max_stale, numeraire)
        if key not in port_cache:
            port_cache[key] = est.load_portfolios(
                args.weighting, args.min_firms, max_stale,
                path=_paths(numeraire)[0])
        return port_cache[key]

    def signal(components, placebo, numeraire="usd"):
        key = (tuple(components), placebo, numeraire)
        if key not in sig_cache:
            sig_cache[key] = est.load_signal(
                list(components), args.min_coverage, placebo=placebo,
                path=_paths(numeraire)[1])[0]
        return sig_cache[key]

    out = {"grid": lags, "signal_lags": siglags, "default_lag": 3,
           "critical_value": CRIT,
           "auto_rule": "floor(4 * (T/100)^(2/9))  [Newey-West 1994, "
                        "deterministic]",
           "lag0_note": "lag 0 is gamma_0/n, the ordinary standard error of a "
                        "mean with the population variance, not a "
                        "Newey-West estimate",
           "specs": {}}
    flips, checked = [], 0
    subset_check = None

    for spec in SPECS:
        names = names_for(spec)
        num = spec.get("numeraire", "usd")
        cell, country, industry, _, _ = portfolios(spec["max_stale"], num)
        sig = signal(spec["components"], spec["placebo"], num)
        srec = {"flags": spec["flags"], "artefact": spec["artefact"],
                "country_fe": spec["country_fe"], "numeraire": num,
                "industry_fe": bool(spec.get("industry_fe")),
                "max_stale": spec["max_stale"],
                "components": spec["components"],
                "signal_lags": {}}
        for sl in siglags:
            rows, _ = est.build_rows(
                cell, country, industry, sig, names, sl,
                spec["country_fe"],
                industry_fe=spec.get("industry_fe", False))
            r = est.fama_macbeth(rows, names, 3, args.min_cells,
                                 spec["country_fe"], return_betas=True,
                                 industry_fe=spec.get("industry_fe", False))
            if r.get("empty"):
                srec["signal_lags"][str(sl)] = {"empty": True}
                continue
            cols = names if spec["country_fe"] else ["intercept"] + names
            B = np.array(r["betas"], dtype=np.float64)
            months = list(r["beta_months"])
            subs = [("1996-2024", None)] + [(lab, (lo, hi))
                                            for lab, lo, hi in DECADES]
            srow = {"months": len(months),
                    "first": months[0], "last": months[-1], "subsamples": {}}
            for lab, win in subs:
                if win is None:
                    idx = list(range(len(months)))
                else:
                    lo, hi = win
                    idx = [i for i, m in enumerate(months)
                           if lo <= int(m[:4]) <= hi]
                if len(idx) < 3:
                    continue
                # THE SUBSET SHORTCUT, CHECKED ONCE AGAINST A REAL RE-FIT.
                if (subset_check is None and win is not None
                        and lab == "2015-2024"):
                    lo, hi = win
                    sub_rows = [x for x in rows
                                if lo <= int(x[0][:4]) <= hi]
                    rr = est.fama_macbeth(
                        sub_rows, names, 3, args.min_cells,
                        spec["country_fe"], return_betas=True,
                        industry_fe=spec.get("industry_fe", False))
                    got = np.array(rr["betas"], dtype=np.float64)
                    want = B[idx]
                    d = (float(np.max(np.abs(got - want)))
                         if got.shape == want.shape else float("inf"))
                    subset_check = {"spec": spec["label"], "subsample": lab,
                                    "signal_lag": sl,
                                    "months_refit": len(rr["beta_months"]),
                                    "months_subset": len(idx),
                                    "max_abs_diff": d,
                                    "pass": bool(got.shape == want.shape
                                                 and d < 1e-12)}
                    if not subset_check["pass"]:
                        sys.exit(
                            "the decade subset of the full-sample monthly "
                            "betas does not equal a genuine decade re-fit "
                            f"(max abs diff {d:g}, shapes {got.shape} vs "
                            f"{want.shape}). This module's cheapness depends "
                            "on that equality; it is now false, so the sweep "
                            "would report decade standard errors for a "
                            "different set of coefficients than the "
                            "estimator does.")
                rec = {"n_months": len(idx), "coefs": {}}
                for j, nm in enumerate(cols):
                    c = sweep_column(B[idx, j], lags)
                    rec["coefs"][nm] = c
                    checked += 1
                    if c["verdict_stable"] is False:
                        at3 = c["verdict_by_lag"].get("3")
                        differ = sorted(k for k, v in
                                        c["verdict_by_lag"].items()
                                        if v != at3)
                        flips.append({
                            "spec": spec["label"], "signal_lag": sl,
                            "subsample": lab, "coef": nm,
                            "mean": c["mean"],
                            "significant_at_default": at3,
                            "t_at_default": c["by_lag"]["3"]["t"],
                            "lags_disagreeing": differ,
                            "t_min_abs": c["t_min"], "t_max_abs": c["t_max"]})
                srow["subsamples"][lab] = rec
            srec["signal_lags"][str(sl)] = srow
        out["specs"][spec["label"]] = srec

    # EVERY COMMITTED SPECIFICATION IS IN THE SWEEP, CHECKED AGAINST DISK.
    # A specification that is reported and not swept is a published
    # t-statistic with an unexamined bandwidth under it.
    on_disk = set()
    for root, _dirs, files in os.walk(config.RESULTS_DIR):
        for f in files:
            if f.startswith("l1_given_l0") and f.endswith(".json"):
                rel = os.path.relpath(os.path.join(root, f),
                                      config.RESULTS_DIR).replace("\\", "/")
                on_disk.add(rel)
    swept = {s["artefact"] for s in SPECS}
    # DIAGNOSTICS, NOT REPORTED SPECIFICATIONS. An artefact here is one this
    # study runs to answer a question ABOUT the data rather than to report a
    # coefficient - so the README quotes no t-statistic from it and there is
    # nothing for a bandwidth sweep to bound. The roster carries the reason,
    # and an entry whose file has gone fails below, because a roster that has
    # stopped being true is this repository's most frequently logged defect.
    diagnostic = {
        # THE CAPITALISATION ARM, REV-013. Three runs whose purpose is to
        # show what the headline does NOT depend on - the value weights, and
        # the country whose capitalisations panel_forensics.py found wrong by
        # a factor of order 100. They are quoted in README to establish that
        # the two-way estimate STRADDLES 1.96 under perturbation, not to
        # report a coefficient of their own, and the specification they
        # perturb is itself swept below. A bandwidth sweep of a
        # non-robustness demonstration would be measuring the stability of an
        # instability.
        "variants/l1_given_l0__country_fe=True__weighting=ew.json":
            "the equal-weighted arm under the country effect. Equal weights "
            "are immune to every capitalisation defect in the panel at once "
            "- the Brazilian units error, the 3,708 identity violations, the "
            "tiny-per-firm caps - because they use no capitalisation at all. "
            "REV-013.",
        "variants/l1_given_l0__country_fe=True__industry_fe=True"
        "__weighting=ew.json":
            "the same, under the two-way effect the study now leads with. "
            "REV-013.",
        "variants/l1_given_l0__country_fe=True__exclude_country=BRA"
        "__industry_fe=True.json":
            "Brazil excluded under the TWO-WAY effect, where the exclusion "
            "is complete: that design carries no `industry_lag`, so the "
            "value-weighted industry control the defect flows through is "
            "absent. Under --country-fe alone the same flag leaves the "
            "defect in place, which is why this run exists. REV-013.",
        "variants/l1_given_l0__country_fe=True__exclude_country=BRA.json":
            "the Brazil-excluded sensitivity. src/study/panel_forensics.py "
            "found Brazilian capitalisations wrong by a factor of order 100 "
            "before 2016-06; this artefact exists to show the headline does "
            "not depend on the defect, and its own t-statistics are not "
            "reported as a specification. REV-013.",
    }
    gone = sorted(k for k in diagnostic if k not in on_disk)
    if gone:
        sys.exit("these entries of the diagnostic roster are not on disk, so "
                 "the roster excuses nothing:\n  " + "\n  ".join(gone))
    missing = sorted(on_disk - swept - set(diagnostic))
    if missing:
        sys.exit("these committed l1_given_l0 artefacts are NOT in this "
                 "module's SPECS list, so their t-statistics have an "
                 "unswept bandwidth under them:\n  "
                 + "\n  ".join(missing)
                 + "\nAdd them to SPECS in src/study/nw_lag_sweep.py.")
    absent = sorted(swept - on_disk)
    # SYMMETRY WITH THE DIAGNOSTIC ROSTER, which exits when one of ITS
    # entries is missing. A SPECS entry naming an artefact that is not on
    # disk means this module has just swept bandwidths for a specification
    # whose committed result does not exist - and the first version recorded
    # that as a data field for a reader to notice. REV-013.
    if absent:
        sys.exit("these SPECS entries name artefacts that are not on disk, "
                 "so their bandwidths were swept for a result nobody can "
                 "open:\n  " + "\n  ".join(absent))
    out["specs_checked_against_disk"] = {
        "found": sorted(on_disk), "swept": sorted(swept),
        "diagnostic_not_swept": diagnostic,
        "swept_but_not_on_disk": absent}

    out["subset_equals_refit"] = subset_check
    out["flips"] = flips
    out["n_t_statistics_swept"] = checked
    out["n_flips"] = len(flips)

    print(f"bandwidths {lags} + auto = floor(4(T/100)^(2/9))   "
          f"critical value {CRIT}")
    print(f"{checked} t-statistics swept over "
          f"{len(lags) + 1} bandwidths each\n")
    hdr = "  ".join(f"{('L' + str(L)):>7}" for L in lags)
    for lab, srec in out["specs"].items():
        for sl, srow in srec["signal_lags"].items():
            if srow.get("empty"):
                continue
            for sub, rec in srow["subsamples"].items():
                print(f"{lab}  signal lag {sl}  {sub}  "
                      f"({rec['n_months']} months)")
                print(f"  {'coefficient':<15}{hdr}  {'auto':>7}  stable")
                for nm, c in rec["coefs"].items():
                    row = "  ".join(f"{c['by_lag'][str(L)]['t']:>7.2f}"
                                    for L in lags)
                    a = c["by_lag"]["auto"]
                    print(f"  {nm:<15}{row}  {a['t']:>7.2f}  "
                          f"{'yes' if c['verdict_stable'] else 'NO':>6}"
                          f"   (L{a['lag']})")
                print()

    if flips:
        print(f"{len(flips)} verdict(s) change at the 5% level somewhere on "
              f"the grid:")
        for f in flips:
            print(f"  {f['spec']:<22} lag {f['signal_lag']}  "
                  f"{f['subsample']:<10} {f['coef']:<14} "
                  f"t={f['t_at_default']:+.2f} at L3, "
                  f"{'significant' if f['significant_at_default'] else 'not significant'}"
                  f"; disagrees at {','.join(f['lags_disagreeing'])}")
    else:
        print("no verdict at the 5% level changes anywhere on the grid.")

    # EVERY PANEL THE SWEEP ACTUALLY READ. Recording only the default pair
    # while sweeping a local-currency specification would let that panel be
    # rebuilt underneath this artefact with nothing noticing - which is
    # DEF-072/DEF-080's shape, and the reason `need` is computed above.
    out["_provenance"] = provenance.record(
        os.path.abspath(__file__), sorted(need),
        do_hash=not args.no_hash)
    path, variant, tag = provenance.result_path("nw_lag_sweep", ap, args)
    out["variant"] = variant
    if tag:
        print(f"\n  NON-DEFAULT SPECIFICATION: {tag}")
        print("  -> results/variants/, so the default result is not replaced.")
    config.write_json(out, path, indent=2, allow_nan=True)
    print(f"\nwrote {os.path.relpath(path, config.RESULTS_DIR)}")


if __name__ == "__main__":
    main()
