"""Check 2: reconcile the dashboard's final month (December 2025) with the Part I executive report.

The "report" column holds figures as printed in our team's Part I executive
report (Version B, evidence January 2024-December 2025, cutoff 2026-01-01).
Observed quantities must match the printed value to its displayed rounding.
Forecast-based quantities are compared with a tolerance, because the dashboard
refits a lighter model (MAP sBG without per-cohort random effects, empirical
contribution per member) at every month instead of the report's full NumPyro
posterior. The written explanation is in docs/reconciliation.md.

Usage:  uv run python checks/reconcile_final_month.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import metrics  # noqa: E402

FORECAST_TOL = 0.03  # 3% relative tolerance for model-dependent values


def dashboard_values() -> dict[str, float]:
    r = metrics.compute("2025-12")
    k, lc, cash, ret = r["kpis"], r["ltv_cohort"].set_index("cohort_month"), r["cash_cohort"], r["retention"]
    v = {"active members, Dec 2025": k["active_members"],
         "contribution before acquisition, Dec 2025 ($)": k["month_contribution"],
         "recorded acquisition spend, Dec 2025 ($)": k["month_acquisition_spend"],
         "operating contribution after spend, Dec 2025 ($)": k["month_contribution"] - k["month_acquisition_spend"],
         "six-payment retention, Jan-Jun 2024 joiners (%)": 100 * k["age5_retention_2024_janjun"],
         "six-payment retention, Jan-Jun 2025 joiners (%)": 100 * k["age5_retention_2025_janjun"],
         "cash after acquisition at 6th payment, 2024 Jan-Jun ($)": k["age5_cash_2024_janjun"],
         "cash after acquisition at 6th payment, 2025 Jan-Jun ($)": k["age5_cash_2025_janjun"]}
    for y in (2024, 2025):
        c = [f"{y}-{i:02d}" for i in range(1, 7)]
        w = lc.loc[c]
        v[f"historical average CAC, {y} Jan-Jun ($)"] = w.acquisition_spend.sum() / w.n_acquired.sum()
        s = cash[(cash.age_month == 5) & cash.cohort_month.isin(c)]
        v[f"six-payment contribution, {y} Jan-Jun ($)"] = (
            (s.cumulative_contribution_per_customer * s.n_acquired).sum() / s.n_acquired.sum())
    tri = ret.set_index(["cohort_month", "age_month"]).retained_share
    for cm, age in (("2024-01", 5), ("2024-01", 23), ("2025-06", 5), ("2025-11", 1)):
        v[f"retention triangle {cm}, payment {age + 1} (%)"] = 100 * tri.loc[(cm, age)]
    v["net 12-payment value, Jan 2024 cohort ($)"] = lc.loc["2024-01", "net_ltv"]
    v["net 12-payment value, Jan 2025 cohort ($)"] = lc.loc["2025-01", "net_ltv"]
    d = r["decision"].assign(cell=lambda x: x.channel.str.title() + " / " + x.primary_need.str.replace("_", " "))
    for row in d.itertuples():
        v[f"{row.cell}: benchmark cohort"] = row.benchmark_cohort
        v[f"{row.cell}: historical CAC ($)"] = row.historical_cac
        v[f"{row.cell}: latest iCAC ($)"] = row.cost
        v[f"{row.cell}: iCAC 95% upper ($)"] = row.icac_ci_upper
        v[f"{row.cell}: first-year value before CAC ($)*"] = row.value_before_cac
        v[f"{row.cell}: forecast share of value (%)*"] = 100 * row.value_forecast_share
        v[f"{row.cell}: break-even value share (%)*"] = 100 * row.break_even_value_share
        v[f"{row.cell}: payback vs iCAC (payment)*"] = (
            "beyond 12" if pd.isna(row.payback_month_vs_cost) else int(row.payback_month_vs_cost))
    v["recommended cell ranked first on value less iCAC"] = d.iloc[0].cell
    return v


REPORT = {  # as printed in the Part I report (page / exhibit)
    "active members, Dec 2025": (3007, "p.10 Fig 6"),
    "contribution before acquisition, Dec 2025 ($)": (99473, "p.10"),
    "recorded acquisition spend, Dec 2025 ($)": (21915, "p.10"),
    "operating contribution after spend, Dec 2025 ($)": (77558, "p.10"),
    "six-payment retention, Jan-Jun 2024 joiners (%)": (52.2, "p.3, p.6"),
    "six-payment retention, Jan-Jun 2025 joiners (%)": (61.6, "p.3, p.6"),
    "cash after acquisition at 6th payment, 2024 Jan-Jun ($)": (-1, "p.3"),
    "cash after acquisition at 6th payment, 2025 Jan-Jun ($)": (46, "p.3"),
    "historical average CAC, 2024 Jan-Jun ($)": (108, "p.3"),
    "six-payment contribution, 2024 Jan-Jun ($)": (107, "p.3"),
    "historical average CAC, 2025 Jan-Jun ($)": (85, "p.3"),
    "six-payment contribution, 2025 Jan-Jun ($)": (131, "p.3"),
    "retention triangle 2024-01, payment 6 (%)": (51, "Fig 3"),
    "retention triangle 2024-01, payment 24 (%)": (20, "Fig 3"),
    "retention triangle 2025-06, payment 6 (%)": (61, "Fig 3"),
    "retention triangle 2025-11, payment 2 (%)": (89, "Fig 3"),
    "net 12-payment value, Jan 2024 cohort ($)": (56, "p.12"),
    "net 12-payment value, Jan 2025 cohort ($)": (106, "p.12"),
    "recommended cell ranked first on value less iCAC": ("Search / build skill", "p.14 Table 6"),
}
CELL_REPORT = {  # Table 4 (value, forecast share, hist CAC), Table 5/6 (iCAC, interval, break-even), Fig 10 (payback)
    "Search / build skill": (284, 46, 85, 151, 215, 53.0, 6),
    "Partner / build skill": (300, 47, 81, 239, 439, 79.8, 9),
    "Search / save time": (187, 38, 79, 256, 500, 137.0, "beyond 12"),
    "Partner / save time": (215, 41, 72, 297, 678, 138.2, "beyond 12"),
}
for cell, (val, fs, hc, icac, up, be, pb) in CELL_REPORT.items():
    REPORT[f"{cell}: benchmark cohort"] = ("2025-07", "p.12")
    REPORT[f"{cell}: historical CAC ($)"] = (hc, "Table 4/5")
    REPORT[f"{cell}: latest iCAC ($)"] = (icac, "Table 5/6")
    REPORT[f"{cell}: iCAC 95% upper ($)"] = (up, "Table 6")
    REPORT[f"{cell}: first-year value before CAC ($)*"] = (val, "Table 4/6")
    REPORT[f"{cell}: forecast share of value (%)*"] = (fs, "Table 4")
    REPORT[f"{cell}: break-even value share (%)*"] = (be, "Table 6")
    REPORT[f"{cell}: payback vs iCAC (payment)*"] = (pb, "Fig 10")


def reconcile() -> pd.DataFrame:
    dash = dashboard_values()
    rows = []
    for key, (rep, src) in REPORT.items():
        got = dash[key]
        model_based = key.endswith("*")
        if isinstance(rep, str) or isinstance(got, str):
            ok, diff = str(rep) == str(got), ""
        elif model_based and not key.endswith("(payment)*"):
            rel = (got - rep) / abs(rep)
            ok, diff = abs(rel) <= FORECAST_TOL, f"{100 * rel:+.1f}%"
        else:
            decimals = 1 if isinstance(rep, float) else 0
            ok, diff = round(got, decimals) == rep, f"{got - rep:+.2f}"
        rows.append({"item": key, "report": rep, "dashboard": got if isinstance(got, str) else round(got, 2),
                     "difference": diff, "type": "forecast-based" if model_based else "observed",
                     "source": src, "result": "match" if ok else "DIFFERS"})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    out = reconcile()
    pd.set_option("display.width", 220)
    pd.set_option("display.max_colwidth", 60)
    print("Check 2 - December 2025 dashboard vs Part I executive report")
    print(out.to_string(index=False))
    n_bad = (out.result != "match").sum()
    print(f"\n{len(out) - n_bad}/{len(out)} items match (observed: exact to printed rounding; "
          f"forecast-based (*): within {FORECAST_TOL:.0%}).")
    out.to_csv(Path(__file__).resolve().parents[1] / "docs" / "reconciliation_dec2025.csv", index=False)
    sys.exit(0 if n_bad == 0 else 1)
