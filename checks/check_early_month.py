"""Check 1: recompute an early dashboard month independently, using only records through its cutoff.

This script does not use DuckDB or the canonical SQL. It reads the raw CSVs with
pandas, drops every record dated on or after the cutoff, and rebuilds the
observed retention triangle, cohort sizes, historical average CAC, cumulative
cash per customer, active members and monthly contribution. It then compares
them with metrics.compute(<month>) and also confirms that no later record leaks
into that month (the same cells computed from the full Dec-2025 data match).

Usage:  uv run python checks/check_early_month.py [YYYY-MM]   (default 2024-06)
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import metrics  # noqa: E402

DATA = metrics.DATA_DIR
TOL = 1e-6


def independent(as_of: str) -> dict[str, pd.DataFrame]:
    cutoff = metrics.cutoff_for(as_of)
    def read(name: str, dates: list[str]) -> pd.DataFrame:
        df = pd.read_csv(DATA / f"{name}.csv")
        for col in dates:  # explicit ISO-8601 parsing; fails loudly instead of leaving strings
            df[col] = pd.to_datetime(df[col], format="ISO8601")
        return df

    tx = read("transactions", ["occurred_at"])
    sp = read("subscription_periods", ["period_start", "renewal_due_at"])
    spend = read("campaign_spend", ["spend_date"])
    tx, sp, spend = tx[tx.occurred_at < cutoff], sp[sp.renewal_due_at < cutoff], spend[spend.spend_date < cutoff]

    pay = tx[(tx.transaction_type == "payment") & (tx.gross_amount - tx.discount_amount > 0)]
    first = pay.sort_values(["occurred_at", "transaction_id"]).groupby("person_id").occurred_at.first()
    cohort = first.dt.to_period("M").rename("cohort")

    paid = sp[sp.renewal_outcome == "paid"].assign(month=lambda d: d.period_start.dt.to_period("M"))
    paid = paid.drop_duplicates(["person_id", "month"]).join(cohort, on="person_id")
    paid["age"] = (paid.month - paid.cohort).apply(lambda x: x.n)
    retained = paid.groupby(["cohort", "age"]).size().rename("n_retained")

    tx = tx.join(cohort, on="person_id")
    tx["month"] = tx.occurred_at.dt.to_period("M")
    tx["age"] = (tx.month - tx.cohort).apply(lambda x: x.n)
    tx["contribution"] = tx.gross_amount - tx.discount_amount - tx.refund_amount - tx.variable_cost
    contrib = tx.groupby(["cohort", "age"]).contribution.sum()

    n_acq = cohort.value_counts().rename("n_acquired")
    tri = pd.concat([retained, contrib], axis=1).fillna(0).reset_index()
    tri = tri.join(n_acq, on="cohort")
    tri["retained_share"] = tri.n_retained / tri.n_acquired

    month_spend = (spend.assign(m=spend.spend_date.dt.to_period("M"))
                   .assign(s=lambda d: d.media_spend + d.other_acquisition_spend).groupby("m").s.sum())
    tri["cac"] = tri.cohort.map(month_spend) / tri.n_acquired
    tri = tri.sort_values(["cohort", "age"])
    tri["cash_per_customer"] = tri.groupby("cohort").contribution.cumsum() / tri.n_acquired - tri.cac
    tri["cohort"] = tri.cohort.astype(str)

    company = {"active_members": int(paid[paid.month == pd.Period(as_of, "M")].person_id.nunique()),
               "month_contribution": float(tx[tx.month == pd.Period(as_of, "M")].contribution.sum())}
    return {"triangle": tri, "company": company}


def compare(as_of: str) -> list[tuple[str, bool, str]]:
    ind = independent(as_of)
    dash = metrics.compute(as_of)
    results = []

    ret = dash["retention"][dash["retention"].status == "observed"]
    m = ind["triangle"].merge(ret, left_on=["cohort", "age"], right_on=["cohort_month", "age_month"],
                              suffixes=("_ind", "_dash"), how="outer", indicator=True)
    results.append(("retention cells present in both", (m._merge == "both").all(),
                    f"{(m._merge == 'both').sum()} cells"))
    gap = (m.retained_share_ind - m.retained_share_dash).abs().max()
    results.append(("retention triangle", gap < TOL, f"max abs gap {gap:.2e}"))

    cash = dash["cash_cohort"][dash["cash_cohort"].status == "observed"]
    c = ind["triangle"].merge(cash, left_on=["cohort", "age"], right_on=["cohort_month", "age_month"])
    gap = (c.cash_per_customer_x - c.cash_per_customer_y).abs().max()
    results.append(("cash after acquisition per customer", gap < TOL, f"max abs gap {gap:.2e}"))
    cac = ind["triangle"].drop_duplicates("cohort").merge(dash["ltv_cohort"], left_on="cohort", right_on="cohort_month")
    gap = (cac.cac_x - cac.cac_y).abs().max()
    results.append(("historical average CAC", gap < TOL, f"max abs gap {gap:.2e}"))

    k = dash["kpis"]
    for key in ("active_members", "month_contribution"):
        ok = abs(ind["company"][key] - k[key]) < 0.005
        results.append((key, ok, f"independent {ind['company'][key]:,.2f} vs dashboard {k[key]:,.2f}"))

    results.append(("no holdout result before its 31-day window closes",
                    (pd.to_datetime(dash["tests"].followup_end_at) <= metrics.cutoff_for(as_of)).all(),
                    f"{len(dash['tests'])} completed tests visible"))
    results.append(("observed rows stop at the cutoff month",
                    (dash["cells"].query("status == 'observed'")
                     .eval("cohort_index + age_month").max() <= pd.Period(as_of, "M").ordinal
                     - pd.Period("2024-01", "M").ordinal), "latest observed calendar month <= as-of"))

    # leakage: the same observed cells computed later (Dec 2025) must be identical
    late = metrics.compute(metrics.LAST_MONTH)["cells"].query("status == 'observed'")
    early = dash["cells"].query("status == 'observed'")
    keys = ["cohort_month", "channel", "primary_need", "age_month"]
    j = early.merge(late, on=keys, suffixes=("_early", "_late"))
    gap = max((j.n_retained_early - j.n_retained_late).abs().max(),
              (j.contribution_early - j.contribution_late).abs().max())
    results.append(("observed cells unchanged when later data arrive", len(j) == len(early) and gap < TOL,
                    f"{len(j)} cells, max gap {gap:.2e}"))
    return results


if __name__ == "__main__":
    month = sys.argv[1] if len(sys.argv) > 1 else "2024-06"
    rows = compare(month)
    print(f"Check 1 - independent recomputation for {month} (cutoff {metrics.cutoff_for(month):%Y-%m-%d}, exclusive)")
    for name, ok, detail in rows:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    sys.exit(0 if all(ok for _, ok, _ in rows) else 1)
