"""Randomised fixtures for the deferred CRSP flush, with its rule as invariants.

REV-011 justified a change with "a 500-case fuzz over CCM-realistic link
successions produced ZERO duplicate aborts" and "232 gvkey-months the gated
build drops". Neither number is re-derivable from this repository, which is
exactly what DEF-088 through DEF-094 are about - a coverage claim that was run
once and reported. REV-012's own audit then found a defect in that flush that
every fixture in `tests/test_icio_structure.py` was blind to by construction,
because all of them set `linkenddt` equal to `nameenddt`. This file is the
measurement, committed, seeded and re-runnable.

    python tests/fuzz_crsp_flush.py
    python tests/fuzz_crsp_flush.py --cases 2000 --seed 7

WHAT IT ASSERTS, per case, against `run_crsp` end to end:

  1. ONE ROW PER GVKEY-MONTH. The duplicate guard `sys.exit`s the build, so a
     violation is fatal rather than merely wrong. This is REV-010's abort.
  2. THE DOCUMENTED WINNER. A strict day-test match beats every deferred row;
     among deferred rows a delisting beats a bare close, then the later END OF
     COVERAGE - the earlier of the link and share-code intervals, which is the
     defect REV-012 fixed - then the lower permno. Recomputed here from the
     fixture, independently of the module.
  3. EVERY DEFERRED ROW IS ACCOUNTED FOR. recovered + superseded + outranked
     + ambiguous equals the number of rows the fallback resolved. A row that
     is dropped and not counted is the class this whole arm keeps producing.
  4. THE SCREEN COUNTERS COUNT WRITTEN ROWS. `stale` must equal the number of
     rows in the OUTPUT that carry it, not the number the loop built.
  5. ORDER INDEPENDENCE. The same fixture with `crsp.csv.gz`, `ccm_link.csv.gz`
     and `pit_crsp_names.csv.gz` shuffled produces identical rows and counters.

It is not a substitute for the named tests in `tests/test_icio_structure.py`:
a fuzz finds the case nobody thought of, a named test says what the rule is.
"""

from __future__ import annotations

import argparse
import os
import random
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from test_icio_structure import _crsp_fixture, _run_crsp   # noqa: E402

DAY = "2010-03-31"
MONTH = "2010-03"
OPEN_END = "9999-12-31"          # what load_intervals writes for an empty date


def _case(rng, n):
    """One gvkey, `n` permnos, each with a link and a share-code interval."""
    permnos = [f"1000{i}" for i in range(1, n + 1)]
    links, names, msf, dels, truth = [], [], [], [], {}
    strict_used = False
    for i, p in enumerate(permnos):
        # At most ONE permno may match strictly: two would write two rows for
        # one gvkey-month, which is the duplicate abort, not an ordering.
        strict = (not strict_used) and rng.random() < 0.35
        if strict:
            strict_used = True
            link_end = name_end = ""            # open link, open share code
        else:
            # One or both intervals close inside the month. At least one must,
            # or the row is not deferred at all.
            # A SMALL SET OF CLOSE DATES, DELIBERATELY. Drawn uniformly over
            # the month, two permnos essentially never tie, and the branch
            # that reports a genuine ambiguity - the one REV-011 made
            # unreachable and REV-012 fixed - is then never exercised. Four
            # candidate days make ties common.
            which = rng.choice(("link", "name", "both"))
            day = rng.choice((5, 12, 19, 26))
            mid = f"2010-03-{day:02d}"
            other = rng.choice(["", f"2010-03-{rng.choice((5, 12, 19, 26)):02d}"])
            link_end = mid if which in ("link", "both") else other
            name_end = mid if which in ("name", "both") else other
            if link_end > DAY or link_end == "":
                if name_end == "" or name_end > DAY:
                    link_end = mid              # force at least one close
        delist = rng.random() < 0.4
        if delist:
            # A delisting RECORD with no return: it sets `delisting_here`,
            # which is the ordering criterion under test, and leaves the
            # month's return alone so each permno stays identifiable by it.
            dels.append({"permno": p, "dlstdt": f"2010-03-{rng.randint(2, 28):02d}",
                         "dlstcd": "100", "dlret": ""})
        ret = f"{(i + 1) * 0.011:.6f}"
        stale = rng.random() < 0.3
        msf.append({"permno": p, "date": DAY, "ret": ret,
                    "retx": "0" if stale else ret, "prc": "10",
                    "shrout": "100"})
        links.append({"lpermno": p, "gvkey": "001234", "linkdt": "2000-01-01",
                      "linkenddt": link_end, "linktype": "LU", "linkprim": "P"})
        names.append({"permno": p, "namedt": "2000-01-01",
                      "nameenddt": name_end, "shrcd": "11"})
        le = link_end or OPEN_END
        ne = name_end or OPEN_END
        truth[p] = {"ret": ret, "stale": stale, "delist": delist,
                    "strict": le >= DAY and ne >= DAY,
                    "close": min(le, ne)}
    return permnos, links, names, msf, dels, truth


def _expected(truth):
    """The winner, from the rule as this repository documents it."""
    strict = [p for p, t in truth.items() if t["strict"]]
    if strict:
        return strict[0], "strict"
    order = sorted(truth, key=lambda p: (not truth[p]["delist"],
                                         tuple(-ord(c) for c in truth[p]["close"]),
                                         p))
    return order[0], "deferred"


def _shuffled(rng, rows):
    out = list(rows)
    rng.shuffle(out)
    return out


def run(cases, seed, verbose=False):
    rng = random.Random(seed)
    # A REAL TEMP DIRECTORY, NOT `data/`. The named suite writes a handful of
    # fixtures under `data/derived/cache/_test` and leaves them; a thousand
    # trees there is 30 MB of small files on what is, on the machine this
    # repository lives on, a OneDrive mount - which took this from two seconds
    # to over a minute and could not delete what it wrote, because that mount
    # refuses `unlink` in some sessions and `shutil.rmtree(..., ignore_errors)`
    # says nothing when it fails. A harness measured only where it was written
    # is the defect this file exists to stop. REV-012.
    base = tempfile.mkdtemp(prefix="fuzz-crsp-flush-")
    bad = []
    tally = {"strict": 0, "deferred": 0, "ambiguous": 0, "outranked": 0}
    for c in range(cases):
        n = rng.randint(2, 4)
        permnos, links, names, msf, dels, truth = _case(rng, n)
        name = f"fuzz_{seed}_{c}"
        rd, raw = _crsp_fixture(name, links, names, msf, dels, base)
        rows, stats = _run_crsp(rd, raw)

        want, how = _expected(truth)
        tally[how] += 1
        tally["ambiguous"] += stats["crsp_deferred_month_ambiguous"]
        tally["outranked"] += stats["crsp_deferred_month_outranked"]

        def note(msg):
            bad.append(f"case {c} ({n} permnos): {msg}\n"
                       f"    truth={truth}\n    stats={dict(stats)}\n"
                       f"    rows={[(r['month'], r['ret_usd']) for r in rows]}")

        # 1
        keys = [(r["gvkey"], r["month"]) for r in rows]
        if keys != [("001234", MONTH)]:
            note(f"expected exactly one gvkey-month, got {keys}")
            continue
        # 2
        got = rows[0]["ret_usd"]
        if abs(float(got) - float(truth[want]["ret"])) > 1e-12:
            note(f"expected permno {want} ({how}) to own the month, "
                 f"ret {truth[want]['ret']}, got {got}")
        # 3 - PER COUNTER, NOT AS A SUM. A total that balances cannot tell
        # `superseded` from `ambiguous`, and filing a two-permno collision
        # under `superseded` is precisely the REV-011 defect: the sum was
        # right the whole time it was wrong.
        deferred = [p for p, t in truth.items() if not t["strict"]]
        if how == "strict":
            want_counts = {"crsp_delist_month_recovered": 0,
                           "crsp_delist_month_superseded": len(deferred),
                           "crsp_deferred_month_outranked": 0,
                           "crsp_deferred_month_ambiguous": 0}
        else:
            std = (truth[want]["delist"], truth[want]["close"])
            tie = sum(1 for p in deferred if p != want
                      and (truth[p]["delist"], truth[p]["close"]) == std)
            want_counts = {"crsp_delist_month_recovered": 1,
                           "crsp_delist_month_superseded": 0,
                           "crsp_deferred_month_outranked":
                               len(deferred) - 1 - tie,
                           "crsp_deferred_month_ambiguous": tie}
        for k, v in want_counts.items():
            if stats[k] != v:
                note(f"{k} is {stats[k]}, expected {v} "
                     f"({len(deferred)} deferred, winner {want} by {how})")
        # 4
        written_stale = sum(1 for r in rows if "stale" in r["flags"].split("|"))
        if stats["stale"] != written_stale:
            note(f"stale counter {stats['stale']} against {written_stale} "
                 f"stale row(s) in the output")
        # 5
        rd2, raw2 = _crsp_fixture(name + "_shuf", _shuffled(rng, links),
                                  _shuffled(rng, names), _shuffled(rng, msf),
                                  _shuffled(rng, dels), base)
        rows2, stats2 = _run_crsp(rd2, raw2)
        if rows2 != rows or dict(stats2) != dict(stats):
            note("shuffling the input files changed the output")
        if verbose and not bad:
            print(f"  case {c:4d}  {n} permnos  {how:<9} winner {want}")
        # SWEPT UP. Five hundred cases leave a thousand fixture trees under
        # `data/derived/cache/_test`, ~30 MB, in a directory that is on a
        # OneDrive mount on the machine this actually runs on. The named suite
        # writes a fixed handful and can leave them; a fuzz cannot.
        for r in (raw, raw2):
            shutil.rmtree(os.path.dirname(r), ignore_errors=True)

    shutil.rmtree(base, ignore_errors=True)
    print(f"\nfuzz_crsp_flush: {cases} case(s), seed {seed}")
    print(f"  {tally['strict']} with a strict day-test match, "
          f"{tally['deferred']} decided by the flush")
    print(f"  {tally['outranked']} row(s) outranked, "
          f"{tally['ambiguous']} genuine tie(s) reported")
    if bad:
        print(f"\n{len(bad)} FAILURE(S):")
        for b in bad[:10]:
            print("  " + b)
        return 1
    print("  all invariants hold")
    return 0


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--cases", type=int, default=500)
    ap.add_argument("--seed", type=int, default=20261012)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    sys.exit(run(args.cases, args.seed, args.verbose))


if __name__ == "__main__":
    main()
