"""
Does the cell map survive its own data? A rebuilt, sceptical version.

The first version of this script reported that the assigned country receives a
median 100.0% of a firm's named segment revenue. That number was an artefact and
the rebuild exists because an independent review found it. Two problems:

**67.9% of tested firms name exactly ONE country.** For those the share in that
country is 100% by construction and "assigned = largest" collapses to "does the
assignment equal the single name the firm gave". The headline is therefore
reported on firms naming at least TWO countries, where the firm actually had a
choice; the all-firms figure is kept only as an artefact-prone upper bound.

**The `incorporation` baseline was near-circular.** 97.2% of the rows in which a
non-haven firm names its own country carry Compustat's `geotp == 2` domestic
flag, and Compustat sets that flag from `loc` - the same field the cell map uses.
81.5% of all named revenue sits in rows where the segment country equals the
firm's own `loc`. Excluding rows literally labelled "Domestic" removed only 2.9%
of rows and was nowhere near sufficient. So the primary column is now
**`geotp == 3` only**: rows the firm itself flags as non-domestic, which the
mapping had no hand in producing. On that cut the incorporation baseline falls
from 87.0% to 4.2% - it was never a benchmark, it was the domestic flag - while
the haven-override arm holds at 63.9%.

Non-ICIO countries are excluded. Venezuela, Ecuador, Uruguay, the Dominican
Republic and the four haven codes are real segment labels but are not among
ICIO's 81 entries, so a firm can never be *assigned* them; leaving them in
inflated the denominator and guaranteed "not largest" verdicts.

Usage
-----
    python src/segments/validate_cell_map.py
    python src/segments/validate_cell_map.py --counterfactual
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                   # noqa: E402
from linkage import cell_map as cm              # noqa: E402
from segments import label_landscape as ll      # noqa: E402

SEGMENTS = os.path.join(config.RAW_DIR, "wrds", "segments.csv.gz")
UNIVERSE = os.path.join(config.RAW_DIR, "wrds", "universe.csv.gz")
CROSSWALK = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "region_crosswalk.csv")


def load_crosswalk(countries):
    """Label -> (kind, iso3). Any iso3 outside ICIO's 81 is re-kinded.

    A country ICIO does not model can never be an assignment, so scoring revenue
    against it is a guaranteed miss. It is excluded from the denominator and
    counted separately rather than silently deflating every share.
    """
    cw = pd.read_csv(CROSSWALK, dtype=str).fillna("")
    out, non_icio = {}, []
    for _, r in cw.iterrows():
        kind, iso = r["kind"], r["iso3"]
        if kind in ("country", "haven") and iso and iso not in countries:
            non_icio.append(f"{r['label']}={iso}")
            kind = "non_icio"
        out[r["label"].lower()] = (kind, iso)
    if non_icio:
        print(f"  crosswalk: {len(non_icio)} labels map outside ICIO's 81 and are "
              f"excluded from scoring: {', '.join(non_icio)}")
    return out


def firm_table(uni):
    uni = uni[uni["tpci"].astype(str) == "0"].copy()
    uni["_p"] = (uni.get("epf", "").astype(str).str.upper() == "Y").astype(int)
    uni["_n_exch"] = uni.groupby("gvkey")["excntry"].transform("nunique")
    return (uni.sort_values(["gvkey", "_p"], ascending=[True, False])
            .groupby("gvkey", as_index=False).first())


def score(named, fm, countries, label):
    """Per-firm shares under one row filter. Returns a tidy frame."""
    rev = (named.groupby(["gvkey", "iso3"])["sales"].sum().reset_index()
           .rename(columns={"sales": "rev"}))
    tot = rev.groupby("gvkey")["rev"].sum().rename("tot")
    rev = rev.join(tot, on="gvkey")
    rev["share"] = rev["rev"] / rev["tot"]
    sh = rev.set_index(["gvkey", "iso3"])["share"]
    ncty = rev.groupby("gvkey")["iso3"].nunique().rename("ncty")
    top = rev.sort_values("rev").groupby("gvkey").tail(1).set_index("gvkey")

    j = fm.join(top[["iso3"]], how="inner").rename(columns={"iso3": "top"})
    j = j.join(ncty)
    j["share_assigned"] = [sh.get((g, a), 0.0) if a in countries else np.nan
                           for g, a in zip(j.index, j["assigned"])]
    j["_filter"] = label
    return j, sh


def report(j, min_ncty, cut_label, out, key):
    sub = j[(j["ncty"] >= min_ncty) & j["share_assigned"].notna()]
    print(f"\n    {cut_label}")
    print(f"      {'basis':<32}{'firms':>7}{'med share':>11}"
          f"{'assigned=largest':>18}")
    rows, dropped = {}, {}
    for b, g in sub.groupby("basis"):
        if len(g) < 20:
            # Record rather than silently omit: a reader must be able to see
            # that a basis existed and was too small, not infer it was absent.
            dropped[b] = int(len(g))
            continue
        med = g["share_assigned"].median()
        hit = (g["top"] == g["assigned"]).mean()
        print(f"      {b:<32}{len(g):>7,}{med:>11.1%}{hit:>18.1%}")
        rows[b] = {"n": int(len(g)), "median_share": float(med),
                   "assigned_is_largest": float(hit)}
    if dropped:
        print("      (omitted, n < 20: "
              + ", ".join(f"{k}={v}" for k, v in dropped.items()) + ")")
    out[key] = {"reported": rows, "omitted_too_small": dropped}


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--counterfactual", action="store_true",
                    help="also evaluate the DELETED exchange-first rule, so the "
                         "number that justified deleting it stays reproducible")
    args = ap.parse_args()

    for p in (SEGMENTS, UNIVERSE):
        if not os.path.exists(p):
            sys.exit(f"missing {p}")

    countries = cm.load_countries()
    cw = load_crosswalk(countries)

    seg = pd.read_csv(SEGMENTS, dtype=str, low_memory=False)
    # THE DEF-013 GATE, AT THE THIRD SITE THAT READS THIS FILE. REV-012 put it
    # into `label_landscape.py` and `build_exhibit.py` and missed this one -
    # which `run_pit.ps1` runs FIRST, and which overwrites the committed
    # `results/cell_map_validation.json`. Measured on a 540-row, 60-firm,
    # 2018-only extract: this module published `assigned_is_largest: 1.0` over
    # n=60 and replaced a 3,885-byte artefact with 1,251 bytes, exit 0, and
    # only the two modules that run after it refused. A guard wired into all
    # but one of the sites it names, again. REV-012.
    ll.refuse_partial(seg, "cell_map_validation.json")
    seg = seg[seg["stype"] == "GEOSEG"]
    seg = seg[seg["datadate"].astype(str) == seg["srcdate"].astype(str)].copy()
    seg["yr"] = pd.to_datetime(seg["datadate"], errors="coerce").dt.year
    seg = seg[seg["yr"] >= 1998]                       # OBS-005
    seg["lab"] = seg["snms"].fillna("").str.strip()
    seg["sales"] = pd.to_numeric(seg["sales"], errors="coerce")
    seg = seg[seg["sales"].notna() & (seg["sales"] > 0)]
    r = seg["lab"].str.lower().map(cw)
    seg["kind"] = r.map(lambda t: t[0] if isinstance(t, tuple) else "unmapped")
    seg["iso3"] = r.map(lambda t: t[1] if isinstance(t, tuple) else "")

    named = seg[seg["kind"].eq("country") & seg["iso3"].ne("")]
    print(f"segment rows 1998+ with positive sales: {len(seg):,}")
    print(f"  scored (ICIO country named): {len(named):,} rows, "
          f"{named['gvkey'].nunique():,} firms")

    fm_src = firm_table(pd.read_csv(UNIVERSE, dtype=str, low_memory=False))
    recs = []
    for rec in fm_src.to_dict("records"):
        c, b = cm.map_country(rec.get("fic"), rec.get("excntry"),
                              rec.get("loc"), countries)
        recs.append({"gvkey": rec["gvkey"], "assigned": c, "basis": b,
                     "loc": str(rec.get("loc")).upper(),
                     "exc": str(rec.get("excntry")).upper(),
                     "fic": str(rec.get("fic")).upper(),
                     "n_exch": int(rec.get("_n_exch") or 1)})
    fm = pd.DataFrame(recs).set_index("gvkey")

    out = {}
    print("\n[A] DOES THE ASSIGNED COUNTRY RECEIVE REVENUE?")
    print("    Bases whose assignment is ROW are omitted: ROW is never a segment")
    print("    label, so their score is 0.0 by construction, not by measurement.")

    for filt, flabel, keypfx in (
            (named, "ALL rows  (contaminated: 97.2% of a non-haven firm's "
                    "own-country rows are the loc-derived domestic flag)", "all"),
            (named[named["geotp"] == "3"],
             "geotp == 3 ONLY  (rows the firm flags NON-DOMESTIC - the "
             "non-circular test)", "nondom")):
        j, sh = score(filt, fm, countries, flabel)
        j = j[j["assigned"] != "ROW"]
        print(f"\n  --- {flabel}")
        one = (j["ncty"] == 1).mean() if len(j) else float("nan")
        print(f"      firms {len(j):,}; naming exactly one country {one:.1%}")
        report(j, 1, "all firms (artefact-prone upper bound)", out, f"{keypfx}_ncty1")
        report(j, 2, "firms naming >= 2 countries  <-- HEADLINE", out, f"{keypfx}_ncty2")
        report(j, 3, "firms naming >= 3 countries", out, f"{keypfx}_ncty3")

    # ---- Test B ------------------------------------------------------------
    print("\n[B] HEAD-TO-HEAD: headquarters vs exchange for haven firms")
    j, sh = score(named, fm, countries, "all")
    hav = j[j["fic"].isin(cm.INCORPORATION_HAVENS)]
    d = hav[(hav["loc"] != hav["exc"]) & hav["loc"].isin(countries)
            & hav["exc"].isin(countries)]
    print(f"    haven firms with named revenue {len(hav):,}; hq != exchange {len(d):,}")
    tb = {}
    for lo, lab in ((1, "all"), (2, ">=2 countries  <-- HEADLINE"), (3, ">=3 countries")):
        s = d[d["ncty"] >= lo]
        if len(s) < 20:
            continue
        hq = np.array([sh.get((g, c), 0.0) for g, c in zip(s.index, s["loc"])])
        ex = np.array([sh.get((g, c), 0.0) for g, c in zip(s.index, s["exc"])])
        hqt = (s["top"] == s["loc"]).mean()
        ext = (s["top"] == s["exc"]).mean()
        neither = 1 - hqt - ext
        print(f"      {lab:<28} n={len(s):>4}   hq {np.median(hq):>6.1%}/"
              f"{hqt:>5.1%}   exch {np.median(ex):>6.1%}/{ext:>5.1%}"
              f"   neither largest {neither:>5.1%}")
        tb[lab] = {"n": int(len(s)), "hq_median": float(np.median(hq)),
                   "hq_largest": float(hqt), "exch_median": float(np.median(ex)),
                   "exch_largest": float(ext), "neither_largest": float(neither)}
    single = d[d["n_exch"] == 1]
    if len(single) >= 20:
        hq = np.array([sh.get((g, c), 0.0) for g, c in zip(single.index, single["loc"])])
        ex = np.array([sh.get((g, c), 0.0) for g, c in zip(single.index, single["exc"])])
        print(f"      {'single-listed firms only':<28} n={len(single):>4}   "
              f"hq {np.median(hq):>6.1%}/{(single['top']==single['loc']).mean():>5.1%}"
              f"   exch {np.median(ex):>6.1%}/{(single['top']==single['exc']).mean():>5.1%}")
        tb["single_listed"] = {"n": int(len(single)),
                               "hq_median": float(np.median(hq)),
                               "exch_median": float(np.median(ex))}
    out["test_b"] = tb

    # ---- who the deletion actually affects ---------------------------------
    if args.counterfactual:
        print("\n[C] THE DELETED RULE: who it affected, and what their HQ was")
        pool = fm[fm["fic"].isin(cm.INCORPORATION_HAVENS)
                  & ~fm["loc"].isin(countries)]
        print(f"    haven firms with no ICIO headquarters: {len(pool):,}")
        print(f"    of these, in the segment test: "
              f"{len(pool.index.intersection(j.index)):,}")
        print("    their headquarters codes: " + ", ".join(
            f"{k}={v}" for k, v in pool["loc"].value_counts().head(8).items()))
        print("    their exchange countries: " + ", ".join(
            f"{k}={v}" for k, v in pool["exc"].value_counts().head(8).items()))
        print("    >>> every one has a headquarters that is itself a haven or a")
        print("        non-ICIO territory. That, not the 87-firm subgroup, is the")
        print("        argument for ROW.")
        out["deleted_rule_pool"] = {
            "n": int(len(pool)), "n_in_test": int(len(pool.index.intersection(j.index))),
            "hq": {k: int(v) for k, v in pool["loc"].value_counts().head(10).items()},
            "exchange": {k: int(v) for k, v in pool["exc"].value_counts().head(10).items()}}

    p = os.path.join(config.RESULTS_DIR, "cell_map_validation.json")
    config.write_json(out, p, indent=2)
    print(f"\nwrote {os.path.basename(p)}")


if __name__ == "__main__":
    main()
