"""Day 3 — Zenodo trial, Delhi only.

Check whether the Zenodo harmonised AQI dataset can fill Delhi's
2023-2024 OpenAQ gap, before using it for any other city.

Dataset: Pandey et al., Zenodo 23411316, v4 (2026-10-16),
"Air Quality Index (AQI) and Pollutant Dataset for 26 Indian Cities
(2015-2024)", file India_AQI_Integrated_Final.csv (37.7 MB).
https://zenodo.org/records/23411316

What this script does:
  1. Loads the Zenodo CSV, keeps Delhi rows only, takes the median
     PM2.5 across stations for each date (same median rule as clean.py).
  2. Loads our cleaned table data/processed/city_day.parquet
     (Delhi only) and merges the two on date.
  3. On dates where BOTH have PM2.5, reports how closely they agree:
     n overlapping days, correlation, mean absolute error (MAE),
     and mean bias (Zenodo minus OpenAQ).
  4. Counts how many of Delhi's missing 2023-2024 days Zenodo
     would fill.

How to run (in VS Code, after downloading the CSV once):
    1. Download India_AQI_Integrated_Final.csv from the Zenodo
       link above and save it as
       data/raw/zenodo/India_AQI_Integrated_Final.csv
       (raw data is git-ignored — never commit it).
    2. python -m src.validate_zenodo_delhi

What we already know (checked 2026-12-23, before pushing):
  Zenodo Delhi covers 2015-01-01 → 2024-12-31. Daily medians:
  2023: 365/365 days present, 2024: 366/366 days present.
  So in principle it fills the whole 2023-2024 gap for Delhi.
  2022 is broken in Zenodo (1 date, 0 PM2.5 values) — do not
  use Zenodo for 2022. The agreement check in step 3 is the
  real test: if MAE is small on overlapping days, trust it;
  if it is large, do not fill the gap with it.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

ZENODO_PATH = Path("data/raw/zenodo/India_AQI_Integrated_Final.csv")
CITY_DAY_PATH = Path("data/processed/city_day.parquet")


def zenodo_delhi_daily() -> pd.DataFrame:
    """Zenodo Delhi rows -> one median PM2.5 per date."""
    df = pd.read_csv(
        ZENODO_PATH, usecols=["City_Canonical", "Date", "PM2.5"], low_memory=False
    )
    df = df[df["City_Canonical"] == "Delhi"].copy()
    df["date"] = pd.to_datetime(df["Date"], format="mixed").dt.date
    df["pm25_zenodo"] = pd.to_numeric(df["PM2.5"], errors="coerce")
    daily = (
        df.groupby("date")["pm25_zenodo"]
        .median()
        .reset_index()
        .sort_values("date")
    )
    return daily


def main() -> None:
    if not ZENODO_PATH.exists():
        print(f"ERROR: Zenodo CSV not found at {ZENODO_PATH}")
        print("  Download India_AQI_Integrated_Final.csv from")
        print("  https://zenodo.org/records/23411316 and save it there.")
        raise SystemExit(1)
    if not CITY_DAY_PATH.exists():
        print(f"ERROR: cleaned table not found at {CITY_DAY_PATH}")
        print("  Run `python -m src.clean` first.")
        raise SystemExit(1)

    zenodo = zenodo_delhi_daily()
    print(
        f"Zenodo Delhi: {len(zenodo)} daily medians, "
        f"{zenodo['date'].min()} to {zenodo['date'].max()}, "
        f"PM2.5 present on {int(zenodo['pm25_zenodo'].notna().sum())} days"
    )

    city_day = pd.read_parquet(CITY_DAY_PATH)
    delhi = city_day[city_day["city"] == "Delhi"].copy()
    delhi["date"] = pd.to_datetime(delhi["date"]).dt.date
    delhi = delhi[["date", "pm25"]].rename(columns={"pm25": "pm25_openaq"})

    merged = delhi.merge(zenodo, on="date", how="outer").sort_values("date")

    both = merged.dropna(subset=["pm25_openaq", "pm25_zenodo"])
    print(f"\nOverlapping days (both have PM2.5): {len(both)}")
    if len(both) >= 10:
        corr = both["pm25_openaq"].corr(both["pm25_zenodo"])
        mae = (both["pm25_zenodo"] - both["pm25_openaq"]).abs().mean()
        bias = (both["pm25_zenodo"] - both["pm25_openaq"]).mean()
        print(f"  Correlation: {corr:.3f}")
        print(f"  MAE (Zenodo vs OpenAQ): {mae:.1f} ug/m3")
        print(f"  Mean bias (Zenodo - OpenAQ): {bias:+.1f} ug/m3")
        print("  Overlapping days by year:")
        print(
            both.assign(year=pd.to_datetime(both["date"]).dt.year)
            .groupby("year")
            .size()
            .to_string()
        )
    else:
        print("  Too few overlapping days to judge agreement.")

    for year in (2023, 2024):
        sub = merged[pd.to_datetime(merged["date"]).dt.year == year]
        missing_openaq = int(sub["pm25_openaq"].isna().sum())
        fillable = int(
            sub[sub["pm25_openaq"].isna()]["pm25_zenodo"].notna().sum()
        )
        print(
            f"\n{year}: OpenAQ missing on {missing_openaq} days, "
            f"Zenodo would fill {fillable} of them"
        )

    print(
        "\nRule of thumb: if MAE is under ~20 ug/m3, Zenodo is a "
        "reasonable fill for Delhi's gap. If it is much larger, "
        "do not fill — train with the gap instead."
    )


if __name__ == "__main__":
    main()
