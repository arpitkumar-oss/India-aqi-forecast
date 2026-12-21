"""Day 1 + Day 2 — PM2.5 fetch from OpenAQ v3, all 8 cities.

Usage (from the repo root, after `pip install -r requirements.txt`):
    cp .env.example .env   # then put your free OpenAQ key in .env
    python -m src.collect_openaq            # all 8 cities
    python -m src.collect_openaq --city Delhi   # one city only

What it does:
  1. Finds OpenAQ locations within 25 km of each city centre that
     measure PM2.5 (OpenAQ v3 parameter id 2).
  2. Fetches daily aggregates (/sensors/{id}/days) for 2019-01-01 → today
     for every PM2.5 sensor found, respecting the 60 req/min limit.
  3. Saves one Parquet file per city to
     data/raw/openaq/{city}_pm25_daily.parquet
     (raw data is git-ignored — never commit it).
  4. Prints per-city sensor + row counts, and the missing % per sensor.

Day 1 result (Delhi only): 73,542 rows, 99 sensors, 2019-01-01 → 2026-12-19.
Delhi output is identical to Day 1 — same file, same columns.

Known trap: OpenAQ has almost no CPCB data from Nov 2022 – Feb 2025.
If that window looks empty, it is a source gap, not a bug here.
The Zenodo harmonised CPCB CSV is the Day 3 fallback (see data/README.md).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

BASE_URL = "https://api.openaq.org/v3"
RADIUS_M = 25_000
DATE_FROM = "2019-01-01"
DATE_TO = date.today().isoformat()

# city -> (latitude, longitude). Keep the keys exactly as the file names
# use them: data/raw/openaq/{city}_pm25_daily.parquet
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

# Kept so Day 1 code / notes that import these still work.
DELHI_LAT, DELHI_LON = CITIES["Delhi"]
OUT_PATH = Path("data/raw/openaq/delhi_pm25_daily.parquet")


def _headers() -> dict[str, str]:
    key = os.getenv("OPENAQ_API_KEY")
    if not key:
        print("ERROR: OPENAQ_API_KEY is not set.", file=sys.stderr)
        print("  1. Copy .env.example to .env", file=sys.stderr)
        print("  2. Get a free key at https://openaq.org/ and paste it in .env", file=sys.stderr)
        print("     (local .env only — never on GitHub, never in .env.example)", file=sys.stderr)
        raise SystemExit(1)
    return {"X-API-Key": key}


def _get(session: requests.Session, path: str, params: dict) -> dict:
    """GET with retries.

    OpenAQ limit is 60 req/min, 2,000/hr. The connection can also drop
    mid-download (ChunkedEncodingError / IncompleteRead), so retry
    transient failures instead of crashing the whole run.
    """
    url = f"{BASE_URL}{path}"
    for attempt in range(4):
        try:
            resp = session.get(url, params=params, timeout=60)
        except (
            requests.exceptions.ChunkedEncodingError,
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
        ) as exc:
            if attempt == 3:
                raise
            wait = 10 * (attempt + 1)
            print(
                f"  Connection dropped ({exc.__class__.__name__}), "
                f"retrying in {wait}s (attempt {attempt + 2}/4)...",
                file=sys.stderr,
            )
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
        return resp.json()
    raise RuntimeError(f"GET {path} failed after 4 attempts")


def _has_more_pages(data: dict, rows: list, limit: int, page: int) -> bool:
    """True if another page is worth fetching.

    OpenAQ v3's meta does not reliably include ``pages`` (its example
    meta has only page/limit/found, and ``found`` can be the string
    ">1000"), so a full page is the reliable signal that more rows
    exist. If ``pages`` is present, trust it instead.
    """
    meta = data.get("meta", {})
    pages = meta.get("pages")
    if pages is not None:
        return page < pages
    return len(rows) >= limit


def find_city_pm25_sensors(
    session: requests.Session, lat: float, lon: float
) -> list[dict]:
    """Return [{location_id, location_name, sensor_id, sensor_name}, ...]."""
    sensors: list[dict] = []
    page = 1
    while True:
        data = _get(
            session,
            "/locations",
            {
                "coordinates": f"{lat},{lon}",
                "radius": RADIUS_M,
                "parameters_id": 2,  # PM2.5 in OpenAQ v3
                "limit": 100,
                "page": page,
            },
        )
        results = data.get("results", [])
        for loc in results:
            for sensor in loc.get("sensors", []):
                param = sensor.get("parameter", {})
                if param.get("name") == "pm25":
                    sensors.append(
                        {
                            "location_id": loc["id"],
                            "location_name": loc.get("name"),
                            "sensor_id": sensor["id"],
                            "sensor_name": sensor.get("name"),
                        }
                    )
        if not _has_more_pages(data, results, 100, page):
            break
        page += 1
        time.sleep(1)  # stay well under 60 req/min
    return sensors


def find_delhi_pm25_sensors(session: requests.Session) -> list[dict]:
    """Day 1 name, kept for compatibility — same as find_city_... for Delhi."""
    return find_city_pm25_sensors(session, DELHI_LAT, DELHI_LON)


def add_date_column(df: pd.DataFrame) -> pd.DataFrame:
    """Create a ``date`` column from whatever date field OpenAQ returned.

    The /days endpoint returns the day inside
    ``period.datetimeFrom.local`` (e.g. "2025-02-01T00:00:00+05:30"),
    which json_normalize flattens to ``period.datetimeFrom.local`` —
    not ``date.local`` as the original script assumed. Try the real
    field first, then fall back to the older/alternate names, so a
    future API shape does not silently produce a file with no date.
    """
    candidates = [
        "period.datetimeFrom.local",
        "period.datetimeFrom.utc",
        "datetimeFrom.local",
        "datetimeFrom.utc",
        "date.local",
        "datetime.local",
    ]
    for col in candidates:
        if col in df.columns:
            df["date"] = pd.to_datetime(df[col]).dt.date
            return df
    raise ValueError(
        "Could not find a date column in the OpenAQ response. "
        f"Columns were: {df.columns.tolist()}"
    )


def fetch_sensor_days(session: requests.Session, sensor_id: int) -> pd.DataFrame:
    """Daily aggregates for one sensor, 2019 → today, all pages."""
    frames: list[pd.DataFrame] = []
    page = 1
    while True:
        data = _get(
            session,
            f"/sensors/{sensor_id}/days",
            {"date_from": DATE_FROM, "date_to": DATE_TO, "limit": 1000, "page": page},
        )
        rows = data.get("results", [])
        if rows:
            # json_normalize flattens nested
            # {"period": {"datetimeFrom": {"local": ...}}} into
            # period.datetimeFrom.local, and "value" stays a plain number.
            frames.append(pd.json_normalize(rows))
        if not _has_more_pages(data, rows, 1000, page):
            break
        page += 1
        time.sleep(1)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def fetch_city(session: requests.Session, city: str) -> tuple[int, int, Path]:
    """Fetch one city, save its parquet, return (sensors, rows, path).

    A failing sensor is skipped and the city continues. A city with
    no sensors / no rows returns (0, 0, path) instead of crashing.
    """
    lat, lon = CITIES[city]
    out_path = Path(f"data/raw/openaq/{city.lower()}_pm25_daily.parquet")
    print(f"\n=== {city} ({lat}, {lon}) ===")
    sensors = find_city_pm25_sensors(session, lat, lon)
    print(f"Found {len(sensors)} PM2.5 sensors near {city}.")
    if not sensors:
        print(f"No sensors found near {city} — skipping this city.")
        return 0, 0, out_path

    all_frames: list[pd.DataFrame] = []
    for s in sensors:
        try:
            df = fetch_sensor_days(session, s["sensor_id"])
        except requests.exceptions.RequestException as exc:
            # One flaky sensor must not throw away the whole run.
            print(f"  {s['location_name']}: skipped after retries ({exc})")
            continue
        if df.empty:
            print(f"  {s['location_name']}: no daily data returned")
            continue
        df["location_id"] = s["location_id"]
        df["location_name"] = s["location_name"]
        df["sensor_id"] = s["sensor_id"]
        df["city"] = city
        all_frames.append(df)
        print(f"  {s['location_name']}: {len(df)} daily rows")

    if not all_frames:
        print(f"No daily data fetched for {city}.")
        return len(sensors), 0, out_path

    out = pd.concat(all_frames, ignore_index=True)
    # Normalise the columns we care about; keep everything else as returned.
    # Raises a clear error (instead of silently saving a file with no
    # date column) if OpenAQ changes its response shape again.
    out = add_date_column(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(out_path, index=False)
    print(f"Saved {len(out):,} rows to {out_path}")

    print("\nMissing % (value column) per sensor:")
    value_col = "value.value" if "value.value" in out.columns else "value"
    missing = (
        out.groupby("location_name")[value_col]
        .apply(lambda s: round(100 * s.isna().mean(), 1))
        .sort_values(ascending=False)
    )
    print(missing.to_string())
    return len(sensors), len(out), out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch OpenAQ PM2.5 for 8 cities")
    parser.add_argument(
        "--city", choices=list(CITIES), help="Fetch one city only (default: all 8)"
    )
    args = parser.parse_args()

    load_dotenv()
    session = requests.Session()
    session.headers.update(_headers())

    cities = [args.city] if args.city else list(CITIES)
    total_rows = 0
    print("Row counts per city:")
    for city in cities:
        try:
            n_sensors, n_rows, _path = fetch_city(session, city)
        except requests.exceptions.RequestException as exc:
            # One failing city must not throw away the cities already done.
            print(f"{city}: SKIPPED after retries ({exc})")
            continue
        total_rows += n_rows
        print(f"  {city}: {n_sensors} sensors, {n_rows:,} rows")

    print(f"\nTotal: {total_rows:,} rows across {len(cities)} cities.")


if __name__ == "__main__":
    main()
