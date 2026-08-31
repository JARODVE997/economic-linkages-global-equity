# WRDS probe

> **RETRACTED READING.** The `top_region_labels` counts below come from
> `comp.wrds_segmerged`, which DEF-013 later showed is the CURRENT-ONLY
> copy: 2018-2026, 8,104 firms, not the fifty-year file. Any comparison
> drawn from them is about eight years of data. On the full 1976-2026
> record the label counts are Japan 7,465, Germany 6,603, Cayman 3,782 -
> see DEF-014. The figures are left in place because this file is the
> record of what the probe returned, not a corrected summary.

Run 2026-08-22T17:18:53 · wrds ?


## Verdict

Every required target is reachable.


Segments / L2 revenue-exposure layer: **available**.


Projected global daily extract: **~369,715,008 rows**, about **4.16 GB** gzipped, from 11,553,594 rows measured in 2015 across 32 years.


## Targets

| Target | Resolved to | Columns | Approx rows | Status |
|---|---|---|---|---|
| `security_daily_na` | `comp.secd` | 43 | 160,988,164 | ok |
| `security_daily_glb` | `comp.g_secd` | 54 | 314,267,598 | ok |
| `security_master_na` | `comp.security` | 16 | 75,772 | ok |
| `security_master_glb` | `comp.g_security` | 15 | 128,133 | ok |
| `company_na` | `comp.company` | 40 | 58,111 | ok |
| `company_glb` | `comp.g_company` | 39 | 83,563 | ok |
| `fundamentals_a_na` | `comp.funda` | 949 | 941,609 | ok |
| `fundamentals_a_glb` | `comp.g_funda` | 444 | 1,090,099 | ok |
| `fundamentals_q_na` | `comp.fundq` | 648 | 2,134,740 | ok |
| `fundamentals_q_glb` | `comp.g_fundq` | 381 | 4,111,627 | ok |
| `fx_daily` | `comp.exrt_dly` | 5 | 2,225,168 | ok |
| `index_constituents` | `comp.g_idxcst_his` | 5 | 23,723 | ok |
| `segments_merged` | `comp.wrds_segmerged` | 92 | 458,734 | ok |
| `segments_other` | `comp.seg_ann` | 7 | 39,483 | ok |
| `crsp_daily` | `crsp.dsf` | 20 | 107,682,104 | ok |
| `crsp_monthly` | `crsp.msf` | 21 | 5,153,763 | ok |
| `crsp_delist` | `crsp.dsedelist` | 19 | 38,872 | ok |
| `ccm_link` | `crsp.ccmxpf_linktable` | 9 | 92,711 | ok |
| `ff_factors` | `ff.factors_daily` | 6 | 26,274 | ok |

## Content probes


### `security_master_glb`

- **n_exchanges** — `[{'n_exchanges': 160}]`
- **n_issues** — `[{'n_issues': 132935}]`

### `security_daily_glb`

- **date_range** — `{'min': '1913-07-24', 'max': '2028-12-01', 'future_rows_flag': 'IMPOSSIBLE - rows dated after today'}`
- **rows_2015** — `[{'n': 11553594}]`  
  _one calendar year, used to project the full extract size_

### `security_daily_na`

- **date_range** — `{'min': '1983-12-30', 'max': '2027-11-12', 'future_rows_flag': 'IMPOSSIBLE - rows dated after today'}`

### `segments_merged`

- **rows_by_stype** — `[{'stype': 'GEOSEG', 'n': 222188}, {'stype': 'BUSSEG', 'n': 198179}, {'stype': 'OPSEG', 'n': 38017}, {'stype': 'STSEG', 'n': 585}]`  
  _GEOSEG is the geographic segment rows the L2 layer needs_
- **top_region_labels** — `[{'snms': 'United States', 'n': 56458}, {'snms': 'Europe', 'n': 8814}, {'snms': 'Canada', 'n': 8025}, {'snms': 'Other', 'n': 7457}, {'snms': 'China', 'n': 5827}, {'snms': 'United Kingdom', 'n': 5264}, {'snms': 'International', 'n': 5149}, {'snms': 'North America', 'n': 5079}, {'snms': 'Cayman Islands', 'n': 4988}, {'snms': 'Asia Pacific', 'n': 3811}, {'snms': 'Japan', 'n': 3618}, {'snms': 'Germany', 'n': 3483}, {'snms': 'Americas', 'n': 3397}, {'snms': 'Asia', 'n': 2942}, {'snms': 'Mexico', 'n': 2572}, {'snms': 'EMEA', 'n': 2487}, {'snms': 'Australia', 'n': 2315}, {'snms': 'Brazil', 'n': 2256}, {'snms': 'Latin America', 'n': 2245}, {'snms': 'Rest of World', 'n': 2086}, {'snms': 'Other Countries', 'n': 2051}, {'snms': "People's Republic of China", 'n': 1969}, {'snms': 'France', 'n': 1860}, {'snms': 'Foreign', 'n': 1808}, {'snms': 'Israel', 'n': 1694}]`  
  _free-text region labels; this is the crosswalk problem_

### `fx_daily`

- **n_rows** — `[{'n_rows': 2226580}]`

## Libraries visible to this account

287 libraries are visible. The roster itself is deliberately not published - it is a subscription fingerprint.
