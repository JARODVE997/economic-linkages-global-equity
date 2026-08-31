"""
Build a POINT-IN-TIME firm-year industry panel, and measure what the header
version got wrong.

Why this is the deliverable and not the plumbing
------------------------------------------------
`apply_cell_map.py` assigns every firm ONE industry, from `comp.company.naics` -
a header field carrying today's answer. This module assigns an industry PER
YEAR, from `funda.naicsh`/`sich` and `co_hgic`, which are dated, and then
compares the two.

That comparison is the number the README's disclosure has been standing in for.
"The firm side is not point-in-time" is a statement about a risk; "the static
map misclassifies N% of firm-years, concentrated in survivors" is a measurement
of it. A study that quantifies its own look-ahead is in a different position
from one that admits to it.

The as-of rule, and why it is conservative
------------------------------------------
`naicsh` for fiscal year Y is a field on the fiscal-year-Y record, and that
record is not public until the filing lands - typically two to four months
after the fiscal year end, sometimes much later. Using year Y's code to form a
signal at any point during year Y is look-ahead.

So the panel is built with a LAG: the classification in force for calendar year
Y is the most recent observation with `datadate <= Y-1-12-31`, carried forward.
That is deliberately conservative - it never uses a code before it could have
been read, and where it errs it errs stale rather than early. `--lag-months`
changes it; the value used is recorded in the output.

Forward fill, and its limit
---------------------------
A firm's industry code persists until the vendor restates it, so an observation
is carried forward to later years. It is NOT carried backward: before a firm's
first observation there is no point-in-time answer, and inventing one by
back-filling would reintroduce exactly the defect this module exists to remove.
Those firm-years are reported as `no_pit_code`, not silently filled.

Usage
-----
    python src/linkage/build_pit_panel.py
    python src/linkage/build_pit_panel.py --arm-conflicts
"""

from __future__ import annotations

import argparse
import csv
import gzip
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402

RAW = os.path.join(config.RAW_DIR, "wrds")
HIST = os.path.join(RAW, "pit_history.csv.gz")
GICS = os.path.join(RAW, "pit_gics.csv.gz")
STATIC = os.path.join(config.DATA_DIR, "derived", "firm_cells.csv.gz")
NAICS_MAP = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "reference", "naics_to_icio.csv")
SIC_MAP = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "reference", "sic_to_icio.csv")

Y0, Y1 = int(config.STUDY_START[:4]), int(config.STUDY_END[:4])


def load_naics_map():
    exact, prefix, ambiguous = {}, {}, set()
    with open(NAICS_MAP, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["basis"] == "ambiguous":
                ambiguous.add(r["naics"]); continue
            if not r["icio_industry"]:
                continue
            (exact if r["basis"] in ("both_agree", "one_side_only")
             else prefix)[r["naics"]] = r["icio_industry"]
    return exact, prefix, ambiguous


def map_naics(naics, exact, prefix, ambiguous):
    """Same routing as apply_cell_map.map_industry - deliberately identical.

    If this diverged, the static-vs-PIT comparison below would be measuring the
    difference between two mapping functions rather than between two vintages
    of the same data, and would silently overstate the look-ahead.
    """
    if not naics:
        return None, "no_naics"
    n = re.sub(r"\D", "", str(naics))
    if not n:
        return None, "no_naics"
    if len(n) > 6:
        if n[:6] in exact:
            return exact[n[:6]], "naics6"
        if n[:6] in ambiguous:
            return None, "naics_ambiguous"
        n = n[:6]
    if n in exact:
        return exact[n], "naics6"
    if n in ambiguous:
        return None, "naics_ambiguous"
    if len(n) < 6 and n in prefix:
        return prefix[n], f"naics{len(n)}_as_given"
    for L in (5, 4, 3, 2):
        if L < len(n) and n[:L] in prefix:
            return prefix[n[:L]], f"naics{L}_truncated"
    return None, "naics_unmapped"


def load_sic_map():
    """SIC -> ICIO, from the four-hop Census chain. See build_sic_map.py."""
    if not os.path.exists(SIC_MAP):
        return None
    with open(SIC_MAP, encoding="utf-8") as fh:
        return {r["sic"]: r["icio_industry"] for r in csv.DictReader(fh)
                if r["icio_industry"]}


def map_sic(sich, sic_icio):
    """SIC is four digits; fall back to the 2-digit major group."""
    if not sich or sic_icio is None:
        return None, "no_sic"
    s = re.sub(r"\D", "", str(sich))
    if not s:
        return None, "no_sic"
    s = s.zfill(4)[:4]
    if s in sic_icio:
        return sic_icio[s], "sic4"
    if s[:2] in sic_icio:
        return sic_icio[s[:2]], "sic2_majorgroup"
    return None, "sic_unmapped"


def read_history():
    """gvkey -> sorted [(datadate, naicsh, sich, arm, naicsh_alt, arm_alt)].

    The `_alt` fields carry the OTHER vendor arm's answer for the same
    firm-year, present only where the two arms disagree. `comp.funda` and
    `comp.g_funda` overlap on 14,923 firm-years and differ on 2,371 of them,
    and until DEF-066 the winner was whichever table name sorted first. They
    are empty on files extracted before that change, which is why every read
    here is a `.get`.
    """
    obs = defaultdict(list)
    with gzip.open(HIST, "rt", encoding="utf-8", errors="replace") as fh:
        for d in csv.DictReader(fh):
            dt = (d.get("datadate") or "")[:10]
            if len(dt) < 4 or not dt[:4].isdigit():
                continue
            obs[d["gvkey"]].append((dt, d.get("naicsh") or "",
                                    d.get("sich") or "",
                                    d.get("_source") or "",
                                    d.get("naicsh_alt") or "",
                                    d.get("_source_alt") or ""))
    for k in obs:
        obs[k].sort()
    return obs


def read_gics():
    """gvkey -> [(indfrom, indthru, gsector)] with open intervals closed."""
    iv = defaultdict(list)
    with gzip.open(GICS, "rt", encoding="utf-8", errors="replace") as fh:
        for d in csv.DictReader(fh):
            lo = (d.get("indfrom") or "")[:10]
            hi = (d.get("indthru") or "")[:10] or "9999-12-31"
            if len(lo) < 4:
                continue
            iv[d["gvkey"]].append((lo, hi, d.get("gsector") or ""))
    for k in iv:
        iv[k].sort()
    return iv


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--lag-months", type=int, default=12,
                    help="how long after a fiscal year end its classification "
                         "is treated as knowable, QUANTISED TO WHOLE YEARS: "
                         "12-23 means the fiscal year must have ended before "
                         "calendar year Y begins (the default, and the rule "
                         "this module's docstring describes); 24-35 means a "
                         "full year earlier, and so on. Values below 12 are "
                         "REFUSED - they move the cutoff INTO year Y and "
                         "silently reintroduce the look-ahead this module "
                         "exists to remove. See DEF-093.")
    ap.add_argument("--arm-conflicts", action="store_true",
                    help="report where funda and g_funda disagree, rather than "
                         "resolving it silently")
    args = ap.parse_args()
    # THE FLAG WAS A TRAP AT HALF ITS PLAUSIBLE VALUES. `cutoff_year[y] =
    # y - 1 - (lag - 12) // 12` maps 12-23 to y-1 (correct, and what the
    # committed panel used: `results/pit_panel.json` records lag_months 12)
    # and 0-11 to y - so `--lag-months 6`, which sounds like a natural
    # sensitivity, puts a fiscal-2003 classification in force from January
    # 2003, twelve months before that fiscal year ends. The help text said
    # "how long after a fiscal year end its classification is treated as
    # knowable", which is not what the number means. DEF-093.
    if args.lag_months < 12:
        sys.exit(f"--lag-months {args.lag_months} would put the classification "
                 f"cutoff INSIDE calendar year Y, which is the look-ahead this "
                 f"module exists to remove. The minimum is 12; the value is "
                 f"quantised to whole years, so 12-23 all mean 'the fiscal "
                 f"year must have ended before year Y begins'.\n"
                 f"  Note what 12 does and does not buy: the MINIMUM elapsed "
                 f"time between a fiscal year end and its use is ZERO, not "
                 f"twelve months. A December fiscal-year end - the modal case "
                 f"- is in force from 1 January, before the filing lands. The "
                 f"guarantee is 'the fiscal year had ended', not 'the filing "
                 f"was public'; --lag-months 24 is the first value that "
                 f"guarantees a non-negative knowability margin for every "
                 f"fiscal-year end. REV-010.")

    for p in (HIST, GICS):
        if not os.path.exists(p):
            sys.exit(f"missing {p}\nrun: .\\run_pit.ps1")
    if not os.path.exists(STATIC):
        sys.exit(f"missing {STATIC}\nrun: python src/linkage/apply_cell_map.py")

    exact, prefix, ambiguous = load_naics_map()
    sic_icio = load_sic_map()
    hist, gics = read_history(), read_gics()
    if sic_icio is None:
        print("  (no sic_to_icio.csv - run build_sic_map.py for the second "
              "route; the NAICS panel is built either way)")
    print(f"point-in-time inputs: {len(hist):,} gvkeys with a dated NAICS/SIC, "
          f"{len(gics):,} with dated GICS")

    static = {}
    with gzip.open(STATIC, "rt", encoding="utf-8") as fh:
        for d in csv.DictReader(fh):
            static[d["gvkey"]] = d["industry"] or None
    print(f"static map: {len(static):,} firms, "
          f"{sum(1 for v in static.values() if v):,} with an industry")

    cutoff_year = {y: y - 1 - (args.lag_months - 12) // 12 for y in range(Y0, Y1 + 1)}

    rows = []
    basis, two = Counter(), Counter()
    route_agree = route_disagree = naics_only = sic_only = 0
    vendor_compared = vendor_disagree = 0
    vendor_pairs = Counter()
    route_pairs = Counter()
    marg_n, marg_s = Counter(), Counter()
    agree = disagree = only_static = only_pit = neither = 0
    disagree_pairs = Counter()
    per_year = defaultdict(lambda: [0, 0])       # year -> [compared, disagree]

    for gvkey, seq in hist.items():
        for year in range(Y0, Y1 + 1):
            # most recent observation knowable by the start of `year`
            limit = f"{cutoff_year[year]}-12-31"
            latest = None
            for ob in seq:
                if ob[0] <= limit:
                    latest = ob
                else:
                    break
            if latest is None:
                basis["no_pit_code"] += 1
                continue
            dt, naicsh, sich, arm, naicsh_alt, arm_alt = latest
            pit_ind, pit_basis = map_naics(naicsh, exact, prefix, ambiguous)
            basis[pit_basis] += 1
            st = static.get(gvkey)
            if pit_ind and st:
                per_year[year][0] += 1
                if pit_ind == st:
                    agree += 1
                else:
                    disagree += 1
                    per_year[year][1] += 1
                    disagree_pairs[f"{st} -> {pit_ind}"] += 1
            elif st and not pit_ind:
                only_static += 1
            elif pit_ind and not st:
                only_pit += 1
            else:
                neither += 1
            # THE VENDOR SENSITIVITY. Not "do two classifications of the same
            # firm agree" (that is the SIC route, above) but "do two vendor
            # FILES describing the same firm-year agree". The codes differ on
            # 15.9% of the overlap; what matters downstream is whether they
            # differ after the map to ICIO, which is much coarser.
            alt_ind = ""
            if naicsh_alt:
                alt_ind, _ = map_naics(naicsh_alt, exact, prefix, ambiguous)
                if pit_ind and alt_ind:
                    vendor_compared += 1
                    if pit_ind != alt_ind:
                        vendor_disagree += 1
                        vendor_pairs[f"{pit_ind} | {alt_ind}"] += 1
            sic_ind, sic_basis = map_sic(sich, sic_icio)
            two[sic_basis] += 1
            if pit_ind and sic_ind:
                marg_n[pit_ind] += 1
                marg_s[sic_ind] += 1
                if pit_ind == sic_ind:
                    route_agree += 1
                else:
                    route_disagree += 1
                    route_pairs[f"{pit_ind} | {sic_ind}"] += 1
            elif pit_ind:
                naics_only += 1
            elif sic_ind:
                sic_only += 1
            rows.append({"gvkey": gvkey, "year": year, "as_of": dt,
                         "sic_industry": sic_ind or "",
                         "naicsh": naicsh, "sich": sich,
                         "icio_industry": pit_ind or "",
                         "icio_industry_alt": alt_ind or "",
                         "arm_alt": arm_alt,
                         "basis": pit_basis, "arm": arm,
                         "static_industry": st or "",
                         "differs": int(bool(pit_ind and st and pit_ind != st))})

    out = os.path.join(config.DATA_DIR, "derived", "pit_firm_year.csv.gz")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with config.open_gz_write(out) as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    # TWO POPULATIONS, TWO DENOMINATORS. `no_pit_code` counts a gvkey-year
    # that produced NO ROW - it is incremented next to a `continue` - and every
    # other key counts a row that was written. Dividing all of them by
    # `len(rows)` made this table sum to 151.0% and reported the module's
    # headline coverage statistic, "how much of the panel has no knowable
    # point-in-time classification", as 51.0% when the share of the gvkey-year
    # grid is 33.8%: a 1.51x overstatement of the number the whole entry is
    # about, under a table whose own total visibly exceeded 100%.
    # `build_cell_panel.py` computes the same kind of statistic correctly one
    # module downstream. REV-012.
    grid = len(rows) + basis.get("no_pit_code", 0)
    print(f"\nPANEL  {len(rows):,} firm-years, {Y0}-{Y1}, "
          f"lag {args.lag_months} months")
    print(f"       {grid:,} gvkey-years considered; "
          f"{basis.get('no_pit_code', 0):,} produced no row")
    for k, v in basis.most_common():
        den, of = ((grid, "of grid ") if k == "no_pit_code"
                   else (len(rows), "of panel"))
        print(f"  {k:<22}{v:>10,}{v / max(den, 1):>8.1%}  {of}")

    comparable = agree + disagree
    print("\nSTATIC HEADER vs POINT-IN-TIME  (both have an ICIO industry)")
    print(f"  comparable firm-years: {comparable:,}")
    print(f"  agree:                 {agree:,} ({agree / max(comparable,1):.1%})")
    print(f"  DISAGREE:              {disagree:,} "
          f"({disagree / max(comparable,1):.1%})   <- the look-ahead, measured")
    print(f"  static only: {only_static:,}   pit only: {only_pit:,}   "
          f"neither: {neither:,}")
    print("\n  largest misclassifications (static -> point-in-time):")
    for k, v in disagree_pairs.most_common(10):
        print(f"    {k:<22}{v:>9,}")

    # The shape that matters: if the error rate rises as you go back in time,
    # that is the survival-correlated staleness the README describes, visible.
    print("\n  disagreement rate by year (a rising rate going BACKWARD is the\n"
          "  survivorship signature - today's header is right for today):")
    yrs = sorted(per_year)
    for y in yrs[::4]:
        n, d = per_year[y]
        if n:
            print(f"    {y}  {d:>7,} of {n:>7,}  {d / n:>6.1%}")

    # THE DIRECT TEST. The trend above is consistent with survivorship but does
    # not isolate it: codes also drift simply because more time has elapsed.
    # The sharp version splits firm-years by whether the firm was still being
    # updated at the end of the sample.
    #
    # Compustat freezes a dead firm's header at its last update, so for a firm
    # that vanished in 2003 the header IS roughly its 2003 answer and the static
    # map is nearly right for it. A survivor's header is 2026 and is wrong for
    # 2003. If survivorship is the mechanism, then AT THE SAME CALENDAR TIME the
    # eventual-survivors must disagree far more than the eventual-exits - and
    # the exits' rate must stay low all the way back, because their header never
    # moved on.
    last_obs = {g: seq[-1][0][:4] for g, seq in hist.items() if seq}
    alive_cut = str(Y1 - 2)
    surv = defaultdict(lambda: [0, 0])
    exit_ = defaultdict(lambda: [0, 0])
    for r in rows:
        if not (r["icio_industry"] and r["static_industry"]):
            continue
        bucket = surv if last_obs.get(r["gvkey"], "0") >= alive_cut else exit_
        bucket[r["year"]][0] += 1
        bucket[r["year"]][1] += r["differs"]
    print("\n  SURVIVORSHIP TEST - same calendar year, split by whether the\n"
          f"  firm was still being updated after {alive_cut}:")
    print(f"    {'year':<8}{'survivors':>22}{'exits':>22}")
    for y in yrs[::4]:
        sn, sd = surv[y]
        en, ed = exit_[y]
        sr = f"{sd:,}/{sn:,} = {sd/sn:.1%}" if sn else "-"
        er = f"{ed:,}/{en:,} = {ed/en:.1%}" if en else "-"
        print(f"    {y:<8}{sr:>22}{er:>22}")
    sv_tot = sum(v[0] for v in surv.values()), sum(v[1] for v in surv.values())
    ex_tot = sum(v[0] for v in exit_.values()), sum(v[1] for v in exit_.values())
    print(f"    {'ALL':<8}"
          f"{f'{sv_tot[1]:,}/{sv_tot[0]:,} = {sv_tot[1]/max(sv_tot[0],1):.1%}':>22}"
          f"{f'{ex_tot[1]:,}/{ex_tot[0]:,} = {ex_tot[1]/max(ex_tot[0],1):.1%}':>22}")

    # ---- THE SENSITIVITY MEASURE ------------------------------------------
    # DEF-017 promised two independent routes into industry and the repository
    # has never had them. `sich` and `naicsh` sit on the SAME fiscal-year
    # record, so this is one firm, one date, two classifications - and unlike
    # the two Census ISIC files, they are genuinely different tables.
    #
    # Read the number with its denominator. A route can fail to resolve for
    # reasons that have nothing to do with disagreement: the SIC chain drops
    # 10.7% of codes as unmapped and refuses 9.2% as ambiguous. Those are
    # reported separately and are NOT disagreement.
    both = route_agree + route_disagree
    if both:
        print("\nTWO-ROUTE SENSITIVITY  (NAICS vs SIC, same firm-year)")
        print(f"  both routes resolve:   {both:,} firm-years")
        print(f"  agree:                 {route_agree:,} "
              f"({route_agree / both:.1%})")
        print(f"  DISAGREE:              {route_disagree:,} "
              f"({route_disagree / both:.1%})   <- the measure DEF-017 promised")
        print(f"  NAICS only: {naics_only:,}   SIC only: {sic_only:,}"
              "   (route coverage, not disagreement)")
        # AGAINST WHAT BASELINE? 99% agreement sounds decisive and would also
        # be the answer if ICIO were coarse enough that everything landed in
        # one industry. The null is: each route drawing independently from its
        # OWN observed marginal. If observed agreement is not far above that,
        # the number is measuring coarseness rather than concordance - which is
        # DEF-017's tautology wearing different clothes.
        chance = sum((marg_n[i] / both) * (marg_s[i] / both)
                     for i in set(marg_n) | set(marg_s))
        print(f"  chance agreement:      {chance:.1%}  (independent draws from "
              f"each route's own marginal)")
        print(f"  -> {(route_agree / both) / chance:.1f}x better than chance, "
              f"across {len(set(marg_n) | set(marg_s))} of 50 ICIO industries")
        print("\n  WHAT THIS DOES NOT TEST: both routes converge through the")
        print("  SAME NAICS2017 -> ISIC -> ICIO map, so an error in that map")
        print("  moves both answers identically and cancels. What is tested is")
        print("  Compustat's two classifications of the same firm-year, and the")
        print("  four-hop SIC -> NAICS chain. See DEF-059.")

    # ---- AND THE OTHER SENSITIVITY: WHICH FILE ----------------------------
    # A different question from the one above. There the two routes are two
    # CLASSIFICATIONS of one record; here they are two vendor FILES describing
    # the same firm-year. `comp.funda` and `comp.g_funda` overlap and differ on
    # 15.9% of the overlapping codes, and until DEF-066 the tie was broken by
    # which table name sorted first - a choice nobody had made on purpose.
    #
    # The code-level rate is not the number that matters. ICIO has 50
    # industries and NAICS has 1,057 codes, so most vendor disagreements should
    # collapse to the same cell. How many do not is the exposure.
    if vendor_compared:
        print("\nVENDOR-FILE SENSITIVITY  (comp.funda vs comp.g_funda, "
              "same firm-year)")
        print(f"  firm-years where the arms DISAGREE and both codes resolve: "
              f"{vendor_compared:,}")
        print(f"  ...of which a DIFFERENT ICIO cell: {vendor_disagree:,} "
              f"({vendor_disagree / vendor_compared:.1%})")
        # BOTH denominators, or the 27% reads as a panel-wide exposure. It is
        # conditional on the two vendor files already disagreeing, which is
        # itself rare: the arms only overlap on 14,923 of 1.4m rows.
        print(f"  ...as a share of the whole panel: {vendor_disagree:,} of "
              f"{len(rows):,} firm-years "
              f"({vendor_disagree / max(len(rows), 1):.3%})")
        print("  <- the first rate says the ICIO map does NOT absorb vendor")
        print("     disagreement the way its coarseness suggests; the second")
        print("     says how little of the panel is exposed to it. Quoting")
        print("     either one alone is misleading.")
        for k, v in vendor_pairs.most_common(5):
            print(f"      {k:<20}{v:>7,}")
    else:
        print("\nVENDOR-FILE SENSITIVITY  not measurable from this extract: "
              "\n  `pit_history.csv.gz` carries no `naicsh_alt` column, so it "
              "predates\n  DEF-066 and the losing arm's answer was discarded "
              "at download time.\n  Re-run: .\\py.ps1 src\\fetch\\"
              "fetch_pit_classification.py --target history")
        print("\n  largest route disagreements (NAICS | SIC):")
        for k, v in route_pairs.most_common(8):
            print(f"    {k:<24}{v:>9,}")

    summ = {
        "years": [Y0, Y1], "lag_months": args.lag_months,
        "two_route": {
            "both_resolve": both, "agree": route_agree,
            "disagree": route_disagree,
            "disagree_share": route_disagree / both if both else None,
            "naics_only": naics_only, "sic_only": sic_only,
            "sic_basis": dict(two),
            "chance_agreement": (
                sum((marg_n[i] / both) * (marg_s[i] / both)
                    for i in set(marg_n) | set(marg_s)) if both else None),
            "shared_tail_caveat": (
                "Both routes end in the same NAICS2017 -> ISIC -> ICIO map, so "
                "an error there cancels and is NOT tested. This measures the "
                "vendor's two classifications of one firm-year plus the "
                "SIC -> NAICS chain. See DEF-059."),
            "largest_disagreements": dict(route_pairs.most_common(25)),
            "note": ("NAICS and SIC on the same Compustat fiscal-year record, "
                     "each mapped to ICIO by its own published concordance "
                     "chain. This is the industry sensitivity measure DEF-017 "
                     "promised and the two Census ISIC files could not "
                     "provide. Route coverage failures are reported separately "
                     "and are not disagreement."),
        },
        "survivorship_test": {
            "alive_after": alive_cut,
            "survivors": {"compared": sv_tot[0], "disagree": sv_tot[1],
                          "share": sv_tot[1] / max(sv_tot[0], 1)},
            "exits": {"compared": ex_tot[0], "disagree": ex_tot[1],
                      "share": ex_tot[1] / max(ex_tot[0], 1)},
            "by_year": {str(y): {"survivors": surv[y], "exits": exit_[y]}
                        for y in yrs},
        },
        "firm_years": len(rows), "basis": dict(basis),
        # The denominator each `basis` key belongs to, because they are not the
        # same one and the printed table said they were. REV-012.
        "gvkey_years_considered": grid,
        "basis_denominator": {k: ("gvkey_years_considered"
                                  if k == "no_pit_code" else "firm_years")
                              for k in basis},
        "comparable": comparable, "agree": agree, "disagree": disagree,
        "disagree_share": disagree / max(comparable, 1),
        "static_only": only_static, "pit_only": only_pit, "neither": neither,
        "largest_misclassifications": dict(disagree_pairs.most_common(25)),
        "disagreement_by_year": {str(y): {"compared": per_year[y][0],
                                          "disagree": per_year[y][1]}
                                 for y in yrs},
        "note": ("`disagree` is the share of firm-years where the header NAICS "
                 "and the dated NAICS map to different ICIO industries. It is "
                 "a measurement of the look-ahead the static map carries, not "
                 "an error in either source."),
    }
    p = os.path.join(config.RESULTS_DIR, "pit_panel.json")
    summ["vendor_file_sensitivity"] = {
        "measured": bool(vendor_compared),
        "both_arms_resolve": vendor_compared,
        "different_icio_cell": vendor_disagree,
        "share": (round(vendor_disagree / vendor_compared, 4)
                  if vendor_compared else None),
        "share_of_panel": (round(vendor_disagree / len(rows), 6)
                           if rows else None),
        "panel_firm_years": len(rows),
        "note": ("comp.funda vs comp.g_funda on the same gvkey+datadate. "
                 "`share` is CONDITIONAL on the two files disagreeing and both "
                 "codes resolving - it is not a panel-wide exposure, which is "
                 "`share_of_panel`. The arms overlap on only 14,923 of 1.4m "
                 "rows. DEF-066."),
        "top_pairs": dict(vendor_pairs.most_common(10)),
    }
    config.write_json(summ, p, indent=2)
    print(f"\nwrote {os.path.basename(p)} and "
          f"data/derived/{os.path.basename(out)}")


if __name__ == "__main__":
    main()
