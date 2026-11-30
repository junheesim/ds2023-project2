"""Build the shared FY2026 dataset from the NYC Open Data API (run locally, not on Binder).

Downloads FY2026 payroll rows with the columns the group needs, applies the shared cleaning,
adds agency names, and writes a small compressed file that the dashboard reads. The dashboard
makes no API calls; rerun this script only when the shared data needs to change.

Agency names: FY2026 rows have no agency_name, only a payroll_number agency code. Names come
from FY2025, where each code maps to exactly one agency name (checked below).

Usage (from the repo root):  python data/build_shared.py
"""
import time
from pathlib import Path
from urllib.parse import quote

import pandas as pd

API = "https://data.cityofnewyork.us/resource/k397-673e.csv?"
OUT = Path(__file__).parent / "payroll_fy2026_clean.csv.gz"

COLUMNS = ["payroll_number", "title_description", "agency_start_date", "work_location_borough",
           "base_salary", "pay_basis", "regular_hours", "regular_gross_paid",
           "ot_hours", "total_ot_paid", "total_other_pay"]


def fetch(select, where, extra=""):
    url = f"{API}$select={quote(select)}&$where={quote(where)}{extra}&$limit=1000000"
    for attempt in range(5):
        try:
            return pd.read_csv(url)
        except Exception as e:  # the API intermittently returns 503s
            print(f"  attempt {attempt + 1} failed: {e}; retrying")
            time.sleep(15)
    raise RuntimeError("NYC Open Data API unavailable; try again later")


print("Downloading FY2026 rows (about 1-2 minutes)...")
raw = fetch(",".join(COLUMNS), "fiscal_year=2026 AND leave_status_as_of_june_30='ACTIVE'")
print(f"  {len(raw):,} rows")

print("Downloading agency names (FY2025)...")
codes = fetch("payroll_number,agency_name", "fiscal_year=2025",
              "&$group=payroll_number,agency_name")
assert codes["payroll_number"].is_unique, "a payroll_number maps to more than one agency name"

# ---- Shared cleaning ----
# Active employees only: done in the query above (leave_status_as_of_june_30 = 'ACTIVE').

# Keep the five boroughs (drops out-of-city and missing work locations)
BOROUGHS = {"MANHATTAN": "Manhattan", "BROOKLYN": "Brooklyn", "QUEENS": "Queens",
            "BRONX": "Bronx", "RICHMOND": "Staten Island"}
df = raw[raw["work_location_borough"].isin(BOROUGHS)].copy()
df["borough"] = df["work_location_borough"].map(BOROUGHS)

# Valid start dates only: 17 rows use the placeholder 9999-12-31, which can't be parsed
df["start"] = pd.to_datetime(df["agency_start_date"], errors="coerce")
df = df[df["start"] <= "2026-06-30"]

# Agency names from FY2025 codes
df = df.merge(codes, on="payroll_number", how="left")
missing = df["agency_name"].isna().sum()
assert missing == 0, f"{missing} rows have a payroll_number with no FY2025 agency name"

out = df[["agency_name", "title_description", "borough", "start", "base_salary", "pay_basis",
          "regular_hours", "regular_gross_paid", "ot_hours", "total_ot_paid", "total_other_pay"]].copy()
out["start"] = out["start"].dt.date
out.to_csv(OUT, index=False)
print(f"Wrote {OUT.name}: {len(out):,} rows, {out['agency_name'].nunique()} agencies, "
      f"{OUT.stat().st_size / 1e6:.1f} MB")
