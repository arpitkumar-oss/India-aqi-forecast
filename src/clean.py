"""Day 3 — Clean the Day 2 raw files into one tidy table per city-day.

Usage (from the repo root, in VS Code):
    python -m src.clean

What it does, in plain words:
  1. PM2.5: for each city, take the MEDIAN across all its sensors
     for that day (median, not mean, so one faulty sensor can't
     drag the whole city up). Drop values < 0 or > 2,000 ug/m3
     and count how many were dropped.
  2. Weather: join Open-Meteo daily weather on city + date.
  3. Fires: join Punjab+Haryana daily fire counts on date.
     Fires only exist from 2024-01-01 in our file, so before
     that they stay blank (unknown), not 0. From 2024 onward,
     a day with no fire row means 0 fires.
  4. Fill in every missing calendar day (2019-01-01 to 2026-12-21)
     so gaps are visible as blank pm25 rows, not silently absent.
  5. Save data/processed/city_day.parquet and print, per city:
     rows, pm25 coverage %, and how many rows were dropped.

Output: one row per city per day.
  Expected: 8 cities x 2,912 days = 23,296 rows.
  Columns: city, date, pm25, pm25_mean, n_sensors,
  temperature_2m_max, temperature_2m_min, precipitation_sum,
  wind_speed_10m_max, weather_code, apparent_temperature_max,
  wind_gusts_10m_max, wind_direction_10m_dominant,
  shortwave_radiation_sum, et0_fao_evapotranspiration,
  apparent_temperature_min, rain_sum,
  fire_count, total_frp, mean_frp, high_confidence_count

This is a DRAFT for Arpit to review — not pushed to GitHub yet.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

CITIES = [
    "Delhi", "Mumbai", "Bengaluru", "Chennai",
    "Kolkata", "Hyderabad", "Pune", "Ahmedabad",
]
START = "2019-01-01"
END = "2026-12-21"
FIRES_START = "2024-01-01"
RAW = Path("data/raw")
OUT = Path("data/processed/city_day.parquet")


def _pm25_value_column(df: pd.DataFrame) -> str:
    """OpenAQ daily rows carry the value as 'value' or 'value.value'."""
    for col in ("value", "value.value"):
        if col in df.columns:
            return col
    raise ValueError(f"No PM2.5 value column found. Columns: {df.columns.tolist()}")


def clean_city_pm25(city: str) -> tuple[pd.DataFrame, int, int]:
    """One city's sensors -> one row per day. Returns (frame, raw, dropped)."""
    path = RAW / "openaq" / f"{city.lower()}_pm25_daily.parquet"
    df = pd.read_parquet(path)
    raw_rows = len(df)
    value_col = _pm25_value_column(df)
    df = df.rename(columns={value_col: "pm25_raw"})
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["pm25_raw"] = pd.to_numeric(df["pm25_raw"], errors="coerce")
    # Range check from the README: drop < 0 or > 2,000 ug/m3.
    bad = (df["pm25_raw"] < 0) | (df["pm25_raw"] > 2000)
    dropped = int(bad.sum())
    df = df.loc[~bad & df["pm25_raw"].notna()].copy()
    grouped = (
        df.groupby("date")
        .agg(
            pm25=("pm25_raw", "median"),
            pm25_mean=("pm25_raw", "mean"),
            n_sensors=("sensor_id", "nunique"),
        )
        .reset_index()
    )
    grouped["city"] = city
    return grouped, raw_rows, dropped


def load_weather(city: str) -> pd.DataFrame:
    path = RAW / "weather" / f"{city.lower()}_weather_daily.parquet"
    df = pd.read_parquet(path)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df.drop(columns=["city"], errors="ignore")


def load_fires() -> pd.DataFrame:
    path = RAW / "firms" / "punjab_haryana_fires_daily.parquet"
    df = pd.read_parquet(path)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


def main() -> None:
    fires = load_fires()
    fires_start = pd.to_datetime(FIRES_START).date()
    frames: list[pd.DataFrame] = []
    print("Per-city cleaning:")
    for city in CITIES:
        pm25, raw_rows, dropped = clean_city_pm25(city)
        weather = load_weather(city)
        # Full calendar so missing days show up as blank pm25, not absent.
        calendar = pd.DataFrame(
            {"date": pd.date_range(START, END).date, "city": city}
        )
        merged = calendar.merge(pm25, on=["city", "date"], how="left")
        merged = merged.merge(weather, on="date", how="left")
        merged = merged.merge(fires, on="date", how="left")
        # Fires: 0 only where our file actually covers the date.
        in_fires_range = merged["date"] >= fires_start
        merged.loc[in_fires_range, "fire_count"] = merged.loc[
            in_fires_range, "fire_count"
        ].fillna(0)
        coverage = round(100 * merged["pm25"].notna().mean(), 1)
        print(
            f"  {city}: {raw_rows:,} raw sensor rows, {dropped} dropped, "
            f"{len(merged):,} city-days, pm25 present on {coverage}%"
        )
        frames.append(merged)

    out = pd.concat(frames, ignore_index=True).sort_values(["city", "date"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(OUT, index=False)
    print(f"\nSaved {len(out):,} rows to {OUT}")
    print(f"Overall pm25 coverage: {round(100 * out['pm25'].notna().mean(), 1)}%")
    print("Missing pm25 by year (all cities):")
    print(
        out.assign(year=pd.to_datetime(out["date"]).dt.year)
        .groupby("year")["pm25"]
        .apply(lambda s: f"{round(100 * s.isna().mean(), 1)}% missing")
        .to_string()
    )


if __name__ == "__main__":
    main()
