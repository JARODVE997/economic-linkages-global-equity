"""
Extract DATED firm classification, so the firm side can stop being as-of-today.

The problem this exists to fix
------------------------------
`fetch_universe.py` reads `comp.company` and `comp.g_company`. Those are HEADER
tables: one row per firm, carrying the CURRENT `fic`, `loc`, `naics`, `sic` and
`gsector`, with no `indfrom`/`indthru`. This study applies them to a 1995-2022
panel, so every firm carries its 2026 answer back across thirty years.

Two things make that worse than ordinary staleness, and both are why it is
worth a whole module:

1. **The error is correlated with survival.** Compustat freezes a dead firm's
   header near its last update, so it is roughly right for the years that firm
   was alive. A survivor's header is today's and is wrong for 1995. Measurement
   error that lines up with survival is the structure that manufactures
   cross-sectional signal out of nothing.

2. **The repository's own no-lookahead rule cannot detect it.** House rule 2
   says a signal rebuilt on truncated data must match exactly. Truncating the
   RETURN panel does not truncate a header field, so the rebuild is identical
   and the control passes on the leak. A test that cannot fail on the defect it
   is aimed at is the thing REV-005 was about.

What this pulls
---------------
    co_hgic       historical GICS      gvkey, indfrom, indthru, gsector..gsubind
    co_industry   historical SIC/NAICS gvkey, indfrom, indthru, sic, naics
    stocknames    CRSP dated SIC       permno, namedt, nameenddt, siccd, exchcd

`co_hgic` is the important one: GICS is what `apply_cell_map.py`'s cross-check
uses, and a DATED GICS turns that check from a static tripwire into a
time-varying one at no extra cost.

Nothing here is assumed to exist. Run `--survey` first
-------------------------------------------------------
DEF-013 is the reason. `fetch_segments.py` defaulted to a library where the
right table NAME existed with eight years of history instead of fifty, the
extract succeeded, and nothing errored - the defect surfaced only when someone
asked why a fifty-year file had no rows before 2018. So this module surveys
before it extracts: for every candidate it reports the library, the row count,
the distinct firm count, and the actual span of the dating columns, and it
refuses to extract from a table whose history starts after the study does.

    python src/fetch/fetch_pit_classification.py --survey

Usage
-----
    python src/fetch/fetch_pit_classification.py --survey
    python src/fetch/fetch_pit_classification.py
    python src/fetch/fetch_pit_classification.py --target gics
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config                                    # noqa: E402
from fetch import download as dl                 # noqa: E402

RAW = os.path.join(config.RAW_DIR, "wrds")

# Candidates, in preference order per target. The survey decides; this is a
# shopping list, not a schema - same rule as config.WRDS_CANDIDATE_LIBRARIES.
TARGETS = {
    "gics": {
        "file": "pit_gics.csv.gz",
        "candidates": [("comp", "co_hgic"), ("comp_na_daily_all", "co_hgic"),
                       ("comp", "g_co_hgic"), ("comp_global_daily", "g_co_hgic"),
                       ("comp", "co_hgicind")],
        "union_arms": True,
        "keys": ["gvkey"],
        "dates": ["indfrom", "indthru"],
        "wanted": ["gvkey", "indfrom", "indthru", "gsector", "ggroup", "gind",
                   "gsubind"],
        # GICS was launched in 1999; 1999-06-30 is its birth, not a truncation.
        "min_history": 1999,
        "why_floor": ("GICS did not exist before 1999, so no dated GICS can "
                      "reach STUDY_START and the study's GICS-dependent "
                      "checks are bounded below by 1999H2"),
    },
    # The historical SIC and NAICS as FILED for each fiscal year - `sich` and
    # `naicsh`, one row per gvkey-datadate. This is the point-in-time industry
    # route, and `g_funda` carries `fic` and `loc` per row as well, which would
    # cover the COUNTRY half of the same problem.
    #
    # `co_industry` was the first guess and it was wrong: dated (1950-12-31 for
    # NA, 1980-09-30 global) and deep, but it carries neither `sic` nor `naics`
    # because it holds industry-SPECIFIC FINANCIAL ITEMS - the bank, utility and
    # insurance supplementary items - not industry classification. The name
    # misled me. It is kept below only so a future reader sees it was checked
    # and why it is not the answer. See DEF-049.
    "history": {
        "file": "pit_history.csv.gz",
        "candidates": [("comp", "g_funda"), ("comp_global_daily", "g_funda"),
                       ("comp", "funda"), ("comp_na_daily_all", "funda")],
        "keys": ["gvkey"],
        "dates": ["datadate"],
        "wanted": ["gvkey", "datadate", "sich", "naicsh"],
        "min_history": int(config.STUDY_START[:4]),
        # `funda` is North America and `g_funda` is the rest of the world.
        # They are different UNIVERSES, not better and worse versions of one
        # table, so the answer is both - exactly what `fetch_universe.py` does
        # with its two arms. Picking one silently dropped 77,711 of 114,450
        # firms. See DEF-052.
        "union_arms": True,
        # THE STANDARD COMPUSTAT FILTER, and it is not optional. `funda` holds
        # several rows per gvkey-datadate - INDL/FS by industry format, and
        # STD/SUMM_STD/HIST_STD by data format. The survey's own variation
        # check found it as a side effect: `datafmt` changes for 66.8% of NA
        # gvkeys and `indfmt` for 7.1%, which is not firms changing anything,
        # it is several presentations of the same firm-year. Extracting without
        # this returns two to three duplicate rows per firm-year, silently, and
        # every downstream count would have been inflated by a factor nobody
        # chose. See DEF-050.
        # NOT a WHERE string. Compustat Global does not use North America's
        # format codes, and a literal `datafmt = 'STD'` copied across arms took
        # `g_funda` from 1,090,193 rows to ZERO - silently, because the concat
        # swallowed the empty frame. DEF-053.
        #
        # This is a column -> acceptable-values map. Each arm is asked which of
        # those values it actually contains, the WHERE is built from the
        # intersection, and an empty intersection is a loud failure that prints
        # the arm's real distinct values instead of guessing.
        "dedupe_filter": {
            "indfmt":  ["INDL"],
            "datafmt": ["STD", "HIST_STD"],
            "consol":  ["C"],
            "popsrc":  ["D", "I"],
        },
        # `fic` and `loc` are DELIBERATELY NOT REQUESTED. They exist on every
        # row of `g_funda` and they are back-filled: exactly 0 of 62,615 gvkeys
        # show a single change across 39 years. Pulling them would produce a
        # file that looks point-in-time and is not, which is worse than not
        # having it. See DEF-051.
    },
    "industry_items": {
        "file": "pit_industry_items.csv.gz",
        "candidates": [("comp", "co_industry"), ("comp", "g_co_industry")],
        "keys": ["gvkey"],
        "dates": ["datadate", "indfrom", "indthru"],
        "wanted": ["gvkey", "datadate", "sic", "naics"],
        "min_history": int(config.STUDY_START[:4]),
    },
    "crsp_names": {
        "file": "pit_crsp_names.csv.gz",
        "candidates": [("crsp", "stocknames"), ("crsp_a_stock", "stocknames"),
                       ("crsp", "msenames")],
        "keys": ["permno"],
        # BOTH spellings. `stocknames` uses `nameenddt`, `msenames` uses
        # `nameendt`, and listing one of them reported the other as missing a
        # column it does not have - DEF-047 again, one letter wide.
        "dates": ["namedt", "nameenddt", "nameendt"],
        "wanted": ["permno", "permco", "namedt", "nameenddt", "nameendt",
                   "siccd", "exchcd", "ncusip", "ticker", "shrcd", "hsiccd"],
    },
}

# The gate. A "historical" table whose history starts after the study does is
# the DEF-013 shape: right name, wrong table, and it looks fine.
#
# BUT THE FLOOR IS PER TARGET, and the reason is not a technicality. GICS did
# not exist before 1999 - S&P and MSCI launched it that year - so `co_hgic`
# starting 1999-06-30 is the classification's true birth, not a truncated
# extract. A single floor at STUDY_START would have refused the only dated GICS
# there is and exited non-zero, discarding real data on a rule written for a
# different failure. Where a floor is later than STUDY_START the COST is real
# and has to be carried into the study, not waved through: see
# `history_gap_years` in the sidecar and the note printed at the end.
MIN_HISTORY_START = int(config.STUDY_START[:4])
MIN_FIRMS = 10_000

# A classification layer that reaches a third of the study population is not a
# classification layer. Checked against universe.csv.gz after extraction.
MIN_UNIVERSE_COVERAGE = 0.50


def survey_one(db, target, spec):
    """Report every candidate for one target. Extracts nothing."""
    print(f"\n[{target}]")
    found = []
    for lib, table in spec["candidates"]:
        try:
            d = db.describe_table(library=lib, table=table)
        except Exception as exc:                               # noqa: BLE001
            print(f"    {lib}.{table:<14} not reachable ({type(exc).__name__})")
            continue
        cols = set(d["name"]) if hasattr(d, "columns") and "name" in d else set()
        dates = [c for c in spec["dates"] if c in cols]
        if not dates:
            # DO NOT conclude "not dated" here and move on. The first version
            # did exactly that, and on `co_industry` - 370,203 rows over ~30,000
            # firms, twelve rows each, which is not a header table - it printed
            # "it is not a dated table" and DISCARDED the column list that would
            # have said what the table is actually keyed on. A conclusion drawn
            # from looking for the wrong two names is DEF-013's shape aimed at
            # this script. See DEF-047.
            #
            # So: report the rows-per-key ratio, which is the evidence that the
            # table has history at all, and print every column that could
            # plausibly carry a date. The human decides; the script does not
            # get to close the question by not having asked it.
            key = spec["keys"][0]
            try:
                r = db.raw_sql(f"SELECT COUNT(*) AS n, COUNT(DISTINCT {key}) "
                               f"AS n_keys FROM {lib}.{table}").iloc[0]
                ratio = int(r["n"]) / max(int(r["n_keys"]), 1)
                shape = (f"{int(r['n']):,} rows over {int(r['n_keys']):,} "
                         f"{key}s = {ratio:.1f} rows each")
            except Exception:                                  # noqa: BLE001
                ratio, shape = None, "row count unavailable"
            datish = sorted(c for c in cols if any(
                t in c.lower() for t in ("date", "dt", "from", "thru", "year",
                                         "eff", "begin", "end", "start")))
            verdict = ("MORE THAN ONE ROW PER KEY, so it has history - it is "
                       "dated by something not in this spec"
                       if ratio and ratio > 1.5 else
                       "about one row per key, consistent with a header table")
            print(f"    {lib}.{table:<18} none of {spec['dates']} present.")
            print(f"        {shape} -> {verdict}")
            print(f"        date-like columns actually present: "
                  f"{datish or 'NONE'}")
            print(f"        all columns: {sorted(cols)}")
            continue
        key = spec["keys"][0]
        q = (f"SELECT COUNT(*) AS n, COUNT(DISTINCT {key}) AS n_keys, "
             f"MIN({dates[0]}) AS lo, MAX({dates[-1]}) AS hi "
             f"FROM {lib}.{table}")
        try:
            r = db.raw_sql(q).iloc[0]
        except Exception as exc:                               # noqa: BLE001
            print(f"    {lib}.{table:<14} describe ok, count failed: {exc}")
            continue
        lo, hi = str(r["lo"])[:10], str(r["hi"])[:10]
        missing = [c for c in spec["wanted"] if c not in cols]
        present = [c for c in spec["wanted"] if c in cols]
        print(f"    {lib}.{table:<14} {int(r['n']):>10,} rows  "
              f"{int(r['n_keys']):>8,} {key}s  {lo} to {hi}")
        # Say what IS there, not only what is not. DEF-047 fixed the negative
        # branch and left its mirror image: `co_industry` was reported as dated,
        # 372,777 rows, 1950 to 2026 - and the only clue that it carries neither
        # `sic` nor `naics` was an eleven-item "absent" list the reader had to
        # diff against the spec by eye. It is industry-specific FINANCIAL ITEMS,
        # not industry classification, and one printed line would have said so.
        print(f"        carries: {present}")
        if missing:
            print(f"        absent:  {missing}")
        payload = [c for c in present if c not in spec["keys"] + spec["dates"]]
        if not payload:
            print("        -> NO PAYLOAD COLUMN. This table is dated and does "
                  "not carry what this target is for.")
            continue

        # DATED TABLE, DENORMALISED COLUMN - the trap one level below DEF-047.
        # A fundamentals row may repeat the CURRENT `fic` on every historical
        # row, in which case the table has history and the column does not, and
        # extracting it would produce a point-in-time file that is not point in
        # time. Testable, and cheap: count keys whose value actually changes.
        varies = {}
        for c in payload:
            try:
                v = db.raw_sql(
                    f"SELECT COUNT(*) AS n_keys, "
                    f"SUM(CASE WHEN d > 1 THEN 1 ELSE 0 END) AS n_varying FROM "
                    f"(SELECT {key}, COUNT(DISTINCT {c}) AS d "
                    f" FROM {lib}.{table} WHERE {c} IS NOT NULL "
                    f" GROUP BY {key}) t").iloc[0]
                nk, nv = int(v["n_keys"] or 0), int(v["n_varying"] or 0)
                varies[c] = (nk, nv, nv / nk if nk else 0.0)
            except Exception as exc:                           # noqa: BLE001
                varies[c] = None
                print(f"        {c}: variation check failed ({type(exc).__name__})")
        for c, val in varies.items():
            if val is None:
                continue
            nk, nv, share = val
            flag = ("VARIES over time - genuinely point-in-time"
                    if share > 0.001 else
                    "CONSTANT per key - denormalised header data, NOT dated")
            print(f"        {c:<10} {nv:,} of {nk:,} {key}s change value "
                  f"({share:.1%})  <- {flag}")
        found.append({"library": lib, "table": table, "rows": int(r["n"]),
                      "keys": int(r["n_keys"]), "lo": lo, "hi": hi,
                      "dates": dates, "columns": present,
                      "varies": {c: v for c, v in varies.items() if v},
                      "constant": sorted(c for c, v in varies.items()
                                         if v and v[2] <= 0.001)})
    return found


def pick(found, target, spec):
    """Choose the candidate with the longest usable history, or refuse."""
    floor = spec.get("min_history", MIN_HISTORY_START)
    usable = []
    for f in found:
        try:
            start = int(str(f["lo"])[:4])
        except (TypeError, ValueError):
            continue
        if start > floor:
            print(f"    REFUSED {f['library']}.{f['table']}: history starts "
                  f"{f['lo']}, after the {floor} floor for this target. This "
                  f"is the DEF-013 shape - the right table name in a "
                  f"current-only library.")
            continue
        if f["keys"] < MIN_FIRMS:
            print(f"    REFUSED {f['library']}.{f['table']}: only "
                  f"{f['keys']:,} distinct keys, under the {MIN_FIRMS:,} floor")
            continue
        usable.append((start, f))
    if not usable:
        return None
    # Earliest history first, then WIDEST COVERAGE. `g_co_hgic` carries 64,036
    # gvkeys against `co_hgic`'s 32,012 for the same window, and this study is
    # global - ranking on row count alone would have been an accident that
    # happened to come out right.
    # A candidate whose payload columns NEVER change is dated in name only.
    # Extracting it produces a point-in-time file that is not point in time,
    # which is the one outcome worse than having no file - the study would
    # carry a look-ahead while believing it had removed one. DEF-051.
    alive = []
    for start, f in usable:
        payload = [c for c in f["columns"]
                   if c not in spec["keys"] + spec["dates"]]
        moving = [c for c in payload if c not in f.get("constant", [])]
        if payload and not moving:
            print(f"    REFUSED {f['library']}.{f['table']}: every payload "
                  f"column ({payload}) is constant per key - the TABLE is "
                  f"dated, the COLUMNS are back-filled header data")
            continue
        alive.append((start, f))
    usable = alive
    if not usable:
        return None

    usable.sort(key=lambda t: (t[0], -t[1]["keys"], -t[1]["rows"]))
    best = usable[0][1]
    gap = max(0, int(str(best["lo"])[:4]) - int(config.STUDY_START[:4]))
    best["history_gap_years"] = gap
    print(f"    -> using {best['library']}.{best['table']} "
          f"({best['lo']} to {best['hi']}, {best['keys']:,} keys)")
    if gap:
        print(f"       NOTE: {gap} years of the study window "
              f"({config.STUDY_START[:4]}-{int(str(best['lo'])[:4]) - 1}) have "
              f"no dated classification from this source. {spec.get('why_floor', '')}")
    return best


def pick_arms(found, target, spec):
    """Every usable table, one library each - for targets spanning universes.

    `comp.funda` and `comp_na_daily_all.funda` are the same table reached two
    ways and must be deduplicated. `comp.funda` and `comp.g_funda` are NOT: one
    is North America and the other is the rest of the world, and taking the
    "best" of them is how 68% of the universe disappeared without a message.
    """
    by_table, kept = {}, []
    for f in found:
        by_table.setdefault(f["table"], []).append(f)
    for table, cands in sorted(by_table.items()):
        one = pick(cands, target, spec)
        if one:
            kept.append(one)
    return kept


def coverage_report(results, fail):
    """Per TARGET, not aggregated. The aggregate is what hid DEF-053.

    The first version unioned gvkeys across every target before measuring and
    reported 90.6% while `history` - the only target that was broken - covered
    40.9%. `gics` carries ~90,000 gvkeys and dragged the total over the floor.
    A gate computed on the union cannot see a per-component failure, which is
    exactly DEF-025's lesson about median statistics, arriving for the third
    time in this project and this time in a gate I wrote to catch a coverage
    failure.
    """
    import pandas as pd
    up = os.path.join(RAW, "universe.csv.gz")
    if not os.path.exists(up):
        print("    universe.csv.gz not present, cannot check coverage")
        return
    uni = pd.read_csv(up, dtype=str, low_memory=False, usecols=["gvkey", "tpci"])
    pop = set(uni[uni["tpci"].astype(str) == "0"]["gvkey"].astype(str))
    if not pop:
        return
    print(f"    study universe: {len(pop):,} common-equity firms")
    for target, df in sorted(results.items()):
        if df is None or "gvkey" not in df.columns:
            print(f"    {target:<12} keyed on permno, not gvkey - "
                  f"coverage measured after the CCM link, not here")
            continue
        got = set(df["gvkey"].astype(str))
        share = len(pop & got) / len(pop)
        mark = "ok " if share >= MIN_UNIVERSE_COVERAGE else "LOW"
        print(f"    {target:<12} {len(pop & got):>7,} firms  {share:>6.1%}  "
              f"{mark}")
        if share < MIN_UNIVERSE_COVERAGE:
            fail(f"target `{target}` reaches only {share:.1%} of the "
                 f"{len(pop):,}-firm study universe, below the "
                 f"{MIN_UNIVERSE_COVERAGE:.0%} floor. Check whether one arm "
                 f"returned nothing - see DEF-053.")


def build_filter(db, lib, table, wanted, fail):
    """Ask the arm which of the acceptable values it has, and build a WHERE.

    A filter is only a filter if it removes SOME rows and keeps SOME rows.
    Copying North America's format codes onto Compustat Global removed all of
    them - 1,090,193 rows to zero, silently. See DEF-053.
    """
    if not wanted:
        return None
    clauses = []
    for col, allowed in wanted.items():
        try:
            have = {str(v) for v in
                    db.raw_sql(f"SELECT DISTINCT {col} FROM {lib}.{table}")[col]
                    if v is not None}
        except Exception as exc:                               # noqa: BLE001
            # A FILTER COLUMN THAT CANNOT BE READ IS NOT A FILTER COLUMN THAT
            # IS NOT NEEDED. This printed and `continue`d, so the clause was
            # dropped from the WHERE, `problems` stayed empty and the run
            # exited 0 with a DIFFERENT query from the one it was asked for -
            # the empty-intersection case one branch below `fail()`s for
            # exactly this reason. The consequence is in this module's own
            # comment: dropping `consol = 'C'` gives "two to three duplicate
            # rows per firm-year, silently, and every downstream count would
            # have been inflated by a factor nobody chose". Refused, like the
            # other way of not knowing. REV-012.
            fail(f"{lib}.{table}: filter column `{col}` could not be read "
                 f"({type(exc).__name__}: {exc}). Dropping it would run a "
                 f"different query from the one this arm needs - see DEF-050 "
                 f"and DEF-053 - so the arm is refused instead.")
            return "<<IMPOSSIBLE>>"
        keep = sorted(have & set(allowed))
        if not keep:
            fail(f"{lib}.{table}: filter column `{col}` contains "
                 f"{sorted(have)[:8]} and none of the acceptable values "
                 f"{allowed}. A filter that matches nothing is not a filter - "
                 f"it is the wrong convention for this arm. See DEF-053.")
            return "<<IMPOSSIBLE>>"
        if have - set(keep):
            vals = ", ".join(f"'{v}'" for v in keep)
            clauses.append(f"{col} IN ({vals})" if len(keep) > 1
                           else f"{col} = '{keep[0]}'")
            print(f"        {col}: keeping {keep} of {sorted(have)}")
        else:
            print(f"        {col}: only {keep} present, no filter needed")
    return " AND ".join(clauses) if clauses else None


def extract(db, target, spec, chosen, fail, force=False):
    """Extract every chosen arm and write ONE file, tagged by source."""
    import pandas as pd
    frames = []
    ran = []
    for c in chosen:
        cols = ", ".join(c["columns"])
        where = spec.get("where")
        if spec.get("dedupe_filter"):
            where = build_filter(db, c["library"], c["table"],
                                 spec["dedupe_filter"], fail)
            if where == "<<IMPOSSIBLE>>":
                continue
        q = f"SELECT {cols} FROM {c['library']}.{c['table']}"
        if where:
            q += f" WHERE {where}"
        print(f"    extracting: {q}")
        df = db.raw_sql(q)
        # An arm that returns nothing is a failure, not an empty contribution.
        if len(df) == 0:
            fail(f"{c['library']}.{c['table']} returned 0 rows. The table has "
                 f"{c['rows']:,}, so the filter or the column list does not "
                 f"apply to this arm. Refusing to treat an empty arm as an "
                 f"arm. See DEF-053.")
            continue
        # Which arm a row came from is part of its provenance, and without it a
        # later reader cannot tell a global firm from a North American one, nor
        # reproduce the union.
        df["_source"] = f"{c['library']}.{c['table']}"
        print(f"      {len(df):,} rows")
        frames.append(df)
        # WHAT ACTUALLY RAN, RECORDED PER ARM. The sidecar used to be built
        # from `chosen` - the arms this function INTENDED to read - and from
        # whatever `where` the last loop iteration happened to leave in scope.
        # Three consequences, all of them the record disagreeing with the run:
        # an arm skipped above (impossible filter, or zero rows) still appeared
        # in `source` and `url`; `where` was the LAST arm's predicate, and
        # DEF-053's whole point is that the two arms need DIFFERENT ones, so a
        # reader replaying the recorded predicate against the other arm gets
        # zero rows; and on the impossible-filter branch the internal sentinel
        # `<<IMPOSSIBLE>>` was written into the record as if it were SQL.
        # `main()` writes the manifest before it inspects `problems`, so the
        # false row was published even on the run that exits 1. DEF-093.
        ran.append({"table": f"{c['library']}.{c['table']}",
                    "where": where, "query": q, "rows": int(len(df))})

    frames = [f for f in frames if len(f)]
    if not frames:
        fail(f"{target}: every arm produced nothing")
        return None
    conflicts = 0
    df = pd.concat(frames, ignore_index=True, sort=False) if len(frames) > 1 \
        else frames[0]
    if len(frames) > 1:
        keys = spec["keys"] + [d for d in spec["dates"] if d in df.columns]
        before = len(df)
        payload = [c for c in df.columns
                   if c not in keys + ["_source"]]
        # Do the arms AGREE where they overlap? Dropping a duplicate keeps one
        # arm's answer and discards the other's, and if they disagree that is a
        # silent choice about which vendor arm to believe. Counting it costs one
        # groupby and turns a hidden preference into a reported number.
        dup = df[df.duplicated(subset=keys, keep=False)]
        conflicts = 0
        if len(dup) and payload:
            g = dup.groupby(keys)[payload].nunique()
            conflicts = int((g > 1).any(axis=1).sum())
        # KEEP THE LOSER. Dropping the second arm's row makes the choice of
        # vendor file invisible, and the choice was being made by list order:
        # `comp.funda` comes before `comp.g_funda` alphabetically and therefore
        # won 2,371 disagreements nobody had looked at. The disagreement rate
        # between two vendor files describing the same firm-year is not noise
        # to be resolved away - it is a measurement of how much the industry
        # code depends on which file you read, which is the one sensitivity
        # this repository has never been able to compute. See DEF-066.
        first = df.drop_duplicates(subset=keys, keep="first")
        if payload:
            last = df.drop_duplicates(subset=keys, keep="last")
            alt = last[keys + payload + ["_source"]].rename(
                columns={c: f"{c}_alt" for c in payload + ["_source"]})
            first = first.merge(alt, on=keys, how="left")
            same = first["_source"] == first["_source_alt"]
            for c in payload + ["_source"]:
                # blank where there was no second arm, and where the two agree
                agree = same | (first[c].astype(str)
                                == first[f"{c}_alt"].astype(str))
                first.loc[agree, f"{c}_alt"] = None
        df = first
        if before != len(df):
            print(f"      arms overlap: {before - len(df):,} duplicate "
                  f"{'+'.join(keys)} rows folded, first arm primary")
            print(f"      of the overlapping keys, {conflicts:,} disagree on "
                  f"{payload} between arms"
                  + ("" if conflicts else " - the arms are consistent"))
            if conflicts:
                print(f"      the losing arm's values are kept in "
                      f"{[c + '_alt' for c in payload]} - DEF-066")

    os.makedirs(RAW, exist_ok=True)
    out = os.path.join(RAW, spec["file"])
    # THE IMMUTABILITY RULE REACHES ALL FIVE WRDS EXTRACTS, not two of them.
    # REV-012 put `refuse_overwrite` into `fetch_segments.py` and
    # `fetch_universe.py` and wrote a docstring calling those "the two
    # remaining WRDS extracts" - `data/raw/wrds/` holds five, and the other
    # three are written HERE, with no force flag and no hash check, and
    # `write_manifest("wrds")` then rewrites their rows in the same breath.
    # One of them is `pit_crsp_names.csv.gz`, which `run_crsp` reads for the
    # share-code filter, so a silent replacement changes the US arm of the
    # return panel with nothing recording it. A guard wired into all but one
    # of the sites it names is this round's own recurring shape. REV-012.
    dl.refuse_overwrite(out, force)
    df.to_csv(out, index=False, compression="gzip")
    contributed = {r["table"] for r in ran}
    dl.write_wrds_sidecar(
        out, "+".join(r["table"] for r in ran),
        rows=len(df), columns=list(df.columns),
        query=" ;; ".join(f"{r['table']}: {r['query']}" for r in ran),
        extra={"target": target,
               "arms_that_contributed": ran,
               "arms_considered": [c["library"] + "." + c["table"]
                                   for c in chosen],
               "arms": [{"table": f"{c['library']}.{c['table']}",
                         "contributed": f"{c['library']}.{c['table']}" in contributed,
                         "history_from": c["lo"], "history_to": c["hi"],
                         "distinct_keys": c["keys"],
                         "history_gap_years": c.get("history_gap_years", 0),
                         "column_variation": {
                             k: {"keys": v[0], "keys_changing": v[1],
                                 "share_changing": round(v[2], 4)}
                             for k, v in (c.get("varies") or {}).items()},
                         "constant_columns": c.get("constant", [])}
                        for c in chosen],
               "arm_conflicts": conflicts if len(chosen) > 1 else 0})
    print(f"    wrote {os.path.relpath(out, config.HERE)}  ({len(df):,} rows)")
    return df


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--survey", action="store_true",
                    help="report every candidate and extract nothing. Run this "
                         "first - see DEF-013.")
    ap.add_argument("--target", choices=sorted(TARGETS), action="append",
                    help="limit to one target; repeatable")
    ap.add_argument("--user")
    ap.add_argument("--force", action="store_true",
                    help="replace an extract that is already filed. Without "
                         "this the script refuses, because the recorded hash "
                         "is the only record of what was there.")
    args = ap.parse_args()

    user = (args.user or os.environ.get("WRDS_USER", "").strip()
            or _user_file() or "")
    if not user:
        sys.exit("no WRDS username: pass --user, set $WRDS_USER, or create "
                 "wrds_user.txt (git-ignored)")

    # Stamp the output with the code that produced it. This module is being
    # iterated between human-run WRDS sessions, and a run whose output predates
    # a fix is indistinguishable from a fix that did not work - which cost one
    # full re-run and a wrong diagnosis. The short hash matches the one in
    # results/manifest_scripts.csv, so any pasted transcript can be tied to a
    # commit without asking when it was run.
    import hashlib
    _self = hashlib.sha256(
        open(os.path.abspath(__file__), "rb").read()).hexdigest()[:12]
    print(f"{os.path.basename(__file__)}  sha256:{_self}")
    print(f"connecting to WRDS as {user} ...")
    db = dl.wrds_module().Connection(wrds_username=user)

    # `industry_items` is surveyed on request only. It is kept in TARGETS as
    # the record that `co_industry` was checked and carries no classification
    # codes (DEF-049), but running it by default means every survey prints two
    # refusals that are expected and settled - noise that trains a reader to
    # skim the survey output, which is the one thing they must not do.
    targets = args.target or [t for t in sorted(TARGETS) if t != "industry_items"]
    results, refused, problems = {}, [], []
    try:
        for t in targets:
            spec = TARGETS[t]
            found = survey_one(db, t, spec)
            if args.survey:
                continue
            if spec.get("union_arms"):
                chosen = pick_arms(found, t, spec)
            else:
                one = pick(found, t, spec)
                chosen = [one] if one else []
            if not chosen:
                refused.append(t)
                print(f"    NOTHING USABLE for {t}")
                continue
            got = extract(db, t, spec, chosen, problems.append, args.force)
            if got is None:
                refused.append(t)
            else:
                results[t] = got
    finally:
        db.close()

    if args.survey:
        print("\nsurvey only - nothing extracted. Re-run without --survey once "
              "the table you want is the one above.")
        return

    if results:
        print("\nCOVERAGE")
        coverage_report(results, problems.append)

    print("\nVERDICT")
    for t in targets:
        print(f"  {t:<12}{'extracted' if t in results else 'NOT AVAILABLE'}")
    for pr in problems:
        print(f"\nFAIL: {pr}")
    if problems:
        # THE MANIFEST IS PUBLISHED LAST, AND ONLY ON A RUN THAT SUCCEEDED.
        # It used to be written before `problems` was inspected, so a run that
        # lost one arm - an impossible filter, a zero-row table, an unreadable
        # filter column - filed, sidecarred and MANIFESTED a partial extract
        # and then exited 1. The exit code said so; `manifest_raw_wrds.csv`,
        # which is what a reader of this repository checks, said the extract
        # was complete. DEF-093 fixed what the sidecar CONTAINS and left the
        # ordering, and its own comment says so forty lines up. The files and
        # their sidecars stay on disk - they are evidence - so check [3]
        # reports raw files with no manifest row, which is the true state of a
        # failed extract. REV-012.
        print("\nmanifest_raw_wrds.csv was NOT written: this run did not "
              "complete, and a manifest is the record of one that did. Fix "
              "the failures above and re-run. Anything this run DID file is "
              "protected by the immutability rule, so a re-run refuses it "
              "rather than re-pulling it: pass --force for the targets you "
              "want replaced.")
        sys.exit(1)

    dl.write_manifest("wrds")
    if refused:
        # Loud, and non-zero. The point-in-time claim in PROPOSAL.md rests on
        # this data; discovering three phases later that it never arrived is
        # how DEF-013 happened.
        sys.exit(
            f"\nFAIL: no usable dated table for {refused}. The firm side of "
            f"this study CANNOT be point-in-time without it, house rule 2's "
            f"leakage test cannot detect the resulting look-ahead, and the "
            f"README's disclosure stands as permanent rather than provisional. "
            f"Re-run with --survey and read what is actually there.")
    print("\nNext:  python src/linkage/build_pit_panel.py")


def _user_file():
    p = os.path.join(config.HERE, "wrds_user.txt")
    if os.path.exists(p):
        return open(p, encoding="utf-8").read().strip()
    return None


if __name__ == "__main__":
    main()
