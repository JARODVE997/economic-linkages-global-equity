"""
Tests for the ICIO structural gate.

The test that matters is `test_column_identity_catches_misclassified_final_demand`.
It builds a table whose intermediate/final-demand boundary is deliberately wrong
and asserts that the gate rejects it - because the ROW identity cannot: the two
blocks together are every column, so summing both is invariant to where the
boundary falls. That hole existed until DEF-009 and this test is what keeps it
closed.

Run with pytest, or directly:  python tests/test_icio_structure.py
"""

from __future__ import annotations

import codecs
import csv
import io
import json
import os
import re
import subprocess
import sys
import zipfile

import numpy as np

from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

import config                                   # noqa: E402
from linkage import icio_structure as ics       # noqa: E402
from linkage import cell_map as cm              # noqa: E402
from linkage import build_industry_map as bim   # noqa: E402
from linkage import apply_cell_map as acm       # noqa: E402
from linkage import build_sic_map as bsm        # noqa: E402
from linkage import build_pit_panel as bpp      # noqa: E402
from linkage import build_return_panel as brp  # noqa: E402
from study import build_network_signal as bns  # noqa: E402
from study import estimate_l1_given_l0 as est  # noqa: E402
from study import dilution_test as dil        # noqa: E402
from fetch import ingest_icio_manual as iim   # noqa: E402
from linkage import edition_revision as edr    # noqa: E402
from study import break_test as bt            # noqa: E402
from study import cost_model as cmod          # noqa: E402
from fetch import download as dl              # noqa: E402
from fetch import fetch_returns as fr         # noqa: E402
from fetch import fetch_pit_classification as fpc  # noqa: E402
from segments import label_landscape as sll   # noqa: E402
import check_repo as cr                       # noqa: E402
import provenance as prov                     # noqa: E402


# ---------------------------------------------------------------------------
# a synthetic ICIO year, small enough to reason about, shaped like the real one
# ---------------------------------------------------------------------------

COUNTRIES = ["AAA", "BBB"]
INDUSTRIES = ["X01", "X02"]
SECTORS = [f"{c}_{i}" for c in COUNTRIES for i in INDUSTRIES]      # 4
FD_COLS = [f"{c}_{k}" for c in COUNTRIES for k in ics.FINAL_DEMAND]  # 12


def _fixture_root():
    """The directory the synthetic ICIO fixtures live in.

    They are written into the REAL raw tree on purpose: `find_member` and
    `parse_year` resolve an edition to `data/raw/icio/<edition>/`, so testing
    that convention means using it. A marker file is dropped alongside them so
    check [3]'s "raw files with no manifest" rule can tell a fixture from a
    hand-filed vendor download it should be shouting about - see REV-008.
    """
    root = os.path.join(config.RAW_DIR, "icio", "TEST")
    os.makedirs(root, exist_ok=True)
    marker = os.path.join(root, ".test-fixtures")
    if not os.path.exists(marker):
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("Synthetic ICIO tables written by "
                     "tests/test_icio_structure.py. Not vendor data; not "
                     "manifested; safe to delete.\n")
    return root


def build_table(seed=0, n_rep=40):
    """A table satisfying BOTH identities exactly.

    n_rep replicates each sector so the assessor's 100-entry minimum is met
    without inventing a special case for tests.
    """
    rng = np.random.default_rng(seed)
    sectors = [f"{s}_{r:02d}".replace("_", "", 0) for s in SECTORS for r in range(n_rep)]
    # keep labels parseable: AAA_X01a0 .. rebuild properly
    sectors = [f"{c}_{i}{r:02d}" for c in COUNTRIES for i in INDUSTRIES
               for r in range(n_rep)]
    n = len(sectors)

    Z = np.round(rng.uniform(0.5, 40.0, size=(n, n)), 4)
    FD = np.round(rng.uniform(0.5, 40.0, size=(n, len(FD_COLS))), 4)

    out = Z.sum(axis=1) + FD.sum(axis=1)            # row identity, exact
    tls = np.round(rng.uniform(0.1, 2.0, size=n), 4)
    va = out - Z.sum(axis=0) - tls                  # column identity, exact
    return sectors, Z, FD, tls, va, out


def write_zip(path, year, sectors, Z, FD, tls, va, out, fd_labels=None,
              fd_out_value=None, row_labels=None, drop_tail=()):
    """`row_labels` and `drop_tail` exist for DEF-094.

    One `sectors` list was used for both the header and the row labels, so a
    permutation moved both and the "row labels do not match column labels in
    order" check - the one that catches a transposed matrix - could not be
    reached from a test at all. Same for a missing tail row.
    """
    fd_labels = fd_labels or [f"{c}_{k}" for c in COUNTRIES for k in ics.FINAL_DEMAND]
    fd_labels = (fd_labels * ((FD.shape[1] // len(fd_labels)) + 1))[:FD.shape[1]]
    row_labels = row_labels or sectors

    buf = io.StringIO()
    buf.write(",".join(["V1"] + sectors + fd_labels + ["OUT"]) + "\n")
    for r, lab in enumerate(row_labels):
        row = [lab] + [f"{v:.4f}" for v in Z[r]] + [f"{v:.4f}" for v in FD[r]] \
              + [f"{out[r]:.4f}"]
        buf.write(",".join(row) + "\n")
    for name, vec in (("TLS", tls), ("VA", va)):
        if name in drop_tail:
            continue
        buf.write(",".join([name] + [f"{v:.4f}" for v in vec]
                           + ["0.0000"] * FD.shape[1] + ["0.0000"]) + "\n")
    # The OUT row's value under each final-demand column. Zero is what the real
    # files carry, but it made the DEF-009 fixture toothless: `assess()` drops
    # any column whose reference OUT is non-positive, so the twelve disguised
    # columns were EXCLUDED from the identity built to catch them, and the test
    # was green on the structural checks alone. See DEF-026.
    fd_out = fd_out_value if fd_out_value is not None else 0.0
    buf.write(",".join(["OUT"] + [f"{v:.4f}" for v in out]
                       + [f"{fd_out:.4f}"] * FD.shape[1] + ["0.0000"]) + "\n")

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{year}_SML.csv", buf.getvalue())


def _stage(tmpdir, year, **kw):
    root = _fixture_root()
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, f"test_{year}.zip")
    write_zip(path, year, **kw)
    return path


# ---------------------------------------------------------------------------
# label parsing
# ---------------------------------------------------------------------------

def test_split_label_parses_valid():
    assert ics.split_label("AGO_A01") == ("AGO", "A01")
    assert ics.split_label("USA_C10T12") == ("USA", "C10T12")


def test_split_label_raises_rather_than_bucketing():
    """An unparseable label used to fall silently into the intermediate block,
    putting None into the country list and inflating the matrix."""
    for bad in ("OUT", "row_1", "us_A01", "USAA_A01", "USA1_A01"):
        try:
            ics.split_label(bad)
        except ics.ParseError:
            continue
        raise AssertionError(f"split_label({bad!r}) should have raised")


# ---------------------------------------------------------------------------
# the assessor
# ---------------------------------------------------------------------------

def test_assess_returns_full_keys_when_it_cannot_assess():
    """The worst input must not produce the least informative output."""
    r = ics.assess([("a", 1.0, 1.0)], "rows", "row")
    for k in ("median_abs", "median_signed_large", "decile_trend", "passed",
              "failures", "n"):
        assert k in r, f"missing key {k}"
    assert r["passed"] is False


def test_assess_passes_symmetric_rounding_noise():
    rng = np.random.default_rng(1)
    vals = []
    for i in range(500):
        ref = float(rng.uniform(10, 100_000))
        vals.append((str(i), ref, ref + float(rng.uniform(-0.01, 0.01))))
    r = ics.assess(vals, "rows", "row")
    assert r["passed"], r["failures"]


def test_assess_fails_a_systematic_bias():
    """A misparse drops a constant FRACTION. Rounding cannot do that."""
    rng = np.random.default_rng(2)
    vals = []
    for i in range(500):
        ref = float(rng.uniform(10, 100_000))
        vals.append((str(i), ref, ref * 0.999))       # 0.1% short, every entry
    r = ics.assess(vals, "rows", "row")
    assert not r["passed"]
    assert any("systematically" in f for f in r["failures"]), r["failures"]


# ---------------------------------------------------------------------------
# the gate, end to end
# ---------------------------------------------------------------------------

def test_clean_table_passes():
    sectors, Z, FD, tls, va, out = build_table()
    _stage(None, 3000, sectors=sectors, Z=Z, FD=FD, tls=tls, va=va, out=out)
    r = ics.parse_year("TEST", 3000, verbose=False)
    assert r["passed"], r["failures"]
    assert r["n_intermediate_cols"] == len(sectors)
    assert r["n_final_demand_cols"] == FD.shape[1]


def test_assess_catches_a_defect_confined_to_a_minority_of_rows():
    """The tail statistic. Every other enforced number in the gate is a median.

    Mutation testing on the pre-existing gate: 49% of rows short by 10% passed,
    reporting median_abs = 0.010 - the same value the real 2022 table reports.
    Fifty of 4,050 rows halved passed with no failure recorded. A median is a
    majority vote and a localised defect never gets a majority.

    This is the complement of `test_assess_fails_a_systematic_bias`, which
    covers the defect that touches every entry a little. Between them the two
    cover both shapes; neither covers the other's.
    """
    rng = np.random.default_rng(5)
    refs = [float(rng.uniform(100.0, 100000.0)) for _ in range(4000)]

    def run(frac, scale):
        vals = []
        for i, r in enumerate(refs):
            c = r * scale if i < int(frac * len(refs)) else r + rng.uniform(-0.01, 0.01)
            vals.append((f"row{i}", r, c))
        return ics.assess(vals, "rows", "row")

    assert run(0.0, 1.0)["passed"], "clean rounding noise must still pass"
    for frac, scale, what in ((0.49, 0.90, "49% of rows short by 10%"),
                              (0.0125, 0.50, "50 of 4000 rows halved"),
                              (0.0025, 0.50, "10 of 4000 rows halved")):
        r = run(frac, scale)
        assert not r["passed"], f"the gate accepted {what}"
        assert r["n_outliers"] >= 1, f"no outlier recorded for {what}"


def test_column_identity_catches_misclassified_final_demand():
    """Relabel the final-demand columns so they parse as intermediate.

    The row identity is untouched - it sums every column either way - and the
    column identity must reject. Note what this test does NOT prove: the
    structural checks also reject this table, and they fire first. Mutation
    testing showed the earlier version of this test stayed green with the
    column identity removed from the verdict entirely, because the structural
    failures were carrying it. The assertion is therefore on
    `identity_column["passed"]` directly, and the WIRING - that a column
    identity failure actually reaches the verdict - is a separate test below,
    on a table the structural checks accept. See DEF-026.
    """
    sectors, Z, FD, tls, va, out = build_table(seed=7)
    disguised = [f"{COUNTRIES[k % 2]}_Z{k:02d}" for k in range(FD.shape[1])]
    _stage(None, 3001, sectors=sectors, Z=Z, FD=FD, tls=tls, va=va, out=out,
           fd_labels=disguised, fd_out_value=float(np.median(out)))

    r = ics.parse_year("TEST", 3001, verbose=False)
    assert not r["passed"], (
        "the gate accepted a table whose final-demand columns were "
        "misclassified as intermediate - this is DEF-009 reopening")
    assert not r["identity_column"]["passed"], (
        "the COLUMN identity accepted misclassified final-demand columns. It "
        "is the only check in the gate that can see the intermediate/final "
        "demand boundary; if it passes here, DEF-009 is reopening even if the "
        "structural checks happen to reject this particular table.")
    assert r["identity_row"]["passed"], (
        "the row identity was supposed to be blind to this; if it now fails, "
        "the test no longer demonstrates why the column identity is needed")


def test_column_identity_failure_reaches_the_verdict():
    """The wiring test. Structurally perfect table, broken column identity.

    Value added is scaled down by half. Nothing structural changes - the block
    is square, the labels match, the final-demand vocabulary is intact - and
    the ROW identity is untouched, because VA is a tail row and no sector row
    sums over it. Only `intermediate + TLS + VA = OUT` breaks. So this table
    can be rejected by exactly one thing, and if `parse_year` stops folding the
    column identity's failures into its verdict, this test is the one that
    notices.
    """
    sectors, Z, FD, tls, va, out = build_table(seed=11)
    _stage(None, 3003, sectors=sectors, Z=Z, FD=FD, tls=tls, va=va * 0.5,
           out=out)
    r = ics.parse_year("TEST", 3003, verbose=False)

    assert not r["structural_failures"], (
        f"this fixture is supposed to be structurally clean, so that the "
        f"column identity is the only thing that can reject it; instead: "
        f"{r['structural_failures']}")
    assert r["identity_row"]["passed"], "the row identity must not see this"
    assert not r["identity_column"]["passed"], (
        "half the value added went missing and the column identity did not "
        "notice - the discriminator is not discriminating")
    assert not r["passed"], (
        "the column identity failed and the VERDICT still passed: its failures "
        "are no longer wired into r['failures']. That is DEF-009 exactly.")


def test_ragged_row_is_rejected():
    sectors, Z, FD, tls, va, out = build_table(seed=3)
    root = _fixture_root()
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, "test_3002.zip")
    write_zip(path, 3002, sectors, Z, FD, tls, va, out)
    with zipfile.ZipFile(path) as z:
        text = z.read("3002_SML.csv").decode()
    lines = text.split("\n")
    lines[1] = lines[1].rsplit(",", 1)[0]          # drop one field
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("3002_SML.csv", "\n".join(lines))
    try:
        ics.parse_year("TEST", 3002, verbose=False)
    except ics.ParseError as exc:
        assert "ragged" in str(exc)
        return
    raise AssertionError("a ragged row was accepted")




# ---------------------------------------------------------------------------
# cell_map: the mapping is where the arbitrary choices live, so it is tested
# ---------------------------------------------------------------------------



def test_reference_tables_are_the_right_shape():
    countries = cm.load_countries()
    by_code, isic_index = cm.load_industries()
    assert len(countries) == 81, len(countries)
    assert len(by_code) == 50, len(by_code)
    assert "ROW" in countries
    assert countries["TWN"] == "Chinese Taipei"


def test_isic_specificity_beats_the_division():
    """ICIO splits ISIC division 24 into C24A and C24B. A 4-digit code must hit
    the specific rule before being truncated to its division."""
    _, idx = cm.load_industries()
    assert cm.map_industry_from_isic("2410", idx)[0] == "C24A"
    assert cm.map_industry_from_isic("2420", idx)[0] == "C24B"
    assert cm.map_industry_from_isic("24", idx)[0] is None


def test_no_isic_code_is_claimed_by_two_industries():
    """DEF-076: this test had NO ASSERTION AT ALL.

    Its whole body was `cm.load_industries()` and a comment saying the loader
    raises on collision. Deleting that `raise` left the test green, which is
    the one thing a test named after a guard must not do. It now builds a
    colliding table and requires the loader to refuse it.
    """
    cm.load_industries()          # the real table must load

    import tempfile as _tf
    d = _tf.mkdtemp()
    p = os.path.join(d, "icio_industries.csv")
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["icio_industry", "isic_rev4"])
        w.writerow(["X01", "01, 02"])
        w.writerow(["X02", "02, 03"])         # 02 claimed twice
    try:
        cm.load_industries(path=p)
    except Exception as exc:                   # noqa: BLE001
        assert "02" in str(exc), exc
        return
    raise AssertionError("two industries claimed the same ISIC code and the "
                         "loader accepted it")


def test_haven_incorporation_is_overridden_not_sent_to_row():
    c = cm.load_countries()
    # Headquarters wins over exchange: a Cayman-registered, Shanghai-run,
    # HK-listed firm belongs in China's cell, not Hong Kong's. DEF-012.
    assert cm.map_country("CYM", exchange="HKG", headquarters="CHN",
                          countries=c) == ("CHN", "haven_override_headquarters")
    # No exchange fallback for havens: segment data showed the exchange country
    # receives 0.0% of named revenue for the median such firm. DEF-015.
    assert cm.map_country("CYM", exchange="HKG", countries=c) == \
        ("ROW", "haven_unresolved")
    assert cm.map_country("BMU", headquarters="USA", countries=c) == \
        ("USA", "haven_override_headquarters")


def test_a_real_economy_outside_icio_is_tagged_not_silently_pooled():
    c = cm.load_countries()
    cell, basis = cm.map_country("QAT", exchange="QAT", countries=c)
    assert cell == "ROW" and basis == "no_icio_entry", (cell, basis)


def test_audit_counts_every_firm():
    recs = [{"incorporation": "USA", "isic": "6201"},
            {"incorporation": "CYM", "exchange": "HKG", "isic": "2610"},
            {"incorporation": "QAT", "isic": "6419"},
            {"incorporation": "DEU", "isic": "24"}]
    a = cm.audit(recs)
    assert a["n_firms"] == 4
    assert sum(a["country_basis"].values()) == 4
    assert sum(a["industry_basis"].values()) == 4



# ---------------------------------------------------------------------------
# the segment region crosswalk
# ---------------------------------------------------------------------------

import csv as _csv                                  # noqa: E402

CROSSWALK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "src", "segments", "region_crosswalk.csv")


def _crosswalk():
    with open(CROSSWALK, encoding="utf-8") as fh:
        return list(_csv.DictReader(fh))


def test_crosswalk_has_no_case_insensitive_duplicates():
    """Matching is case-insensitive, so two rows differing only by case are a
    silent last-write-wins collision."""
    seen = {}
    for r in _crosswalk():
        k = r["label"].lower()
        assert k not in seen, f"duplicate label {r['label']!r} vs {seen[k]!r}"
        seen[k] = r["label"]


def test_every_modelled_icio_country_has_a_label():
    """25 of 80 had none before this test existed. The base layer is derived
    from ICIO's own country names precisely so this cannot recur."""
    countries = cm.load_countries()
    covered = {r["iso3"] for r in _crosswalk() if r["kind"] == "country"}
    missing = [i for i in countries if i != "ROW" and i not in covered]
    assert not missing, f"no crosswalk label for {missing}"


def test_row_is_never_mapped_as_a_country():
    """ICIO names entry 81 'Rest of the World', which is also a segment label
    meaning 'everywhere else'. Auto-deriving labels from ICIO names would turn a
    non-place into a country."""
    for r in _crosswalk():
        if r["label"].lower() in ("rest of the world", "rest of world"):
            assert r["kind"] == "nongeo", (r["label"], r["kind"])
        assert not (r["kind"] == "country" and r["iso3"] == "ROW")


def test_country_rows_carry_a_three_letter_code():
    for r in _crosswalk():
        if r["kind"] in ("country", "haven"):
            assert len(r["iso3"]) == 3 and r["iso3"].isupper(), r
        else:
            assert r["iso3"] == "", r


def test_non_icio_codes_are_present_but_flagged_by_the_loader():
    """Venezuela and the haven codes are real labels outside ICIO's 81. They
    must stay classified, and the loader must re-kind them so they never score
    (they inflated denominators and guaranteed 'not largest' verdicts)."""
    countries = cm.load_countries()
    outside = {r["iso3"] for r in _crosswalk()
               if r["kind"] in ("country", "haven") and r["iso3"] not in countries}
    assert "VEN" in outside and "CYM" in outside, outside


# ---------------------------------------------------------------------------
# industry route: the two defects that a "100% agreement" check could not see
# ---------------------------------------------------------------------------

def _isic_cell(value, number_format):
    class _C:
        coordinate = "B2"
    c = _C()
    c.value = value
    c.number_format = number_format
    return c


def test_numeric_isic_keeps_its_leading_zero():
    """DEF-018. Census stores ISIC as an integer with a zero-padding format, so
    ISIC 0610 arrives as 610. Read naively it truncates to '61' and returns
    J61 Telecommunications - a real ICIO industry, so nothing complains."""
    assert bim.isic_code(_isic_cell(610, "0000")) == "0610"
    assert bim.isic_code(_isic_cell(729, "0000")) == "0729"
    assert bim.isic_code(_isic_cell(1010, "0000")) == "1010"
    assert bim.isic_code(_isic_cell(12, "000")) == "012"
    assert bim.isic_code(_isic_cell("4330\n\n", "0000")) == "4330"


def test_padded_isic_reaches_the_right_icio_industry():
    _, idx = cm.load_industries()
    assert cm.map_industry_from_isic("0610", idx)[0] == "B06"   # crude petroleum
    assert cm.map_industry_from_isic("0729", idx)[0] == "B07"   # metal ores
    assert cm.map_industry_from_isic("0111", idx)[0] == "A01"   # cereals
    assert cm.map_industry_from_isic("0510", idx)[0] == "B05"   # hard coal
    # and the wrong answers the bug produced, so the test states them
    assert cm.map_industry_from_isic("610", idx)[0] == "J61"
    assert cm.map_industry_from_isic("729", idx)[0] == "M"


def test_isic_width_is_never_guessed():
    """A numeric cell whose format states no width must raise, not default."""
    try:
        bim.isic_code(_isic_cell(610, "General"))
    except bim.WidthError:
        return
    raise AssertionError("a width-less numeric ISIC cell was silently accepted")


def test_prefix_unanimity_counts_ambiguous_children():
    """DEF-019. NAICS 3363 has eight children: seven ambiguous across C22..
    C302T309 and one resolved to C25. Dropping the ambiguous ones from the vote
    made the parent look unanimous and sent every motor-vehicle-parts firm to
    fabricated metal. The published map must refuse 3363 entirely."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "src", "linkage", "reference", "naics_to_icio.csv")
    with open(path, encoding="utf-8") as fh:
        rows = {r["naics"]: r for r in csv.DictReader(fh)}
    assert "336370" in rows and rows["336370"]["icio_industry"] == "C25"
    assert rows["336310"]["basis"] == "ambiguous"
    assert "3363" not in rows, (
        "NAICS 3363 inherited an industry despite having ambiguous children")
    assert "336" not in rows, "refusal must propagate to shorter prefixes"


def test_no_prefix_entry_outranks_an_ambiguous_child():
    """The invariant behind the test above, checked over the whole file rather
    than one example."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "src", "linkage", "reference", "naics_to_icio.csv")
    with open(path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    ambiguous6 = {r["naics"] for r in rows
                  if len(r["naics"]) == 6 and r["basis"] == "ambiguous"}
    bad = [r["naics"] for r in rows
           if r["basis"].startswith("prefix")
           and any(a.startswith(r["naics"]) for a in ambiguous6)]
    assert not bad, f"prefixes with an ambiguous descendant: {bad[:10]}"


def test_the_published_naics_map_places_the_head_of_the_network():
    """DEF-018 at the ARTEFACT level, not the function level.

    `isic_code` and `map_industry_from_isic` are both guarded by tests, and
    both stayed green while 112 rows of the published `naics_to_icio.csv` were
    rewritten by hand with the exact DEF-018 signature - crude petroleum,
    metal ores, coal and agriculture all re-pointed at Telecommunications and
    Professional Services. Production reads the CSV, not the functions, so the
    CSV is what has to be asserted on.

    Every pair below is a NAICS code whose ISIC parent sits in division 01-09,
    which is precisely the range a lost leading zero destroys.
    """
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "src", "linkage", "reference", "naics_to_icio.csv")
    with open(path, encoding="utf-8") as fh:
        m = {r["naics"]: r["icio_industry"] for r in csv.DictReader(fh)}
    expect = {
        "111110": "A01",   # soybean farming            <- ISIC 0111
        "112111": "A01",   # beef cattle ranching       <- ISIC 0141
        "113110": "A02",   # timber tract operations    <- ISIC 0210
        "114111": "A03",   # finfish fishing            <- ISIC 0311
        "212111": "B05",   # bituminous surface coal    <- ISIC 0510
        "211120": "B06",   # crude petroleum extraction <- ISIC 0610
        "212221": "B07",   # gold ore mining            <- ISIC 0729
        "212321": "B08",   # construction sand & gravel <- ISIC 0810
        "213111": "B09",   # drilling oil and gas wells <- ISIC 0910
    }
    wrong = {n: (m.get(n), want) for n, want in expect.items()
             if m.get(n) != want}
    assert not wrong, (
        f"the published NAICS map sends the head of the production network to "
        f"the wrong ICIO industry (got, expected): {wrong}. A value of J61 or "
        f"M is the DEF-018 signature - an ISIC code read as an integer, its "
        f"leading zero lost, truncated into a real but unrelated division.")


def test_the_naics_map_matches_the_build_that_produced_it():
    """A structural assertion on the whole artefact, not nine sample rows.

    Nine hand-picked codes catch the DEF-018 signature and nothing else: a
    reviewer rewrote 1,894 of the 1,906 rows to a single ICIO industry and the
    suite stayed green, because only 12 rows are named anywhere in it. The map
    is GENERATED, so the thing to assert is that it still looks like its own
    build record - `industry_map_build.json`, written by the same run.

    This cannot detect a change that preserves every count. It can detect a
    file that was hand-edited, truncated, half-written, or regenerated from a
    different concordance - which is the realistic set.
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "src", "linkage", "reference",
                           "naics_to_icio.csv"), encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    build = json.load(open(os.path.join(root, "results",
                                        "industry_map_build.json"),
                           encoding="utf-8"))

    six = [r for r in rows if len(r["naics"]) == 6]
    pref = [r for r in rows if r["basis"].startswith("prefix")]
    assert len(six) == sum(build["resolution"].values()), (
        f"{len(six)} six-digit rows against {sum(build['resolution'].values())} "
        f"in the build record")
    for basis, n in build["resolution"].items():
        got = sum(1 for r in six if r["basis"] == basis)
        assert got == n, f"basis {basis}: {got} rows, build record says {n}"
    assert len(pref) == build["prefix_entries"], (
        f"{len(pref)} prefix rows against {build['prefix_entries']}")

    # ICIO has 50 industries and a healthy map spreads across most of them.
    # Any collapse - every row to one industry, or a whole block re-pointed -
    # moves this hard.
    used = Counter(r["icio_industry"] for r in rows if r["icio_industry"])
    assert len(used) >= 40, (
        f"the map uses only {len(used)} of ICIO's 50 industries: "
        f"{sorted(used)}. A collapse is the DEF-018/DEF-019 failure shape.")
    top_share = used.most_common(1)[0][1] / sum(used.values())
    assert top_share < 0.25, (
        f"{used.most_common(1)[0][0]} takes {top_share:.1%} of all assignments "
        f"- no single ICIO industry should dominate a NAICS crosswalk")

    # and the head of the production network must be represented at all
    for ind in ("A01", "A02", "A03", "B05", "B06", "B07", "B08", "B09"):
        assert used.get(ind, 0) > 0, (
            f"no NAICS code maps to {ind}. Divisions 01-09 are exactly what a "
            f"lost ISIC leading zero destroys - see DEF-018.")


def test_sic_is_padded_to_four_digits():
    """DEF-058. SIC has no three-digit codes; 89 arrive from Census as three,
    and they are 0111-0999 - agriculture, forestry and fishing, the same range
    DEF-018 destroyed in the ISIC file."""
    assert bsm.sic4("111") == "0111"
    assert bsm.sic4("729") == "0729"
    assert bsm.sic4("2011") == "2011"
    assert bsm.sic4("abc") is None
    assert bsm.sic4("12345") is None, "SIC is never five digits"


def test_the_float_trap_in_the_xls_reader():
    """xlrd returns numerics as floats. Stripping non-digits from the STRING
    turns SIC 0111 into "1110" and NAICS 111110 into "1111400" - plausible,
    wrong, and silent. It has to go through int first. DEF-058."""
    assert bsm._norm(111.0) == "111"
    assert bsm._norm(111110.0) == "111110"
    assert bsm._norm("  2011 ") == "2011"
    assert bsm._norm(None) == ""
    # and the whole point: padding the normalised value gives the real code
    assert bsm.sic4(bsm._norm(111.0)) == "0111"


def test_the_published_sic_map_places_the_head_of_the_network():
    """Artefact-level, like the NAICS guard. Production reads the CSV."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "src", "linkage", "reference", "sic_to_icio.csv")
    if not os.path.exists(path):
        return                      # second route is optional; skip if unbuilt
    with open(path, encoding="utf-8") as fh:
        m = {r["sic"]: r["icio_industry"] for r in csv.DictReader(fh)}
    four = [k for k in m if len(k) == 4]
    assert four, "no four-digit SIC codes in the published map"
    assert all(k.isdigit() for k in four), "non-numeric SIC code"
    # every 0xxx code must survive as 0xxx, not 3 digits
    assert not [k for k in m if len(k) == 3], (
        f"three-digit SIC codes in the map: {[k for k in m if len(k) == 3][:5]}"
        " - SIC has no three-digit level, so these lost a leading zero")
    agri = [k for k in four if k.startswith("0") and m[k]]
    assert len(agri) >= 20, (
        f"only {len(agri)} agriculture/forestry/fishing SIC codes resolve. "
        f"That range is what a lost leading zero destroys - DEF-058.")


def test_sic_route_falls_back_to_major_group_not_to_a_guess():
    sic_icio = {"2011": "C10T12", "20": "C10T12"}
    assert bpp.map_sic("2011", sic_icio) == ("C10T12", "sic4")
    assert bpp.map_sic("2099", sic_icio) == ("C10T12", "sic2_majorgroup")
    assert bpp.map_sic("9999", sic_icio) == (None, "sic_unmapped")
    assert bpp.map_sic("", sic_icio) == (None, "no_sic")
    # a three-digit vendor code is padded, not truncated
    assert bpp.map_sic("111", {"0111": "A01"}) == ("A01", "sic4")


def test_the_two_industry_routes_use_the_same_naics_router():
    """`build_pit_panel.map_naics` is a deliberate copy of
    `apply_cell_map.map_industry`. If they diverge, the static-vs-PIT
    comparison measures the gap between two functions rather than between two
    vintages of the same data, and overstates the look-ahead while looking
    like a finding."""
    exact, prefix, ambiguous = acm.load_naics_map()
    e2, p2, a2 = bpp.load_naics_map()
    assert (exact, prefix, ambiguous) == (e2, p2, a2), \
        "the two modules loaded different NAICS maps"
    for code in ("111110", "211120", "3363", "336370", "5112", "999999", "",
                 "336370.0", "61"):
        assert acm.map_industry(code, exact, prefix, ambiguous) == \
            bpp.map_naics(code, e2, p2, a2), f"routers disagree on {code!r}"


def test_gics_plausible_uses_only_real_icio_industries():
    by_code, _ = cm.load_industries()
    # DEF-076: without this the test is vacuous when the table is empty - the
    # loop body never runs and `GICS_PLAUSIBLE = {}` passes.
    assert len(acm.GICS_PLAUSIBLE) >= 8, len(acm.GICS_PLAUSIBLE)
    assert all(inds for inds in acm.GICS_PLAUSIBLE.values())
    for sector, inds in acm.GICS_PLAUSIBLE.items():
        unknown = inds - set(by_code)
        assert not unknown, f"GICS {sector} lists non-ICIO industries {unknown}"


# Collected by the runner below. Stated explicitly because the runner reads
# `globals()`, which is positional: an earlier version collected mid-file and
# silently ran 8 of 14 while printing "8/8 passed", and a test appended BELOW
# the runner block is invisible to it in exactly the same way. A hard count is
# the only thing that notices. Update it deliberately when adding a test.
# ---------------------------------------------------------------------------
# the return panel: two sources, one numeraire
# ---------------------------------------------------------------------------

def _fx_file(tmp, rows, header=("datadate", "fromcurd", "tocurd", "exratd")):
    import gzip as _gz
    with _gz.open(tmp, "wt", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    return tmp


def _tmp(name, base=None):
    """A scratch directory for fixtures, marked as fixtures.

    `base` OVERRIDES the location, for a caller that writes many fixtures
    rather than a handful. The default is under `data/`, which is git-ignored
    and where the marker below is needed; `tests/fuzz_crsp_flush.py` writes a
    thousand trees and passes a real temp directory instead, because `data/`
    on the machine this repository lives on is a OneDrive mount - slow to
    write and, in some sessions, unable to delete. REV-012.

    The marker is not decoration. `check_repo._find_input` indexes everything
    under `data/` by basename, so a fixture called `crsp.csv.gz` became the
    file check [9] compared `return_panel.json` against and the gate reported
    the study's largest input as changed because the suite had run. Both
    checks that walk `data/` skip a directory carrying this file. DEF-093.
    """
    if base is not None:
        os.makedirs(base, exist_ok=True)
        return os.path.join(base, name)
    d = os.path.join(config.DATA_DIR, "derived", "cache", "_test")
    os.makedirs(d, exist_ok=True)
    marker = os.path.join(d, ".test-fixtures")
    if not os.path.exists(marker):
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("Fixtures written by tests/test_icio_structure.py. "
                     "check_repo.py skips this directory.\n")
    return os.path.join(d, name)


def test_month_index_is_adjacent_across_a_year_boundary():
    """December to January is one month, not eleven and not -11.

    The gap rule is `b - a == 1`. Had the index been (year, month) compared
    lexically, or month-of-year alone, every December-January return in the
    panel would have been dropped as a gap and nothing would have said so.
    """
    dec, jan = brp.mi("1999-12-31"), brp.mi("2000-01-31")
    assert jan - dec == 1, (dec, jan)
    assert brp.mlabel(dec) == "1999-12" and brp.mlabel(jan) == "2000-01"
    assert brp.mi("2000-01-03") == brp.mi("2000-01-31")


def test_fx_shape_base_to_x_is_inverted_correctly():
    """Published as (BASE -> X), a yen is worth about a cent, not 100 dollars."""
    rows = []
    for day in ("2015-12-15", "2015-12-31"):
        rows += [(day, "GBP", "USD", 1.48), (day, "GBP", "JPY", 178.0),
                 (day, "GBP", "EUR", 1.36)]
    rates, meta = brp.load_fx(_fx_file(_tmp("fx_base.csv.gz"), rows),
                              verbose=False)
    assert meta["shape"] == "base_to_x" and meta["base"] == "GBP"
    m = brp.mi("2015-12-31")
    assert abs(rates[("JPY", m)] - 1.48 / 178.0) < 1e-12
    assert abs(rates[("GBP", m)] - 1.48) < 1e-12
    assert rates[("USD", m)] == 1.0


def test_fx_shape_x_to_usd_is_taken_as_published():
    rows = [("2015-12-31", "JPY", "USD", 0.0083),
            ("2015-12-31", "GBP", "USD", 1.48),
            ("2015-12-31", "EUR", "USD", 1.09)]
    rates, meta = brp.load_fx(_fx_file(_tmp("fx_x.csv.gz"), rows), verbose=False)
    assert meta["shape"] == "x_to_base" and meta["base"] == "USD"
    assert abs(rates[("JPY", brp.mi("2015-12-31"))] - 0.0083) < 1e-12


def test_a_reciprocal_fx_table_is_refused_not_used():
    """The whole point of the anchors.

    A table read in the wrong direction produces a series that is smooth,
    plausible, correctly shaped and wrong by a factor of ten thousand. No
    structural check can see it; only a known magnitude can.
    """
    rows = [("2015-12-31", "JPY", "USD", 120.0),      # yen PER dollar
            ("2015-12-31", "GBP", "USD", 0.676),
            ("2015-12-31", "EUR", "USD", 0.917)]
    try:
        brp.load_fx(_fx_file(_tmp("fx_bad.csv.gz"), rows), verbose=False)
    except SystemExit as exc:
        assert "direction check FAILED" in str(exc), exc
        return
    raise AssertionError("a reciprocal FX table was accepted")


def test_an_fx_table_with_no_identifiable_base_is_refused():
    rows = [("2015-12-31", "JPY", "USD", 0.0083),
            ("2015-12-31", "GBP", "EUR", 1.36),
            ("2015-12-31", "EUR", "USD", 1.09)]
    try:
        brp.load_fx(_fx_file(_tmp("fx_amb.csv.gz"), rows), verbose=False)
    except SystemExit as exc:
        assert "which side" in str(exc), exc
        return
    raise AssertionError("an ambiguous FX table was accepted")


def _row(g, iid, day, px, cur="EUR", aj=1.0, tr=1.0, sh=1000.0):
    return {"gvkey": g, "iid": iid, "datadate": day, "prccd": str(px),
            "ajexdi": str(aj), "trfd": ("" if tr is None else str(tr)),
            "curcdd": cur, "cshoc": str(sh)}


def _flat_fx(cur, days, rate):
    return {(cur, brp.mi(d)): rate for d in days}


def test_a_return_is_not_chained_across_a_missing_month():
    """Two prices three months apart are not a monthly return."""
    fx = _flat_fx("EUR", ("2010-01-31", "2010-04-30"), 1.3)
    carry, st = {}, Counter()
    brp.one_security_month(_row("1", "01W", "2010-01-31", 100.0), carry, fx, st)
    r = brp.one_security_month(_row("1", "01W", "2010-04-30", 130.0), carry,
                               fx, st)
    assert r["ret_local"] is None and r["ret_usd"] is None, r
    assert "gap" in r["flags"], r["flags"]
    assert st["gap"] == 1


def test_a_currency_change_kills_the_local_return_and_not_the_usd_one():
    """DEF-062. The USD leg is built from converted LEVELS for this reason."""
    fx = {("DEM", brp.mi("1998-12-31")): 0.60,
          ("EUR", brp.mi("1999-01-31")): 1.18}
    carry, st = {}, Counter()
    brp.one_security_month(_row("1", "01W", "1998-12-31", 100.0, cur="DEM"),
                           carry, fx, st)
    r = brp.one_security_month(_row("1", "01W", "1999-01-31", 51.0, cur="EUR"),
                               carry, fx, st)
    assert r["ret_local"] is None and "curchg" in r["flags"], r
    assert r["ret_usd"] is not None
    assert abs(r["ret_usd"] - ((51.0 * 1.18) / (100.0 * 0.60) - 1.0)) < 1e-12


def test_a_missing_total_return_factor_is_labelled_not_silently_a_one():
    """`trfd` null means price return. The number is still produced - there is
    nothing better - but the row says so, because a panel that mixes total and
    price returns without a marker cannot be split back apart later."""
    fx = _flat_fx("EUR", ("2010-01-31", "2010-02-28"), 1.3)
    carry, st = {}, Counter()
    a = brp.one_security_month(_row("1", "01W", "2010-01-31", 100.0, tr=None),
                               carry, fx, st)
    b = brp.one_security_month(_row("1", "01W", "2010-02-28", 110.0, tr=None),
                               carry, fx, st)
    assert "no_trfd" in a["flags"] and "no_trfd" in b["flags"]
    assert abs(b["ret_local"] - 0.10) < 1e-12
    assert st["no_trfd"] == 2


def test_the_split_factor_is_divided_out_before_the_ratio():
    """A 2-for-1 split doubles ajexdi and halves the price. Net return zero."""
    fx = _flat_fx("EUR", ("2010-01-31", "2010-02-28"), 1.0)
    carry, st = {}, Counter()
    brp.one_security_month(_row("1", "01W", "2010-01-31", 100.0, aj=1.0),
                           carry, fx, st)
    b = brp.one_security_month(_row("1", "01W", "2010-02-28", 50.0, aj=0.5),
                               carry, fx, st)
    assert abs(b["ret_local"]) < 1e-12, b["ret_local"]


def test_share_classes_are_value_weighted_on_the_lagged_cap():
    """Not the contemporaneous one. Weighting a return by the cap it just
    produced puts the outcome into the weight."""
    # the caps AFTER the return differ from the caps before it; a test where
    # they coincide cannot tell the two weightings apart, and the first draft
    # of this one could not - it passed against a deliberate mutation.
    recs = {"01W": {"m": 0, "iid": "01W", "ret_local": 0.10, "ret_usd": 0.10,
                    "cur": "EUR", "mcap": 990.0, "w": 900.0, "flags": ""},
            "02W": {"m": 0, "iid": "02W", "ret_local": -0.10, "ret_usd": -0.10,
                    "cur": "EUR", "mcap": 90.0, "w": 100.0, "flags": ""}}
    out, st = [], Counter()
    brp.emit_firm_month("1", 0, recs, "vw",
                        type("W", (), {"writerow": lambda s, r: out.append(r)})(),
                        st)
    assert abs(float(out[0]["ret_usd"]) - 0.08) < 1e-9, out[0]
    # weighting on the contemporaneous cap would give 0.08333...
    assert abs(float(out[0]["ret_usd"]) - (99 - 9) / 1080) > 1e-4, out[0]
    assert out[0]["n_issues"] == 2 and st["multiclass_firm_months"] == 1
    out2 = []
    brp.emit_firm_month("1", 0, recs, "largest",
                        type("W", (), {"writerow": lambda s, r: out2.append(r)})(),
                        st)
    assert abs(float(out2[0]["ret_usd"]) - 0.10) < 1e-9, out2[0]


def test_shumway_covers_the_performance_codes_and_nothing_else():
    """500 and 520-584. 100 is a merger, 470 is an exchange move, 585 is not a
    code at all - imputing -30% to any of them invents a loss."""
    assert 500 in brp.SHUMWAY_CODES and 520 in brp.SHUMWAY_CODES
    assert 584 in brp.SHUMWAY_CODES
    for c in (100, 200, 470, 501, 519, 585, 600):
        assert c not in brp.SHUMWAY_CODES, c
    assert brp._icode("560.0") == 560 and brp._icode("") == -1


def test_the_primary_issue_rule_does_not_filter_on_active_status():
    """`secstat` says whether an issue is trading TODAY. Using it to pick the
    primary issue would drop every dead firm, so the universe filter itself
    would create the survivorship bias the panel exists to measure."""
    import gzip as _gz
    p = _tmp("uni.csv.gz")
    with _gz.open(p, "wt", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["gvkey", "iid", "tpci", "epf",
                                           "secstat", "arm"])
        w.writeheader()
        w.writerows([
            {"gvkey": "A", "iid": "01W", "tpci": "0", "epf": "Y",
             "secstat": "I", "arm": "global"},          # dead, still primary
            {"gvkey": "A", "iid": "02W", "tpci": "0", "epf": "N",
             "secstat": "A", "arm": "global"},
            {"gvkey": "B", "iid": "01W", "tpci": "0", "epf": "",
             "secstat": "I", "arm": "global"},          # no epf anywhere
            {"gvkey": "C", "iid": "01W", "tpci": "%", "epf": "Y",
             "secstat": "A", "arm": "global"},          # not common equity
            {"gvkey": "D", "iid": "01", "tpci": "0", "epf": "",
             "secstat": "A", "arm": "na"},              # wrong arm
        ])
    pri, basis = brp.load_primary(p, verbose=False)
    assert pri["A"] == {"01W"}, pri
    assert pri["B"] == {"01W"}, pri
    assert "C" not in pri and "D" not in pri, sorted(pri)
    assert basis["epf"] == 1 and basis["no_epf_all_common"] == 1


def test_an_open_ended_link_does_not_expire():
    """`linkenddt` empty means still valid. Read as a date it sorts before
    every observation and the firm silently loses its whole recent history."""
    import gzip as _gz
    p = _tmp("link.csv.gz")
    with _gz.open(p, "wt", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["lpermno", "gvkey", "linkdt",
                                           "linkenddt", "linktype", "linkprim"])
        w.writeheader()
        w.writerows([
            {"lpermno": "1", "gvkey": "A", "linkdt": "1990-01-01",
             "linkenddt": "", "linktype": "LU", "linkprim": "P"},
            {"lpermno": "2", "gvkey": "B", "linkdt": "1990-01-01",
             "linkenddt": "1995-06-30", "linktype": "LU", "linkprim": "P"},
            {"lpermno": "3", "gvkey": "C", "linkdt": "1990-01-01",
             "linkenddt": "", "linktype": "NR", "linkprim": "P"},
        ])
    iv = brp.load_intervals(p, "lpermno", "linkdt", "linkenddt", ["gvkey"],
                            keep=lambda d: (d["linktype"] in ("LU", "LC")
                                            and d["linkprim"] in ("P", "C")
                                            and d["lpermno"]))
    assert brp.lookup(iv, "1", "2024-08-30") == ("A",)
    assert brp.lookup(iv, "2", "2024-08-30") is None
    assert brp.lookup(iv, "2", "1994-08-30") == ("B",)
    assert brp.lookup(iv, "3", "1994-08-30") is None


def _rec(m, ret, pxr=None, flags="", ajr=None):
    return {"m": m, "iid": "01W", "ret_local": ret, "ret_usd": ret,
            "cur": "EUR", "mcap": None, "pxr": pxr, "ajr": ajr,
            "w": None, "flags": flags}


def test_a_price_that_changes_scale_is_not_a_return():
    """gvkey 364136: 2.0 CLP for fourteen months, then 2,000,000,000.0 CLP for
    ten more, on an unchanged adjustment factor and no trades in between. The
    reversal screen cannot see it - it never reverses - and the adjustment
    screen cannot either, because the price is exactly what moved."""
    recs = [_rec(0, None), _rec(1, 999999999.0, pxr=1e9), _rec(2, 0.0, pxr=1.0)]
    st = Counter()
    brp.apply_screens(recs, st, "ince_porter")
    assert recs[1]["ret_local"] is None and recs[1]["ret_usd"] is None
    assert "implausible" in recs[1]["flags"], recs[1]["flags"]
    assert st["implausible"] == 1
    assert recs[2]["ret_local"] == 0.0, "an ordinary month must survive"


def test_the_partner_of_an_implausible_month_is_still_examined():
    """The screens used to run in the wrong order.

    Implausible records were nulled first; the pair test then read `ret_local`,
    found None, and skipped the pair. For a price going 0.11 -> 2012.50 -> 0.12
    the +1,829,400% leg was killed and its -99.99% partner reached the panel
    with no flag at all. The pair test now runs on a snapshot taken before any
    kill.
    """
    recs = [_rec(0, 18294.0, pxr=18295.0), _rec(1, -0.99994, pxr=0.00006)]
    st = Counter()
    brp.apply_screens(recs, st, "ince_porter")
    assert all(r["ret_local"] is None for r in recs), recs
    assert "implausible" in recs[0]["flags"]
    assert "reversal" in recs[1]["flags"], recs[1]["flags"]


def test_a_reversal_pair_is_nulled_on_both_sides():
    """One month of +400% followed by -80% is a data error twice, not a round
    trip. Nulling only the spike would leave the correction in the panel."""
    recs = [_rec(0, 4.0, pxr=5.0), _rec(1, -0.8, pxr=0.2)]
    st = Counter()
    brp.apply_screens(recs, st, "ince_porter")
    assert all(r["ret_local"] is None for r in recs), recs
    assert all("reversal" in r["flags"] for r in recs)


def test_a_reversal_needs_the_two_months_to_be_adjacent():
    recs = [_rec(0, 4.0, pxr=5.0), _rec(3, -0.8, pxr=0.2)]
    st = Counter()
    brp.apply_screens(recs, st, "ince_porter")
    assert recs[0]["ret_local"] == 4.0 and recs[1]["ret_local"] == -0.8
    assert st["reversal"] == 0


def test_an_adjustment_factor_jump_is_caught_though_it_never_reverses():
    """The price moved 1.299 to 0.303 and the return came out +400%, because
    `ajexdi` fell by a factor of five thousand. Nothing reverses afterwards;
    the discriminator is that the PRICE went the other way."""
    # ajexdi fell by a factor of 5,000; the price went the other way
    recs = [_rec(0, 5.0, pxr=0.233, ajr=0.0002), _rec(1, 0.01, pxr=1.01)]
    st = Counter()
    brp.apply_screens(recs, st, "ince_porter")
    assert recs[0]["ret_local"] is None, recs[0]
    assert "adj_artefact" in recs[0]["flags"]
    assert recs[1]["ret_local"] == 0.01

    # ...and a genuine +350% in a month containing a 5-for-1 split is NOT an
    # artefact, though its price ratio is identical in kind. Splits cluster
    # after run-ups, so screening on the price ratio alone trims the right
    # tail exactly where real extreme returns live.
    split = [_rec(0, 3.5, pxr=0.9, ajr=0.2)]
    st2 = Counter()
    brp.apply_screens(split, st2, "ince_porter")
    assert split[0]["ret_local"] == 3.5, split[0]
    assert "adj_artefact" not in split[0]["flags"]


def test_screen_none_flags_everything_and_deletes_nothing():
    """So the cost of the screen is measurable rather than arguable."""
    recs = [_rec(0, 4.0, pxr=5.0), _rec(1, -0.8, pxr=0.2), _rec(2, 20.0, pxr=21.0)]
    st = Counter()
    brp.apply_screens(recs, st, "none")
    assert [r["ret_local"] for r in recs] == [4.0, -0.8, 20.0]
    assert "reversal" in recs[0]["flags"] and "implausible" in recs[2]["flags"]


def test_a_stale_price_is_labelled():
    """8.3% of the global panel is a price identical to last month's. That is
    a security that did not trade, and a zero return from it is not the same
    observation as a zero return from one that did."""
    fx = _flat_fx("EUR", ("2010-01-31", "2010-02-28"), 1.0)
    carry, st = {}, Counter()
    brp.one_security_month(_row("1", "01W", "2010-01-31", 7.0), carry, fx, st)
    b = brp.one_security_month(_row("1", "01W", "2010-02-28", 7.0), carry, fx, st)
    assert "stale" in b["flags"] and b["ret_local"] == 0.0
    assert st["stale"] == 1


def test_a_join_key_written_by_pandas_as_a_float_still_matches():
    """`lpermno` arrives as '10000.0' because its column has nulls. Compared as
    a string to msf's '10000' it matches nothing, and the failure shows up as a
    coverage statistic rather than an error - 87,669 rows with 'no gvkey' and a
    panel with no US arm at all. DEF-064."""
    assert brp.ikey("10000.0") == brp.ikey("10000") == "10000"
    assert brp.ikey(" 25881.0 ") == "25881"
    assert brp.ikey("") == "" and brp.ikey(None) == ""
    assert brp.ikey("01W") == "01W", "a non-numeric key must pass through"
    # and the reason it is never applied to gvkey:
    assert brp.ikey("001000") == "1000"


def test_the_panel_carries_a_start_of_month_cap_not_only_an_end_of_month_one():
    """A value-weighted portfolio return has to weight by the cap the month
    STARTED with. Weighting by the cap it produced puts the outcome into its
    own weight, and the bias runs toward whatever went up."""
    recs = {"01W": {"m": 0, "iid": "01W", "ret_local": 0.10, "ret_usd": 0.10,
                    "cur": "EUR", "mcap": 990.0, "w": 900.0, "flags": ""},
            "02W": {"m": 0, "iid": "02W", "ret_local": -0.10, "ret_usd": -0.10,
                    "cur": "EUR", "mcap": 90.0, "w": 100.0, "flags": ""}}
    out, st = [], Counter()
    brp.emit_firm_month("1", 0, recs, "vw",
                        type("W", (), {"writerow": lambda s, r: out.append(r)})(),
                        st)
    assert float(out[0]["mktcap_usd"]) == 1080.0
    assert float(out[0]["mktcap_usd_lag"]) == 1000.0
    assert "mktcap_usd_lag" in brp.FIELDS



# ---------------------------------------------------------------------------
# the L1 signal: three components, and the one that is the study
# ---------------------------------------------------------------------------

def test_the_three_components_partition_every_source_target_pair():
    """dom, fsi and foi must be disjoint and exhaustive. If they overlap, a
    source is counted twice and the components no longer add to the total; if
    they leave a gap, weight silently vanishes and `foi` - the smallest and the
    only one the study is about - is where a gap would hide."""
    labels = ["AAA_X01", "AAA_X02", "BBB_X01", "BBB_X02"]
    m = bns.masks(labels)
    tot = m["dom"].astype(int) + m["fsi"].astype(int) + m["foi"].astype(int)
    assert (tot == 1).all(), tot
    assert m["dom"][0, 1] and not m["dom"][0, 2]        # AAA_X01 -> AAA_X02
    assert m["fsi"][2, 0] and not m["fsi"][3, 0]        # BBB_X01 -> AAA_X01
    assert m["foi"][3, 0]                               # BBB_X02 -> AAA_X01


def test_the_signal_is_a_weighted_mean_over_the_sources_that_have_returns():
    labels = ["AAA_X01", "AAA_X02", "BBB_X01", "BBB_X02"]
    m = bns.masks(labels)
    M = np.zeros((4, 4), dtype=np.float32)
    # target 0 buys: 0.6 from AAA_X02 (dom), 0.3 from BBB_X01 (fsi),
    #                0.1 from BBB_X02 (foi)
    M[1, 0], M[2, 0], M[3, 0] = 0.6, 0.3, 0.1
    R = np.array([[0.0], [0.10], [-0.20], [0.50]], dtype=np.float32)
    P = np.array([[0.0], [1.0], [1.0], [1.0]], dtype=np.float32)
    num, den, tot, flat, _, _c = bns.signal_block(M, m, R, P)
    # the placebo: same three sources, weights all 1, so the flat mean of the
    # observed ones is (0.10 - 0.20 + 0.50) / 3
    assert abs(flat["all"][0][0, 0] / flat["all"][1][0, 0]
               - (0.10 - 0.20 + 0.50) / 3.0) < 1e-6
    assert flat["all"][1][0, 0] == 3.0
    assert abs(num["all"][0, 0] / den["all"][0, 0]
               - (0.6 * 0.10 + 0.3 * -0.20 + 0.1 * 0.50) / 1.0) < 1e-6
    assert abs(num["dom"][0, 0] / den["dom"][0, 0] - 0.10) < 1e-6
    assert abs(num["foi"][0, 0] / den["foi"][0, 0] - 0.50) < 1e-6
    assert abs(tot["dom"][0] + tot["fsi"][0] + tot["foi"][0]
               - tot["all"][0]) < 1e-9


def test_weight_coverage_separates_a_quiet_supplier_from_an_unseen_one():
    """The distinction the study cannot do without. A supplier that returned
    zero and a supplier with no listed firm both contribute nothing to the
    numerator; only `den/tot` tells them apart, and renormalising over what
    happens to be present makes them identical."""
    labels = ["AAA_X01", "AAA_X02", "BBB_X01", "BBB_X02"]
    m = bns.masks(labels)
    M = np.zeros((4, 4), dtype=np.float32)
    M[1, 0], M[2, 0], M[3, 0] = 0.6, 0.3, 0.1

    quiet = bns.signal_block(
        M, m, np.array([[0.], [0.], [0.], [0.]], dtype=np.float32),
        np.array([[0.], [1.], [1.], [1.]], dtype=np.float32))[:3]
    unseen = bns.signal_block(
        M, m, np.array([[0.], [0.], [0.], [0.]], dtype=np.float32),
        np.array([[0.], [0.], [0.], [0.]], dtype=np.float32))[:3]

    # identical signal, opposite meaning
    assert quiet[0]["all"][0, 0] == unseen[0]["all"][0, 0] == 0.0
    assert abs(quiet[1]["all"][0, 0] / quiet[2]["all"][0] - 1.0) < 1e-6
    assert unseen[1]["all"][0, 0] == 0.0
    assert abs(float(quiet[2]["all"][0]) - 1.0) < 1e-6
    assert float(quiet[2]["all"][0]) == float(unseen[2]["all"][0])


def test_the_flat_placebo_ignores_the_linkage_weights_entirely():
    """It has to, or it is not a placebo. If the flat average moved with the
    weights it would inherit whatever the weighted signal was picking up and
    the horse race between them would be rigged toward a tie."""
    labels = ["AAA_X01", "AAA_X02", "BBB_X01", "BBB_X02"]
    m = bns.masks(labels)
    R = np.array([[0.0], [0.10], [-0.20], [0.50]], dtype=np.float32)
    P = np.array([[0.0], [1.0], [1.0], [1.0]], dtype=np.float32)
    out = []
    for w in ((0.6, 0.3, 0.1), (0.1, 0.1, 0.8)):
        M = np.zeros((4, 4), dtype=np.float32)
        M[1, 0], M[2, 0], M[3, 0] = w
        num, den, _, flat, _p, _c = bns.signal_block(M, m, R, P)
        out.append((num["all"][0, 0] / den["all"][0, 0],
                    flat["all"][0][0, 0] / flat["all"][1][0, 0]))
    assert abs(out[0][0] - out[1][0]) > 0.05, "the weighted signal must move"
    assert abs(out[0][1] - out[1][1]) < 1e-6, "the flat one must not"


def test_the_permutation_placebo_keeps_the_weights_and_moves_the_partners():
    """The placebo with teeth. It must preserve each target's weight vector -
    same concentration, same effective number of partners - while changing
    which cells those weights land on. A placebo that also flattens the weights
    is testing two things at once and can only lose."""
    labels = ["AAA_X01", "AAA_X02", "BBB_X01", "BBB_X02", "CCC_X03"]
    m = bns.masks(labels)
    M = np.zeros((5, 5), dtype=np.float32)
    # target 0's foi sources are BBB_X02 (0.9) and CCC_X03 (0.1)
    M[3, 0], M[4, 0] = 0.9, 0.1
    R = np.array([[0.], [0.], [0.], [1.0], [-1.0]], dtype=np.float32)
    P = np.ones((5, 1), dtype=np.float32)
    ident = np.arange(5)
    _, _, _, _, same, _c = bns.signal_block(M, m, R, P, ident)
    assert abs(same[0][0, 0] / same[1][0, 0] - (0.9 - 0.1) / 1.0) < 1e-6
    swapped = np.array([0, 1, 2, 4, 3])          # the two foi sources trade places
    _, _, _, _, other, _c = bns.signal_block(M, m, R, P, swapped)
    assert abs(other[0][0, 0] / other[1][0, 0] - (0.1 - 0.9) / 1.0) < 1e-6
    # the total weight is unchanged - only its assignment moved
    assert abs(float(same[1][0, 0]) - float(other[1][0, 0])) < 1e-6


def test_the_permutation_stays_inside_the_component_it_is_placeboing():
    """DEF-075. Permuting the FULL weight vector and masking afterwards drags
    a target's DOMESTIC weights - 63-76% of its mass - into the foreign
    cross-industry placebo, which concentrates it into a handful of enormous
    weights and makes it far noisier than the signal it stands in for. The
    placebo must be built from foi weights only."""
    labels = ["AAA_X01", "AAA_X02", "BBB_X01", "BBB_X02"]
    m = bns.masks(labels)
    M = np.zeros((4, 4), dtype=np.float32)
    M[1, 0] = 9.0          # AAA_X02 -> AAA_X01: DOMESTIC, and huge
    M[3, 0] = 1.0          # BBB_X02 -> AAA_X01: the only foi source
    R = np.array([[0.], [0.], [0.], [1.0]], dtype=np.float32)
    P = np.ones((4, 1), dtype=np.float32)
    # send row 1 (the domestic 9.0) to position 3, which IS foi for target 0
    perm = np.array([0, 2, 3, 1])
    *_, permuted, _c = bns.signal_block(M, m, R, P, perm)
    # total placebo weight must not exceed the foi weight that exists (1.0);
    # under the old order it would have been 9.0, dwarfing the real signal
    assert float(permuted[1][0, 0]) <= 1.0 + 1e-6, float(permuted[1][0, 0])


def test_the_cap_weighted_placebo_uses_partner_size_and_not_linkage():
    """The hole the permutation placebo leaves open.

    A permutation sends a target's weights to RANDOM cells, and random cells
    are small and thin while real input-output partners are large and liquid.
    So beating the permutation does not rule out that the signal is simply the
    lagged return of big foreign cells. The cap-weighted version keeps the
    same sources and weights them by size instead of by linkage share.
    """
    labels = ["AAA_X01", "AAA_X02", "BBB_X01", "BBB_X02", "CCC_X03"]
    m = bns.masks(labels)
    M = np.zeros((5, 5), dtype=np.float32)
    M[3, 0], M[4, 0] = 0.9, 0.1          # linkage says BBB_X02 dominates
    R = np.array([[0.], [0.], [0.], [1.0], [-1.0]], dtype=np.float32)
    P = np.ones((5, 1), dtype=np.float32)
    C = np.array([[0.], [0.], [0.], [1.0], [9.0]], dtype=np.float32)
    *_, capw = bns.signal_block(M, m, R, P, np.arange(5), C)
    # size says CCC_X03 dominates, 9 to 1, and the sign flips
    assert abs(capw[0][0, 0] / capw[1][0, 0] - (1.0 - 9.0) / 10.0) < 1e-6
    # and it must not be the linkage answer, which is +0.8
    assert abs(capw[0][0, 0] / capw[1][0, 0] - 0.8) > 0.5
    # an unobserved partner contributes no weight, not zero return
    P2 = np.array([[0.], [0.], [0.], [1.0], [0.0]], dtype=np.float32)
    *_, capw2 = bns.signal_block(M, m, R, P2, np.arange(5), C)
    assert abs(capw2[0][0, 0] / capw2[1][0, 0] - 1.0) < 1e-6


def test_the_component_split_is_taken_from_the_year_being_processed():
    """Two ICIO years need not order their cells the same way. A mask built
    once and reused would mislabel every edge without changing a single total,
    so nothing downstream could detect it."""
    a = bns.masks(["AAA_X01", "BBB_X01"])
    b = bns.masks(["BBB_X01", "AAA_X01"])
    assert a["fsi"][0, 1] and a["fsi"][1, 0]
    assert not a["dom"][0, 1]
    # the same two cells in the other order give the transposed, not identical,
    # domestic mask - which is what makes reuse across years unsafe
    assert (a["dom"] == b["dom"]).all()      # symmetric here...
    c = bns.masks(["AAA_X01", "AAA_X02", "BBB_X01"])
    d = bns.masks(["AAA_X01", "BBB_X01", "AAA_X02"])
    assert c["dom"][0, 1] and not d["dom"][0, 1]


# ---------------------------------------------------------------------------
# the estimator
# ---------------------------------------------------------------------------

def test_the_previous_month_crosses_the_year_boundary():
    """Every regressor in the study is a lag. January reaching back to the
    previous February instead of December would misalign the entire panel by
    eleven months and leave the standard errors looking perfectly healthy."""
    assert est.prev_month("2000-01") == "1999-12"
    assert est.prev_month("2000-03") == "2000-02"
    assert est.prev_month("1996-01") == "1995-12"


def test_fama_macbeth_recovers_a_planted_coefficient():
    """An estimator that has never been shown a known answer is a hypothesis."""
    rng = np.random.default_rng(7)
    truth = [0.02, -0.05, 0.30]
    rows = []
    for t in range(300):
        m = f"{1996 + t // 12:04d}-{t % 12 + 1:02d}"
        X = rng.normal(0, 0.05, size=(120, 3))
        y = 0.004 + X @ np.array(truth) + rng.normal(0, 0.03, 120)
        rows.extend((m, float(y[i]), list(X[i])) for i in range(120))
    r = est.fama_macbeth(rows, ["a", "b", "c"], 3, 30)
    got = {c["name"]: c["mean"] for c in r["coefs"]}
    assert abs(got["intercept"] - 0.004) < 0.002, got
    for nm, tv in zip(("a", "b", "c"), truth):
        assert abs(got[nm] - tv) < 0.01, (nm, got[nm], tv)
    assert r["months"] == 300 and r["total_obs"] == 36000


def test_newey_west_widens_the_interval_on_a_serially_correlated_series():
    """Plain Fama-MacBeth standard errors assume the monthly estimates are
    independent. Monthly return signals are not, and the correction has to move
    in the direction that makes a claim harder to sustain, not easier."""
    rng = np.random.default_rng(11)
    x = [0.0]
    for _ in range(3000):
        x.append(0.7 * x[-1] + rng.normal())
    x = np.array(x[1:])
    plain = x.std(ddof=1) / np.sqrt(len(x))
    nw = est.newey_west(x, 6)
    assert nw > plain * 1.5, (plain, nw)
    # and on white noise it must not inflate much
    w = rng.normal(size=3000)
    assert abs(est.newey_west(w, 6) / (w.std(ddof=1) / np.sqrt(3000)) - 1) < 0.25


def test_country_fixed_effects_absorb_within_country_variation():
    """The strictest country control, and the two traps in implementing it.

    (1) A regressor that is CONSTANT within the group is annihilated by
    demeaning, leaving a singular design matrix and no estimate at all - which
    is why `country_lag` must not be in `names` when this is on. (2) The
    intercept goes the same way. Both were live: the first version produced
    zero monthly coefficients and reported it as `NOTHING ESTIMATED`.
    """
    rng = np.random.default_rng(3)
    rows = []
    for t in range(120):
        m = f"{2000 + t // 12:04d}-{t % 12 + 1:02d}"
        for cc in ("AAA", "BBB", "CCC"):
            level = rng.normal(0, 0.05)          # a country-month common shock
            for _ in range(40):
                x = rng.normal(0, 0.02)
                # the outcome is the country shock PLUS a within-country signal
                y = level + 0.30 * x + rng.normal(0, 0.01)
                rows.append((m, y, [x], cc))
    r = est.fama_macbeth(rows, ["sig"], 3, 30, country_fe=True)
    got = {c["name"]: c["mean"] for c in r["coefs"]}
    assert "intercept" not in got, got
    assert abs(got["sig"] - 0.30) < 0.02, got
    # the country shock dominates the raw cross-section; without the fixed
    # effect the same data give a far noisier estimate of the same slope
    plain = est.fama_macbeth([(m, y, x) for m, y, x, _ in rows], ["sig"], 3, 30)
    p_se = [c["se"] for c in plain["coefs"] if c["name"] == "sig"][0]
    f_se = [c["se"] for c in r["coefs"] if c["name"] == "sig"][0]
    assert f_se < p_se, (f_se, p_se)


def test_a_missing_network_signal_is_dropped_not_filled_with_zero():
    """Filling a missing network signal with zero asserts the network was flat,
    which is precisely the null this regression exists to be able to reject."""
    cell = {("AAA_X01", "2000-02"): 0.05, ("AAA_X01", "2000-01"): 0.01,
            ("AAA_X02", "2000-02"): 0.05, ("AAA_X02", "2000-01"): 0.01}
    country = {("AAA", "2000-01"): 0.02}
    industry = {("X01", "2000-01"): 0.03, ("X02", "2000-01"): 0.03}
    sig = {("AAA_X01", "2000-01"): {"foi_up": 0.04, "foi_do": 0.01}}
    names = ["own_lag", "country_lag", "industry_lag", "foi_up", "foi_do"]
    rows, drop = est.build_rows(cell, country, industry, sig, names)
    assert len(rows) == 1 and rows[0][0] == "2000-02", rows
    assert rows[0][2] == [0.01, 0.02, 0.03, 0.04, 0.01]
    assert drop["no_lagged_signal"] == 1, dict(drop)


def test_the_missing_regressor_counter_names_the_right_regressor_under_fe():
    """A diagnostic that names the WRONG column is worse than no diagnostic.

    `extra` is sliced from names[2:] under --country-fe and names[3:]
    otherwise, because country_lag is not a regressor once the fixed effect
    absorbs it. The counter zipped against a hard-coded names[3:], so under FE
    every label was shifted by one - a run dropping rows for a missing
    `foi_up` reported them as missing `foi_do`, and the last name fell off the
    end of the zip entirely. The count was right and the cause was not, which
    is the failure mode that sends a reader to rebuild the wrong file
    (DEF-078).
    """
    cell = {("AAA_X01", "2000-02"): 0.05, ("AAA_X01", "2000-01"): 0.01}
    industry = {("X01", "2000-01"): 0.03}
    # foi_do is present; foi_up is the one that is missing.
    sig = {("AAA_X01", "2000-01"): {"foi_do": 0.01}}
    names = ["own_lag", "industry_lag", "foi_up", "foi_do"]
    rows, drop = est.build_rows(cell, {}, industry, sig, names,
                                country_fe=True)
    assert not rows, rows
    assert drop["missing:foi_up"] == 1, dict(drop)
    assert "missing:foi_do" not in drop, dict(drop)


def test_keyed_rows_are_the_same_rows_in_the_same_order():
    """The same-sample decomposition intersects two keyed builds, so the keyed
    path has to be the SAME row-builder and not a second one that agrees today.

    If `keyed=True` ever diverged - a different screen, a different lag, a
    different slice - the module comparing two of its outputs would still print
    a tidy table, and the table would be answering a question nobody asked.
    """
    cell = {("AAA_X01", "2000-02"): 0.05, ("AAA_X01", "2000-01"): 0.01,
            ("AAA_X02", "2000-02"): 0.07, ("AAA_X02", "2000-01"): 0.02,
            ("BBB_X01", "2000-02"): 0.03, ("BBB_X01", "2000-01"): 0.04}
    country = {("AAA", "2000-01"): 0.02, ("BBB", "2000-01"): 0.05}
    industry = {("X01", "2000-01"): 0.03, ("X02", "2000-01"): 0.06}
    sig = {k: {"foi_up": 0.04, "foi_do": 0.01}
           for k in (("AAA_X01", "2000-01"), ("AAA_X02", "2000-01"),
                     ("BBB_X01", "2000-01"))}
    names = ["own_lag", "country_lag", "industry_lag", "foi_up", "foi_do"]
    flat, d1 = est.build_rows(cell, country, industry, sig, names)
    keyed, d2 = est.build_rows(cell, country, industry, sig, names, keyed=True)
    assert list(keyed.values()) == flat, (keyed, flat)
    assert dict(d1) == dict(d2), (dict(d1), dict(d2))
    assert set(keyed) == {("AAA_X01", "2000-02"), ("AAA_X02", "2000-02"),
                          ("BBB_X01", "2000-02")}, set(keyed)


def test_the_core_set_counts_regression_rows_not_cells_that_merely_exist():
    """The dilution test's whole logic is "the cells that carried the early
    result", and that set is what the answer depends on.

    Two ways to get it wrong. Counting cells that appear in the PORTFOLIO file
    rather than in the regression admits cells whose lagged signal was always
    missing - they contributed nothing to the early estimate and would then be
    treated as the cross-section that produced it. And an exclusive threshold
    silently drops the boundary cells, which at a 36-of-108 cut is not a
    rounding difference. See OBS-018.
    """
    keys = ([("AAA_X01", f"2000-{m:02d}") for m in range(1, 13)]      # 12
            + [("AAA_X02", f"2000-{m:02d}") for m in range(1, 4)]     # 3
            + [("BBB_X01", f"2000-{m:02d}") for m in range(1, 6)])    # 5
    assert dil.core_set(keys, 5) == {"AAA_X01", "BBB_X01"}
    # inclusive at the threshold: BBB_X01 has exactly 5
    assert "BBB_X01" in dil.core_set(keys, 5)
    assert "BBB_X01" not in dil.core_set(keys, 6)
    assert dil.core_set(keys, 1) == {"AAA_X01", "AAA_X02", "BBB_X01"}
    assert dil.core_set(keys, 99) == set()
    assert dil.core_set([], 1) == set()


def test_a_file_already_on_disk_still_gets_its_provenance_sidecar():
    """Filing bytes without a sidecar files them without provenance.

    `write_manifest` builds the manifest FROM the .meta.json sidecars, so the
    sidecar is not a convenience - it is the only route a raw file has into the
    manifest, and from there into check [3]. The ingest script's
    already-present branch returned before writing one, which meant the
    documented escape hatch for an ambiguous filename ("dropped straight into
    the right folder by hand") produced a file that no check in this repository
    could see, under a printed success line. DEF-079.
    """
    import json as _json
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        dst = os.path.join(d, "ICIO2021_2010-2014.zip")
        open(dst, "wb").write(b"\x00" * 8)
        cfg = {"base": "https://example.invalid/ICIO/"}
        meta = iim._write_meta(dst, cfg, "2021", os.path.basename(dst), "a" * 64)
        side = dst + ".meta.json"
        assert os.path.exists(side), "no sidecar written"
        got = _json.load(open(side, encoding="utf-8"))
        assert got["sha256"] == "a" * 64, got
        assert got["bytes"] == 8, got
        assert got["url"].endswith("/2021/ICIO2021_2010-2014.zip"), got
        # the returned dict and the written file must agree - the copy path
        # reports from the return value and the manifest reads the file
        assert got == meta, (got, meta)


def test_the_edition_industry_crosswalk_is_derived_and_refuses_to_guess():
    """The 50-to-45 map decides what is being differenced.

    A hardcoded crosswalk is correct until the next edition and gives no
    signal when it stops being. This one is derived from the ISIC division
    ranges in the codes, so the test is that the derivation reproduces the
    five splits OECD documents for the 2025 edition - agriculture and mining
    to 2-digit divisions, basic iron and steel from non-ferrous metals, ship
    and boat building from other transport equipment - and that it RAISES
    rather than guessing when a code fits nothing. See OBS-019.
    """
    assert edr.divisions("C10T12") == ("C", frozenset({10, 11, 12}))
    assert edr.divisions("A01_02") == ("A", frozenset({1, 2}))
    assert edr.divisions("C24A") == ("C", frozenset({24}))
    # a 3-digit group lands on the 2-digit division that contains it
    assert edr.divisions("C302T309") == ("C", frozenset({30}))
    assert edr.divisions("D") == ("D", frozenset())

    fine = ["A01", "A02", "A03", "B05", "B06", "C24A", "C24B",
            "C301", "C302T309", "C10T12", "D"]
    coarse = ["A01_02", "A03", "B05_06", "C24", "C30", "C10T12", "D"]
    m = edr.industry_map(fine, coarse)
    assert m["A01"] == m["A02"] == "A01_02", m
    assert m["C24A"] == m["C24B"] == "C24", m
    assert m["C301"] == m["C302T309"] == "C30", m
    assert m["C10T12"] == "C10T12" and m["D"] == "D", m
    # every coarse activity must receive something, or the map is not onto
    assert set(m.values()) == set(coarse), sorted(set(coarse) - set(m.values()))
    # and a fine code with no home must stop the run, not be dropped
    try:
        edr.industry_map(fine + ["Z99"], coarse)
    except SystemExit:
        pass
    else:                                        # pragma: no cover
        raise AssertionError("an unmappable code was silently swallowed")


def test_the_break_test_can_tell_a_step_from_a_slope():
    """A break test run alone reports a break in any trending series.

    A step is a crude approximation to a slope, so sup-Wald is significant on
    a pure trend - which is exactly the alternative this study has to rule
    out, since "arbitraged away" predicts a slope and "regime change" predicts
    a step. The shape comparison is what separates them, so it is the thing
    that has to be tested. See OBS-020.
    """
    T = 300
    t = np.arange(T, dtype=float)
    step = np.where(t < 180, 1.0, 0.0)
    slope = 1.0 - t / T
    # a clean step: the break is found, at the right place, and preferred
    stat, k, _ = bt.sup_wald(step, 0.15)
    assert abs(k - 180) <= 1, k
    assert bt.fits(step, k)["best"] == "break", bt.fits(step, k)
    # a clean slope: sup-Wald still fires, and the SHAPE comparison saves it
    stat2, k2, _ = bt.sup_wald(slope, 0.15)
    assert stat2 > 0
    assert bt.fits(slope, k2)["best"] == "trend", bt.fits(slope, k2)
    # a flat series has no shape at all: all three residual sums are rounding
    # error, so the comparison must refuse rather than pick the smallest one
    flat = bt.fits(np.zeros(T) + 0.5, 150)
    assert flat["best"] == "degenerate", flat


def test_the_break_search_respects_its_own_trimming():
    """A break estimated from four observations is not a break.

    Untrimmed, the maximum of the sup-Wald sequence is routinely attained at
    the first or last admissible date, where one segment has almost no data
    and its variance is meaningless.
    """
    T = 200
    b = np.zeros(T)
    b[:8] = 40.0                       # a huge step, inside the trimmed region
    stat, k, stats = bt.sup_wald(b, 0.25)
    assert k >= int(0.25 * T), (k, T)
    assert np.all(np.isnan(stats[:int(0.25 * T)])), "trimmed region was searched"


def test_the_stationary_bootstrap_returns_a_series_of_the_same_length():
    """And with a long mean block it returns a contiguous circular block,
    which is the property that preserves the autocorrelation the Newey-West
    standard errors already say is there."""
    rng = np.random.default_rng(0)
    b = np.arange(50, dtype=float)
    out = bt.block_bootstrap(b, rng, 10.0)
    assert len(out) == len(b)
    assert set(out.tolist()) <= set(b.tolist())
    huge = bt.block_bootstrap(b, np.random.default_rng(1), 1e9)
    d = np.diff(huge) % len(b)
    assert set(d.tolist()) == {1.0}, huge[:10]


def test_double_demeaning_reaches_a_fixed_point_not_one_pass():
    """Removing industry means reintroduces country means, and vice versa.

    A single sequential pass - demean by country, then by industry - leaves a
    country tilt, and a portfolio built on it would trade that tilt while the
    module claimed to be country-neutral. The neutralisation therefore
    iterates to a fixed point, and this asserts BOTH margins are flat at the
    end.

    THE PANEL HERE IS DELIBERATELY UNBALANCED, and the first version of this
    test was not - which made it prove nothing. On a complete country x
    industry grid one pass of each margin IS exact, so the negative control
    passed and the iteration looked unnecessary. It is necessary precisely
    because the real grid is unbalanced: only 2,066 of 4,000 cells are ever
    occupied, and no country holds every industry. See OBS-021.
    """
    cells, sig = [], {}
    rng = np.random.default_rng(7)
    holes = {("BBB", "X01"), ("BBB", "X02"), ("CCC", "X04"),
             ("DDD", "X03"), ("DDD", "X04"), ("DDD", "X05")}
    for ci, c in enumerate(["AAA", "BBB", "CCC", "DDD"]):
        for ii, i in enumerate(["X01", "X02", "X03", "X04", "X05"]):
            if (c, i) in holes:
                continue
            k = f"{c}_{i}"
            cells.append(k)
            sig[k] = 3.0 * ci - 2.0 * ii + float(rng.normal())

    def margins(keys, z):
        by_c, by_i = {}, {}
        for k, v in zip(keys, z):
            by_c.setdefault(k.split("_")[0], []).append(v)
            by_i.setdefault(k.split("_", 1)[1], []).append(v)
        return (max(abs(np.mean(v)) for v in by_c.values()),
                max(abs(np.mean(v)) for v in by_i.values()))

    keys, z = cmod.neutralise(cells, sig, "country_industry")
    mc, mi = margins(keys, z)
    assert mc < 1e-9 and mi < 1e-9, (mc, mi)

    # NEGATIVE CONTROL: one pass of each leaves the country margin non-zero
    keys1, z1 = cmod.neutralise(cells, sig, "country_industry", iters=1)
    mc1, _ = margins(keys1, z1)
    assert mc1 > 1e-6, ("one pass was already flat; the test proves nothing",
                        mc1)

    # and `country` alone flattens country only
    keys2, z2 = cmod.neutralise(cells, sig, "country")
    mc2, mi2 = margins(keys2, z2)
    assert mc2 < 1e-9 and mi2 > 1e-6, (mc2, mi2)


def test_weights_are_dollar_neutral_and_a_departing_cell_is_traded_out():
    """Gross notional 1, net 0, and a cell that leaves is unwound in full.

    Dropping a departed cell from the turnover sum instead of unwinding it is
    the difference between a turnover figure and a flattering one: the
    position does not vanish, it is sold.
    """
    z = np.array([2.0, -1.0, -1.0, 0.5, -0.5])
    w = cmod.weights([f"A_{i}" for i in range(5)], z)
    assert abs(sum(abs(v) for v in w.values()) - 1.0) < 1e-12, w
    assert abs(sum(w.values())) < 1e-12, w
    assert cmod.weights(["A_1"], np.array([0.0])) == {}

    # The universe is what was INVESTABLE at the rebalance: a cell needs both
    # a signal and a portfolio return at t-1, both observable then. So the
    # fixture supplies a t-1 return month as well - a cell with a signal and
    # no prior return was never in the book (REV-008).
    cells = [f"C{n:02d}_X{n % 5:02d}" for n in range(40)]
    sig = {c: float(i - 20) for i, c in enumerate(cells)}
    ret = {c: 0.0 for c in cells}
    months = ["2000-02", "2000-03"]
    sbm = {"2000-01": sig, "2000-02": {c: sig[c] for c in cells[:30]}}
    rbm = {"2000-01": ret, "2000-02": ret,
           "2000-03": {c: 0.0 for c in cells[:30]}}
    # `run_backtest` returns (rows, diagnostics) since REV-012 section 14 -
    # the month counts and the neutralisation-convergence report reach the
    # artefact rather than only stdout.
    rows, _ = cmod.run_backtest(months, sbm, rbm, {}, "raw", 0.0)
    assert len(rows) == 2, rows
    # every position is replaced or unwound, so traded notional is bounded by
    # the two books' gross exposure and is strictly positive
    assert 0 < rows[1]["traded"] <= 2.0 + 1e-9, rows[1]
    assert rows[0]["traded"] > 0.99, rows[0]      # first month builds the book


def test_two_inputs_with_the_same_basename_are_recorded_separately():
    """OECD reuses SML block filenames across editions; the edition is the
    directory. Keying provenance by basename collapsed a two-edition
    comparison into one entry holding one hash, and check [9] then re-hashed
    that one file and printed green. See DEF-081.
    """
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        a = os.path.join(d, "2023", "2011-2015_SML.zip")
        b = os.path.join(d, "2025", "2011-2015_SML.zip")
        c = os.path.join(d, "only_once.csv")
        for path, body in ((a, b"aaa"), (b, b"bbbb"), (c, b"c")):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "wb").write(body)
        rec = prov.record(os.path.abspath(__file__), [a, b, c])
        keys = set(rec["inputs"])
        assert len(keys) == 3, keys
        # the colliding pair is promoted to distinguishing paths...
        collided = sorted(k for k in keys if k.endswith("2011-2015_SML.zip"))
        assert len(collided) == 2, collided
        assert all("/" in k for k in collided), collided
        assert (rec["inputs"][collided[0]]["sha256"]
                != rec["inputs"][collided[1]]["sha256"]), rec["inputs"]
        # ...and the one that does not collide keeps its bare name
        assert "only_once.csv" in keys, keys


def test_split_label_admits_split_economies_and_still_rejects_industry_codes():
    """The guard was relaxed to admit CN1/MX2 and swallowed A01_02 with it.

    `split_label` is the boundary detector for the intermediate/final-demand
    split. `A01_02`, `C17_18` and `J62_63` are real ICIO INDUSTRY codes; once
    the country test was loosened to "three upper-case alphanumerics" they
    parsed as countries `A01`, `C17`, `J62` and RAISED NOTHING - a column
    moved into the wrong block in silence, which is worse than the crash the
    relaxation was fixing. See DEF-084.
    """
    assert ics.split_label("AUS_01T02") == ("AUS", "01T02")
    assert ics.split_label("ROW_D") == ("ROW", "D")
    for good in ("CN1_A01", "CN2_C29", "MX1_D", "MX2_C10T12"):
        c, i = ics.split_label(good)
        assert len(c) == 3 and i, (good, c, i)
    for bad in ("A01_02", "C17_18", "J62_63", "D35_XX", "c17_18", "AU_01"):
        try:
            got = ics.split_label(bad)
        except ics.ParseError:
            continue
        raise AssertionError(f"{bad!r} must not parse as a country: {got}")


def test_the_year_rule_is_one_rule_for_both_naming_conventions():
    """`find_member` and --all-years discovery each carried their own copy.

    They disagreed: `find_member` was taught `ICIO2021_<year>.csv` and
    discovery was not, so `--all-years` on the 2021 edition found zero years
    and died on `years[0]` with a bare IndexError - the structural gate could
    not be run over the edition the parser had just been extended for. Both
    now call `year_of_member`. See DEF-084.
    """
    assert ics.year_of_member("2013_SML.csv") == 2013
    assert ics.year_of_member("ICIO2021_2013.csv") == 2013
    assert ics.year_of_member("icio2021_1995.csv") == 1995
    # a readme, an annex, or a block name must not become a year
    for junk in ("ReadMe_ICIO_small.xlsx", "2016-2020_SML.csv",
                 "notes_2013.csv", "ICIO2021_ReadMe_csv.xlsx"):
        assert ics.year_of_member(junk) is None, junk



# ---------------------------------------------------------------------------
# DEF-094: tests written against surviving mutations
#
# A mutation study replaced one semantic element at a time in the modules this
# suite imports - a flipped comparison, a swapped axis, a removed `.T`, a
# loosened threshold - and re-ran the suite. 67 of 138 mutations survived, so
# roughly half the coverage this file claimed was not load-bearing. The tests
# below were written against the survivors that carry the most: a look-ahead
# into the portfolio weights, the network matrices themselves, the fixed
# effect, the delisting month, and the two structural gates that had thresholds
# nothing pinned. Each one was checked by re-applying its mutation and watching
# THIS test fail.
# ---------------------------------------------------------------------------

def test_the_portfolio_weight_is_the_cap_before_the_return_not_after():
    """A one-character edit in `one_security_month` reintroduces look-ahead.

    `w` is the weight a cell portfolio gives this security, and it must be the
    capitalisation the month STARTED with. Writing `mcap` there instead of the
    previous month's puts the return inside its own weight, for every
    value-weighted cell portfolio in the study. The existing share-class test
    hand-builds records with `w` already populated, so it tests the CONSUMER of
    this field and nothing tested the producer: the mutation survived the whole
    suite. DEF-094.
    """
    fx = {("USD", brp.mi("2010-02-28")): 1.0, ("USD", brp.mi("2010-03-31")): 1.0}
    carry, stats = {}, Counter()
    row = lambda day, px: {"gvkey": "001", "iid": "01", "datadate": day,
                           "prccd": str(px), "ajexdi": "1", "trfd": "1",
                           "curcdd": "USD", "cshoc": "100"}
    a = brp.one_security_month(row("2010-02-28", 10.0), carry, fx, stats)
    b = brp.one_security_month(row("2010-03-31", 20.0), carry, fx, stats)
    assert a["w"] is None, "the first month of a security has no prior cap"
    assert abs(b["ret_local"] - 1.0) < 1e-12, b["ret_local"]
    assert abs(b["mcap"] - 2000.0) < 1e-9, b["mcap"]
    assert abs(b["w"] - 1000.0) < 1e-9, (
        f"the weight is {b['w']}, which is the cap AFTER a +100% month. It "
        f"must be the 1000.0 the month started with, or every value-weighted "
        f"cell return weights each firm by the return it just earned.")


def test_a_delisting_month_survives_a_link_that_closes_mid_month():
    """DEF-095. CRSP dates a monthly row at the month end and closes a link on
    the delisting date, so a day-level interval test drops the delisting month
    - the firm's worst - before the delisting return is ever applied.
    """
    iv = {"10001": [("2005-01-01", "2010-03-15", ("gv1",))]}
    assert brp.lookup(iv, "10001", "2010-03-31") is None, (
        "the day-level lookup is expected to miss here; that is the defect")
    assert brp.lookup_month(iv, "10001", "2010-03-31") == ("gv1",), (
        "an interval that closes inside the month is in force for that month")
    assert brp.lookup_month(iv, "10001", "2010-02-28") == ("gv1",)
    assert brp.lookup_month(iv, "10001", "2010-04-30") is None, (
        "the month AFTER the interval closes must still miss")
    two = {"1": [("2005-01-01", "2010-03-10", ("A",)),
                 ("2010-03-11", "2010-03-20", ("B",))]}
    assert brp.lookup_month(two, "1", "2010-03-31") == ("B",), (
        "when two intervals overlap the month, the one in force latest wins")
    live = {"1": [("2005-01-01", "2010-03-10", ("A",)),
                  ("2010-03-11", "2011-01-01", ("B",))]}
    assert brp.lookup_month(live, "1", "2010-03-31") == ("B",), (
        "an exact day match must still take precedence")


def test_the_crsp_arm_keeps_the_row_whose_link_closes_mid_month():
    """DEF-095, at the CALL SITE rather than in the helper.

    Asserting that `lookup_month` behaves is not the same as asserting that
    `run_crsp` uses it: swapping the call back to `lookup` left the previous
    test green. This one drives the arm end to end over a two-month fixture in
    which the link and the share-code interval both close on the delisting
    date, and asserts the delisting month reaches the output with its
    delisting return applied.
    """
    tmp = _tmp("crsp_delist_month")
    rd = os.path.join(tmp, "raw", "wrds", "returns")
    nd = os.path.join(tmp, "raw", "wrds")
    os.makedirs(rd, exist_ok=True)

    def wgz(path, header, rows):
        with config.open_gz_write(path) as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            for r in rows:
                w.writerow(r)

    wgz(os.path.join(rd, "crsp.csv.gz"),
        ["permno", "date", "ret", "retx", "prc", "shrout"],
        [{"permno": "10001", "date": "2010-02-28", "ret": "0.01",
          "retx": "0.01", "prc": "10", "shrout": "100"},
         {"permno": "10001", "date": "2010-03-31", "ret": "-0.10",
          "retx": "-0.10", "prc": "9", "shrout": "100"}])
    wgz(os.path.join(rd, "ccm_link.csv.gz"),
        ["lpermno", "gvkey", "linkdt", "linkenddt", "linktype", "linkprim"],
        [{"lpermno": "10001", "gvkey": "001234", "linkdt": "2000-01-01",
          "linkenddt": "2010-03-15", "linktype": "LU", "linkprim": "P"}])
    wgz(os.path.join(nd, "pit_crsp_names.csv.gz"),
        ["permno", "namedt", "nameenddt", "shrcd"],
        [{"permno": "10001", "namedt": "2000-01-01",
          "nameenddt": "2010-03-15", "shrcd": "11"}])
    wgz(os.path.join(rd, "crsp_delist.csv.gz"),
        ["permno", "dlstdt", "dlstcd", "dlret"],
        [{"permno": "10001", "dlstdt": "2010-03-15", "dlstcd": "574",
          "dlret": "-0.35"}])

    rows, stats = [], Counter()

    class _Out:
        def writerow(self, r):
            rows.append(r)

    old_ret, old_raw = brp.RET_DIR, config.RAW_DIR
    try:
        brp.RET_DIR = rd
        config.RAW_DIR = os.path.join(tmp, "raw")
        brp.run_crsp(2010, 2010, {}, _Out(), stats, "dlret", True,
                     screen="none", verbose=False)
    finally:
        brp.RET_DIR, config.RAW_DIR = old_ret, old_raw

    months = sorted(r["month"] for r in rows)
    assert months == ["2010-02", "2010-03"], (
        f"the delisting month is missing: {months}. The link and the share-code "
        f"interval both close on 2010-03-15 and CRSP dates the row 2010-03-31, "
        f"so a day-level interval test drops the firm's last - and worst - "
        f"month before the delisting return is ever applied. "
        f"no_gvkey={stats['crsp_no_gvkey']} no_shrcd={stats['crsp_no_shrcd']}")
    march = [r for r in rows if r["month"] == "2010-03"][0]
    assert "delist" in march["flags"], march["flags"]
    assert stats["delist_dlret"] == 1, dict(stats)
    # the month's own -10% compounded with the -35% delisting return
    assert abs(float(march["ret_usd"]) - (-0.415)) < 1e-9, march["ret_usd"]
    assert stats["delist_no_monthly_row"] == 0, (
        "the delisting month WAS emitted, so the orphan counter must be 0")


def _crsp_fixture(name, links, names, msf, delists, base=None):
    """A minimal CRSP arm on disk: msf, CCM link, stocknames, delistings."""
    tmp = _tmp(name, base)
    rd = os.path.join(tmp, "raw", "wrds", "returns")
    nd = os.path.join(tmp, "raw", "wrds")
    os.makedirs(rd, exist_ok=True)

    def wgz(path, header, rows):
        with config.open_gz_write(path) as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            for r in rows:
                w.writerow(r)

    wgz(os.path.join(rd, "crsp.csv.gz"),
        ["permno", "date", "ret", "retx", "prc", "shrout"], msf)
    wgz(os.path.join(rd, "ccm_link.csv.gz"),
        ["lpermno", "gvkey", "linkdt", "linkenddt", "linktype", "linkprim"],
        links)
    wgz(os.path.join(nd, "pit_crsp_names.csv.gz"),
        ["permno", "namedt", "nameenddt", "shrcd"], names)
    wgz(os.path.join(rd, "crsp_delist.csv.gz"),
        ["permno", "dlstdt", "dlstcd", "dlret"], delists)
    return rd, os.path.join(tmp, "raw")


def _run_crsp(rd, raw, verbose=False, **kw):
    rows, stats, emitted = [], Counter(), {}

    class _Out:
        def writerow(self, r):
            rows.append(r)

    old_ret, old_raw = brp.RET_DIR, config.RAW_DIR
    try:
        brp.RET_DIR = rd
        config.RAW_DIR = raw
        brp.run_crsp(2010, 2010, {}, _Out(), stats, "dlret", True,
                     screen="none", verbose=verbose, emitted=emitted, **kw)
    finally:
        brp.RET_DIR, config.RAW_DIR = old_ret, old_raw
    return rows, stats


_LINK_A = {"lpermno": "10001", "gvkey": "001234", "linkdt": "2000-01-01",
           "linkenddt": "2010-03-15", "linktype": "LU", "linkprim": "P"}
_LINK_B = {"lpermno": "10002", "gvkey": "001234", "linkdt": "2010-03-16",
           "linkenddt": "2020-01-01", "linktype": "LU", "linkprim": "P"}
_NAME_A = {"permno": "10001", "namedt": "2000-01-01",
           "nameenddt": "2010-03-15", "shrcd": "11"}
_NAME_B = {"permno": "10002", "namedt": "2010-03-16",
           "nameenddt": "2020-01-01", "shrcd": "11"}
_MSF_A = {"permno": "10001", "date": "2010-03-31", "ret": "-0.10",
          "retx": "-0.10", "prc": "9", "shrout": "100"}
_MSF_B = {"permno": "10002", "date": "2010-03-31", "ret": "0.05",
          "retx": "0.05", "prc": "11", "shrout": "100"}


def test_a_mid_month_link_handover_does_not_duplicate_the_gvkey_month():
    """REV-010. The first version of DEF-095's fix aborted the panel build.

    A gvkey's primary CCM link handing over from one permno to another
    mid-month is the ordinary succession pattern: A closes 03-15, B opens
    03-16, neither overlaps, both LU/P, both common equity. Under a blanket
    month-overlap fallback A resolved by overlap and B by day, the arm wrote
    TWO rows for one gvkey-month, and the duplicate guard `sys.exit`ed the
    whole run - inside the open output file, leaving a valid-gzip, US-only,
    duplicate-bearing panel on disk with no JSON beside it.
    """
    rd, raw = _crsp_fixture("crsp_handover", [_LINK_A, _LINK_B],
                            [_NAME_A, _NAME_B], [_MSF_A, _MSF_B], [])
    rows, stats = _run_crsp(rd, raw)
    keys = sorted((r["gvkey"], r["month"]) for r in rows)
    assert keys == [("001234", "2010-03")], (
        f"one gvkey-month, one row: got {keys}. Two permnos resolving to one "
        f"gvkey in the handover month double the firm's weight in its cell "
        f"portfolio and abort the build.")
    assert not stats["crsp_duplicate_gvkey_month"], dict(stats)
    assert rows[0]["ret_usd"] == "0.05", (
        "the month belongs to the permno whose link is in force at month end")


def test_a_delisting_month_yields_to_a_successor_that_claims_it():
    """The same handover, but the predecessor also delists in that month.

    The successor's row IS the firm's month; writing the delisting row beside
    it would be a double count. The delisting row is dropped and counted, not
    silently discarded. REV-010.
    """
    dl = [{"permno": "10001", "dlstdt": "2010-03-15", "dlstcd": "574",
           "dlret": "-0.35"}]
    rd, raw = _crsp_fixture("crsp_superseded", [_LINK_A, _LINK_B],
                            [_NAME_A, _NAME_B], [_MSF_A, _MSF_B], dl)
    rows, stats = _run_crsp(rd, raw)
    assert len(rows) == 1 and rows[0]["ret_usd"] == "0.05", rows
    assert stats["crsp_delist_month_superseded"] == 1, dict(stats)
    assert not stats["crsp_duplicate_gvkey_month"], dict(stats)


def test_delist_no_monthly_row_means_no_monthly_row():
    """The counter has been wrong in both directions.

    It originally counted permnos absent from a POST-FILTER set, so
    non-common-equity delistings dominated it; DEF-095 moved it to
    `emitted_months`, which is also post-filter. A delisting whose msf row
    exists but was filtered out is a different fact from one with no msf row
    at all, and only the second is what this counter's name claims. REV-010.
    """
    adr_name = {"permno": "20001", "namedt": "2000-01-01",
                "nameenddt": "2010-03-15", "shrcd": "31"}
    adr_link = {"lpermno": "20001", "gvkey": "009999",
                "linkdt": "2000-01-01", "linkenddt": "2010-03-15",
                "linktype": "LU", "linkprim": "P"}
    adr_msf = {"permno": "20001", "date": "2010-03-31", "ret": "-0.20",
               "retx": "-0.20", "prc": "5", "shrout": "50"}
    # A common-equity firm alongside it, so the arm's own "a join that matches
    # almost nothing is a bug" guard (DEF-064) does not fire on a fixture of
    # one filtered row.
    # 10002 delists too, in a month it DOES reach the panel in - so it must
    # count in neither bucket. Without that third case, deleting
    # `emitted_months.add(...)` from the emit path leaves the suite green:
    # the mutation sweep found it surviving, because both surviving
    # assertions happened to hold with the set empty. REV-011.
    dl = [{"permno": "20001", "dlstdt": "2010-03-15", "dlstcd": "574",
           "dlret": "-0.40"},
          {"permno": "30001", "dlstdt": "2010-06-30", "dlstcd": "574",
           "dlret": "-0.50"},
          {"permno": "10002", "dlstdt": "2010-11-30", "dlstcd": "574",
           "dlret": "-0.15"}]
    ok_msf = [{"permno": "10002", "date": f"2010-{k:02d}-28", "ret": "0.01",
               "retx": "0.01", "prc": "11", "shrout": "100"}
              for k in range(1, 13)]
    rd, raw = _crsp_fixture("crsp_orphan", [adr_link, _LINK_B],
                            [adr_name, _NAME_B], [adr_msf] + ok_msf, dl)
    rows, stats = _run_crsp(rd, raw)
    assert stats["crsp_not_common"] == 1, dict(stats)
    assert stats["delist_no_monthly_row"] == 1, (
        f"permno 30001 has no msf row at all and is the only event that "
        f"belongs in this counter; got {stats['delist_no_monthly_row']}. "
        f"permno 20001's row EXISTS on disk and was filtered as non-common "
        f"equity, which is a different fact.")
    assert stats["delist_month_filtered"] == 1, (
        f"only permno 20001 belongs here: its row exists and was filtered. "
        f"permno 10002 delists in a month it DOES reach the panel in, so it "
        f"belongs in neither bucket; got {stats['delist_month_filtered']}, "
        f"which means the emitted set is not being recorded.")


def test_the_weight_matrices_are_normalised_on_the_target_axis():
    """`weight_matrices` builds the object the whole study rests on, and the
    suite never called it: dropping `fill_diagonal`, transposing the
    normalisation, and removing the `.T` on the downstream matrix all survived.

    The convention, fixed by DEF-082: a TARGET's weight vector is the COLUMN.
    """
    Z = np.array([[5.0, 2.0, 1.0],
                  [3.0, 7.0, 4.0],
                  [6.0, 1.0, 9.0]])
    x = np.array([10.0, 20.0, 40.0])
    labels = ["AAA_X01", "AAA_X02", "BBB_X01"]
    orig = bns.load_intermediate
    try:
        bns.load_intermediate = lambda edition, year: (labels, Z, x)
        _, M = bns.weight_matrices("TEST", 1999)
    finally:
        bns.load_intermediate = orig
    up, dn = M["upstream"], M["downstream"]
    assert np.allclose(np.diag(up), 0.0) and np.allclose(np.diag(dn), 0.0), (
        "a cell must not be its own linkage partner - without fill_diagonal "
        "its own lagged return enters its own signal")
    assert abs(up[1, 0] - 3.0 / 10.0) < 1e-6, up[1, 0]
    assert abs(up[2, 1] - 1.0 / 20.0) < 1e-6, up[2, 1]
    assert abs(dn[1, 0] - 2.0 / 10.0) < 1e-6, dn[1, 0]
    assert abs(dn[0, 2] - 6.0 / 40.0) < 1e-6, dn[0, 2]
    assert not np.allclose(up, dn.T), (
        "upstream and downstream must not collapse into each other")


def test_country_fixed_effects_demean_the_regressors():
    """The existing FE test draws an i.i.d. regressor, so it cannot tell a
    demeaned design matrix from an undemeaned one: dropping
    `gx - gx.mean(axis=0)` survived it.

    Note what this does NOT assert, because it is not true: dropping
    `gy - gy.mean()` changes nothing. With X demeaned within group, `Xg' 1 = 0`,
    so `Xg' yg == Xg' (yg - mean(yg))` exactly and the estimate is identical. A
    mutation study reported that line as a surviving mutation; it is
    algebraically inert, not untested, and writing a test that "caught" it
    would have been a test that lies. DEF-094.
    """
    rng = np.random.default_rng(7)
    rows = []
    for m in [f"2001-{k:02d}" for k in range(1, 13)]:
        for ci, country in enumerate(["AAA", "BBB", "CCC", "DDD"]):
            shift = (ci - 1.5) * 5.0
            yshift = -(ci - 1.5) * 5.0
            for k in range(12):
                x = shift + rng.normal(0, 0.02)
                y = yshift + 0.5 * (x - shift) + rng.normal(0, 0.01)
                rows.append((m, y, [x], country))
    out = est.fama_macbeth(rows, ["x"], 3, 8, country_fe=True)
    b = next(c["mean"] for c in out["coefs"] if c["name"] == "x")
    assert abs(b - 0.5) < 0.05, (
        f"within-country slope is 0.5 and the fixed effect returned {b:.3f}. "
        f"An undemeaned design matrix leaves the country level in X and the "
        f"estimate is pulled toward the spurious between-country relation.")


def test_a_missing_country_is_unresolved_not_the_rest_of_the_world():
    """DEF-030. Shrinking `MISSING` to {""} survived the whole suite, and the
    module's own comment calls the result "a confident, specific, false claim
    that the firm belongs to a real economy ICIO does not model".
    """
    for bad in ("", "nan", "NaN", "N/A", "NULL", "<NA>", "-", ".", "NAT",
                float("nan")):
        got = cm.map_country(bad, bad, bad)
        assert got[1] == "unresolved", (
            f"{bad!r} resolved as {got!r}; a missing country is not a country")
    ok = cm.map_country("USA", "USA", "USA")
    assert ok[0] == "USA" and ok[1] != "unresolved", ok


def test_the_adjustment_factor_artefact_is_caught_in_both_directions():
    """REV-008 made the screen symmetric because a factor that moves the wrong
    way turns a flat month into about -99.98%, which is bounded below by -1 and
    can never reach the |v| > 9 ceiling. Removing the negative arm survived the
    suite: the only existing case exercises the upward one.
    """
    def rec(v, pxr, ajr):
        return {"m": 100, "iid": "01", "ret_local": v, "ret_usd": v,
                "cur": "USD", "mcap": 1.0, "pxr": pxr, "ajr": ajr,
                "flags": "", "w": 1.0}
    down = [rec(-0.9998, 1.01, 5000.0)]
    brp.apply_screens(down, Counter(), "ince_porter")
    assert "adj_artefact" in down[0]["flags"], (
        "a -99.98% month against an unmoved price and a 5000x adjustment "
        "factor is an artefact and must be flagged")
    assert down[0]["ret_local"] is None, "and it must not enter the panel"
    up = [rec(5.0, 1.01, 5000.0)]
    brp.apply_screens(up, Counter(), "ince_porter")
    assert "adj_artefact" in up[0]["flags"], "the upward arm still fires"
    real = [rec(3.5, 4.5, 5.0)]
    brp.apply_screens(real, Counter(), "ince_porter")
    assert "adj_artefact" not in real[0]["flags"], (
        "a genuine +350% move with a matching price move is not an artefact")


def test_the_stationary_bootstrap_actually_restarts_its_blocks():
    """Replacing the geometric restart with `j = (j + 1) % T` turns every draw
    into a circular ROTATION of the same series - a null built from 999
    rotations - and the existing test asserts only length and set membership,
    both of which a rotation satisfies by construction.
    """
    rng = np.random.default_rng(3)
    series = list(range(60))
    draws = [bt.block_bootstrap(series, rng, 6) for _ in range(40)]
    assert all(len(d) == len(series) for d in draws)
    steps, restarts = set(), 0
    for d in draws:
        for a, b in zip(d, d[1:]):
            if (a + 1) % len(series) != b:
                restarts += 1
            steps.add((b - a) % len(series))
    assert restarts > 0, (
        "no draw ever restarted a block: every sample is a rotation of the "
        "input, so the bootstrap null carries no resampling at all")
    assert len(steps) > 1, f"only one step size observed: {steps}"
    rot = [bt.block_bootstrap(series, rng, 10 ** 9) for _ in range(5)]
    assert all(sorted(r) == series for r in rot), (
        "with an enormous mean block the draw is a rotation, which is the "
        "documented degenerate limit")


def test_the_sup_wald_statistic_is_scaled_by_the_variance():
    """Dropping the variance normalisation - returning the raw mean difference
    - survived, because the existing test asserts only the argmax LOCATION and
    that the statistic is positive, and both are invariant to the scaling.
    """
    n = 200
    quiet = np.array([0.0] * (n // 2) + [1.0] * (n // 2))
    noisy = np.array([(-1.0) ** i * 3.0 for i in range(n // 2)]
                     + [1.0 + (-1.0) ** i * 3.0 for i in range(n // 2)])
    sq = bt.sup_wald(quiet, 0.15)[0]
    sn = bt.sup_wald(noisy, 0.15)[0]
    assert sq > sn * 5, (
        f"the same 1.0 step gives {sq:.2f} in a quiet series and {sn:.2f} in a "
        f"noisy one. Without the variance in the denominator these would be "
        f"equal, and a break in noise would score like a break in signal.")


def test_the_structural_gate_rejects_a_permuted_matrix():
    """Eight checks in `icio_structure` could be deleted TOGETHER and the suite
    still reported 82/82 - including the one that catches a transposed or
    permuted matrix, and the one that catches a missing tail row. No test had
    ever built a violating table. DEF-094.
    """
    sectors, Z, FD, tls, va, out = build_table(seed=11)
    permuted = list(sectors)
    permuted[0], permuted[1] = permuted[1], permuted[0]
    _stage(None, 3101, sectors=sectors, Z=Z, FD=FD, tls=tls, va=va, out=out,
           row_labels=permuted)
    r = ics.parse_year("TEST", 3101, verbose=False)
    assert not r["passed"], (
        "a table whose row labels no longer match its column labels in order "
        "is transposed or permuted and must be refused")
    assert any("row labels" in f for f in r["structural_failures"]), (
        f"the refusal must NAME the permutation; got {r['structural_failures']}")

    sectors2, Z2, FD2, tls2, va2, out2 = build_table(seed=13)
    _stage(None, 3103, sectors=sectors2, Z=Z2, FD=FD2, tls=tls2, va=va2,
           out=out2, drop_tail=("VA",))
    r2 = ics.parse_year("TEST", 3103, verbose=False)
    assert not r2["passed"] and any("missing tail row" in f
                                    for f in r2["structural_failures"]), (
        f"a table with no VA row must be refused by name; "
        f"got {r2['structural_failures']}")


def test_the_structural_gate_rejects_an_unknown_final_demand_vocabulary():
    """`set(fd_cats) != set(FINAL_DEMAND)` is the check that notices an edition
    whose final-demand categories were renamed. It was deletable. DEF-094.
    """
    sectors, Z, FD, tls, va, out = build_table(seed=12)
    cats = list(ics.FINAL_DEMAND)
    cats[0] = "NOTACATEGORY"
    labels = [f"{c}_{k}" for c in COUNTRIES for k in cats]
    _stage(None, 3102, sectors=sectors, Z=Z, FD=FD, tls=tls, va=va, out=out,
           fd_labels=labels)
    r = ics.parse_year("TEST", 3102, verbose=False)
    assert not r["passed"], "a renamed final-demand category must be refused"
    assert any("final demand categories" in f for f in r["structural_failures"]), (
        f"the refusal must name the vocabulary; got {r['structural_failures']}")


# Two permnos on one gvkey whose links BOTH close mid-month, so both rows are
# resolved by the month-overlap fallback and both are deferred. Nothing claims
# the month by the day test, so the flush has to decide - and the criteria it
# decides by are the subject of the four tests below. REV-012.
_LINK_10 = {"lpermno": "10001", "gvkey": "001234", "linkdt": "2000-01-01",
            "linkenddt": "2010-03-10", "linktype": "LU", "linkprim": "P"}
_LINK_20 = {"lpermno": "10002", "gvkey": "001234", "linkdt": "2000-01-01",
            "linkenddt": "2010-03-20", "linktype": "LU", "linkprim": "P"}
_NAME_10 = {"permno": "10001", "namedt": "2000-01-01",
            "nameenddt": "2010-03-10", "shrcd": "11"}
_NAME_20 = {"permno": "10002", "namedt": "2000-01-01",
            "nameenddt": "2010-03-20", "shrcd": "11"}


def test_a_delisting_row_outranks_a_bare_link_close_on_the_same_month():
    """The first level of the deferred flush's ordering.

    Permno 10001 delists on 03-10 and its link closes there; permno 10002's
    link merely stops on 03-20 with no delisting record. Both months resolve
    only by overlap, so both are deferred and the flush picks one. The
    delisting row is the firm's month - it carries the delisting return, which
    is the whole reason the fallback exists - and it must win even though the
    other link closed LATER, which is the next criterion down.

    The loser is `outranked`, not `ambiguous` and not `superseded`: it lost on
    a stated rule, and `superseded` means something else entirely (a successor
    claimed the month by the day test).
    """
    dl = [{"permno": "10001", "dlstdt": "2010-03-10", "dlstcd": "574",
           "dlret": "-0.35"}]
    rd, raw = _crsp_fixture("crsp_outrank_delist", [_LINK_10, _LINK_20],
                            [_NAME_10, _NAME_20], [_MSF_A, _MSF_B], dl)
    rows, stats = _run_crsp(rd, raw)
    assert len(rows) == 1, rows
    assert abs(float(rows[0]["ret_usd"]) - (-0.415)) < 1e-9, (
        f"the delisting row must win the month: got {rows[0]['ret_usd']}, "
        f"wanted -0.415 (the month's -10% compounded with the -35% delisting "
        f"return). 0.05 means the bare link close won on its later date.")
    assert stats["crsp_delist_month_recovered"] == 1, dict(stats)
    assert stats["crsp_deferred_month_outranked"] == 1, dict(stats)
    assert not stats["crsp_deferred_month_ambiguous"], (
        f"one row lost on a stated criterion, which is not an ambiguity: "
        f"{dict(stats)}")
    assert not stats["crsp_delist_month_superseded"], (
        f"nothing claimed this month by the day test: {dict(stats)}")


def test_the_later_link_close_wins_and_the_lower_permno_does_not():
    """The second level, and the one REV-011 documented without implementing.

    Neither permno delists, so the first criterion ties. 10002's link closes
    on 03-20 and 10001's on 03-10, and the interval that closed latest is the
    one in force when trading stopped - so 10002's row is the firm's month.

    10002 is also the HIGHER permno, deliberately. REV-011's sort key went
    straight from the delisting flag to the permno number, so it would pick
    10001 here, under a comment claiming permno was only the last resort.
    """
    rd, raw = _crsp_fixture("crsp_outrank_close", [_LINK_10, _LINK_20],
                            [_NAME_10, _NAME_20], [_MSF_A, _MSF_B], [])
    rows, stats = _run_crsp(rd, raw)
    assert len(rows) == 1, rows
    assert rows[0]["ret_usd"] == "0.05", (
        f"the later-closing link owns the month: got {rows[0]['ret_usd']}, "
        f"wanted 0.05 (permno 10002, closing 03-20). -0.1 is permno 10001, "
        f"which wins only if the close date is not in the sort key at all.")
    assert stats["crsp_deferred_month_outranked"] == 1, dict(stats)
    assert not stats["crsp_deferred_month_ambiguous"], dict(stats)


def test_two_deferred_rows_of_equal_standing_are_reported_not_absorbed():
    """The counter that was zero by construction rather than by evidence.

    Both links close on 03-15, neither permno delists: the two rows tie on
    every criterion the flush states, and the winner falls through to permno
    order, which is arbitrary. That is the case the ambiguity counter exists to
    print, and REV-011 added it to a branch that could never run - it wrote
    each winning key into `strict_claimed`, the set the next iteration tests
    first, so the second row was filed as `superseded`, a counter whose message
    tells the reader a successor claimed the month by the day test.
    """
    same = [dict(_LINK_10, linkenddt="2010-03-15"),
            dict(_LINK_20, linkenddt="2010-03-15")]
    nm = [dict(_NAME_10, nameenddt="2010-03-15"),
          dict(_NAME_20, nameenddt="2010-03-15")]
    rd, raw = _crsp_fixture("crsp_ambiguous", same, nm,
                            [_MSF_A, _MSF_B], [])
    rows, stats = _run_crsp(rd, raw)
    assert len(rows) == 1 and rows[0]["ret_usd"] == "-0.1", rows
    assert stats["crsp_deferred_month_ambiguous"] == 1, (
        f"a genuine tie must be REPORTED: {dict(stats)}. Zero here with one "
        f"row dropped means the tie was absorbed by another counter.")
    assert not stats["crsp_delist_month_superseded"], (
        f"no successor claimed this month by the day test: {dict(stats)}")
    assert not stats["crsp_deferred_month_outranked"], dict(stats)


def test_a_dropped_deferred_row_gives_back_its_screen_tallies():
    """`stale` counted a security-month the panel does not contain.

    A deferred row is tallied through the screens as it is built, and only the
    flush knows whether it will be written. Permno 10001's row is stale and is
    then superseded by the successor that claims the month by the day test - so
    the panel holds no stale row, and `stale` must say so. These counters exist
    to be compared against the global arm's, where nothing is deferred, so an
    over-count here is a difference between arms that no screen caused.
    """
    stale_a = dict(_MSF_A, retx="0")
    dl = [{"permno": "10001", "dlstdt": "2010-03-15", "dlstcd": "574",
           "dlret": "-0.35"}]
    rd, raw = _crsp_fixture("crsp_uncount_dropped", [_LINK_A, _LINK_B],
                            [_NAME_A, _NAME_B], [stale_a, _MSF_B], dl)
    rows, stats = _run_crsp(rd, raw)
    assert len(rows) == 1 and rows[0]["ret_usd"] == "0.05", rows
    assert stats["crsp_delist_month_superseded"] == 1, dict(stats)
    assert stats["stale"] == 0, (
        f"the only stale row was dropped: stale={stats['stale']}")
    assert stats["delist_dlret"] == 0, (
        f"the delisting return was never written either: {dict(stats)}")

    # the same row, written this time, to show the counter is not simply dead
    rd2, raw2 = _crsp_fixture("crsp_uncount_kept", [_LINK_A],
                              [_NAME_A], [stale_a], dl)
    rows2, stats2 = _run_crsp(rd2, raw2)
    assert len(rows2) == 1, rows2
    assert stats2["stale"] == 1 and stats2["delist_dlret"] == 1, dict(stats2)


def test_the_two_delisting_counters_reach_the_run_log_not_only_the_json():
    """They are computed at the end of `run_crsp` and printed in the middle.

    `delist_no_monthly_row` and `delist_month_filtered` are the two counters
    the whole DEF-095/REV-010 split rests on, and the print loop skips a
    counter that is not in `stats` yet. REV-010 left both lines below it, so
    those two were the only ones that never printed - and the block looked
    like it worked, because the other three did.
    """
    rd, raw = _crsp_fixture("crsp_counters_print", [_LINK_A, _LINK_B],
                            [_NAME_A, _NAME_B], [_MSF_A, _MSF_B],
                            [{"permno": "10001", "dlstdt": "2010-03-15",
                              "dlstcd": "574", "dlret": "-0.35"}])
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        rows, stats = _run_crsp(rd, raw, verbose=True)
    finally:
        sys.stdout = old
    out = buf.getvalue()
    for k in ("delist_no_monthly_row", "delist_month_filtered",
              "crsp_delist_month_superseded"):
        assert k in out, (
            f"{k} is in stats ({stats[k]}) and not in the run log:\n{out}")


def test_a_mid_month_link_close_with_no_delisting_still_keeps_the_month():
    """REV-010 gated the fallback on a delisting record. REV-011 removed it.

    A gvkey that simply stops being linked mid-month carries no `msedelist`
    row, so the gate reinstated DEF-095's loss for exactly those firm-months -
    232 of them on a 500-case fuzz over CCM-realistic successions - while the
    test written to justify the gate passed with the gate removed, which is how
    it survived a round.
    """
    rd, raw = _crsp_fixture(
        "crsp_no_delist_record", [_LINK_10], [_NAME_10],
        [{"permno": "10001", "date": "2010-02-28", "ret": "0.01",
          "retx": "0.01", "prc": "10", "shrout": "100"}, _MSF_A], [])
    rows, stats = _run_crsp(rd, raw)
    months = sorted(r["month"] for r in rows)
    assert months == ["2010-02", "2010-03"], (
        f"the link closes 2010-03-10 with no delisting record and CRSP dates "
        f"the row 2010-03-31: {months}, no_gvkey={stats['crsp_no_gvkey']}")
    assert stats["crsp_delist_month_recovered"] == 1, dict(stats)


def test_the_size_screen_cuts_by_rank_and_the_unmeasurable_cells_go_first():
    """`--min-cap-pct` has been wrong three times, in three directions.

    A universe half of which has no measurable capitalisation: the first
    version excluded those cells from the percentile denominator and RETAINED
    them, so the screen dropped less than its own name promises; the second
    took the percentile over the measurable subset and then dropped the
    unmeasurable cells as well, removing them twice; the third took a VALUE
    percentile, which is degenerate when the bottom of the distribution is a
    tie - and it always is, because every unmeasurable cell carries the same
    sentinel, so `>= cut` kept every one of them and the screen dropped
    nothing. A rank cut over the whole universe drops exactly the fraction
    named, whatever the ties. REV-011.
    """
    cells = [f"C{n:02d}_X{n % 5:02d}" for n in range(80)]
    measurable, blind = cells[:40], cells[40:]
    sig = {c: float(i - 40) + 0.5 for i, c in enumerate(cells)}
    prev_ret = {c: 0.0 for c in cells}
    # only the cells with no capitalisation earn anything, so a non-zero gross
    # is the signature of one of them still being in the book
    ret = dict({c: 0.0 for c in measurable}, **{c: 1.0 for c in blind})
    caps = {c: float(i + 1) for i, c in enumerate(measurable)}
    buf, old = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        rows, _ = cmod.run_backtest(["2000-02"], {"2000-01": sig},
                                    {"2000-01": prev_ret, "2000-02": ret},
                                    {"2000-02": caps}, "raw", 50.0)
    finally:
        sys.stdout = old
    assert len(rows) == 1, rows
    assert rows[0]["n"] == 40, (
        f"a 50% rank cut over 80 cells must leave 40: got {rows[0]['n']}. "
        f"20 means the unmeasurable cells were dropped twice; 60 or 80 means "
        f"they were waved through.")
    assert abs(rows[0]["gross"]) < 1e-12, (
        f"a cell with no capitalisation is still in the book: "
        f"gross={rows[0]['gross']}")
    assert "dropped 40" in buf.getvalue(), (
        f"the screen has to say what it cost: {buf.getvalue()!r}")


# A link that never closes, and a share-code interval that does. A row is
# deferred by EITHER of the two intervals it needs, so these fixtures separate
# them - which every fixture above ties together by setting `linkenddt` equal
# to `nameenddt`, and which is why the defect the two tests below pin survived
# the round that introduced it. REV-012.
_LINK_OPEN_10 = {"lpermno": "10001", "gvkey": "001234", "linkdt": "2000-01-01",
                 "linkenddt": "", "linktype": "LU", "linkprim": "P"}
_LINK_OPEN_20 = {"lpermno": "10002", "gvkey": "001234", "linkdt": "2000-01-01",
                 "linkenddt": "", "linktype": "LU", "linkprim": "P"}


def test_a_row_deferred_by_its_share_code_does_not_outrank_a_later_link():
    """The close date that ranks a deferred row is the EARLIER of its two.

    Permno 10001's link and share-code interval both close on 03-25; permno
    10002's link is still OPEN and only its share code closes, on 03-05. Both
    rows are deferred and neither delists, so the flush decides on when
    coverage ended - and 10001 traded twenty days longer.

    The first version of this ranking recorded the LINK's close date whatever
    had deferred the row, so 10002 carried `9999-12-31`, the default
    `load_intervals` writes for an open link, and beat 10001 automatically.
    Every share-code-deferred row beat every link-deferred row, and the loser
    was counted under a branch whose comment says it lost on a stated
    criterion.
    """
    nm = [dict(_NAME_10, nameenddt="2010-03-25"),
          dict(_NAME_20, nameenddt="2010-03-05")]
    links = [dict(_LINK_10, linkenddt="2010-03-25"), _LINK_OPEN_20]
    rd, raw = _crsp_fixture("crsp_shrcd_close", links, nm,
                            [_MSF_A, _MSF_B], [])
    rows, stats = _run_crsp(rd, raw)
    assert len(rows) == 1, rows
    assert rows[0]["ret_usd"] == "-0.1", (
        f"the permno covered to 03-25 owns the month: got "
        f"{rows[0]['ret_usd']}, wanted -0.1. 0.05 is permno 10002, whose "
        f"share code stopped on 03-05 and whose link never closed at all.")
    assert stats["crsp_deferred_month_outranked"] == 1, dict(stats)
    assert not stats["crsp_deferred_month_ambiguous"], dict(stats)


def test_two_share_code_deferrals_are_ranked_and_not_called_ambiguous():
    """Two open links, two share-code closes fifteen days apart.

    Nothing here is tied, so nothing here is an ambiguity. Recording the link's
    close put both rows at `9999-12-31`, which tied them, handed the month to
    the LOWER permno - the one that stopped first - and printed a message
    saying two links had closed mid-month on the same date when neither link
    had closed at all.
    """
    nm = [dict(_NAME_10, nameenddt="2010-03-05"),
          dict(_NAME_20, nameenddt="2010-03-20")]
    rd, raw = _crsp_fixture("crsp_shrcd_pair", [_LINK_OPEN_10, _LINK_OPEN_20],
                            nm, [_MSF_A, _MSF_B], [])
    rows, stats = _run_crsp(rd, raw)
    assert len(rows) == 1, rows
    assert rows[0]["ret_usd"] == "0.05", (
        f"the later share-code close owns the month: got "
        f"{rows[0]['ret_usd']}, wanted 0.05 (permno 10002, 03-20).")
    assert not stats["crsp_deferred_month_ambiguous"], (
        f"the two rows differ on a stated criterion, so this is not an "
        f"ambiguity: {dict(stats)}")
    assert stats["crsp_deferred_month_outranked"] == 1, dict(stats)


# ---------------------------------------------------------------------------
# the acquisition layer, which had no test of any kind until REV-012 because
# four of its five modules called sys.exit in the module body and could not be
# imported without a WRDS subscription
# ---------------------------------------------------------------------------

WRDS_MODULES = ("src/fetch/fetch_returns.py", "src/fetch/fetch_universe.py",
                "src/fetch/fetch_segments.py",
                "src/fetch/fetch_pit_classification.py",
                "src/fetch/probe_wrds.py")


def _src(rel):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return io.open(os.path.join(root, *rel.split("/")), encoding="utf-8").read()


def test_every_wrds_module_can_be_imported_without_the_wrds_package():
    """`sys.exit` in a module body kills whatever imports the file.

    All five WRDS modules opened with `try: import wrds / except ImportError:
    sys.exit(...)`, so this suite could not import them on a machine without a
    subscription - which is every fresh clone, and is why not one of them had a
    test. The import moved to `download.wrds_module()`, called at the point of
    use, so the operator still gets the same message at the same moment and
    the modules are reachable from here.

    ALL FIVE, not the two the suite happens to import. The first version of
    this test iterated over the modules already imported at the top of this
    file and source-scanned exactly one of them - and re-inserting the removed
    guard into `fetch_segments.py` left the suite at 112/112. A regression test
    that covers the module where the regression is loudest, and none of the
    four where it is silent, is the shape this whole round is about.
    """
    assert callable(dl.wrds_module)
    for rel in WRDS_MODULES:
        src = _src(rel)
        assert not re.search(r"^\s*import wrds\s*$", src, re.M), (
            f"{rel}: a module-body `import wrds` is back, and with it the "
            f"sys.exit that makes this file unimportable on a clone")
        assert "wrds_module()" in src, (
            f"{rel}: nothing here asks for the wrds package at all - the "
            f"connection cannot be made and the operator gets no message")


# (call site, what must be called there, why it matters)
WIRED_GUARDS = (
    ("src/fetch/fetch_segments.py", "dl.refuse_overwrite(out, args.force)",
     "the segment extract is replaced with no trace"),
    ("src/fetch/fetch_universe.py", "dl.refuse_overwrite(out, args.force)",
     "the universe extract is replaced with no trace"),
    ("src/fetch/fetch_pit_classification.py", "dl.refuse_overwrite(out, force)",
     "the three pit extracts are replaced with no trace"),
    # THE CALL, NOT THE DEFINITION. `"_refuse_empty(df, out, q)"` is a
    # substring of `"def _refuse_empty(df, out, q):"`, so the bare form passed
    # with the call deleted - and the same anchor made the mutation sweep
    # report SKIP, which is how it was found. Leading newline and indent.
    ("src/fetch/fetch_returns.py", "\n    _refuse_empty(df, out, q)\n",
     "a zero-row whole-table extract is filed"),
    ("src/fetch/fetch_returns.py",
     "_refuse_empty(df, out, month_end_sql(arm, year, year, daily))",
     "a zero-row year is filed"),
    ("src/fetch/fetch_pit_classification.py", 'if where == "<<IMPOSSIBLE>>":',
     "an arm whose filter could not be built runs anyway"),
    ("src/segments/build_exhibit.py", "ll.refuse_partial(",
     "a partial extract regenerates the committed exhibit"),
    ("src/segments/label_landscape.py", "refuse_partial(df,",
     "a partial extract regenerates the committed label landscape"),
    ("src/segments/validate_cell_map.py", "ll.refuse_partial(",
     "a partial extract regenerates the committed cell-map validation"),
    ("src/study/build_network_signal.py",
     "_icio_inputs(args.edition, loaded_years)",
     "the signal panel declares inputs it never opened"),
)


def test_every_guard_this_round_added_is_wired_into_its_caller():
    """A guard is a call site, and every test of one tested the helper.

    REV-012 added `refuse_overwrite`, `_refuse_empty`, `refuse_partial`,
    `vouched` and `_icio_inputs`, and wrote a test for each of them - against
    the FUNCTION. An audit deleted all five call sites at once and the suite
    reported 112/112, so nothing measured the wiring that makes any of them do
    anything. Two of the guards had in fact been wired into all but one of the
    sites they name, which is how that was found.

    THIS IS A TEXT CHECK AND IT IS SAID RATHER THAN LEFT TO BE DISCOVERED. The
    call paths run inside `main()` against a live WRDS session or a 79 MB
    panel, and this repository has neither in its test environment. Matching
    the call as a string catches a deletion and a rename; it does not catch a
    call made under a condition that is never true. It is the floor, not the
    coverage.
    """
    for rel, needle, why in WIRED_GUARDS:
        assert needle in _src(rel), (
            f"{rel} no longer calls `{needle}` - {why}. The helper's own test "
            f"still passes, which is the point of this one.")


def test_a_degenerate_bootstrap_block_is_refused():
    """A mean block of 1 is an i.i.d. bootstrap, and this module says so.

    `break_test.py`'s docstring argues that the coefficient series is
    autocorrelated enough that an i.i.d. bootstrap "would be wrong", and then
    took `--block 1` without a word.

    THE FIRST VERSION OF THIS GUARD WAS WRONG ABOUT WHY. It refused
    `--block <= --nw-lag`, quoting the flag's own help - "must exceed the
    Newey-West lag the coefficients are summarised with". That help text is
    false FOR THIS MODULE: `monthly_series` calls `fama_macbeth` one month at
    a time, and its own docstring says the standard error of a one-month fit
    "is meaningless and unused". `--nw-lag` has no effect on the series being
    resampled at all, so the guard refused legitimate configurations
    (`--nw-lag 6` against the default block of 6) for a reason that does not
    apply. A documented constraint that is not checked is a comment; a
    documented constraint that is not TRUE is worse, and the check written to
    enforce it is how it was found. REV-012.

    Driven through the real entry point rather than the function, because the
    guard's whole point is that it fires before anything else does - it sits
    above the input-file checks, so this runs with no panel on disk.
    """
    out = subprocess.run(
        [sys.executable, os.path.join(config.HERE, "src", "study",
                                      "break_test.py"),
         "--block", "1", "--draws", "1"],
        capture_output=True, text=True, cwd=config.HERE, timeout=120)
    assert out.returncode != 0, (
        "break_test.py accepted a mean block of 1 and exited 0. A block of 1 "
        "is an i.i.d. bootstrap, which this module's own docstring says would "
        "be the wrong null for an autocorrelated series.")
    said = (out.stdout + out.stderr)
    # NOT `"--block" in said`. argparse prints every optional in its usage
    # line on ANY parse error, so that assertion passes for the wrong reason
    # the moment some other argument becomes invalid - a case this suite has
    # already had once. Matched on a phrase only this refusal emits. REV-012.
    assert "i.i.d. bootstrap" in said, (
        f"it refused, but not for this reason: {said[:400]!r}")


def test_every_argument_parser_refuses_prefix_abbreviation():
    """`--u` must not silently mean `--update`, in any module.

    `check_repo.py` carries the entry that names this: a documented command
    was written with an abbreviated flag, argparse matched it to a longer one
    by prefix, and the command did something other than what it said. That
    parser was given `allow_abbrev=False`; the other twenty-four in the
    repository were not, so the rule held at one site and nowhere else - REV-012 section
    9's shape, one more time. `build_edges.py` is the sharp case: it declares
    both `--year` and `--years`, so `--year 2010` is unambiguous only because
    the exact match wins, and any future third flag beginning `--year` makes
    it ambiguous again.

    A text check, deliberately: constructing every parser here would import
    every module, and several open a WRDS session or a 79 MB panel at import
    time. Matching the constructor catches a new parser written without the
    flag, which is the failure mode. REV-012.
    """
    import glob
    src_root = os.path.join(config.HERE, "src")
    bad = []
    for fp in sorted(glob.glob(os.path.join(src_root, "**", "*.py"),
                               recursive=True)):
        text = open(fp, encoding="utf-8").read()
        for m in re.finditer(r"argparse\.ArgumentParser\(", text):
            tail = text[m.end():m.end() + 400]
            depth, close = 1, None
            for i, ch in enumerate(tail):
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        close = i
                        break
            args = tail[:close] if close is not None else tail
            if "allow_abbrev=False" not in args:
                bad.append(os.path.relpath(fp, config.HERE))
    assert not bad, (
        f"{len(bad)} ArgumentParser(s) allow prefix abbreviation: "
        f"{', '.join(sorted(set(bad)))}. Pass allow_abbrev=False - `--u` "
        f"matching `--update` is a defect this repository has already had, "
        f"and `build_edges.py` declares both --year and --years.")


def test_an_unverifiable_download_is_refused_whatever_the_encoding():
    """DEF-038's rule, and the clause that exempted a body from it.

    Two things can vouch for a download: a Content-Length, which urllib3
    enforces on the raw stream, or a strong structural check. The refusal was
    written `not total and not encoded and not strong` - so a response with NO
    Content-Length and a re-encoded body (chunked plus gzip, an ordinary
    server configuration) skipped it entirely, and for a `.txt` or `.csv`, for
    which `_verify_shape` has no check, nothing vouched for the bytes at any
    level. They were then filed, hashed, and skipped forever after because the
    hash matches its own record.
    """
    assert dl.vouched(1024, False), "a Content-Length is evidence"
    assert dl.vouched(0, True), "a strong structural check is evidence"
    assert dl.vouched(1024, True)
    assert not dl.vouched(0, False), (
        "no length and no structural check is no evidence, and the encoding "
        "of the body does not change that")


def test_a_zero_row_extract_is_refused_rather_than_filed():
    """It would be filed, hashed, manifested, and skipped forever after.

    `_skip_if_filed` returns the recorded row count, and `0` is not `None`, so
    a zero-row year is never re-extracted: a valid hash row in
    manifest_raw_wrds_returns.csv for a file with no data in it, and a year
    silently absent from a panel that reports its own coverage.
    """
    class _DF:
        def __init__(self, n):
            self.n = n

        def __len__(self):
            return self.n

    fr._refuse_empty(_DF(3), "/tmp/x.csv.gz", "SELECT 1")      # returns
    try:
        fr._refuse_empty(_DF(0), "/tmp/x.csv.gz", "SELECT 1")
    except SystemExit as exc:
        assert "0 rows" in str(exc), str(exc)
    else:
        raise AssertionError("an empty extract was accepted")


def test_a_filed_extract_is_not_replaced_without_being_asked():
    """DEF-006's immutability rule, in the two scripts that never got it.

    `fetch_segments.py` and `fetch_universe.py` overwrote a filed extract and
    rewrote the manifest to match in the same breath, so the replacement left
    no trace: same name, new bytes, new hash, new row. `data/` is git-ignored,
    so the recorded hash is the only thing a reader can check.
    """
    # NO PRIOR STATE, AND NO DELETION EITHER. This test asserts an ABSENCE and
    # then creates the thing it asserted absent, so the fixture left behind by
    # one run made the next one fail: it passed once, which is one fewer run
    # than "it passed" usually means. The first fix swept the directory - and
    # `shutil.rmtree` is a no-op on a mount that refuses unlink, which is what
    # this repository is actually stored on, so it passed once there too. The
    # absence is asserted on a path the test never writes; the file it does
    # write is overwritten every run. Neither depends on being able to delete.
    d = _tmp("refuse_overwrite")
    os.makedirs(d, exist_ok=True)
    dl.refuse_overwrite(os.path.join(d, "never_written.csv.gz"))
    p = os.path.join(d, "universe.csv.gz")
    with open(p, "wb") as fh:
        fh.write(b"filed")
    with open(p + ".meta.json", "w", encoding="utf-8") as fh:
        json.dump({"sha256": "abc123def456", "bytes": 5}, fh)
    try:
        dl.refuse_overwrite(p)
    except SystemExit as exc:
        assert "abc123def456"[:16] in str(exc), str(exc)
    else:
        raise AssertionError("a filed extract was silently replaced")
    dl.refuse_overwrite(p, force=True)           # asked for, and allowed


def test_a_filter_column_that_cannot_be_read_refuses_the_arm():
    """Two ways of not knowing, and only one of them was refused.

    An empty intersection between the arm's values and the acceptable ones
    already `fail()`s. A column whose DISTINCT query raises was printed and the
    clause dropped, so the arm ran a different query from the one it was asked
    for and the run exited 0. This module's own comment says what dropping
    `consol = 'C'` costs: two to three duplicate rows per firm-year.
    """
    class _DB:
        def __init__(self, ok):
            self.ok = ok

        def raw_sql(self, q):
            col = q.split("DISTINCT ")[1].split(" ")[0]
            if col not in self.ok:
                raise RuntimeError("permission denied")
            return {col: self.ok[col]}

    got = []
    where = fpc.build_filter(_DB({"consol": ["C", "D"]}), "comp", "funda",
                             {"consol": ["C"]}, got.append)
    assert where == "consol = 'C'" and not got, (where, got)

    got = []
    where = fpc.build_filter(_DB({}), "comp", "funda", {"consol": ["C"]},
                             got.append)
    assert where == "<<IMPOSSIBLE>>", where
    assert got and "could not be read" in got[0], got


def test_the_segment_coverage_gate_runs_where_the_extract_is_read():
    """DEF-013 ran at acquisition and nowhere else.

    `fetch_segments.py` refuses to FILE an extract whose history starts after
    1990 or which carries under 20,000 firms. Nothing applied that test to the
    file on disk, and `build_exhibit.py` OVERWRITES a committed exhibit from
    it: on a 920-row synthetic extract it wrote both artefacts and reported
    "Cayman passes Japan 2004" with no warning.
    """
    import pandas as pd
    small = pd.DataFrame({"gvkey": [f"{i:06d}" for i in range(50)],
                          "datadate": ["2015-12-31"] * 50})
    probs = sll.coverage_problems(small)
    assert len(probs) == 2, probs
    assert any("history starts in 2015" in x for x in probs), probs
    assert any("only 50 firms" in x for x in probs), probs

    full = pd.DataFrame({"gvkey": [f"{i:06d}" for i in range(25_000)],
                         "datadate": ["1976-12-31"] * 25_000})
    assert sll.coverage_problems(full) == [], sll.coverage_problems(full)


def test_a_credential_survives_a_nul_run_and_a_stray_byte():
    """The two ways a file could still hide from check [1] after REV-011.

    REV-011 replaced two wrong heuristics with a measurement - decode three
    ways, keep the most printable - taken over the first 4,096 bytes. Nothing
    printable survives any decoding of 4,096 NULs, so all three candidates
    score 0.0 and the tie falls to the encoding tried first. And the BOM table
    above it decoded STRICTLY, so a UTF-8 BOM plus one invalid byte raised,
    `read_text` caught it, and the file left every content scan with nothing
    printed.
    """
    token = "PG" + "PASSWORD=hunter2swordfish\n"
    behind_nuls = b"\x00" * 5000 + token.encode("utf-16-le")
    assert token.strip() in cr.decode(behind_nuls), (
        "a UTF-16 transcript behind a NUL run longer than the old 4 KiB "
        "window decoded as UTF-8, which leaves every keyword split by NULs "
        "and no content rule able to match it")
    bom_and_junk = (codecs.BOM_UTF8 + token.encode("utf-8")
                    + b"a stray byte: \xff\n")
    assert token.strip() in cr.decode(bom_and_junk), (
        "one invalid byte after a BOM raised inside decode(), and read_text "
        "turned that into None - the file removed from every content scan in "
        "the gate with nothing printed")


EXPECTED_TESTS = 116



def test_the_estimators_recover_answers_planted_in_synthetic_data():
    """The known-answer half of tests/verify_estimators.py, in the gate.

    `verify_estimators.py` is a documented command and a step of
    `run_study.ps1`, but its cross-checks need the two derived panels and a
    clean clone has neither - so on the machine of anyone reproducing this
    from GitHub, the strongest control in the repository would never run. The
    synthetic cases need nothing: they generate their own data with a truth
    chosen in advance. Those run here, on every gate, on every machine.
    REV-013.
    """
    sys.path.insert(0, os.path.join(config.HERE, "tests"))
    import verify_estimators as ve
    cases = ve.known_answer_cases()
    assert len(cases) >= 6, f"expected at least six cases, got {len(cases)}"
    bad = [c for c in cases if not c["pass"]]
    assert not bad, ("known-answer case(s) failed: "
                     + "; ".join(c["case"] for c in bad))

if __name__ == "__main__":
    fns = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_")]
    # Two counts, and they have to agree with each other AND with the constant.
    # `globals()` is what actually runs; the source scan is what the file
    # CONTAINS. A hard constant alone does not close the hole it was added for:
    # a test appended below this block is absent from globals(), so the
    # collected count is unchanged and the equality still holds. Only the
    # source count notices. Verified by appending a failing test below and
    # watching the first version report 28/28, exit 0.
    # Any indentation, not column 0: a `def test_` nested inside a class or a
    # helper is defined in the file, is never collected by a globals() scan,
    # and a column-anchored regex could not tell the difference.
    src = io.open(__file__, encoding="utf-8").read()
    declared = len(re.findall(r"^\s*def (test_\w+)", src, re.M))
    if declared > len(fns):
        print(f"  FAIL  {declared} tests are defined in this file but only "
              f"{len(fns)} were collected. A test defined AFTER the __main__ "
              f"block, or nested inside a class or a function, is never "
              f"collected by a globals() scan - move it to module level, above "
              f"this block.")
        sys.exit(1)
    if declared < len(fns):
        print(f"  FAIL  {len(fns)} tests were collected but only {declared} "
              f"are defined with `def` in this file. Something is creating a "
              f"test_* name dynamically - a lambda, an exec, or an import - "
              f"and a reader of the source cannot see it.")
        sys.exit(1)
    if len(fns) != EXPECTED_TESTS:
        print(f"  FAIL  collected {len(fns)} tests, expected {EXPECTED_TESTS}. "
              f"Update EXPECTED_TESTS deliberately when adding or removing one.")
        sys.exit(1)
    failed = 0
    for name, fn in fns:
        try:
            fn()
            print(f"  PASS  {name}")
        except BaseException as exc:            # noqa: BLE001
            # BaseException, not Exception. A bare sys.exit(0) inside a test
            # raises SystemExit, which Exception does not catch: the runner
            # aborted after four tests, printed no summary, and exited 0.
            failed += 1
            print(f"  FAIL  {name}: {type(exc).__name__}: {exc}")
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
