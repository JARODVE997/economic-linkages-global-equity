"""
Which inputs produced this number.

Every JSON in `results/` is a claim, and a claim whose inputs are unknown
cannot be checked, reproduced, or invalidated. Twice while building the study
layer a module was run against a deliberately partial panel - one year of data
instead of twenty-nine - and wrote its summary into `results/` because the test
harness patched the data path and not the output path. Both files looked
exactly like the real thing. Nothing in the repository could tell them apart,
and the only reason they were caught is that the person who made the mistake
happened to be watching.

So every result now carries `_provenance`: the producing script and its hash,
and for each input file its size, modification time and SHA-256. A summary
built from a one-year panel and one built from the full panel then differ in a
field a reader can see, and `check_repo.py` check [9] fails when a committed
result names an input whose hash no longer matches what is on disk.

Hashing is not free - the return panel is a few hundred megabytes - so it runs
once per result, at the end of a job that already took minutes. `--no-hash`
exists for iteration and it RECORDS that it was used, because a provenance
record that quietly omits the check is worse than none.
"""

from __future__ import annotations

import hashlib
import os
import time

import config


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _is_optional(path, optional):
    """Match an `optional` entry by basename OR by path, either way round.

    The old test was `name in optional or p in optional`, which required the
    caller to pass exactly the form `record` happened to compare. No caller
    ever did, so `optional` was dead code for as long as it existed and the
    one module its docstring is written about - `build_return_panel.py`, which
    is DESIGNED to run without a cell map - passed that input as required.
    A parameter nothing can trigger is a promise the code does not keep.
    REV-008.
    """
    if not optional:
        return False
    # A BARE NAME matches by basename; a PATH matches only as a path.
    # Unioning both forms meant declaring `data/derived/cell_map.csv` optional
    # also excused `data/raw/vendor/cell_map.csv` - suppressing check [9]'s
    # missing-input failure for a genuinely required file that merely shared a
    # name. Same basename-is-not-an-identity error as DEF-081. DEF-088.
    names = {str(o) for o in optional if os.sep not in str(o)
             and "/" not in str(o)}
    paths = {os.path.normpath(str(o)) for o in optional
             if os.sep in str(o) or "/" in str(o)}
    return (os.path.basename(path) in names
            or os.path.normpath(path) in paths)


_DATA_INDEX = None


def _data_index():
    """Basename -> the files under `data/` carrying it. Built once per run.

    Skips the directories check [3] and check [9] skip, so a test fixture
    called `crsp.csv.gz` does not make the real one look ambiguous. REV-012.
    """
    global _DATA_INDEX
    if _DATA_INDEX is None:
        _DATA_INDEX = {}
        top = os.path.join(config.DATA_DIR)
        for dirpath, dirs, files in os.walk(top):
            dirs[:] = [d for d in dirs if d != "_to_delete"]
            if ".test-fixtures" in files:
                dirs[:] = []
                continue
            for f in files:
                _DATA_INDEX.setdefault(f, set()).add(
                    os.path.abspath(os.path.join(dirpath, f)))
    return _DATA_INDEX


def record(script, inputs, do_hash=True, optional=()):
    """A provenance block for a results JSON.

    `script` is the producing module's path; `inputs` are the data files it
    read. A missing input is recorded as missing rather than skipped - a file
    that was not there is exactly the kind of thing a reader needs to know.

    `optional` names inputs the module is DESIGNED to run without. The
    coverage-trade measurement in `build_return_panel.py` skips itself when the
    cell map is absent and says so, and a panel built before the cell map
    exists is a legitimate artefact, not a partial run. Without the
    distinction, check [9]'s missing-input rule would fail the gate for it.
    """
    out = {
        "script": os.path.basename(script),
        "script_sha256": sha256(script)[:16],
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "hashed": bool(do_hash),
        "inputs": {},
    }
    # BASENAME IS NOT AN IDENTITY. Four of the five SML block names repeat
    # across the 2023 and 2025 ICIO editions, so a module reading both wrote
    # ONE entry keyed `2011-2015_SML.zip` holding one of the two hashes, and
    # the block then claimed a comparison of two editions had read a single
    # file. Where a basename repeats, every colliding input is promoted to a
    # path that distinguishes it. Non-colliding inputs keep the bare name so
    # that existing results stay readable and comparable.
    # WITHIN THE RUN WAS NOT WIDE ENOUGH. The first version compared the
    # basenames THIS run reads, so a module that reads one edition wrote the
    # bare name `2011-2015_SML.zip` while a file of that name also sat in a
    # different edition's directory - and check [9], which resolves a recorded
    # input by basename across `data/`, then found two candidates and could
    # verify neither. Recorded ambiguously, reported unverified, silently: the
    # same "basename is not an identity" defect one level out, found by running
    # the pipeline with both editions on disk rather than by reading the code.
    # The test is now "is this basename unique under `data/`", which is the
    # question the reader of the block actually has. REV-012.
    #
    # AND THAT TEST ASKS IT OF THE WRONG DISK. REV-014.
    #
    # "Is this basename unique under `data/`" is a question about the machine
    # the artefact is WRITTEN on. Check [9] asks it of the machine the artefact
    # is READ on. Those are different machines, and the answer differs exactly
    # when the reader has more data than the writer did.
    #
    # This repository is developed on a Windows machine holding BOTH ICIO
    # editions and computed on in a container holding only the 2025 one. The
    # container saw `2011-2015_SML.zip` once, so it wrote the bare name; the
    # Windows gate then found two files of that name and could verify neither,
    # in three committed artefacts. The rule was correct, tested, and asked
    # about an environment that is not the one its answer has to hold in.
    #
    # So the rule no longer depends on any disk. **Every input under `data/raw/`
    # is recorded by its repo-relative path, always.** Those are VENDOR files:
    # their names are chosen by the OECD and by WRDS, this repository does not
    # control them, they are versioned by DIRECTORY (`icio/2023/`, `icio/2025/`)
    # rather than by filename, and a basename is therefore not an identity for
    # them on any machine. Derived files keep the bare name - those names are
    # generated here, carry their variant tag, and the within-run collision
    # test still covers them.
    #
    # The cost is honest and small: an artefact written before this rule keeps
    # its bare names and stays verifiable while they do not collide.
    # `return_panel.json` is the one such artefact whose inputs are raw, and
    # regenerating it needs a WRDS entitlement. It is named here rather than
    # quietly left in a mixed state.
    raw_dir = os.path.join(os.path.abspath(config.DATA_DIR), "raw")

    def _under_raw(path):
        ap = os.path.abspath(path)
        return ap == raw_dir or ap.startswith(raw_dir + os.sep)

    seen = {}
    for p in inputs:
        seen.setdefault(os.path.basename(p), []).append(p)
    collide = {b for b, v in seen.items() if len(set(v)) > 1}
    collide |= {b for b in seen if len(_data_index().get(b, ())) > 1}

    def _key(path):
        b = os.path.basename(path)
        if b not in collide and not _under_raw(path):
            return b
        rel = os.path.relpath(os.path.abspath(path), config.HERE)
        return rel.replace(os.sep, "/")

    for p in inputs:
        name = _key(p)
        if not os.path.exists(p):
            out["inputs"][name] = {"missing": True,
                                   "optional": _is_optional(p, optional)}
            continue
        st = os.stat(p)
        rec = {"bytes": st.st_size,
               "mtime": time.strftime("%Y-%m-%dT%H:%M:%S",
                                      time.localtime(st.st_mtime))}
        if do_hash:
            rec["sha256"] = sha256(p)[:16]
        out["inputs"][name] = rec
    return out


def variant_tag(ap, args, ignore=()):
    """A filename tag naming every argument that is not at its default.

    A sensitivity run is a different specification, and writing it to the same
    path as the headline result silently replaces one with the other. The
    argument IS recorded inside the JSON, so a reader who opens the file can
    tell - but a reader who does not open it cannot, and neither can check [9],
    which compares inputs and not arguments.

    So `estimate_l1_given_l0.py --max-stale 0.25` writes
    `l1_given_l0__max_stale=0.25.json` and leaves the default result alone.
    Sensitivity runs then accumulate instead of overwriting, which is also what
    makes a grid of them comparable afterwards.

    `ignore` is for arguments that change how a result is COMPUTED but not what
    it says - `--no-hash` is the only one today.
    """
    parts, chosen = [], {}
    for k, v in sorted(vars(args).items()):
        if k in ignore:
            continue
        # `is`-aware comparison. `0.0 == 0` and `False == 0` are both true in
        # Python, so `--max-stale 0`, `--winsor 0` and a store_true whose
        # default is 0 all compared EQUAL to their defaults, produced an empty
        # tag, and routed to the HEADLINE path - silently overwriting the
        # default result. That is DEF-072 and DEF-080 exactly, surviving for
        # the one value most likely to be used as a corner-case sensitivity
        # run. Types must match before values do. DEF-088.
        dflt = ap.get_default(k)
        if type(v) is type(dflt) and v == dflt:
            continue
        if v is None and dflt is None:
            continue
        chosen[k] = v
        flat = ",".join(str(x) for x in v) if isinstance(v, list) else str(v)
        flat = "".join(c if (c.isalnum() or c in ".,-") else "_" for c in flat)
        parts.append(f"{k}={flat}")
    return "__".join(parts), chosen

# `user` IS IN THE DEFAULT IGNORE SET. Every module that calls `variant_tag`
# by hand passes `ignore={"no_hash", "user"}`; `result_path`, which exists so
# that policy is not copied per module, dropped half of it. A module carrying
# `--user` that adopted this helper would write the WRDS username into a
# filename under `results/variants/` and into the committed JSON's `variant`
# field - the repository's hardest constraint, defeated by a default argument.
# Not reachable today (the five scripts with `--user` do not route results),
# which is why it is a one-line divergence and not an incident. DEF-093.
def result_path(stem, ap, args, ignore=("no_hash", "user"), results_dir=None):
    """(path, variant, tag) for a result, routed by `variant_tag`.

    THE ROUTING, not just the tag. `variant_tag` computes the tag and then
    every module has to remember to build the variants path from it. That is
    two lines of policy copied per module, and copied policy is policy that
    disagrees with itself eventually: DEF-072 was logged when a sensitivity run
    overwrote the headline result, the guard was written into
    `estimate_l1_given_l0.py`, and four later modules were written without it -
    at which point `cost_model.py --component foi_up` replaced the headline
    cost artefact with the control's numbers and printed nothing unusual
    (DEF-080).

    Variants live in a SUBDIRECTORY because `results/` is counted by check [8],
    so writing them beside the headline artefacts would break that check on
    every sensitivity run and train a reader to skim its output.
    """
    import config                                # noqa: PLC0415
    tag, variant = variant_tag(ap, args, ignore=set(ignore))
    root = results_dir or config.RESULTS_DIR
    if not tag:
        return os.path.join(root, stem + ".json"), None, ""
    d = os.path.join(root, "variants")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{stem}__{tag}.json"), variant, tag


def variant_data_path(path, tag):
    """Route a DERIVED DATA file the same way `result_path` routes the JSON.

    `result_path` sends a non-default run's summary to `results/variants/`, so
    the headline JSON survives a sensitivity run. The much larger sibling - the
    `.csv.gz` panel the same module writes, and the file every downstream
    module actually reads - was written to a fixed path regardless. So
    `build_network_signal.py --edition 2023` left `results/network_signal.json`
    intact and authoritative while OVERWRITING
    `data/derived/network_signal.csv.gz` underneath it: the headline result now
    described a file that was no longer on disk, and nothing connected the two,
    because a module's provenance block lists what it READ and never what it
    wrote. That is DEF-072/DEF-080's shape one level down, in the routing that
    was centralised here to end it.

    A tagged run writes a tagged data file and says so. Downstream modules keep
    reading the default path, which is the point: a sensitivity run must not
    silently change the input of the next stage. DEF-093.
    """
    if not tag:
        return path
    for ext in (".csv.gz", ".tsv.gz", ".txt.gz", ".csv", ".json"):
        if path.endswith(ext):
            return path[:-len(ext)] + "__" + tag + ext
    root, ext = os.path.splitext(path)
    return root + "__" + tag + ext
