# Data quality

## Day 2 — full fetch complete (2026-12-21/22)

Arpit ran all three fetches in VS Code. Raw files are git-ignored and
stay on his laptop only; counts below are from the saved parquets.

### OpenAQ PM2.5 — 185,317 rows, 8 cities

| City | Rows |
| --- | ---: |
| Delhi | 73,605 |
| Mumbai | 35,149 |
| Kolkata | 17,332 |
| Bengaluru | 13,917 |
| Hyderabad | 12,827 |
| Ahmedabad | 12,364 |
| Pune | 10,952 |
| Chennai | 9,171 |
| **Total** | **185,317** |

Delhi alone was 73,542 rows on Day 1 (2019-01-01 → 2026-12-19);
the Day 2 run added 63 rows for the two new days.

### Weather (Open-Meteo) — 23,296 rows

2,912 rows per city × 8 cities, 2019-01-01 → 2026-12-21, no gaps.
12 daily variables per city-day.

### FIRMS fires (Punjab+Haryana) — 1,036 daily rows, 171,179 fires

First run used `VIIRS_NOAA20_NRT` only: 82 daily rows, 11,805 fires,
2026-10-01 → 2026-12-21. NRT covers roughly the last ~2 months only.
The SP backfill (`VIIRS_NOAA20_SP`, 2024-01-01 → 2026-09-30) was
merged in with `merge_with_existing()` in `collect_firms.py`
(commit `b8a2c89d`), giving the full range
2024-01-01 → 2026-12-21: **1,036 daily rows, 171,179 fires**.
That added 954 fire-days, including the Oct–Nov 2024 and 2025
stubble-burning seasons.

## Day 3 — cleaned table (2026-12-23)

`python -m src.clean` (commit `6198ad1c`) merged the three sources
into `data/processed/city_day.parquet`: one row per city per day,
full calendar 2019-01-01 → 2026-12-21.

- **Saved: 23,296 rows** (8 cities × 2,912 days), exactly as expected.
- PM2.5 is the **median** across a city's sensors for that day
  (not the mean, so one faulty sensor cannot drag a city up).
  `pm25_mean` and `n_sensors` are kept alongside it.
- **Bad values dropped: 97 in total** — PM2.5 < 0 or > 2,000 µg/m³.
  Delhi 40, Mumbai 12, Bengaluru 12, Kolkata 12, Ahmedabad 10,
  Chennai 8, Pune 3, Hyderabad 0.
- Fires are blank before 2024-01-01 (unknown, not 0). From 2024
  onward a day with no fire row means 0 fires.

### PM2.5 coverage in the cleaned table

Overall: **77.5%** of city-days have a PM2.5 value.

| City | PM2.5 present |
| --- | ---: |
| Mumbai | 96.9% |
| Delhi | 96.5% |
| Hyderabad | 95.0% |
| Kolkata | 79.8% |
| Chennai | 75.0% |
| Bengaluru | 68.9% |
| Ahmedabad | 57.9% |
| Pune | 50.3% |

### Missing PM2.5 by year (all cities)

| Year | Missing |
| --- | ---: |
| 2019 | 31.4% |
| 2020 | 6.4% |
| 2021 | 17.1% |
| 2022 | 31.3% |
| 2023 | 54.6% |
| 2024 | 31.9% |
| 2025 | 4.5% |
| 2026 | 2.1% |

### The Nov 2022 – Feb 2025 OpenAQ gap, and the Zenodo fallback

The gap is real and visible above: 2023 is the worst year
(54.6% missing), 2024 is 31.9% missing. It is a source gap in
OpenAQ/CPCB data, not a bug in the fetch — the same gap was
already present in the Day 1 Delhi-only fetch (2023: 321 rows,
2024: 587 rows, vs 15,476 in 2025).

**Decision (2026-12-23): DO NOT use Zenodo — train with the gap as-is.**

Trial: Zenodo only for Delhi first, checked with
`src/validate_zenodo_delhi.py` (commit `54e64175`).
Dataset: Pandey et al., Zenodo 23411316, v4,
"Air Quality Index (AQI) and Pollutant Dataset for 26 Indian
Cities (2015-2024)", file `India_AQI_Integrated_Final.csv`.
Zenodo Delhi covers 2015-01-01 → 2024-12-31; daily medians
2023: 365/365 days, 2024: 366/366 days. 2022 is broken in
Zenodo (1 date, 0 PM2.5 values) — do not use it for 2022.

Validation on **1,727 overlapping days** where both Zenodo
and OpenAQ have Delhi PM2.5:
- Correlation: **0.599**
- MAE (Zenodo vs OpenAQ): **39.2 µg/m³** (rule of thumb was < 20)
- Mean bias (Zenodo − OpenAQ): **+4.0 µg/m³**

So Zenodo roughly follows the trend but is off by ~39 µg/m³
on a typical day — too noisy to fill specific missing days.
It would only have filled 51 Delhi days anyway (46 in 2023,
5 in 2024): Delhi's 2023–2024 gap is much smaller than the
all-city average. Do not extend Zenodo to the other cities.

Consequence: the model trains with the gap as-is. 2025–2026
(the most recent, most complete years) are nearly complete,
but the model sees far fewer 2023–2024 examples, including
two stubble-burning seasons.

Pune (50.3%) and Ahmedabad (57.9%) are weak across the whole
period, not just in the gap years — likely fewer/later-starting
sensors there. That is a separate coverage issue from the
2023–2024 gap, and the Zenodo dataset may or may not help there.
