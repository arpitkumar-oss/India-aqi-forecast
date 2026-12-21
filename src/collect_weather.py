"""Day 2 — Daily weather from Open-Meteo Archive API, all 8 cities.

Usage (from the repo root, after `pip install -r requirements.txt`):
    python -m src.collect_weather            # all 8 cities, 2019 → today
    python -m src.collect_weather --city Delhi   # one city only
    # Small live test (what was run before pushing):
    python -m src.collect_weather --city Delhi --start 2026-12-01 --end 2026-12-19 --variables temperature_2m_max,temperature_2m_min

No API key needed. Output: one Parquet per city,
data/raw/weather/{city}_weather_daily.parquet, with a ``city`` column
and a ``date`` column.

IMPORTANT — Open-Meteo daily-variable limit (found by testing):
  * The archive daily API only has these daily variables — do NOT ask
    for temperature_2m_mean, relative_humidity_2m_mean,
    dew_point_2m_mean or surface_pressure_mean, they do not exist
    for daily archive data and the request will fail.
  * A request for 5 days x 8 variables from this shared IP returned:
    {"error": true, "reason": "Daily API request limit exceeded.
    Please try again tomorrow."}
    while 1–2 variables over a year worked fine.
  * So this script fetches in YEARLY chunks, at most 6 daily variables
    per request, sleeps 2s between requests, retries a rate-limit
    error, and saves after each city-year — a crash loses little,
    and a skipped chunk is logged, not silently dropped.

Valid daily variables used here (all verified against the archive API):
  temperature_2m_max, temperature_2m_min, precipitation_sum,
  wind_speed_10m_max, wind_gusts_10m_max, wind_direction_10m_dominant,
  shortwave_radiation_sum, et0_fao_evapotranspiration, weather_code,
  apparent_temperature_max, apparent_temperature_min, rain_sum
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

BASE_URL = "https://archive-api.open-meteo.com/v1/archive"

CITIES: dict[str, tuple[float, float]] = {
    "Delhi": (28.6139, 77.2090),
    "Mumbai": (19.0760, 72.8777),
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
    "Kolkata": (22.5726, 88.3639),
    "Hyderabad": (17.3850, 78.4867),
    "Pune": (18.5204, 73.8567),
    "Ahmedabad": (23.0225, 72.5714),
}

# At most 6 variables per request — see the rate-limit note above.
VARIABLE_GROUPS: list[list[str]] = [
    [
        "temperature_2m_max",
        "temperature_2m_min",
        "precipitation_sum",
        "wind_speed_10m_max",
        "weather_code",
        "apparent_temperature_max",
    ],
    [
        "wind_gusts_10m_max",
        "wind_direction_10m_dominant",
        "shortwave_radiation_sum",
        "et0_fao_evapotranspiration",
        "apparent_temperature_min",
        "rain_sum",
    ],
]

DEFAULT_START = "2019-01-01"


def _get_json(session: requests.Session, params: dict) -> dict:
    """GET with retries. Returns the parsed JSON.

    Open-Meteo can answer a rate-limit as HTTP 200 with
    {"error": true, "reason": "Daily API request limit exceeded..."}.
    That is retried (with a longer wait) instead of being treated
    as a successful empty result.
    """
    for attempt in range(4):
        try:
            resp = session.get(BASE_URL, params=params, timeout=60)
        except (
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
        ) as exc:
            if attempt == 3:
                raise
            wait = 10 * (attempt + 1)
            print(f"  Connection dropped ({exc}), retrying in {wait}s...", file=sys.stderr)
            time.sleep(wait)
            continue
        if resp.status_code == 429:
            if attempt == 3:
                resp.raise_for_status()
            time.sleep(60)
            continue
        if resp.status_code in (500, 502, 503, 504):
            if attempt == 3:
                resp.raise_for_status()
            time.sleep(10 * (attempt + 1))
            continue
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            # Daily-limit error, e.g. "Daily API request limit exceeded.
            # Please try again tomorrow." — retry, then give up on
            # this chunk instead of crashing the whole city.
            if attempt == 3:
                raise RuntimeError(f"Open-Meteo error: {data.get('reason')}")
            wait = 60 * (attempt + 1)
            print(
                f"  Open-Meteo error ({data.get('reason')}), "
                f"retrying in {wait}s (attempt {attempt + 2}/4)...",
                file=sys.stderr,
            )
            time.sleep(wait)
            continue
        return data
    raise RuntimeError("Open-Meteo request failed after 4 attempts")


def fetch_chunk(
    session: requests.Session,
    lat: float,
    lon: float,
    start: str,
    end: str,
    variables: list[str],
) -> pd.DataFrame:
    """One request for one date range and up to 6 variables."""
    data = _get_json(
        session,
        {
            "latitude": lat,
            "longitude": lon,
            "start_date": start,
            "end_date": end,
            "daily": ",".join(variables),
            "timezone": "auto",
        },
    )
    daily = data.get("daily", {})
    times = daily.get("time", [])
    if not times:
        return pd.DataFrame()
    df = pd.DataFrame({"date": pd.to_datetime(times).date})
    for var in variables:
        df[var] = daily.get(var)
    return df


def fetch_city(
    session: requests.Session,
    city: str,
    start: str,
    end: str,
    variables: list[str] | None = None,
) -> tuple[int, Path]:
    """Fetch one city in yearly chunks, saving after each year.

    Returns (rows, path). A chunk that still fails after retries is
    logged and skipped — the city file keeps the years that worked.
    """
    lat, lon = CITIES[city]
    out_path = Path(f"data/raw/weather/{city.lower()}_weather_daily.parquet")
    print(f"\n=== {city} ({lat}, {lon}) {start} → {end} ===")
    groups = [variables] if variables else VARIABLE_GROUPS
    start_year = int(start[:4])
    end_year = int(end[:4])

    frames: list[pd.DataFrame] = []
    skipped: list[str] = []
    for year in range(start_year, end_year + 1):
        chunk_start = start if year == start_year else f"{year}-01-01"
        chunk_end = end if year == end_year else f"{year}-12-31"
        year_frames: list[pd.DataFrame] = []
        for group in groups:
            try:
                df = fetch_chunk(session, lat, lon, chunk_start, chunk_end, group)
            except Exception as exc:  # noqa: BLE001 — log and skip this chunk
                print(f"  {year} {group[0]}...: SKIPPED ({exc})")
                skipped.append(f"{year}:{group[0]}")
                continue
            if not df.empty:
                year_frames.append(df)
            time.sleep(2)  # rate-limit spacing between requests
        if not year_frames:
            continue
        # Merge the variable groups on date.
        merged = year_frames[0]
        for other in year_frames[1:]:
            merged = merged.merge(other, on="date", how="outer")
        frames.append(merged)
        # Save after each year so a crash loses only the current chunk.
        so_far = pd.concat(frames, ignore_index=True).sort_values("date")
        so_far["city"] = city
        out_path.parent.mkdir(parents=True, exist_ok=True)
        so_far.to_parquet(out_path, index=False)
        print(f"  {year}: {len(merged)} rows saved so far to {out_path} ({len(so_far):,} total)")

    if not frames:
        print(f"No weather data fetched for {city}.")
        return 0, out_path
    total = sum(len(f) for f in frames)
    if skipped:
        print(f"  Skipped chunks (re-run later): {', '.join(skipped)}")
    print(f"Saved {total:,} rows to {out_path}")
    return total, out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Open-Meteo weather for 8 cities")
    parser.add_argument("--city", choices=list(CITIES), help="One city only (default: all 8)")
    parser.add_argument("--start", default=DEFAULT_START, help="Start date YYYY-MM-DD")
    parser.add_argument("--end", default=date.today().isoformat(), help="End date YYYY-MM-DD")
    parser.add_argument(
        "--variables",
        help="Comma-separated daily variables for a small test run, e.g. temperature_2m_max,temperature_2m_min",
    )
    args = parser.parse_args()

    session = requests.Session()
    variables = args.variables.split(",") if args.variables else None
    if variables and len(variables) > 6:
        parser.error("--variables takes at most 6 variables (Open-Meteo rate limit)")

    cities = [args.city] if args.city else list(CITIES)
    total_rows = 0
    print("Row counts per city:")
    for city in cities:
        try:
            n_rows, _path = fetch_city(session, city, args.start, args.end, variables)
        except requests.exceptions.RequestException as exc:
            print(f"{city}: SKIPPED after retries ({exc})")
            continue
        total_rows += n_rows
        print(f"  {city}: {n_rows:,} rows")
    print(f"\nTotal: {total_rows:,} rows across {len(cities)} cities.")


if __name__ == "__main__":
    main()
