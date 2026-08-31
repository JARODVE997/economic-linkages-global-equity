"""What a provenance block calls its inputs, and why a basename will not do.

`provenance.record` writes the `_provenance.inputs` mapping that check [9]
verifies. The KEY of each entry is how a reader - and the checker - finds the
file again, so the key has to identify one file, on every machine, forever.

Two rounds have now found that it did not.

REV-012 found the first: four of the five OECD SML block names repeat across
the 2023 and 2025 ICIO editions, so a module reading both wrote ONE entry
holding one of two hashes, and the block claimed a two-edition comparison had
read a single file. The fix promoted a colliding basename to a repo-relative
path.

REV-014 found the second, and it is the one this file exists for. The test for
"does this basename collide" ran against **the disk the artefact was written
on**. Check [9] asks the same question of **the disk it is read on**. This
repository is written in a container holding one ICIO edition and checked on a
machine holding two: the container saw `2011-2015_SML.zip` once and wrote the
bare name, and the gate on the other machine found two files of that name and
could verify neither, in three committed artefacts. The rule was right, was
tested, and asked about the wrong environment.

The rule is now a property of the INPUT and of nothing else: every file under
`data/raw/` is keyed by its repo-relative path, always. Those are vendor
files - the OECD and WRDS choose their names, and they are versioned by
DIRECTORY rather than by filename, so a basename is not an identity for them
anywhere. Derived files keep the bare name; this repository generates those
names and puts the variant tag in them.

    python tests/test_provenance.py

Case 4 is the regression test for REV-014 specifically: it records the same
input twice, once with a colliding sibling on disk and once without, and
asserts the KEY IS THE SAME BOTH TIMES. A key that changes with the contents
of a neighbouring directory is the defect, whichever way it falls.
"""

from __future__ import annotations

import importlib
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))


def _tree(root):
    """A minimal repository shape: data/raw, data/derived, results."""
    for d in ("data/raw/icio/2025", "data/raw/icio/2023", "data/raw/tnic",
              "data/derived", "results"):
        os.makedirs(os.path.join(root, *d.split("/")), exist_ok=True)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def _record_in(root, inputs):
    """Run `provenance.record` with HERE and DATA_DIR pointed at `root`.

    The modules read those at import time, so both are patched and the data
    index cache is cleared - a cache built against the previous tree would
    answer the collision question about a directory that is not there.
    """
    import config
    import provenance
    importlib.reload(config)
    config.HERE = root
    config.DATA_DIR = os.path.join(root, "data")
    config.RAW_DIR = os.path.join(config.DATA_DIR, "raw")
    importlib.reload(provenance)
    provenance.config = config
    provenance._DATA_INDEX = None
    script = _write(os.path.join(root, "src", "fake_module.py"), "x = 1\n")
    return provenance.record(script, inputs, do_hash=False)


def run():
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), detail))

    # 1. A DERIVED INPUT WITH A UNIQUE BASENAME KEEPS THE BARE NAME.
    #    Existing artefacts stay readable and comparable; this is the
    #    behaviour REV-012 deliberately preserved.
    with tempfile.TemporaryDirectory() as root:
        _tree(root)
        p = _write(os.path.join(root, "data", "derived",
                                "portfolio_month.csv.gz"), "a")
        keys = list(_record_in(root, [p])["inputs"])
        check("a derived input keeps its bare name",
              keys == ["portfolio_month.csv.gz"], f"got {keys}")

    # 2. A RAW INPUT IS KEYED BY PATH EVEN WHEN ITS BASENAME IS UNIQUE.
    #    This is the rule REV-014 added. Under the old rule this key was
    #    `tnic3_data.zip`, which is unique here and would have passed.
    with tempfile.TemporaryDirectory() as root:
        _tree(root)
        p = _write(os.path.join(root, "data", "raw", "tnic",
                                "tnic3_data.zip"), "a")
        keys = list(_record_in(root, [p])["inputs"])
        check("a raw input is keyed by path even when its basename is unique",
              keys == ["data/raw/tnic/tnic3_data.zip"], f"got {keys}")

    # 3. TWO INPUTS COLLIDING WITHIN ONE RUN ARE BOTH KEYED BY PATH.
    #    REV-012's rule, still load-bearing: this is `edition_revision.py`
    #    reading both editions, and one bare key holding one of two hashes is
    #    what it was written to prevent.
    with tempfile.TemporaryDirectory() as root:
        _tree(root)
        a = _write(os.path.join(root, "data", "raw", "icio", "2023",
                                "2011-2015_SML.zip"), "a")
        b = _write(os.path.join(root, "data", "raw", "icio", "2025",
                                "2011-2015_SML.zip"), "b")
        keys = sorted(_record_in(root, [a, b])["inputs"])
        check("two inputs colliding within one run are both keyed by path",
              keys == ["data/raw/icio/2023/2011-2015_SML.zip",
                       "data/raw/icio/2025/2011-2015_SML.zip"], f"got {keys}")

    # 4. THE KEY DOES NOT DEPEND ON WHAT ELSE IS ON DISK.  <-- REV-014
    #    The same input, recorded twice: once in a tree where a file of that
    #    basename sits in a sibling edition directory, once in a tree where it
    #    does not. Under the old rule these produced DIFFERENT keys, and the
    #    artefact written on the emptier machine was the ambiguous one.
    def key_for(with_sibling):
        with tempfile.TemporaryDirectory() as root:
            _tree(root)
            p = _write(os.path.join(root, "data", "raw", "icio", "2025",
                                    "2011-2015_SML.zip"), "a")
            if with_sibling:
                _write(os.path.join(root, "data", "raw", "icio", "2023",
                                    "2011-2015_SML.zip"), "b")
            else:
                shutil.rmtree(os.path.join(root, "data", "raw", "icio",
                                           "2023"))
            return list(_record_in(root, [p])["inputs"])

    alone, crowded = key_for(False), key_for(True)
    check("the key of an input does not depend on what else is on disk",
          alone == crowded == ["data/raw/icio/2025/2011-2015_SML.zip"],
          f"alone {alone}, with a colliding sibling {crowded}")

    # 5. A MISSING INPUT IS STILL KEYED THE SAME WAY.
    #    `record` writes a `missing: True` entry rather than skipping, and a
    #    missing raw input that came back as a bare name would be a hole in
    #    exactly the case a reader most needs the path.
    with tempfile.TemporaryDirectory() as root:
        _tree(root)
        p = os.path.join(root, "data", "raw", "icio", "2025", "gone.zip")
        rec = _record_in(root, [p])["inputs"]
        keys = list(rec)
        check("a missing raw input is keyed by path and marked missing",
              keys == ["data/raw/icio/2025/gone.zip"]
              and rec[keys[0]].get("missing") is True, f"got {rec}")

    print("\ntest_provenance: what a provenance block calls its inputs")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            print(f"        {detail}")
    n_pass = sum(1 for _, ok, _ in results if ok)
    print(f"\n{n_pass}/{len(results)} passed")
    return 0 if n_pass == len(results) else 1


if __name__ == "__main__":
    sys.exit(run())
