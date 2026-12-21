# Data

Raw and processed data are **never committed** — see `.gitignore`.
This folder only documents where data lives and where it came from.

## Layout

- `data/raw/openaq/` — cached OpenAQ API responses + daily PM2.5 extracts (Parquet)
  - One file per city: `{city}_pm25_daily.parquet`
    (Delhi, Mumbai, Bengaluru, Chennai, Kolkata, Hyderabad, Pune, Ahmedabad)
  - Built by `src/collect_openaq.py` (Day 1 Delhi-only, Day 2 all 8 cities)
- `data/raw/weather/` — Open-Meteo archive daily weather, one file per city:
  `{city}_weather_daily.parquet`, built by `src/collect_weather.py`
- `data/raw/firms/` — NASA FIRMS VIIRS fire daily aggregates:
  `punjab_haryana_fires_daily.parquet`, built by `src/collect_firms.py`
- `data/raw/zenodo/` — fallback harmonised CPCB CSV (2015–2024), if used
- `data/processed/city_day.parquet` — one row per city per day (built by `src/clean.py`, Day 3)

## Known trap

OpenAQ has almost no CPCB data from **Nov 2022 – Feb 2025**. If Delhi looks
gappy in that window, that is a source gap, not a bug in the fetch script.
The Zenodo harmonised dataset is the fallback — record its exact file
version/date here if you use it.

## Open-Meteo — daily-variable limit (found by testing, Day 2)

The archive daily API only has these daily variables — do **not** ask for
`temperature_2m_mean`, `relative_humidity_2m_mean`, `dew_point_2m_mean`
or `surface_pressure_mean`; they do not exist for daily archive data.

A request for 5 days × 8 variables from this shared IP returned:
`{"error": true, "reason": "Daily API request limit exceeded. Please try again tomorrow."}`
while 1–2 variables over a year worked fine. So `collect_weather.py`
fetches in yearly chunks, at most 6 daily variables per request,
sleeps 2 s between requests, retries a rate-limit error, and saves
after each city-year.

## FIRMS — key step

NASA FIRMS needs a free MAP_KEY. Get one at
https://firms.modaps.eosdis.nasa.gov/api/map_key/
and put it in your **local `.env` only** (never on GitHub):
`FIRMS_MAP_KEY=your-key-here`
`src/collect_firms.py` refuses to run without it and prints this
same instruction. Default run is 2024-01-01 → today, in 5-day
windows, source VIIRS_NOAA20_NRT (Suomi NPP delivery ceased
2 Nov 2026 — use NOAA-20/21 for recent dates).

## Sources

- OpenAQ v3 API — CPCB stations via OpenAQ. Free API key required.
- Open-Meteo archive + forecast APIs — no key needed.
- NASA FIRMS — free MAP_KEY required.
- CPCB AQI bands / NAAQS thresholds: read from CPCB at build time and cite
  the page here. Do not hard-code bands from memory.
