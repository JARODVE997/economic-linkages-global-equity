"""
Monthly total returns for the global + North American universe.

The size problem, and why the aggregation happens on the server
---------------------------------------------------------------
`comp.g_secd` is ~314m rows and `comp.secd` ~161m. Pulling 475m daily rows to
build a monthly panel would move roughly 4 GB over the wire to throw 95% of it
away, and every later re-run would pay again.

So the month-end selection runs IN POSTGRES:

    SELECT DISTINCT ON (gvkey, iid, date_trunc('month', datadate)) ...
    ORDER BY gvkey, iid, date_trunc('month', datadate), datadate DESC

which returns the last trading day in each month with a price. ~475m rows
become ~20m. Daily is still available with `--daily` for a narrow window when
the cost model needs it; it is not the default and the docstring says why.

Chunked by year, and resumable
------------------------------
One file per arm per year, with a sidecar. A year already on disk with a
matching hash is skipped, so an interrupted run resumes instead of restarting -
which matters when the full pull is sixty queries against a remote database.
This is the one place where "a filed file is immutable" (DEF-040) is load
bearing rather than principled.

Survey first. Always.
---------------------
`--survey` runs the real query against ONE year and reports what came back:
null rates for the fields the return calculation depends on, securities whose
trading currency changes mid-year, and months-per-security. Every one of those
silently corrupts a return if it is not known about, and none of them raises.

    .\\py.ps1 src\\fetch\\fetch_returns.py --survey

What this does NOT do
---------------------
It extracts. It does not compute returns - that is `build_return_panel.py`,
because the adjustment convention (prccd / ajexdi x trfd), the currency
conversion and the delisting treatment are research choices that belong
somewhere they can be tested, not welded into a download.

Known and unhandled here, all real:
  * Compustat Global has NO delisting return. The US arm can borrow CRSP's via
    the CCM link; the rest of the world cannot, and the resulting survivorship
    bias is a limitation to state, not a bug to fix.
  * Both security files contain impossible dates - `g_secd` runs to 2028-12-01
    and back to 1913 (OBS-001). The extract is bounded by config's study window
    and the out-of-range count is reported rather than silently dropped.

Usage
-----
    .\\py.ps1 src\\fetch\\fetch_returns.py --survey
    .\\py.ps1 src\\fetch\\fetch_returns.py
    .\\py.ps1 src\\fetch\\fetch_returns.py --arm glb --from 2010 --to 2015
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
from fetch import download as dl                 # noqa: E402


RAW = os.path.join(config.RAW_DIR, "wrds", "returns")

# Sources pulled whole rather than year by year. CRSP monthly is ~5.2m rows -
# small enough that chunking would add failure modes without buying anything.
WHOLE = {
    "crsp": {
        "lib": "crsp", "table": "msf",
        "cols": ["permno", "permco", "date", "ret", "retx", "prc", "shrout",
                 "vol", "cfacpr", "cfacshr"],
        "why": "US total return INCLUDING dividends - the field Compustat NA "
               "is missing on 52.3% of common equity (DEF-060)",
    },
    "crsp_delist": {
        "lib": "crsp", "table": "msedelist",
        "cols": ["permno", "dlstdt", "dlstcd", "dlret", "dlretx"],
        "why": "the delisting return. A firm that is acquired or fails leaves "
               "the panel; without dlret its final return is silently zero "
               "instead of -30%, and the bias runs one way.",
    },
    "fx": {
        "lib": "comp", "table": "exrt_dly",
        "cols": ["datadate", "fromcurd", "tocurd", "exratd"],
        "why": "Global prices are in LOCAL currency (`curcdd`). A return "
               "computed from them is a local-currency return, and pooling "
               "local returns across 40 currencies is not a global "
               "cross-section - it is 40 different numeraires stacked. "
               "Whether the study wants USD, local, or local-plus-a-currency-"
               "factor is a research choice, so the panel carries the series "
               "and `build_return_panel.py` makes the choice. See DEF-062.",
    },
    "ccm_link": {
        "lib": "crsp", "table": "ccmxpf_lnkhist",
        "cols": ["gvkey", "lpermno", "lpermco", "linktype", "linkprim",
                 "linkdt", "linkenddt"],
        "why": "CRSP permno <-> Compustat gvkey. Everything else in this "
               "repository is keyed on gvkey.",
    },
}

ARMS = {
    "glb": {"lib": "comp", "table": "g_secd",
            "cols": ["gvkey", "iid", "datadate", "prccd", "ajexdi", "trfd",
                     "curcdd", "cshoc", "cshtrd", "exchg", "tpci", "fic",
                     "secstat"]},
    "na":  {"lib": "comp", "table": "secd",
            "cols": ["gvkey", "iid", "datadate", "prccd", "ajexdi", "trfd",
                     "curcdd", "cshoc", "cshtrd", "exchg", "tpci", "fic",
                     "secstat"]},
}

# Fields the return calculation cannot proceed without. A high null rate here
# is not a data-quality footnote, it is the difference between a total return
# and a price return, and the two are not the same series.
CRITICAL = ["prccd", "ajexdi", "trfd", "curcdd"]


def month_end_sql(arm, y0, y1, daily=False):
    a = ARMS[arm]
    cols = ", ".join(a["cols"])
    where = (f"datadate >= '{y0}-01-01' AND datadate <= '{y1}-12-31' "
             f"AND prccd IS NOT NULL")
    if daily:
        return f"SELECT {cols} FROM {a['lib']}.{a['table']} WHERE {where}"
    # DISTINCT ON is Postgres-specific and WRDS is Postgres. The ORDER BY must
    # lead with the same expressions as DISTINCT ON or the server rejects it;
    # `datadate DESC` last is what picks the month's final trading day.
    return (f"SELECT DISTINCT ON (gvkey, iid, date_trunc('month', datadate)) "
            f"{cols} FROM {a['lib']}.{a['table']} WHERE {where} "
            f"ORDER BY gvkey, iid, date_trunc('month', datadate), datadate DESC")


def _skip_if_filed(out, force):
    """A file is only 'already on disk' if it still hashes to what was filed.

    THE RESUME PATH DID NOT VERIFY ANYTHING. The test was
    `os.path.exists(out) and os.path.exists(out + ".meta.json")`, no hash, and
    this module's own docstring said the opposite: "A year already on disk with
    a matching hash is skipped." `download.fetch` DOES compute it and refuses
    on mismatch - "refetching over it destroys the evidence" - so the two
    acquisition routes in this repository disagreed on the DEF-040 rule, and
    the WRDS route was the lenient one.

    What that cost: a filed extract truncated after the fact - an interrupted
    copy, a full disk, a hand edit - printed `[skip]`, counted its recorded
    rows into the headline total, and `write_manifest` then copied the OLD
    hash and OLD byte count into `results/manifest_raw_wrds_returns.csv`. The
    committed manifest asserted a digest for bytes that were no longer there,
    and the manifest is the artefact that ships: `data/` is git-ignored, so a
    reader has nothing else. DEF-093.
    """
    if force or not (os.path.exists(out) and os.path.exists(out + ".meta.json")):
        return None
    try:
        m = json.load(open(out + ".meta.json", encoding="utf-8"))
    except ValueError as exc:
        raise RuntimeError(
            f"{os.path.basename(out)}.meta.json is unreadable ({exc}), so the "
            f"file beside it cannot be certified. `download.fetch` refuses on "
            f"the same condition; delete both and re-extract.") from exc
    want = m.get("sha256")
    got = dl._sha256(out)
    # A SIDECAR WITH NO DIGEST CANNOT SAY "hash matches", and the first
    # version printed exactly that: `if want and got and ...` fell through a
    # falsy `want` straight to the success line. `write_wrds_sidecar`'s own
    # docstring records that this repository once wrote sidecars with no
    # `bytes`, `sha256` or `url` - which is the case this guard exists for, so
    # it was silent on its own motivating example. REV-010.
    if not want:
        raise RuntimeError(
            f"{os.path.basename(out)} has a sidecar with no `sha256`, so "
            f"nothing about the file on disk can be verified and `[skip]` "
            f"would be a claim rather than a check. Re-extract it with "
            f"--force, which rewrites the sidecar.")
    if want and got and got != want:
        raise RuntimeError(
            f"{os.path.basename(out)} is on disk but does not match the hash "
            f"in its sidecar (recorded {want[:16]}, on disk {got[:16]}). "
            f"Re-extracting over it would file a fresh digest for a file "
            f"whose history is now unknown; delete it deliberately, or pass "
            f"--force, and say why.")
    print(f"  [skip] {os.path.basename(out)}  ({m.get('rows', 0):,} rows, "
          f"hash matches)")
    return m.get("rows", 0)


def _refuse_empty(df, out, q):
    """AN EMPTY EXTRACT IS A FAILURE, NOT AN EMPTY CONTRIBUTION.

    Both extract paths here wrote whatever came back. A zero-row year was
    filed, sidecarred with `rows: 0`, and - because `_skip_if_filed` returns
    `0`, which is not None - skipped on every later run, permanently: a valid
    hash row in `manifest_raw_wrds_returns.csv` for a file with no data in it,
    and a year silently absent from a panel that reports its coverage. Every
    sibling in this repository already refuses it - `survey()` above prints
    "NOTHING RETURNED", `fetch_pit_classification.extract()` calls it "an arm
    that returns nothing is a failure" - and the two functions that actually
    file the returns panel did not. REV-012.
    """
    if len(df):
        return
    sys.exit(f"{os.path.basename(out)}: the query returned 0 rows, so there "
             f"is nothing to file. A zero-row extract that is filed is "
             f"skipped forever after on its own hash and disappears from "
             f"every count downstream. Query:\n  {q}")


def extract_whole(db, key, force=False):
    """Pull a table in one query. No chunking, no resume - it is small."""
    spec = WHOLE[key]
    os.makedirs(RAW, exist_ok=True)
    out = os.path.join(RAW, f"{key}.csv.gz")
    filed = _skip_if_filed(out, force)
    if filed is not None:
        return filed
    q = f"SELECT {', '.join(spec['cols'])} FROM {spec['lib']}.{spec['table']}"
    print(f"  [get ] {spec['lib']}.{spec['table']}")
    df = db.raw_sql(q)
    _refuse_empty(df, out, q)
    df.to_csv(out, index=False, compression="gzip")
    dl.write_wrds_sidecar(out, f"{spec['lib']}.{spec['table']}", rows=len(df),
                          columns=list(df.columns), query=q,
                          extra={"role": key, "why": spec["why"]})
    print(f"         {len(df):,} rows -> {os.path.basename(out)}")
    return len(df)


def survey_crsp(db):
    """Does CRSP actually solve what Compustat NA could not?"""
    print("\n[crsp] survey")
    df = db.raw_sql("SELECT permno, date, ret, retx, prc, shrout FROM crsp.msf "
                    "WHERE date >= '2015-01-01' AND date <= '2015-12-31'")
    n = len(df)
    print(f"    {n:,} security-months, {df['permno'].nunique():,} permnos")
    for c in ("ret", "retx", "prc"):
        print(f"      {c:<6}{df[c].isna().mean():>7.1%} null")
    print("    -> compare Compustat NA trfd at 52.3% null on common equity")
    d = db.raw_sql("SELECT COUNT(*) n, SUM(CASE WHEN dlret IS NOT NULL THEN 1 "
                   "ELSE 0 END) with_ret FROM crsp.msedelist")
    r = d.iloc[0]
    print(f"    delisting events: {int(r['n']):,}, "
          f"{int(r['with_ret']):,} carry a delisting return "
          f"({int(r['with_ret'])/max(int(r['n']),1):.0%})")
    l = db.raw_sql("SELECT linktype, linkprim, COUNT(*) n FROM "
                   "crsp.ccmxpf_lnkhist GROUP BY linktype, linkprim "
                   "ORDER BY n DESC LIMIT 8")
    print("    CCM link rows by type (LU/LC + P/C is the standard filter):")
    for _, x in l.iterrows():
        print(f"      {x['linktype']}/{x['linkprim']}  {int(x['n']):>7,}")


def survey(db, arm, year):
    """Run the real query on one year and report what would corrupt a return."""
    print(f"\n[{arm}] survey on {year}")
    df = db.raw_sql(month_end_sql(arm, year, year))
    if df.empty:
        print("    NOTHING RETURNED - the query or the window is wrong")
        return None
    n = len(df)
    print(f"    {n:,} security-months, {df['gvkey'].nunique():,} gvkeys, "
          f"{df.groupby(['gvkey', 'iid']).ngroups:,} securities")

    print("    null rates on the fields a total return depends on:")
    for c in CRITICAL:
        if c not in df.columns:
            print(f"      {c:<8} COLUMN ABSENT")
            continue
        nl = df[c].isna().mean()
        flag = ""
        if c == "trfd" and nl > 0.05:
            flag = "  <- price return, not total return, for these"
        elif c == "ajexdi" and nl > 0.01:
            flag = "  <- split adjustment impossible for these"
        print(f"      {c:<8}{nl:>7.1%}{flag}")

    # WHERE are the nulls? A headline rate decides nothing. `trfd` null at
    # 39.5% in the North American arm is either "39.5% of the study universe
    # has no total return" or "the missing ones are preferred stock and units
    # that the universe filter already excludes", and those call for different
    # extracts. Break it down before choosing. See DEF-060.
    if "trfd" in df.columns and df["trfd"].isna().any():
        print("    WHERE the trfd nulls are:")
        for by in ("tpci", "secstat", "exchg"):
            if by not in df.columns:
                continue
            g = (df.assign(_n=df["trfd"].isna())
                   .groupby(by)["_n"].agg(["mean", "size"])
                   .sort_values("size", ascending=False).head(6))
            parts = [f"{k}={r['mean']:.0%}/{int(r['size']):,}"
                     for k, r in g.iterrows()]
            print(f"      by {by:<8}{'  '.join(parts)}")
        # tpci == '0' is common equity, which is the study universe. If the
        # nulls vanish there, the headline rate is about instruments this study
        # never looks at.
        if "tpci" in df.columns:
            ce = df[df["tpci"].astype(str) == "0"]
            if len(ce):
                print(f"      COMMON EQUITY ONLY (tpci=0): "
                      f"{ce['trfd'].isna().mean():.1%} null over {len(ce):,} "
                      f"security-months  <- this is the rate that matters")

    # CAN every traded currency actually be converted? A currency present in
    # `curcdd` but absent from the FX table is a security whose return cannot
    # be expressed in any common numeraire - it would either be dropped
    # silently or, worse, pooled as though it were already USD.
    if arm == "glb" and "curcdd" in df.columns:
        cur = df["curcdd"].dropna().unique()
        print(f"    trading currencies in {year}: {len(cur)}")
        try:
            # `comp.exrt_dly` is published as (fromcurd='GBP', tocurd=X) - one
            # base, 205 quote currencies. The first version of this check asked
            # for `WHERE tocurd = 'USD'` and would have reported the convertible
            # set as {GBP}: one row, every other currency declared unconvertible.
            # The convertible set is the QUOTE side, provided the base itself
            # quotes USD. See DEF-063.
            pairs = db.raw_sql("SELECT DISTINCT fromcurd, tocurd "
                               "FROM comp.exrt_dly")
            bases = set(pairs["fromcurd"].dropna())
            quotes = set(pairs["tocurd"].dropna())
            if len(bases) == 1 and len(quotes) > 1:
                base = next(iter(bases))
                have = (quotes | {base}) if "USD" in quotes else set()
            elif len(quotes) == 1 and len(bases) > 1:
                have = bases | quotes
            else:
                have = set()
                print("    (FX table has neither a single base nor a single "
                      f"quote: {len(bases)} from / {len(quotes)} to - "
                      "build_return_panel.py will refuse it)")
            missing = sorted(set(cur) - have - {"USD"})
            n_rows = int(df["curcdd"].isin(missing).sum())
            print(f"    convertible to USD: {len(set(cur) & have) + ('USD' in cur):,}"
                  f" of {len(cur)}")
            if missing:
                print(f"      NO USD RATE for {missing[:8]} "
                      f"({n_rows:,} security-months, "
                      f"{n_rows / len(df):.2%} of the year)")
        except Exception as exc:                               # noqa: BLE001
            print(f"    (FX coverage check failed: {type(exc).__name__})")

    # A security whose trading currency changes mid-panel produces a spurious
    # return across the change unless it is converted first. Silent otherwise.
    cur = df.groupby(["gvkey", "iid"])["curcdd"].nunique()
    n_multi = int((cur > 1).sum())
    print(f"    securities with >1 trading currency in {year}: {n_multi:,} "
          f"({n_multi / max(len(cur), 1):.2%})"
          + ("  <- returns across the change are wrong until converted"
             if n_multi else ""))

    # Months per security: >12 means DISTINCT ON did not collapse to month-end
    # and the whole premise of this query is broken.
    per = df.groupby(["gvkey", "iid"])["datadate"].nunique()
    bad = int((per > 12).sum())
    print(f"    months per security: median {per.median():.0f}, max {per.max()}"
          + (f"   <- {bad:,} EXCEED 12, the month-end collapse FAILED"
             if bad else "   (<=12 as expected)"))
    if bad:
        sys.exit("month-end aggregation is not collapsing to one row per "
                 "security-month. Do not extract until this is understood.")
    return df


def extract_year(db, arm, year, force=False, daily=False):
    os.makedirs(RAW, exist_ok=True)
    kind = "daily" if daily else "monthly"
    out = os.path.join(RAW, f"{kind}_{arm}_{year}.csv.gz")
    filed = _skip_if_filed(out, force)
    if filed is not None:
        return filed
    df = db.raw_sql(month_end_sql(arm, year, year, daily))
    _refuse_empty(df, out, month_end_sql(arm, year, year, daily))
    df.to_csv(out, index=False, compression="gzip")
    dl.write_wrds_sidecar(out, f"{ARMS[arm]['lib']}.{ARMS[arm]['table']}",
                          rows=len(df), columns=list(df.columns),
                          query=month_end_sql(arm, year, year, daily),
                          extra={"arm": arm, "year": year, "frequency": kind})
    print(f"  [get ] {os.path.basename(out)}  {len(df):,} rows")
    return len(df)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--survey", action="store_true")
    ap.add_argument("--arm", choices=["glb", "na", "crsp"], action="append",
                    help="`crsp` selects the whole-table sources (CRSP, "
                         "delistings, FX, CCM link) with no yearly chunking.")
    ap.add_argument("--from", dest="y0", type=int,
                    default=int(config.RETURN_START[:4]))
    ap.add_argument("--to", dest="y1", type=int,
                    default=int(config.STUDY_END[:4]))
    ap.add_argument("--daily", action="store_true",
                    help="pull every trading day. ~475m rows across the full "
                         "window; use only with a narrow --from/--to.")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--user")
    args = ap.parse_args()

    if args.daily and (args.y1 - args.y0) > 2:
        sys.exit(f"--daily over {args.y1 - args.y0 + 1} years is ~"
                 f"{(args.y1 - args.y0 + 1) * 15:.0f}m rows. Narrow the window "
                 f"or drop --daily; the monthly panel is the default for a "
                 f"reason.")

    user = args.user or os.environ.get("WRDS_USER", "").strip() or _user_file()
    if not user:
        sys.exit("no WRDS username")
    print(f"{os.path.basename(__file__)}  "
          f"sha256:{dl._sha256(os.path.abspath(__file__))[:12]}")
    print(f"connecting to WRDS as {user} ...")
    db = dl.wrds_module().Connection(wrds_username=user)

    # DEFAULT IS GLOBAL ONLY. The North American arm now comes from CRSP,
    # because Compustat NA has no total return factor on 52.3% of common-equity
    # security-months and the gap is worst on the small and OTC venues where
    # this study expects its effect to live. `--arm na` still works and is
    # still wrong for returns; it is kept for the price series and for anyone
    # who wants to reproduce the comparison. See DEF-060.
    arms = [a for a in (args.arm or ["glb"]) if a in ARMS]
    try:
        if args.survey:
            for a in arms:
                survey(db, a, min(2015, args.y1))
            # THE SAME CONDITION THE EXTRACT PATH USES. `crsp` is a valid
            # `--arm` choice and is not in `ARMS`, so `--survey --arm crsp`
            # filtered it out of `arms`, then failed `if not args.arm`, and
            # surveyed nothing at all while printing "survey only - nothing
            # extracted" - which reads as success. REV-012.
            if not args.arm or "crsp" in args.arm:
                survey_crsp(db)
            print("\nsurvey only - nothing extracted.")
            return
        # Counted PER SOURCE, never summed. The first version added the row
        # counts of `crsp.msf` (security-months), `crsp.msedelist` (delisting
        # EVENTS) and `ccmxpf_lnkhist` (LINK ROWS) into one integer and printed
        # it as "security-months" - 18,721,754 against an actual 13,405,760
        # global security-months. Three different units in one total, on the
        # headline line of the run. See DEF-061.
        counts = {}
        if not args.arm or "crsp" in args.arm:
            print("\n[US arm: CRSP, not Compustat - see DEF-060]")
            for k in WHOLE:
                counts[k] = extract_whole(db, k, args.force)
        for a in arms:
            print(f"\n[{a}] {args.y0}-{args.y1}")
            n = 0
            for y in range(args.y0, args.y1 + 1):
                n += extract_year(db, a, y, args.force, args.daily)
            counts[a] = n
        UNITS = {"crsp": "US security-months", "crsp_delist": "delisting events",
                 "fx": "daily FX rate observations",
                 "ccm_link": "permno-gvkey link rows",
                 "glb": "global security-months", "na": "NA security-months"}
        print("\nEXTRACTED")
        for k, v in counts.items():
            print(f"  {v:>12,}  {UNITS.get(k, k)}")
    finally:
        db.close()

    dl.write_manifest("wrds/returns")
    print("\nNext:  .\\py.ps1 src\\linkage\\build_return_panel.py")


def _user_file():
    p = os.path.join(config.HERE, "wrds_user.txt")
    return open(p, encoding="utf-8").read().strip() if os.path.exists(p) else None


if __name__ == "__main__":
    main()
