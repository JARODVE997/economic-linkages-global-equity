"""Measure whether a control is load-bearing, by deleting it.

Two claims in this repository are measurements rather than assertions, and
both were reported before this file existed - which made them unverifiable
from the repository, and a coverage claim that cannot be re-run is the exact
thing DEF-088 through DEF-094 are about. This is the harness. REV-011.

    python tests/mutation_sweep.py --target tests
    python tests/mutation_sweep.py --target gate
    python tests/mutation_sweep.py --target tests --limit 8

`--target tests` exits non-zero if any mutation survives; `--target gate`
always exits 0, because a deletable rule is a measurement and seven of the
eight are unreachable by construction. Both print their list either way.

`--target tests` applies one semantic mutation at a time to the modules
`tests/test_icio_structure.py` imports and reports how many the suite fails to
notice. `--target gate` deletes one `fail()` site at a time from
`src/check_repo.py` and reports how many `--self-test` fails to notice. Both
are slow on purpose: each mutation is a full run of the thing under test, in a
throwaway copy of the tree, and nothing is written back.

WHAT THIS IS NOT. It is not a coverage tool and it does not enumerate every
possible mutation - the list below is hand-written, one entry per element a
reader of the module would call load-bearing, which is a judgement. A survivor
is evidence; a caught mutation is weaker evidence, because a test can catch a
mutation for the wrong reason. Read the numbers as a floor on what is untested.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize


def _offset(src, rowcol):
    """(line, col) from `tokenize` to a character offset in `src`."""
    row, col = rowcol
    acc = 0
    for i, ln in enumerate(src.splitlines(True), start=1):
        if i == row:
            return acc + col
        acc += len(ln)
    raise ValueError(rowcol)


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# (path, original, replacement, what it breaks)
MUTATIONS = [
    ("src/linkage/build_return_panel.py", '"w": (prev or {}).get("mcap"),',
     '"w": mcap,', "the portfolio weight becomes the cap AFTER the return"),
    ("src/linkage/build_return_panel.py", "m = _match_month(link, p, day)",
     "m = _match(link, p, day)", "the delisting month is dropped again"),
    ("src/linkage/build_return_panel.py",
     "scm = _match_month(names, p, day)", "scm = _match(names, p, day)",
     "same, via the share-code interval"),
    # REV-012 BEGINS HERE and runs to the `cost_model` entry below - 25 of
    # the 39, in four groups plus one: eight in the deferred flush (this
    # block), seven on the guard CALL SITES, two from the section-13 code
    # audit, seven in the last group headed below, and the `cost_model`
    # size-rank cut that belongs to none of them.
    #
    # THIS COMMENT HAS NOW MISCOUNTED ITS OWN ENTRIES FOUR TIMES: "the next
    # nine entries" over eight, "the entries AFTER this block predate
    # REV-011" over fifteen that do not, "three groups" covering 22 of 23,
    # and "23 of the 37" after two more were added in the same round. Every
    # one was correct when written and none survived the next edit to the
    # list it describes. A comment that enumerates a list it sits inside is
    # a hand-maintained count, and this file's own subject is that
    # hand-maintained counts drift - so the honest version of this comment
    # is the one that says how to recompute it: group boundaries are the
    # `#` lines, and `python -c` over MUTATIONS gives the totals. REV-012. REV-011 shipped this file with 14
    # entries, every one of them older than itself - the harness built to stop
    # a round going out unmeasured did not measure the round that built it -
    # and those 14 are the three above this comment and the eleven below the
    # `cost_model` line. Each entry between here and there was written by an
    # audit, survived the suite when it was written, and is caught by a test
    # added beside it.
    #
    # The first version of this comment said "the next nine entries, and only
    # those" over eight, and "the entries AFTER this block predate REV-011"
    # over fifteen that do not. A comment about which entries are new, wrong
    # about which entries are new, in the file about measuring what is new.
    # REV-012.
    ("src/linkage/build_return_panel.py",
     "                m = _match_month(link, p, day)",
     "                m = _match_month(link, p, day) if delisting_here "
     "else None",
     "the month-overlap fallback is gated on a delisting record again "
     "(REV-010)"),
    ("src/linkage/build_return_panel.py",
     "deferred.sort(key=lambda t: (t[1], t[0], not t[4], _desc(t[5]), t[2]))",
     "deferred.sort(key=lambda t: (t[1], t[0], not t[4], t[2]))",
     "the deferred flush decides by permno NUMBER, not by which link closed "
     "last (REV-011)"),
    ("src/linkage/build_return_panel.py",
     "deferred.sort(key=lambda t: (t[1], t[0], not t[4], _desc(t[5]), t[2]))",
     "deferred.sort(key=lambda t: (t[1], t[0], _desc(t[5]), t[2]))",
     "a bare link close outranks the delisting row it should lose to"),
    ("src/linkage/build_return_panel.py",
     "    return tuple(-ord(c) for c in s)", "    return s",
     "the close-date tie-break runs backwards, earliest first"),
    ("src/linkage/build_return_panel.py",
     "        prev = seen_deferred.get((gvk, mth_s))",
     "        strict_claimed.add((gvk, mth_s))\n"
     "        prev = seen_deferred.get((gvk, mth_s))",
     "the ambiguity branch is unreachable again and a two-permno collision is "
     "filed as `superseded` (REV-011)"),
    ("src/linkage/build_return_panel.py",
     "            stats[SCREEN_COUNTER[fl]] -= 1", "            pass",
     "a deferred row that is dropped leaves its screen tallies behind"),
    ("src/linkage/build_return_panel.py",
     '    if verbose:\n        if stats.get("crsp_deferred_month_ambiguous"):',
     '    if False:\n        if stats.get("crsp_deferred_month_ambiguous"):',
     "the delisting counters reach the JSON and never the run log"),
    ("src/linkage/build_return_panel.py",
     "                row_close = min(row_close, name_close)",
     "                pass",
     "a row deferred by its SHARE CODE is ranked by a link that never closed"),
    # THE CALL SITES, not only the helpers. An audit deleted all five of
    # REV-012's new guard calls at once and the suite stayed at 112/112,
    # because every test written for them tested the FUNCTION. These mutate
    # the wiring. REV-012.
    ("src/fetch/fetch_segments.py", "dl.refuse_overwrite(out, args.force)",
     "pass",
     "the segment extract is overwritten with the guard still in the file"),
    ("src/fetch/fetch_universe.py", "dl.refuse_overwrite(out, args.force)",
     "pass",
     "the universe extract is overwritten with the guard still in the file"),
    ("src/fetch/fetch_pit_classification.py",
     "dl.refuse_overwrite(out, force)", "pass",
     "the three pit extracts are overwritten, one of which run_crsp reads"),
    ("src/fetch/fetch_returns.py", "\n    _refuse_empty(df, out, q)\n",
     "\n    pass\n",
     "a zero-row whole-table extract is filed after all"),
    ("src/segments/validate_cell_map.py",
     'll.refuse_partial(seg, "cell_map_validation.json")', "pass",
     "the first module to read a partial segment extract publishes from it"),
    ("src/segments/build_exhibit.py",
     'll.refuse_partial(df, "exhibit_segment_geography.html/.json")', "pass",
     "a partial extract regenerates the committed exhibit"),
    ("src/study/build_network_signal.py",
     "net = [q for q in _icio_inputs(args.edition, loaded_years)",
     "net = [q for q in []",
     "the signal panel declares no ICIO input at all"),
    # REV-012 section 13: the code-and-drivers audit. TWO of that section's
    # repairs are mutated here - the two that add a refusal a test can
    # drive without a panel. The others change behaviour that this suite
    # cannot reach without the 79 MB panel or a WRDS session (the
    # skipped-month unwind, the net-return t, the dual-channel coverage
    # grid, the two --all-years guards) and are unmutated, which is stated
    # rather than left to be counted. `config.write_json` has neither a
    # mutation nor a test and is the largest of those gaps. REV-012.
    ("src/linkage/build_edges.py",
     "ap = argparse.ArgumentParser(allow_abbrev=False)",
     "ap = argparse.ArgumentParser()",
     "`--year` can match `--years` by prefix again, in the one module that "
     "declares both"),
    ("src/study/break_test.py", "    if args.block <= 1:",
     "    if False:",
     "a mean block of one - an i.i.d. bootstrap - runs silently and writes "
     "a null the module's own docstring calls wrong"),
    # The last group of seven: four in the acquisition layer, testable at all
    # only since REV-012 made its modules importable without a WRDS
    # subscription; one in `label_landscape.py`'s read-time coverage gate; and
    # two in `check_repo.py`'s decode, which is section 5's work rather than
    # the acquisition layer's. The heading read "The acquisition layer" flat
    # and covered all seven, which is the block-comment-wrong-about-its-own-
    # entries defect this file has now produced twice. REV-012.
    ("src/fetch/download.py", "    return bool(total) or bool(strong)",
     "    return True",
     "a download with no length and no structural check is filed anyway"),
    ("src/fetch/download.py",
     "    if force or not os.path.exists(path):\n        return",
     "    if True:\n        return",
     "a filed extract is replaced with no trace and no --force"),
    ("src/fetch/fetch_returns.py", "    if len(df):\n        return",
     "    if True:\n        return",
     "a zero-row year is filed, hashed and skipped forever after"),
    ("src/fetch/fetch_pit_classification.py",
     "                 f\"and DEF-053 - so the arm is refused instead.\")\n"
     "            return \"<<IMPOSSIBLE>>\"",
     "                 f\"and DEF-053 - so the arm is refused instead.\")\n"
     "            continue",
     "an unreadable filter column is dropped and the arm runs anyway"),
    ("src/segments/label_landscape.py",
     "    if n_firms < SEGMENT_MIN_FIRMS:", "    if False:",
     "a partial segment extract regenerates the committed label landscape"),
    ("src/check_repo.py", "            cand = raw.decode(enc, errors=\"replace\")",
     "            cand = raw[:4096].decode(enc, errors=\"replace\")",
     "a UTF-16 credential behind a 4 KiB NUL run goes unseen again"),
    ("src/check_repo.py", "            return raw.decode(enc, errors=\"replace\")",
     "            return raw.decode(enc)",
     "a BOM plus one bad byte hides a file from every content rule"),
    ("src/study/cost_model.py",
     "order = sorted(universe, key=lambda c: (capv.get(c, -1.0), c))",
     "order = sorted(universe, key=lambda c: (capv.get(c, 1e18), c))",
     "a cell with no measurable size ranks as the LARGEST cell there is"),
    ("src/linkage/build_return_panel.py",
     "big = (v > EXTREME) or (v < -ADJ_ARTEFACT_DOWN)", "big = (v > EXTREME)",
     "the adjustment-factor screen goes one-sided again"),
    ("src/linkage/build_return_panel.py", "emitted_months.add((p, day[:7]))",
     "pass", "the delisting orphan counter loses its evidence"),
    ("src/study/build_network_signal.py",
     "up = np.nan_to_num(Zf / safe[None, :])",
     "up = np.nan_to_num(Zf / safe[:, None])",
     "the upstream matrix is normalised on the wrong axis"),
    ("src/study/build_network_signal.py",
     "dn = np.nan_to_num(Zf / safe[:, None]).T",
     "dn = np.nan_to_num(Zf / safe[:, None])",
     "the downstream matrix loses its transpose"),
    ("src/study/build_network_signal.py", "np.fill_diagonal(Zf, 0.0)", "pass",
     "a cell becomes its own linkage partner"),
    # RE-ANCHORED IN REV-013. The fixed-effect demeaning moved into `_demean`
    # when the two-way specification was added, and this mutation's anchor
    # stopped matching: the sweep reported "38 of 39 caught, 1 NOT MEASURED"
    # rather than quietly summarising 38 of 38, which is the behaviour that
    # makes a drifting list visible instead of self-shrinking.
    ("src/study/estimate_l1_given_l0.py", "X[ii] -= X[ii].mean(axis=0)",
     "pass", "the fixed effect stops demeaning the regressors"),
    ("src/linkage/cell_map.py",
     'MISSING = {"", "NAN", "NONE", "NA", "N/A", "NULL", "NAT", "-", ".",\n'
     '               "<NA>"}', 'MISSING = {""}',
     "a missing country resolves as the Rest of the World (DEF-030)"),
    ("src/study/break_test.py", "stats[k] = (a.mean() - c.mean()) ** 2 / d",
     "stats[k] = abs(a.mean() - c.mean())",
     "sup-Wald loses its variance normalisation"),
    ("src/linkage/icio_structure.py", "if sector_rows != inter_names:",
     "if False:", "a transposed or permuted matrix is accepted"),
    ("src/linkage/icio_structure.py",
     "if set(fd_cats) != set(FINAL_DEMAND):", "if False:",
     "a renamed final-demand vocabulary is accepted"),
    ("src/linkage/icio_structure.py",
     "for r in TAIL_ROWS:\n        if r not in tail:",
     "for r in ():\n        if r not in tail:",
     "a table with a missing tail row is accepted"),
]


def _copy_tree(dst):
    shutil.copytree(ROOT, dst, symlinks=True,
                    ignore=shutil.ignore_patterns("data", "logs", ".git",
                                                  "_to_delete", "__pycache__"))


def _run(cmd, cwd):
    """Return code and BOTH streams.

    stdout alone was enough while every caller only wanted the check's own
    printed findings. It stopped being enough the moment a caller needed to
    know whether the run had FALLEN OVER: a Python traceback goes to stderr,
    so a crash detector reading `r.stdout` sees a clean, short, entirely
    innocent-looking string and concludes nothing went wrong. The gate sweep's
    crash guard was written against `r.stdout` first and was inert for exactly
    that reason - a guard that cannot see the thing it guards against, which
    is the defect class this repository logs more than any other.
    REV-013 / DEF-099.
    """
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=3600)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, "(timeout)"


def sweep_tests(limit=None):
    muts = MUTATIONS[:limit] if limit else MUTATIONS
    survived, skipped = [], []
    print(f"mutation sweep: {len(muts)} mutation(s), suite = "
          f"tests/test_icio_structure.py\n")
    for path, old, new, why in muts:
        d = tempfile.mkdtemp(prefix="mutsweep-")
        dst = os.path.join(d, "repo")
        _copy_tree(dst)
        fp = os.path.join(dst, *path.split("/"))
        src = open(fp, encoding="utf-8").read()
        if src.count(old) != 1:
            # A SKIP IS A LOSS OF COVERAGE, NOT A NEUTRAL EVENT. The first
            # version printed this line and left the mutation out of both
            # totals, so a list whose anchors had drifted out of the source
            # still summarised as "N of N caught" over a smaller N - a
            # coverage claim quietly rounding itself down, in the file written
            # to stop coverage from being claimed. Counted and non-zero now.
            # REV-012.
            print(f"  SKIP     {path}: anchor appears {src.count(old)} times "
                  f"- NOT MEASURED: {why}")
            skipped.append((path, why))
            shutil.rmtree(d, ignore_errors=True)
            continue
        open(fp, "w", encoding="utf-8").write(src.replace(old, new))
        rc, out = _run([sys.executable, "tests/test_icio_structure.py"], dst)
        tail = [l for l in out.splitlines() if "passed" in l]
        caught = rc != 0
        if not caught:
            survived.append((path, why))
        print(f"  {'CAUGHT  ' if caught else 'SURVIVED'} {why}")
        print(f"           {path}  ->  {tail[-1] if tail else '(no summary)'}")
        shutil.rmtree(d, ignore_errors=True)
    print(f"\n{len(muts) - len(survived) - len(skipped)} of {len(muts)} "
          f"caught; {len(survived)} SURVIVED; {len(skipped)} not measured")
    for path, why in survived:
        print(f"  survivor: {why}  ({path})")
    for path, why in skipped:
        print(f"  stale anchor, mutation never applied: {why}  ({path})")
    return 1 if (survived or skipped) else 0


def sweep_gate(limit=None, jobs=None, full=False, verify=6):
    """Delete one `fail()` site at a time and re-run --self-test.

    ONE FULL SELF-TEST PER SITE, so this is the slow half of the file: it
    prints the live count when it starts, minutes each. That number has gone stale in this
    docstring three rounds running, which is why it is now printed rather
    than promised. It ran single-threaded and
    printed nothing until the end, which made a measurement this repository
    calls "the number to ask for" one nobody would actually wait for - and an
    unrun measurement is the thing DEF-088 through DEF-094 are about. Each site
    is an independent subprocess against its own throwaway copy, so `--jobs`
    is free; the results are collected and sorted before they are summarised,
    so the OUTPUT does not depend on it. REV-012.
    """
    fp = os.path.join(ROOT, "src", "check_repo.py")
    src = open(fp, encoding="utf-8").read()
    # TOKENS, NOT A REGEX OVER THE RAW TEXT. `re.finditer(r"\bfail\(", src)`
    # counts the characters `fail(` wherever they appear - including inside a
    # COMMENT. REV-012 wrote two comments in `check_repo.py` that describe
    # what reaches a `fail()` line, and this sweep immediately counted them as
    # two more deletable rules: the enumeration went 69 to 71, "10 DELETABLE"
    # was really eight, and the two extras were unfailable by construction
    # because deleting half a comment changes nothing. **The instrument that
    # measures how much of the gate is untested counted the gate's own
    # documentation, and reported the gate as weaker than it is.**
    #
    # `tokenize` gives NAME tokens only, so a comment, a docstring and a
    # string literal are all invisible to it, and the site is the real call.
    # It also means this count can no longer drift with prose. REV-012.
    #
    # AND THE CUT IS GONE, because it was a blind spot rather than a filter.
    # It read `cut = src.index("def self_test")` and dropped every site after
    # it - which existed for exactly one reason, the `def fail(msg):` inside
    # `main()`, whose tokens are also NAME `fail` followed by OP `(`. A
    # POSITION was standing in for a PROPERTY, and the moment REV-013 added
    # check [11] below `self_test` its SEVEN rules became invisible: the sweep
    # kept printing 69 and kept calling it the whole gate.
    #
    # That is DEF-098's finding, one round later and in the same file. The
    # instrument built so a coverage claim would stop being an assertion did
    # not measure the round that extended the thing it measures - because
    # where a function happens to sit decided whether its rules counted.
    # Excluding the DEFINITION is the property that was meant all along, and
    # it holds wherever anyone puts the next check. REV-013.
    sites = []
    prev = prev2 = None
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if (prev is not None
                and prev.type == tokenize.NAME and prev.string == "fail"
                and tok.type == tokenize.OP and tok.string == "("
                and not (prev2 is not None and prev2.type == tokenize.NAME
                         and prev2.string == "def")):
            a0 = _offset(src, prev.start)
            sites.append((a0, a0 + len("fail(")))
        prev2, prev = prev, tok

    # WHICH CHECK EACH SITE BELONGS TO. Only that check's own self-test cases
    # can notice its rule going missing - every case runs exactly one check
    # function - so the sweep asks for that one and gets the same verdict in a
    # tenth of the time. `--verify-equivalence N` re-runs the first N sites
    # with the FULL self-test and refuses to report if any verdict differs,
    # because a faster measurement that quietly disagrees with the slow one is
    # worse than the slow one. REV-013.
    defs = [(m.start(), m.group(1))
            for m in re.finditer(r"^def (\w+)\(", src, re.M)]

    def enclosing(a0):
        name = None
        for pos, nm in defs:
            if pos < a0:
                name = nm
            else:
                break
        return name if (name or "").startswith("check_") else None

    owners = [enclosing(a) for a, _ in sites]
    orphan = [i for i, o in enumerate(owners) if o is None]
    if orphan:
        print(f"  note: {len(orphan)} fail() site(s) are not inside a "
              f"check_* function and will be swept with the full self-test")
    if limit:
        sites = sites[:limit]
    lines = src.splitlines(True)
    offs, acc = [], 0
    for ln in lines:
        offs.append(acc)
        acc += len(ln)
    jobs = max(1, jobs or (os.cpu_count() or 1))
    # THE TWO NUMBERS, AND THEY USED TO CONTRADICT EACH OTHER. This line
    # printed `len(sites)` under the words "inside the gate's checks" three
    # lines after announcing that one of them is not inside a check_*
    # function. Both sentences were in every run's output and only one could
    # be true.
    print(f"gate sweep: {len(sites)} fail() site(s), "
          f"{len(sites) - len(orphan)} of them inside a check_* function, "
          f"one --self-test run each, {jobs} at a time\n")

    def one(job):
        idx, site = job
        a, b = site
        owner = owners[idx]
        d = tempfile.mkdtemp(prefix="gatesweep-")
        dst = os.path.join(d, "repo")
        _copy_tree(dst)
        muted = src[:a] + "_muted(" + src[b:]
        muted = muted.replace("def check_credentials(",
                              "def _muted(*a, **k):\n    return None\n\n\n"
                              "def check_credentials(", 1)
        open(os.path.join(dst, "src", "check_repo.py"), "w",
             encoding="utf-8").write(muted)
        cmd = [sys.executable, "src/check_repo.py", "--self-test"]
        if owner and not full:
            cmd += ["--self-test-check", owner]
        rc, out = _run(cmd, dst)
        # A CRASH IS NOT A CATCH, and reading it as one cost this sweep every
        # number it has ever reported in shortcut mode.
        #
        # `--self-test-check` filtered the case list with `c["fn"].__name__`,
        # and one case wraps its check in functools.partial, which has no
        # `__name__`. So the shortcut raised AttributeError for EVERY check
        # name, exited 1, and this function returned "the suite noticed the
        # deletion" - for all 76 owned sites, without running a single
        # planted case. The equivalence guard below could not see it either:
        # it compares the fast and slow return codes, and a crash and a catch
        # are both non-zero. "76 of 77 caught" was a traceback, 76 times.
        #
        # The bug is fixed in check_repo.py. This line is the second half of
        # the fix, and it is the half that matters: an exit code is trusted
        # only when the run it came from did not fall over. REV-013 / DEF-099.
        crashed = "Traceback (most recent call last)" in out
        n = next(j for j in range(len(lines))
                 if offs[j] <= a < offs[j] + len(lines[j]))
        shutil.rmtree(d, ignore_errors=True)
        return n, (3 if crashed else rc)

    # PROGRESS, BECAUSE THIS IS ONE SELF-TEST RUN PER SITE - the count is
    # printed above from the live enumeration, minutes each. The first version printed nothing until
    # the last one finished, so a sweep that had hung and a sweep that was
    # working looked identical for hours. The counter below is COMPLETION
    # order, which is submission order only at `--jobs 1`; the summary is
    # sorted by line, so the answer never depends on the scheduling. REV-012.
    # THE FAST PATH IS CHECKED AGAINST THE SLOW ONE, on real sites, BEFORE
    # the sweep rather than after it - a disagreement discovered at the end
    # has already spent the hour it was supposed to save. Not on synthetic
    # input either: the claim is that restricting the self-test to one check
    # gives the same verdict on THESE deletions, and only these deletions can
    # test it. REV-013.
    if not full and verify:
        step = max(1, len(sites) // verify)
        picks = list(range(0, len(sites), step))[:verify]
        print(f"  verifying the per-check shortcut against the full "
              f"self-test on {len(picks)} site(s)...", flush=True)
        with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
            fast = list(ex.map(one, [(i, sites[i]) for i in picks]))
            full = True
            slow = list(ex.map(one, [(i, sites[i]) for i in picks]))
            full = False
        bad = [(f[0] + 1, f[1], sl[1]) for f, sl in zip(fast, slow)
               if f[1] != sl[1]]
        if bad:
            print("  the shortcut DISAGREES with the full self-test:")
            for n, r1, r2 in bad:
                print(f"    line {n}: per-check rc {r1}, full rc {r2}")
            print("  refusing to report a measurement the slow path "
                  "contradicts.")
            return 1
        # AND A SAMPLE THAT CRASHED AGREES WITH ITSELF. Equal return codes
        # prove the two paths reached the same verdict; they do not prove
        # either path ran. Both halves of this sample crashing identically is
        # exactly the state that produced "76 of 77 caught" out of a
        # traceback, and it passed the line above every time. REV-013.
        crashes = [f[0] + 1 for f in fast + slow if f[1] == 3]
        if crashes:
            print(f"  {len(crashes)} of the {2 * len(picks)} verification "
                  f"runs CRASHED (lines {sorted(set(crashes))}). A crash is "
                  f"not a measurement, and two crashes agreeing is not an "
                  f"equivalence. Refusing to sweep.")
            return 1
        print(f"  agreed on all {len(picks)}.\n", flush=True)

    survived, unmeasured, crashed_sites = [], [], []
    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
        for i, (n, rc) in enumerate(ex.map(one, list(enumerate(sites))), 1):
            # rc 2 is "no self-test case exercises this check" - NOT a catch.
            # Reading it as one made a check with no planted violation report
            # every rule as covered.
            state = ("DELETABLE" if rc == 0
                     else "unmeasured" if rc == 2
                     else "CRASHED  " if rc == 3 else "caught   ")
            print(f"  [{i:3d}/{len(sites)}] line {n + 1:5d}  {state}  "
                  f"{lines[n].strip()[:60]}", flush=True)
            if rc == 0:
                survived.append((n + 1, lines[n].strip()[:70]))
            elif rc in (2, 3):
                unmeasured.append((n + 1, lines[n].strip()[:70]))
                if rc == 3:
                    crashed_sites.append(n + 1)
    caught = len(sites) - len(survived) - len(unmeasured)
    print(f"\n{caught} of {len(sites)} caught; "
          f"{len(survived)} DELETABLE with the self-test still passing; "
          f"{len(unmeasured)} NOT MEASURED (no planted case for that check)")
    for n, text in sorted(survived):
        print(f"  DELETABLE  line {n:5d}  {text}")
    for n, text in sorted(unmeasured):
        print(f"  unmeasured line {n:5d}  {text}")
    if unmeasured:
        print("  A rule with no planted case is a rule this suite cannot "
              "measure. It is reported as unmeasured rather than as caught, "
              "which is what it was before REV-013.")
    if crashed_sites:
        print(f"  {len(crashed_sites)} of those NOT MEASURED because the "
              f"self-test CRASHED, not because no case exercises them: lines "
              f"{sorted(crashed_sites)}. Fix the crash and re-run; a "
              f"traceback read as a catch is how this sweep once reported "
              f"76 of 77.")
        return 1
    # EXIT 0 EVEN WITH SURVIVORS, DELIBERATELY, and unlike `--target tests`.
    # A deletable `fail()` site is a MEASUREMENT, not a defect: seven of the
    # eight are toolchain-failure paths that `--self-test` cannot reach by
    # construction - a missing `git`, an unreadable file - and this repository
    # names them rather than deleting them. Exiting non-zero on those would
    # make a documented command a permanent red, which teaches a reader to
    # ignore it. The list above is the output; read it. REV-012.
    return 0


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--target", choices=["tests", "gate"], default="tests")
    ap.add_argument("--limit", type=int, default=0,
                    help="run only the first N mutations, for a smoke test")
    ap.add_argument("--jobs", type=int, default=0,
                    help="parallel --self-test runs for --target gate. "
                         "Defaults to the CPU count. The output does not "
                         "depend on it; the wall clock does.")
    args = ap.parse_args()
    lim = args.limit or None
    sys.exit(sweep_tests(lim) if args.target == "tests"
             else sweep_gate(lim, args.jobs or None))


if __name__ == "__main__":
    main()
