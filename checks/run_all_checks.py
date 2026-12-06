"""Full sweep: every dashboard month is checked, not just the two report checks.

For each of the 24 months:
  A. Check 1 (independent pandas recomputation and no-leak test)
  B. canonical SQL invariants from the course lab (unique customer-months, retention never rises,
     ledger revenue/cost/spend reconcile, nothing observed after the cutoff)
  C. forecast sanity: forecasts only after the last observed age, membership never rises or
     exceeds the last observed count, forecast share in [0, 1], value = observed + forecast,
     net value = value - CAC, no missing values in displayed columns
  D. holdout timing: exactly the tests whose 31-day window closed by the cutoff
Then Check 2 (December 2025 vs the report).

Usage:  uv run python checks/run_all_checks.py
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "checks"))
import metrics  # noqa: E402
from check_early_month import compare  # noqa: E402
from reconcile_final_month import reconcile  # noqa: E402

warnings.simplefilter("error")  # any pandas/numpy warning counts as a failure

SQL_INVARIANTS = {
    "customer_month unique": "SELECT count(*) - count(DISTINCT (person_id, age_month)) FROM customer_month",
    "nothing observed after cutoff": "SELECT count(*) FROM customer_month WHERE calendar_month >= (SELECT data_as_of FROM lab_settings)",
    "age 0: retained = paying = acquired": "SELECT count(*) FROM cohort_age_summary WHERE age_month=0 AND (n_retained<>n_acquired OR n_paying<>n_acquired)",
    "retention never rises": "SELECT count(*) FROM (SELECT n_retained, lag(n_retained) OVER (PARTITION BY cohort_month,channel,primary_need ORDER BY age_month) AS prev FROM cohort_age_summary) WHERE n_retained>prev",
    "ages contiguous": "SELECT count(*) FROM (SELECT person_id,count(*) n,max(age_month)+1 expected FROM customer_month GROUP BY person_id) WHERE n<>expected",
    "ledger revenue reconciles": "SELECT (SELECT sum(net_revenue) FROM customer_month) - (SELECT sum(gross_amount-discount_amount-refund_amount) FROM transactions)",
    "ledger cost reconciles": "SELECT (SELECT sum(variable_cost) FROM customer_month) - (SELECT sum(variable_cost) FROM transactions)",
    "company spend reconciles": "SELECT (SELECT sum(acquisition_spend) FROM company_totals) - (SELECT sum(media_spend+other_acquisition_spend) FROM campaign_spend)",
}


def sql_invariants(as_of: str) -> list[tuple[str, bool, str]]:
    cutoff = metrics.cutoff_for(as_of)
    cut = f"TIMESTAMP '{cutoff:%Y-%m-%d %H:%M:%S}'"
    con = duckdb.connect()
    con.execute(f"SET TimeZone='UTC'; CREATE VIEW lab_settings AS SELECT {cut} AS data_as_of")
    for name, cols in metrics.SCHEMAS.items():
        types = ", ".join(f"'{k}': '{v}'" for k, v in cols.items())
        con.execute(f"CREATE VIEW raw_{name} AS SELECT * FROM read_csv('{(metrics.DATA_DIR / f'{name}.csv').as_posix()}', "
                    f"header=true, columns={{{types}}}, nullstr='')")
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM raw_{name} WHERE {metrics.AS_OF_FILTERS[name].replace('CUTOFF', cut)}")
    con.execute(metrics.VIEWS_SQL.read_text())
    out = []
    for label, q in SQL_INVARIANTS.items():
        v = con.execute(q).fetchone()[0] or 0
        out.append((f"SQL: {label}", abs(float(v)) < 1e-6, f"{v}"))
    # every acquired customer has attribution and a profile (no one silently dropped by joins)
    n_first = con.execute("SELECT count(*) FROM first_paid").fetchone()[0]
    n_acq = con.execute("SELECT count(*) FROM acquired_customers").fetchone()[0]
    out.append(("SQL: no acquired customer dropped by joins", n_first == n_acq, f"{n_acq}/{n_first}"))
    con.close()
    return out


def forecast_sanity(as_of: str) -> list[tuple[str, bool, str]]:
    r = metrics.compute(as_of)
    c = r["cells"].sort_values(["cohort_month", "channel", "primary_need", "age_month"])
    out = []
    key = ["cohort_month", "channel", "primary_need"]
    last_obs = c[c.status == "observed"].groupby(key).age_month.max().rename("last_obs")
    f = c[c.status == "forecast"].join(last_obs, on=key)
    out.append(("forecasts start after last observed age", bool((f.age_month > f.last_obs).all()), f"{len(f)} rows"))
    out.append(("forecasts stop at payment 12", bool((f.age_month <= metrics.HORIZON - 1).all()), ""))
    d = c.groupby(key).n_retained.diff().dropna()
    out.append(("membership never rises (observed + forecast)", bool((d <= 1e-9).all()), f"max step {d.max():.3g}"))
    dup = c.duplicated(key + ["age_month"]).sum()
    out.append(("one row per cell and age", dup == 0, f"{dup} duplicates"))
    for name in ("ltv_cohort", "ltv_cell"):
        t = r[name]
        fs = t.forecast_share
        out.append((f"{name}: forecast share in [0,1]", bool(fs.between(-1e-9, 1 + 1e-9).all()), ""))
        out.append((f"{name}: value = observed + forecast",
                    bool(np.allclose(t.ltv_before_cac, t.ltv_observed + t.ltv_forecast)), ""))
        out.append((f"{name}: net = value - CAC", bool(np.allclose(t.net_ltv, t.ltv_before_cac - t.cac)), ""))
        miss = t[["n_acquired", "cac", "ltv_before_cac", "net_ltv", "payback_status"]].isna().sum().sum()
        out.append((f"{name}: no missing displayed values", miss == 0, f"{miss} missing"))
        full = t[t.observed_receipts >= metrics.HORIZON]
        out.append((f"{name}: fully observed cohorts have no forecast", bool((full.ltv_forecast.abs() < 1e-9).all()), ""))
    ret = r["retention"]
    out.append(("triangle shares within [0,1]", bool(ret.retained_share.between(0, 1).all()), ""))
    mix = r["mix"].groupby("cohort_month").share_of_cohort.sum()
    out.append(("segment mix sums to 100% per cohort", bool(np.allclose(mix, 1)), ""))
    return out


def holdout_timing(as_of: str) -> list[tuple[str, bool, str]]:
    raw = pd.read_csv(metrics.DATA_DIR / "channel_holdouts.csv")
    # the export mixes '2025-08-01 00:00:00' and '2025-09-01T00:00:00'; parse both explicitly
    raw["followup_end_at"] = pd.to_datetime(raw.followup_end_at, format="ISO8601")
    assert raw.followup_end_at.notna().all()
    expected = set(raw[raw.followup_end_at <= metrics.cutoff_for(as_of)].test_id)
    got = set(metrics.compute(as_of)["tests"].test_id)
    return [("holdout tests = exactly those closed by cutoff", got == expected, f"{len(got)} tests")]


if __name__ == "__main__":
    failures = 0
    for month in metrics.months():
        rows = compare(month) + sql_invariants(month) + forecast_sanity(month) + holdout_timing(month)
        bad = [r for r in rows if not r[1]]
        failures += len(bad)
        print(f"{month}: {len(rows) - len(bad)}/{len(rows)} passed" + ("" if not bad else f"  FAILED: {bad}"))
    rec = reconcile()
    n_bad = int((rec.result != "match").sum())
    failures += n_bad
    print(f"Check 2 (Dec 2025 vs report): {len(rec) - n_bad}/{len(rec)} match")
    tl = metrics.evidence_timeline()
    first = tl[tl.supported].as_of.min()
    print(f"First month the evidence supports 'expand Search / build skill': {first}")
    print("ALL CHECKS PASSED" if failures == 0 else f"{failures} FAILURES")
    sys.exit(0 if failures == 0 else 1)
