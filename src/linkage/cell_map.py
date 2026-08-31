"""
Map a firm to an ICIO cell: (country, industry).

TWO GRIDS, and the difference is not a typo. The ICIO MATRIX is 81 x 50 =
4,050, because ICIO models 80 economies plus one Rest-of-World row. The FIRM
grid is 80 x 50 = 4,000: ROW is a single undifferentiated cell and a linkage
signal cannot say anything about a firm placed there, so those firms are
counted and excluded rather than pooled. `audit()` below reports the matrix
denominator; `apply_cell_map.py` reports the firm one. Both are published and
both are labelled.

This module is where the arbitrary choices live, so it is built to make them
visible rather than convenient. Three principles:

1. **Vendor-determined mappings carry no judgement and are data, not code.**
   The ISIC Rev.4 ranges for all 50 ICIO industries come from the OECD readme's
   Area_Activities sheet and sit in `reference/icio_industries.csv`. Nothing here
   invents them.

2. **Every judgement is tagged and counted.** A mapping returns not just a cell
   but a `basis` saying how it was reached, so the study can report what share of
   firms were placed by rule, by fallback, or by a decision I made.

3. **Two independent routes into industry** were the plan, NAICS and SIC, with
   their disagreement rate as the sensitivity measure - because a crosswalk
   nobody disagrees with is a crosswalk nobody has checked. ONLY NAICS EXISTS
   TODAY. The intended second route through the two US Census files turned out
   to be the same table column-swapped (DEF-017), so its "100% agreement" is a
   tautology and is labelled as one. Read the Status section before quoting any
   sensitivity number from this module.

The country problem, which is bigger than it looks
--------------------------------------------------
ICIO has 81 entries: 80 economies plus Rest of the World. Compustat's country of
incorporation is not the same question. Two failure modes:

**Incorporation havens.** The Cayman Islands, Bermuda, the British Virgin
Islands, Jersey and Guernsey are not ICIO economies and never will be - no
economy of that size produces the output attributed to firms registered there.
Mapping on incorporation sends every Cayman-registered Chinese technology firm to
ROW, which is not a rounding error: it is a systematic reassignment of one of the
largest groups in the emerging-market universe. RETRACTED CLAIM, kept visible: an earlier version of this paragraph said the
probe found `Cayman Islands` in more segment rows than Japan or Germany. That was
false - it came from the wrong table (DEF-013/DEF-014). On the full record Japan
7,465, Germany 6,603, Cayman 3,782. What IS true is the trend: Cayman goes from
absent before 1998 to rank 12 in 2010-2026. And the rule below does not rest on
label counts at all - it rests on 5,309 haven-registered firms measured directly
in the universe extract.

So for a haven, incorporation is discarded and the HEADQUARTERS country is used
- headquarters only. An exchange fallback existed and was deleted in DEF-015,
after segment data showed it assigned countries the firms' own revenue
disclosures contradict. A haven with no usable headquarters goes to ROW tagged
`haven_unresolved` and is counted there. This paragraph described the deleted
fallback as current through three separate corrections before this one, which is
itself the argument for DEF-033's rule: derive an aggregate from the branches
rather than restating them in prose that can drift.

**Genuine absences.** Qatar, Kuwait, Oman, Bahrain, Sri Lanka, Kenya and others
are real economies with real exchanges and no ICIO entry. Those firms belong in
ROW honestly - but ROW is a single undifferentiated cell, so an L1 signal cannot
say anything about them. They must be counted and, most likely, excluded from the
study universe rather than silently pooled. `ROW` is therefore a tagged outcome,
never a default that passes unnoticed.

Status
------
Country mapping and the NAICS route are both implemented and testable.
`build_industry_map.py` builds NAICS 2017 -> ISIC Rev.4 -> ICIO from the US
Census concordance into `reference/naics_to_icio.csv`, and `apply_cell_map.py`
consumes it: 61.5% of firms receive an ICIO industry, 60.0% a full cell.

The SIC route is NOT built, and until it is, the "two independent routes"
sensitivity measure described above does not exist. What stands in for it is the
GICS cross-check in `apply_cell_map.py` - weaker, because its plausible-set
table was revised after seeing the contradictions it produced (DEF-021), and
because an audit showed it cannot detect a permutation of the transport
industries at all. Read it as a regression tripwire, not as validation.
"""

from __future__ import annotations

import csv
import os
import re
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE = os.path.join(HERE, "reference")


# ---------------------------------------------------------------------------
# reference data, loaded from the vendor's own tables
# ---------------------------------------------------------------------------

def load_countries():
    path = os.path.join(REFERENCE, "icio_countries.csv")
    with open(path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    return {r["iso3"]: r["name"] for r in rows}


def _expand_isic(spec):
    """'10, 11, 12' -> {'10','11','12'};  '302 to 309' -> {'302'..'309'}."""
    out = set()
    for part in re.split(r",\s*", str(spec).strip()):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\d+)\s+to\s+(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            width = len(m.group(1))
            out.update(str(v).zfill(width) for v in range(a, b + 1))
        else:
            out.add(part)
    return out


def load_industries(path=None):
    """Return (by_code, isic_index).

    `path` exists so the collision guard below can be TESTED. It had no test
    for it - the one named after it called this function and asserted nothing,
    so deleting the `raise` left the suite green (DEF-076).

    `isic_index` maps an ISIC string to the ICIO industry. Longer ISIC codes are
    matched first, because C24A is '241, 2431' while C20 is '20' - a 4-digit
    code must not be truncated into its division before the specific rule is
    tried.
    """
    path = path or os.path.join(REFERENCE, "icio_industries.csv")
    with open(path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    by_code, isic_index = {}, {}
    for r in rows:
        by_code[r["icio_industry"]] = r
        for code in _expand_isic(r["isic_rev4"]):
            if code in isic_index and isic_index[code] != r["icio_industry"]:
                raise ValueError(f"ISIC {code} claimed by both "
                                 f"{isic_index[code]} and {r['icio_industry']}")
            isic_index[code] = r["icio_industry"]
    return by_code, isic_index


# ---------------------------------------------------------------------------
# country
# ---------------------------------------------------------------------------

# Registered here, operating elsewhere. Incorporation is not economic location
# for these, and treating it as such would put a large slice of the
# emerging-market universe into ROW.
INCORPORATION_HAVENS = {
    "CYM",  # Cayman Islands
    "BMU",  # Bermuda
    "VGB",  # British Virgin Islands
    "JEY", "GGY", "IMN",  # Jersey, Guernsey, Isle of Man
    "LIE",  # Liechtenstein
    "MHL",  # Marshall Islands - shipping
    "PAN",  # Panama - shipping
    "CUW", "ANT",  # Curacao, Netherlands Antilles
    "GIB", "BHS", "BRB",
    # Added after an audit asked why two Greek-run tanker owners with identical
    # operations landed in different ICIO cells on flag state alone. Liberia is
    # the third flag-of-convenience register alongside Panama and the Marshall
    # Islands, both already here; Mauritius is the standard India-inbound
    # holding jurisdiction. The rest are the remaining registries that appear in
    # the universe extract and are not ICIO economies. DEF-032.
    "LBR",                      # flag of convenience, shipping
    "MUS",                      # India-inbound holding
    "SYC", "BLZ", "ABW", "TCA", "VUT", "KNA", "ATG", "VCT", "COK", "WSM",
}

# ICIO DOES model these, so they are not havens by the rule above - they have
# real production and their own cells. They are also where the 1997-2016
# inversion wave went. A firm incorporated here whose headquarters is somewhere
# else keeps its incorporation cell and gains a label, so the population is
# countable rather than invisible. See DEF-031.
INVERSION_DESTINATIONS = {
    "IRL", "NLD", "CHE", "LUX", "GBR", "SGP", "HKG", "CYP", "MLT",
}

# Every basis on which map_country returns "ROW". Kept next to the function so
# that adding a branch and forgetting the aggregate is a visible omission rather
# than a silent undercount.
ROW_BASES = ("no_icio_entry", "haven_unresolved", "unresolved")

# Compustat country codes that are not ISO 3166-1 alpha-3, or that ICIO names
# differently. Kept explicit and short; anything not here is passed through.
COUNTRY_ALIASES = {
    "ROM": "ROU",   # Romania, pre-2002 code
    "ZAR": "COD",   # Zaire -> DR Congo
    "TMP": "TLS",
    "WBG": "PSE",
}


def map_country(incorporation=None, exchange=None, headquarters=None,
                countries=None):
    """Return (icio_country, basis).

    Preference order is deliberate and stated rather than implicit:
      1. incorporation, unless it is a haven
      2. for havens: headquarters ONLY. The exchange fallback was removed after
         segment data showed it assigns countries that receive no revenue
         (DEF-015).
      3. ROW for a real economy with no ICIO entry
      4. ROW, unresolved, when nothing usable was supplied
    """
    countries = countries or load_countries()

    # pandas hands this function numpy.nan for a missing field, and nan is
    # TRUTHY. `if not c` therefore let it through, `str(nan).upper()` became the
    # string "NAN", and every firm with no country of incorporation was returned
    # as ("ROW", "no_icio_entry") - a confident, specific, false claim that the
    # firm belongs to a real economy ICIO does not model. It also made three
    # basis labels unreachable in production, so `unresolved` would have read
    # zero forever. `fetch_universe` LEFT-joins securities to companies, so any
    # gvkey without a company row lands here. See DEF-030.
    MISSING = {"", "NAN", "NONE", "NA", "N/A", "NULL", "NAT", "-", ".",
               "<NA>"}      # pandas nullable dtypes stringify to this

    def norm(c):
        if c is None:
            return None
        c = str(c).strip().upper()
        if c in MISSING or c != c:            # c != c catches float('nan')
            return None
        return COUNTRY_ALIASES.get(c, c)

    inc, exc, hq = norm(incorporation), norm(exchange), norm(headquarters)

    if inc and inc in INCORPORATION_HAVENS:
        # HEADQUARTERS BEFORE EXCHANGE, and the order is not cosmetic. 37.8% of
        # haven-incorporated firms have a headquarters country different from
        # their listing country, and the dominant pattern is CHN -> HKG (826
        # firms) and CHN -> USA (201). Preferring the exchange would place over
        # a thousand mainland-Chinese operating companies in Hong Kong's or the
        # United States' ICIO cell, attributing Chinese production-network
        # exposure to the wrong economy. For a study about economic linkage that
        # is not a tie-break, it is the answer. See DEF-012.
        if hq and hq in countries:
            return hq, "haven_override_headquarters"
        # NO EXCHANGE FALLBACK FOR HAVENS. Segment data settled this: of the 87
        # haven firms assigned by exchange that report named revenue, the median
        # share of revenue in the assigned country is 0.0% and it is the largest
        # market for only 26.4% - against 97.6% and 67.2% for the headquarters
        # branch. Assigning a country the firm's own disclosures contradict is
        # worse than admitting the country is unknown, because ROW is at least
        # honest and can be excluded. See DEF-015.
        return "ROW", "haven_unresolved"

    if inc and inc in countries:
        # An inversion destination that ICIO DOES model gets its incorporation
        # country - correctly, because Ireland and Switzerland have real
        # production and overriding them would be worse than the disease. But
        # Medtronic, Eaton, Accenture, Johnson Controls, Aon, Seagate, Allergan
        # and Perrigo are all IRL-incorporated with a headquarters elsewhere,
        # and under the plain `incorporation` label - the most confident in the
        # taxonomy - they were indistinguishable from a genuinely Irish firm.
        # The rule the module docstring states is "incorporation is not economic
        # location for these"; the rule the code implemented was "haven AND not
        # in ICIO", which is a coverage test, not an economic one.
        #
        # So the assignment is unchanged and the label is not: these are TAGGED
        # so the study can count them and, if it chooses, exclude them. Counting
        # something is not the same as guessing about it. See DEF-031.
        if (inc in INVERSION_DESTINATIONS and hq and hq in countries
                and hq != inc):
            return inc, "incorporation_hq_elsewhere"
        return inc, "incorporation"
    if inc:
        return "ROW", "no_icio_entry"
    for cand, why in ((hq, "headquarters"), (exc, "exchange")):
        if cand and cand in countries:
            return cand, why
    return "ROW", "unresolved"


# ---------------------------------------------------------------------------
# industry
# ---------------------------------------------------------------------------

def map_industry_from_isic(isic, isic_index=None):
    """Return (icio_industry, basis) for an ISIC Rev.4 code.

    Tries the most specific code first: C24A is defined at 3 and 4 digits while
    its parent division 24 is split between C24A and C24B, so truncating to the
    division before trying the specific rule would silently mis-assign every
    metals producer.
    """
    if isic_index is None:
        _, isic_index = load_industries()
    if isic is None:
        return None, "missing"
    s = re.sub(r"\D", "", str(isic))
    if not s:
        return None, "missing"
    for length in (4, 3, 2):
        if len(s) >= length and s[:length] in isic_index:
            return isic_index[s[:length]], f"isic{length}"
    if len(s) >= 2 and s[:2] == "24":
        # Division 24 exists only as C24A/C24B; a 2-digit 24 cannot be resolved.
        return None, "isic24_ambiguous"
    return None, "unmapped"


def audit(records, countries=None, isic_index=None):
    """Summarise how a set of firms was placed. Counts, not vibes."""
    countries = countries or load_countries()
    if isic_index is None:
        _, isic_index = load_industries()
    cb, ib = Counter(), Counter()
    cells = Counter()
    for r in records:
        c, cbasis = map_country(r.get("incorporation"), r.get("exchange"),
                                r.get("headquarters"), countries)
        i, ibasis = map_industry_from_isic(r.get("isic"), isic_index)
        cb[cbasis] += 1
        ib[ibasis] += 1
        if i:
            cells[f"{c}_{i}"] += 1
    n = len(records)
    return {
        "n_firms": n,
        "country_basis": dict(cb),
        "industry_basis": dict(ib),
        # map_country returns "ROW" from THREE branches. This summed one of
        # them and was published as the study's exclusion rate: after DEF-015
        # moved 609 firms into `haven_unresolved`, the reported figure
        # understated the real ROW population by 31% - 1,825 against a true 2,633. Derive it from the
        # branches rather than naming one. DEF-033.
        "share_row": sum(cb.get(k, 0) for k in ROW_BASES) / n if n else None,
        "row_basis_breakdown": {k: cb.get(k, 0) for k in ROW_BASES
                                if cb.get(k, 0)},
        # haven_override_exchange was removed in DEF-015; the key is gone, not
        # merely unused, so summing it would silently read 0 forever.
        "share_haven_override": cb.get("haven_override_headquarters", 0) / n if n else None,
        "share_industry_unmapped": (ib.get("unmapped", 0) + ib.get("missing", 0)
                                    + ib.get("isic24_ambiguous", 0)) / n if n else None,
        "n_cells_occupied": len(cells),
        # the MATRIX denominator, ROW included - see the module docstring.
        # apply_cell_map reports the FIRM denominator, which excludes ROW.
        "n_cells_possible_matrix": len(countries) * 50,
        "n_cells_possible_firm_grid": (len(countries) - 1) * 50,
    }


if __name__ == "__main__":
    countries = load_countries()
    by_code, isic_index = load_industries()
    print(f"ICIO dimensions: {len(countries)} countries x {len(by_code)} "
          f"industries = {len(countries) * len(by_code):,} cells")
    print(f"ISIC codes indexed: {len(isic_index)}")

    print("\nCountry mapping, worked examples")
    for label, kw in [
        ("US firm, US listed", dict(incorporation="USA", exchange="USA")),
        ("Chinese tech, Cayman-registered, HK listed",
         dict(incorporation="CYM", exchange="HKG")),
        ("Cayman-registered, nothing else known", dict(incorporation="CYM")),
        ("Qatari bank, Doha listed", dict(incorporation="QAT", exchange="QAT")),
        ("Romania, legacy code", dict(incorporation="ROM")),
        ("Bermuda shipping, no exchange", dict(incorporation="BMU")),
    ]:
        print(f"  {label:<45} -> {map_country(**kw, countries=countries)}")

    print("\nIndustry mapping, worked examples")
    for isic, why in [("0111", "wheat farming"), ("2410", "basic iron and steel"),
                      ("2420", "non-ferrous metals"), ("24", "division 24, split"),
                      ("6201", "computer programming"), ("64", "financial"),
                      ("3011", "shipbuilding"), ("3030", "aircraft"),
                      ("99", "extraterritorial")]:
        print(f"  ISIC {isic:<5} ({why:<24}) -> "
              f"{map_industry_from_isic(isic, isic_index)}")
