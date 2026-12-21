"""Day 2 — Daily fire counts from NASA FIRMS, Punjab + Haryana.

Usage (from the repo root, after `pip install -r requirements.txt`):
    # 1. Get a FREE key first — the script will not run without it:
    #    https://firms.modaps.eosdis.nasa.gov/api/map_key/
    #    Put it in your LOCAL .env only (never on GitHub):
    #    FIRMS_MAP_KEY=your-key-here
    python -m src.collect_firms            # 2024-01-01 → today (default)
    python -m src.collect_firms --start 2024-10-01 --end 2024-11-30

What it does:
  1. Calls the FIRMS Area API (CSV) in 5-day windows over the
     Punjab+Haryana bbox (west,south,east,north = 73.8,27.6,77.8,32.6).
  2. Aggregates each window to one row per date: fire_count,
     total_frp, mean_frp, high_confidence_count.
  3. Saves data/raw/firms/punjab_haryana_fires_daily.parquet
     (raw data is git-ignored — never commit it), saving after
     each window so a crash loses little.

Default scope is 2024-01-01 → today on purpose: the stubble-burning
seasons matter most, and 2019–2026 in 5-day windows would be ~580
requests per source. Run an earlier range explicitly with --start
if you need it, in small pieces.

API format (verified):
  https://firms.modaps.eosdis.nasa.gov/api/area/csv/[MAP_KEY]/[SOURCE]/[west,south,east,north]/[DAY_RANGE]/[DATE]
  SOURCE: VIIRS_NOAA20_NRT / VIIRS_NOAA21_NRT for recent data,
          VIIRS_SNPP_NRT for older data (Suomi NPP delivery ceased
          2 Nov 2026 — use NOAA-20/21 for recent dates).
  DAY_RANGE: 1–5. DATE: window start, YYYY-MM-DD.
"""

from __future__ import annotations

import argparse
import io
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

BASE_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
# Punjab + Haryana combined, in FIRMS order: west,south,east,north
BBOX = "73.8,27.6,77.8,32.6"
DEFAULT_SOURCE = "VIIRS_NOAA20_NRT"
DEFAULT_START = "2024-01-01"
DAY_RANGE = 5  # FIRMS maximum per request
OUT_PATH = Path("data/raw/firms/punjab_haryana_fires_daily.parquet")


def _map_key() -> str:
    key = os.getenv("FIRMS_MAP_KEY")
    if not key:
        print("ERROR: FIRMS_MAP_KEY is not set.", file=sys.stderr)
        print("  1. Get a free key at:", file=sys.stderr)
        print("     https://firms.modaps.eosdis.nasa.gov/api/map_key/", file=sys.stderr)
        print("  2. Put it in your LOCAL .env file in VS Code:", file=sys.stderr)
        print("     FIRMS_MAP_KEY=your-key-here", file=sys.stderr)
        print("     (local .env only — never on GitHub, never in .env.example)", file=sys.stderr)
        raise SystemExit(1)
    return key


def _get_text(session: requests.Session, url: str) -> str:
    """GET a FIRMS CSV with retries on dropped connections / 5xx."""
    for attempt in range(4):
        try:
            resp = session.get(url, timeout=60)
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
        return resp.text
    raise RuntimeError(f"GET {url} failed after 4 attempts")


def parse_fires_csv(text: str) -> pd.DataFrame:
    """Parse one FIRMS CSV response. Empty / 'no data' → empty frame."""
    if not text or not text.strip():
        return pd.DataFrame()
    first_line = text.strip().splitlines()[0].strip().lower()
    if "no data" in first_line or "error" in first_line:
        return pd.DataFrame()
    df = pd.read_csv(io.StringIO(text))
    return df


def aggregate_fires(df: pd.DataFrame) -> pd.DataFrame:
    """One row per acq_date: fire_count, total_frp, mean_frp,
    high_confidence_count. Returns an empty frame with a ``date``
    column when the input is empty."""
    columns = ["date", "fire_count", "total_frp", "mean_frp", "high_confidence_count"]
    if df.empty or "acq_date" not in df.columns:
        return pd.DataFrame(columns=columns)
    df = df.copy()
    df["date"] = pd.to_datetime(df["acq_date"]).dt.date
    frp = pd.to_numeric(df.get("frp"), errors="coerce") if "frp" in df.columns else pd.Series(0.0, index=df.index)
    df["_frp"] = frp.fillna(0.0)
    conf = df.get("confidence")
    if conf is not None:
        # VIIRS confidence is 'l' / 'n' / 'h' (older files: 'low'/'nominal'/'high').
        high = conf.astype(str).str.lower().isin({"h", "high"})
    else:
        high = pd.Series(False, index=df.index)
    df["_high"] = high
    grouped = (
        df.groupby("date")
        .agg(
            fire_count=("_frp", "size"),
            total_frp=("_frp", "sum"),
            mean_frp=("_frp", "mean"),
            high_confidence_count=("_high", "sum"),
        )
        .reset_index()
    )
    return grouped[columns]


def fetch_window(
    session: requests.Session, key: str, source: str, window_start: date
) -> pd.DataFrame:
    """Fetch one 5-day window starting on window_start, aggregated by date."""
    url = f"{BASE_URL}/{key}/{source}/{BBOX}/{DAY_RANGE}/{window_start.isoformat()}"
    text = _get_text(session, url)
    return aggregate_fires(parse_fires_csv(text))


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch NASA FIRMS fires for Punjab+Haryana")
    parser.add_argument("--start", default=DEFAULT_START, help="Start date YYYY-MM-DD")
    parser.add_argument("--end", default=date.today().isoformat(), help="End date YYYY-MM-DD")
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="FIRMS source, e.g. VIIRS_NOAA20_NRT")
    args = parser.parse_args()

    load_dotenv()
    key = _map_key()
    session = requests.Session()

    start = _parse_date(args.start)
    end = _parse_date(args.end)
    if start > end:
        parser.error("--start must be on or before --end")

    frames: list[pd.DataFrame] = []
    skipped: list[str] = []
    window_start = start
    while window_start <= end:
        try:
            daily = fetch_window(session, key, args.source, window_start)
        except requests.exceptions.RequestException as exc:
            print(f"  {window_start}: SKIPPED after retries ({exc})")
            skipped.append(str(window_start))
            window_start += timedelta(days=DAY_RANGE)
            continue
        if not daily.empty:
            frames.append(daily)
            print(f"  {window_start}: {int(daily['fire_count'].sum())} fires, {len(daily)} days")
        else:
            print(f"  {window_start}: no fires returned")
        # Save after each window so a crash loses little.
        if frames:
            so_far = (
                pd.concat(frames, ignore_index=True)
                .sort_values("date")
                .drop_duplicates(subset=["date"])
            )
            OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
            so_far.to_parquet(OUT_PATH, index=False)
        time.sleep(1)
        window_start += timedelta(days=DAY_RANGE)

    if not frames:
        print("No fire data fetched in this range.")
        if skipped:
            print(f"Skipped windows: {', '.join(skipped)}")
        return
    total = pd.concat(frames, ignore_index=True)
    print(f"\nSaved {len(total)} daily rows ({int(total['fire_count'].sum()):,} fires) to {OUT_PATH}")
    if skipped:
        print(f"Skipped windows (re-run later): {', '.join(skipped)}")


if __name__ == "__main__":
    main()
