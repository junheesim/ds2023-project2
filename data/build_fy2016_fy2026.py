"""Build the multi-year payroll file (FY2016-FY2026) from the NYC Open Data API (run locally, not on Binder).

Same idea as data/build_shared.py, but for several fiscal years. The full data is ~500,000 rows PER YEAR
(about 5 million rows for eleven years), far too big for GitHub (100 MB file limit) and slow on Binder. So the
API adds up the rows for us and we keep ONE ROW PER fiscal year x agency x leave status, with:
    headcount, regular_pay, ot_pay, other_pay   (sums of regular_gross_paid, total_ot_paid, total_other_pay)
The result is a few thousand rows (~1 MB) that the Q3 charts read.

Cleaning (matches the shared file where it can):
  - five boroughs only (drops out-of-city and missing work locations)
  - all leave statuses are kept in the file (so you can compute a leave-status rate); filter
    leave_status == "ACTIVE" in the dashboard to match the shared FY2026 numbers
  - one agency name per payroll code: FY2026 rows have no agency_name (only payroll_number), so every row
    gets the most recent name its payroll code has in an earlier year. Renamed agencies stay one agency.

Usage (from the repo root):  python data/build_fy2016_fy2026.py
"""
import io
import time
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests   # ships with its own certificate list, which avoids "CERTIFICATE_VERIFY_FAILED" on some Windows setups

try:   # optional: lets Python trust the operating system's certificates (helps behind school/work networks or antivirus)
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

API = "https://data.cityofnewyork.us/resource/k397-673e.csv?"
OUT = Path(__file__).parent / "payroll_fy2016_fy2026_clean.csv.gz"
FIRST_YEAR, LAST_YEAR = 2016, 2026

GROUP_COLS = ["fiscal_year", "payroll_number", "agency_name", "work_location_borough",
              "leave_status_as_of_june_30"]
SELECT = (",".join(GROUP_COLS) + ",count(*) as headcount,sum(regular_gross_paid) as regular_pay,"
          "sum(total_ot_paid) as ot_pay,sum(total_other_pay) as other_pay")
BOROUGHS = {"MANHATTAN", "BROOKLYN", "QUEENS", "BRONX", "RICHMOND"}


def fetch(select, where, extra=""):
    url = f"{API}$select={quote(select)}&$where={quote(where)}{extra}&$limit=1000000"
    for attempt in range(5):
        try:
            resp = requests.get(url, timeout=300)
            resp.raise_for_status()
            return pd.read_csv(io.StringIO(resp.text))
        except Exception as e:  # the API intermittently returns 503s
            print(f"  attempt {attempt + 1} failed: {e}; retrying")
            time.sleep(15)
    raise RuntimeError("NYC Open Data API unavailable; try again later")


def download():
    """One small aggregated query per fiscal year (the API does the adding-up)."""
    frames = []
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        print(f"Downloading FY{year} (summed on the server)...")
        part = fetch(SELECT, f"fiscal_year={year}", "&$group=" + ",".join(GROUP_COLS))
        print(f"  {len(part):,} groups, {part['headcount'].sum():,} employee rows")
        frames.append(part)
    return pd.concat(frames, ignore_index=True)


def clean(raw):
    # ---- one agency name per payroll code (latest name available) ----
    named = raw[raw["agency_name"].notna() & raw["payroll_number"].notna()]
    code_to_name = (named.sort_values("fiscal_year")
                         .drop_duplicates("payroll_number", keep="last")
                         .set_index("payroll_number")["agency_name"])

    # ---- five boroughs only ----
    df = raw[raw["work_location_borough"].isin(BOROUGHS)].copy()
    kept = df.groupby("fiscal_year")["headcount"].sum() / raw.groupby("fiscal_year")["headcount"].sum()
    print("\nShare of employee rows kept after the five-borough filter (look for a year that is much lower):")
    print(kept.map("{:.1%}".format).to_string())

    # code's latest name where we have one, otherwise the row's own name
    df["agency"] = df["payroll_number"].map(code_to_name).fillna(df["agency_name"])
    nameless = df["agency"].isna()
    if nameless.any():
        print(f"\nWARNING: {df.loc[nameless, 'headcount'].sum():,} employee rows have no agency name and no "
              f"usable payroll code; labelled 'UNKNOWN AGENCY'.")
        df.loc[nameless, "agency"] = "UNKNOWN AGENCY"

    out = (df.rename(columns={"agency": "agency_name_clean", "leave_status_as_of_june_30": "leave_status"})
             .groupby(["fiscal_year", "agency_name_clean", "leave_status"], as_index=False)
             [["headcount", "regular_pay", "ot_pay", "other_pay"]].sum()
             .rename(columns={"agency_name_clean": "agency_name"}))
    out["fiscal_year"] = out["fiscal_year"].astype(int)
    return out


def main():
    out = clean(download())
    out.to_csv(OUT, index=False)
    print(f"\nWrote {OUT.name}: {len(out):,} rows, {out['agency_name'].nunique()} agencies, "
          f"{OUT.stat().st_size / 1e6:.2f} MB")

    # ---- checks to eyeball before committing ----
    active = out[out["leave_status"] == "ACTIVE"]
    print("\nACTIVE five-borough headcount by fiscal year (should move smoothly, no gaps):")
    print(active.groupby("fiscal_year")["headcount"].sum().to_string())
    shared = Path(__file__).parent / "payroll_fy2026_clean.csv.gz"
    if shared.exists():
        n_shared = len(pd.read_csv(shared, usecols=["agency_name"]))
        n_here = int(active.loc[active["fiscal_year"] == LAST_YEAR, "headcount"].sum())
        print(f"\nFY{LAST_YEAR} ACTIVE headcount here: {n_here:,} vs shared file: {n_shared:,} "
              f"(should differ by only a handful: the shared file also drops ~17 bad start dates)")


if __name__ == "__main__":
    main()