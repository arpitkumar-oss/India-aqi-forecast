# Data quality

## Day 2 — scripts built, small tests done (2026-12-21)

The full Day 2 fetch has **NOT** been run yet. Only the scripts below
were built and tested on small samples. Arpit must run the full fetch
in VS Code — see the commands in the project README.

### What was built

- `src/collect_openaq.py` — generalised from Delhi-only to all 8 cities
  (Delhi, Mumbai, Bengaluru, Chennai, Kolkata, Hyderabad, Pune,
  Ahmedabad). One parquet per city:
  `data/raw/openaq/{city}_pm25_daily.parquet`. Delhi output is
  identical to Day 1 (same file, same columns, plus a `city` column).
  A failing sensor/city is skipped and the run continues.
- `src/collect_weather.py` — Open-Meteo Archive API, no key.
  Yearly chunks, max 6 daily variables per request, 2 s sleep between
  requests, retry on the rate-limit error, saves after each city-year.
  One parquet per city: `data/raw/weather/{city}_weather_daily.parquet`.
- `src/collect_firms.py` — NASA FIRMS Area API, Punjab+Haryana bbox
  73.8,27.6,77.8,32.6, 5-day windows, source VIIRS_NOAA20_NRT.
  Default 2024-01-01 → today. One row per date: fire_count,
  total_frp, mean_frp, high_confidence_count.
  Output: `data/raw/firms/punjab_haryana_fires_daily.parquet`.

### Small-test counts (verified 2026-12-21)

- **Weather, live:** Delhi, 2026-12-01 → 2026-12-19, 2 variables
  (temperature_2m_max, temperature_2m_min) → **19 rows**, dates
  2026-12-01 to 2026-12-19, columns date / temperature_2m_max /
  temperature_2m_min / city. No rate-limit error on this small request.
- **OpenAQ, synthetic:** `add_date_column` on 1,003 synthetic rows
  (2 pages of 1,000) → date column present, 1,003 rows. Pagination
  logic (`_has_more_pages`) tested: full page → more, short page → stop.
  No live OpenAQ test was possible — no key is available in this
  workspace, and Arpit's leaked key must be revoked, not reused.
- **FIRMS, synthetic:** 3-fire CSV over 2 dates → 2 daily rows,
  2024-10-15: 2 fires, total FRP 20.5, high-confidence 1.
  Mocked 2-window fetch worked (1 window with fires, 1 empty).
  Missing-key check: script exits with a clear message telling
  Arpit to get a free key at
  https://firms.modaps.eosdis.nasa.gov/api/map_key/ and put
  `FIRMS_MAP_KEY=` in his local `.env` only.
  No live FIRMS test was possible — Arpit does not have a key yet.

### Open-Meteo rate limit (observed)

A 5-day × 8-variable request from this shared IP returned
`{"error": true, "reason": "Daily API request limit exceeded.
Please try again tomorrow."}`, while 1–2 variables over a year
worked fine. That is why the script uses yearly chunks and at most
6 variables per request. If Arpit hits the same error on the full
run, he should wait and re-run — the script saves after each
city-year, so a re-run only needs the skipped chunks, and the
skipped chunks are printed at the end of each city.

### Still to run (Arpit, in VS Code)

1. `git pull` (get these Day 2 scripts)
2. `python -m src.collect_openaq` — all 8 cities, 2019 → today
3. `python -m src.collect_weather` — all 8 cities, 2019 → today
4. Get a FIRMS key first, put it in local `.env`, then
   `python -m src.collect_firms` — 2024 → today
5. Paste the per-city row counts back here, and they will be
   recorded in this file.

## Day 3

Fill this in on Day 3 after `src/clean.py` runs. Do not guess the numbers.

- Rows per city:
- Missing % per city / station / year:
- Dropped rows (PM2.5 < 0 or > 2,000 µg/m³) and why:
- The Nov 2022 – Feb 2025 OpenAQ gap, and the Zenodo fallback decision:
