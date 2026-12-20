"""Day 1 — Delhi-only PM2.5 fetch from OpenAQ v3.

Usage (from the repo root, after `pip install -r requirements.txt`):
    cp .env.example .env   # then put your free OpenAQ key in .env
    python -m src.collect_openaq

What it does:
  1. Finds OpenAQ locations within 25 km of Delhi centre (28.6139, 77.2090)
     that measure PM2.5 (OpenAQ v3 parameter id 2).
  2. Fetches daily aggregates (/sensors/{id}/days) for 2019-01-01 → today
     for every PM2.5 sensor found, respecting the 60 req/min limit.
  3. Saves one Parquet file to data/raw/openaq/delhi_pm25_daily.parquet
     (raw data is git-ignored — never commit it).
  4. Prints the first 10 rows and the missing % per sensor.

Known trap: OpenAQ has almost no CPCB data from Nov 2022 – Feb 2025.
If that window looks empty, it is a source gap, not a bug here.
The Zenodo harmonised CPCB CSV is the Day 2/3 fallback (see data/README.md).
"""

from __future__ import annotations

import os
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

BASE_URL = "https://api.openaq.org/v3"
DELHI_LAT, DELHI_LON = 28.6139, 77.2090
RADIUS_M = 25_000
DATE_FROM = "2019-01-01"
DATE_TO = date.today().isoformat()
OUT_PATH = Path("data/raw/openaq/delhi_pm25_daily.parquet")


def _headers() -> dict[str, str]:
    key = os.getenv("OPENAQ_API_KEY")
    if not key:
        print("ERROR: OPENAQ_API_KEY is not set.", file=sys.stderr)
        print("  1. Copy .env.example to .env", file=sys.stderr)
        print("  2. Get a free key at https://openaq.org/ and paste it in .env", file=sys.stderr)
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


def find_delhi_pm25_sensors(session: requests.Session) -> list[dict]:
    """Return [{location_id, location_name, sensor_id, sensor_name}, ...]."""
    sensors: list[dict] = []
    page = 1
    while True:
        data = _get(
            session,
            "/locations",
            {
                "coordinates": f"{DELHI_LAT},{DELHI_LON}",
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


def main() -> None:
    load_dotenv()
    session = requests.Session()
    session.headers.update(_headers())

    sensors = find_delhi_pm25_sensors(session)
    print(f"Found {len(sensors)} PM2.5 sensors near Delhi.")
    if not sensors:
        print("No sensors found — check the API key and the OpenAQ status page.")
        raise SystemExit(1)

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
        all_frames.append(df)
        print(f"  {s['location_name']}: {len(df)} daily rows")

    if not all_frames:
        print("No daily data fetched for any sensor.")
        raise SystemExit(1)

    out = pd.concat(all_frames, ignore_index=True)
    # Normalise the columns we care about; keep everything else as returned.
    # Raises a clear error (instead of silently saving a file with no
    # date column) if OpenAQ changes its response shape again.
    out = add_date_column(out)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(OUT_PATH, index=False)
    print(f"\nSaved {len(out):,} rows to {OUT_PATH}")

    print("\nFirst 10 rows:")
    print(out.head(10).to_string(index=False))

    print("\nMissing % (value column) per sensor:")
    value_col = "value.value" if "value.value" in out.columns else "value"
    missing = (
        out.groupby("location_name")[value_col]
        .apply(lambda s: round(100 * s.isna().mean(), 1))
        .sort_values(ascending=False)
    )
    print(missing.to_string())


if __name__ == "__main__":
    main()
