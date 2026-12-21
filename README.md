# India AQI Forecast — 48-hour PM2.5 forecasting for 8 Indian cities

Forecast daily PM2.5 (µg/m³) **24 h and 48 h ahead** for Delhi, Mumbai,
Bengaluru, Chennai, Kolkata, Hyderabad, Pune and Ahmedabad, and show the
result on a dashboard with an API behind it.

This is a portfolio project for AI/ML internship applications (January 2027).
Delhi gets the deepest analysis; the other seven cities prove the model
generalises.

> **Status: Day 2 — fetch scripts built, full fetch not run yet.**
> Day 1 is done: Delhi, 73,542 rows from 99 sensors, 2019-01-01 → 2026-12-19.
> Day 2 scripts are in place (OpenAQ for all 8 cities, Open-Meteo weather,
> NASA FIRMS fires) and were tested on small samples — see
> `reports/data_quality.md` for the exact test counts. No model has been
> trained yet. No MAE/RMSE numbers exist yet, and none are claimed here.

## How it will work

1. **Collect** — CPCB station data via OpenAQ v3, weather via Open-Meteo
   (ERA5 archive for training, forecast API for live inputs), and fire
   data via NASA FIRMS VIIRS (NOAA-20 / NOAA-21).
2. **Clean** — timestamps to IST, duplicate removal, range checks
   (drop PM2.5 < 0 or > 2,000 µg/m³, logging how many), city series as the
   median across stations. Output: `data/processed/city_day.parquet`,
   one row per city per day.
3. **Model** — persistence and seasonal-naive baselines first (every model
   must beat them), then LightGBM as the main model (per-city and pooled,
   with `city` as a categorical feature). A PyTorch LSTM is a stretch goal
   for Week 2 — it ships only if it beats LightGBM on the test split.
4. **Evaluate** — walk-forward / rolling-origin splits, never random.
   Train 2019–2023, validation 2024, test 2025–2026 (final dates set from
   what the data actually supports). Metrics: MAE / RMSE per city and
   horizon, vs persistence.
5. **Serve** — precomputed forecasts via a FastAPI endpoint
   (`/api/forecast?city=Delhi&horizon=48`) and a Streamlit dashboard.

Features are all computable at forecast origin: lags 1/2/3/7/14 days,
rolling 3- and 7-day means, calendar features, weather, and fire
count / FRP lagged 0–2 days. No same-day or future weather, no future
PM2.5, no leakage from the target day.

## Repo layout

```
src/
  collect_openaq.py   # Day 1+2: PM2.5 fetch, all 8 cities (OpenAQ v3)
  collect_weather.py  # Day 2: Open-Meteo archive weather, all 8 cities
  collect_firms.py    # Day 2: NASA FIRMS fires, Punjab+Haryana
  clean.py            # Day 3: -> data/processed/city_day.parquet (planned)
  features.py         # Day 5 (planned)
  evaluate.py         # Day 5: MAE/RMSE vs persistence (planned)
data/
  README.md           # where data lives, sources, known gaps
  raw/                # git-ignored — never commit raw data
  processed/          # git-ignored
reports/
  data_quality.md     # Day 3: rows, missing %, dropped rows, gap analysis
sql/
  eda.sql             # Day 4: worst days, seasonality, Diwali comparison
```

## Quickstart — Day 1

```bash
git clone https://github.com/arpitkumar-oss/India-aqi-forecast.git
cd India-aqi-forecast
pip install -r requirements.txt
cp .env.example .env   # add your free OpenAQ key (https://openaq.org/)
python -m src.collect_openaq
```

The script finds PM2.5 sensors within 25 km of Delhi, fetches daily
aggregates for 2019 → today, saves
`data/raw/openaq/delhi_pm25_daily.parquet`, and prints the first 10 rows
plus the missing % per sensor. Raw data and `.env` are git-ignored —
never commit API keys.

## Quickstart — Day 2 (run these in order, in VS Code)

```bash
git pull
python -m src.collect_openaq    # all 8 cities, 2019 → today (needs OPENAQ_API_KEY in local .env)
python -m src.collect_weather   # all 8 cities, 2019 → today (no key needed)
# FIRMS first: get a free key at https://firms.modaps.eosdis.nasa.gov/api/map_key/
# and put FIRMS_MAP_KEY= in your local .env, then:
python -m src.collect_firms     # Punjab+Haryana fires, 2024 → today
```

Each script prints per-city / per-year row counts — paste them back so
they can be recorded in `reports/data_quality.md`. If Open-Meteo says
"Daily API request limit exceeded", wait until tomorrow and re-run:
the weather script saves after each city-year, so only the skipped
chunks need re-running.

## Roadmap

- **Day 7 — Working v1:** LightGBM trained and evaluated on the test
  split, local Streamlit app showing one city's 48 h forecast, README
  updated with a real results table.
- **Day 14 — Deployed version:** FastAPI + dashboard deployed (hosting
  pricing verified on the day), live link in this README. This is the
  version that goes on the resume for January applications.
- **Day 24 — Finished:** deployed dashboard + API + daily refresh +
  tests + model card + demo video.

## Tech stack

Python 3.11/3.12 · pandas · numpy · pyarrow · requests · scikit-learn ·
LightGBM · matplotlib · plotly · Streamlit · FastAPI · pytest · ruff.
Optional: PyTorch (LSTM), MLflow or a plain `experiments.csv` for run
tracking, DuckDB/SQLite for the SQL analysis.

## Honest limits

- OpenAQ has almost no CPCB data from **Nov 2022 – Feb 2025**; a forecast
  is only as good as the last observed day. The Zenodo harmonised CPCB
  CSV (2015–2024) is the fallback for that gap.
- ERA5 is reanalysis, not a forecast — the live path must use forecast
  weather.
- Diwali, dust storms and sudden GRAP changes will produce the largest
  errors; they will be shown in the error analysis, not hidden.
- AQI categories are derived from the forecast, but CPCB AQI bands /
  NAAQS thresholds are **not** hard-coded here — they will be read from
  CPCB at build time and cited in `data/README.md`.
- This is a planning tool, not a medical device and not a substitute for
  official CPCB/AQI guidance.

## Data sources

- OpenAQ v3 API (CPCB stations) — free API key required.
- Open-Meteo archive + forecast APIs — no key needed.
- NASA FIRMS VIIRS — free MAP_KEY required.
