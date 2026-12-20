# Data

Raw and processed data are **never committed** — see `.gitignore`.
This folder only documents where data lives and where it came from.

## Layout

- `data/raw/openaq/` — cached OpenAQ API responses + daily PM2.5 extracts (Parquet)
- `data/raw/weather/` — Open-Meteo ERA5 archive (training) / forecast API (live)
- `data/raw/firms/` — NASA FIRMS VIIRS fire CSVs (NOAA-20/NOAA-21, not Suomi NPP)
- `data/raw/zenodo/` — fallback harmonised CPCB CSV (2015–2024), if used
- `data/processed/city_day.parquet` — one row per city per day (built by `src/clean.py`, Day 3)

## Known trap

OpenAQ has almost no CPCB data from **Nov 2022 – Feb 2025**. If Delhi looks
gappy in that window, that is a source gap, not a bug in the fetch script.
The Zenodo harmonised dataset is the fallback — record its exact file
version/date here if you use it.

## Sources

- OpenAQ v3 API — CPCB stations via OpenAQ. Free API key required.
- Open-Meteo archive + forecast APIs — no key needed.
- NASA FIRMS — free MAP_KEY required.
- CPCB AQI bands / NAAQS thresholds: read from CPCB at build time and cite
  the page here. Do not hard-code bands from memory.
