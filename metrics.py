"""As-of calculation engine for the Studio North monthly dashboard.

``compute("2024-06")`` rebuilds every dashboard number using only records that
were available by the end of June 2024. Nothing dated on or after the cutoff
(the first day of the following month) enters the calculation:

* transactions        occurred_at       < cutoff
* subscription cycles renewal_due_at    < cutoff   (renewal outcome known)
* campaign spending   spend_date        < cutoff
* channel holdouts    followup_end_at   <= cutoff  (31-day window closed)

The filtered sources are passed through the course's canonical SQL
(``canonical_views.sql``, copied unchanged from customer-economics-lab), so the
observed numbers use exactly the report's definitions. Forecasts come from a
light shifted-Beta-Geometric retention model refit at every cutoff (MAP
estimate with the report's priors) and an empirical contribution-per-member
curve. Every output row carries ``status`` = ``observed`` or ``forecast``.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
VIEWS_SQL = ROOT / "canonical_views.sql"

FIRST_MONTH, LAST_MONTH = "2024-01", "2025-12"
HORIZON = 12              # first twelve monthly receipts (ages 0-11)
MONTHLY_DISCOUNT = 0.01   # report convention: receipt t = age + 1
CELLS = [("search", "build_skill"), ("partner", "build_skill"),
         ("search", "save_time"), ("partner", "save_time")]
RECOMMENDED = ("search", "build_skill")   # the report's recommended campaign

SCHEMAS = {
    "people": {"person_id": "VARCHAR", "record_created_at": "TIMESTAMP", "attributes_recorded_at": "TIMESTAMP",
               "age_band": "VARCHAR", "household_type": "VARCHAR", "primary_need": "VARCHAR", "region": "VARCHAR"},
    "subscription_periods": {"period_id": "VARCHAR", "subscription_id": "VARCHAR", "person_id": "VARCHAR",
                             "period_start": "DATE", "period_end": "DATE", "renewal_due_at": "TIMESTAMP",
                             "renewal_outcome": "VARCHAR", "cancellation_effective_at": "TIMESTAMP",
                             "plan_tier": "VARCHAR"},
    "transactions": {"transaction_id": "VARCHAR", "person_id": "VARCHAR", "period_id": "VARCHAR",
                     "occurred_at": "TIMESTAMP", "transaction_type": "VARCHAR", "related_transaction_id": "VARCHAR",
                     "order_id": "VARCHAR", "charge_type": "VARCHAR", "quantity": "INTEGER",
                     "unit_price": "DECIMAL(12,2)", "gross_amount": "DECIMAL(12,2)",
                     "discount_amount": "DECIMAL(12,2)", "refund_amount": "DECIMAL(12,2)",
                     "variable_cost": "DECIMAL(12,2)"},
    "campaign_spend": {"campaign_id": "VARCHAR", "spend_date": "DATE", "channel": "VARCHAR",
                       "target_need": "VARCHAR", "media_spend": "DECIMAL(12,2)",
                       "other_acquisition_spend": "DECIMAL(12,2)"},
    "acquisition_attribution": {"person_id": "VARCHAR", "first_paid_transaction_id": "VARCHAR",
                                "credited_campaign_id": "VARCHAR", "source_type": "VARCHAR",
                                "attribution_rule": "VARCHAR", "credited_at": "TIMESTAMP"},
    "channel_holdouts": {"test_id": "VARCHAR", "channel": "VARCHAR", "primary_need": "VARCHAR",
                         "assigned_at": "TIMESTAMP", "followup_end_at": "TIMESTAMP", "arm": "VARCHAR",
                         "n_assigned": "INTEGER", "n_buyers": "INTEGER", "media_spend": "DECIMAL(12,2)",
                         "other_acquisition_spend": "DECIMAL(12,2)"},
}
AS_OF_FILTERS = {
    "people": "TRUE",  # profiles are joined only to customers acquired before the cutoff
    "subscription_periods": "renewal_due_at < CUTOFF",
    "transactions": "occurred_at < CUTOFF",
    "campaign_spend": "spend_date < CUTOFF",
    "acquisition_attribution": "credited_at < CUTOFF",
    "channel_holdouts": "followup_end_at <= CUTOFF",
}


def months() -> list[str]:
    """All selectable dashboard months, 'YYYY-MM'."""
    return [str(p) for p in pd.period_range(FIRST_MONTH, LAST_MONTH, freq="M")]


def cutoff_for(as_of: str) -> pd.Timestamp:
    """Exclusive cutoff: the first instant after the selected month ends."""
    return (pd.Period(as_of, freq="M") + 1).to_timestamp()


# --------------------------------------------------------------------------- observed (SQL)
def _observed_tables(as_of: str, data_dir: Path = DATA_DIR) -> dict[str, pd.DataFrame]:
    cutoff = cutoff_for(as_of)
    cut_sql = f"TIMESTAMP '{cutoff:%Y-%m-%d %H:%M:%S}'"
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'; SET threads=1;")
    con.execute(f"CREATE VIEW lab_settings AS SELECT {cut_sql} AS data_as_of")
    for name, cols in SCHEMAS.items():
        types = ", ".join(f"'{k}': '{v}'" for k, v in cols.items())
        path = (data_dir / f"{name}.csv").as_posix()
        con.execute(f"CREATE VIEW raw_{name} AS SELECT * FROM read_csv('{path}', header=true, "
                    f"columns={{{types}}}, nullstr='')")
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM raw_{name} "
                    f"WHERE {AS_OF_FILTERS[name].replace('CUTOFF', cut_sql)}")
    con.execute(VIEWS_SQL.read_text(encoding="utf-8"))
    out = {}
    for view in ["cohort_age_summary", "cohort_acquisition_costs", "monthly_spend", "company_totals",
                 "cohort_cash_economics", "channel_cac"]:
        df = con.execute(f"SELECT * FROM {view}").df()
        for col in df.columns:
            if df[col].dtype == object and col not in ("channel", "primary_need", "test_id"):
                try:
                    df[col] = pd.to_numeric(df[col])
                except (ValueError, TypeError):
                    pass
        out[view] = df
    con.close()
    for df in out.values():
        for col in ("cohort_month", "calendar_month", "test_month"):
            if col in df:
                df[col] = pd.to_datetime(df[col]).dt.to_period("M").astype(str)
    return out


# --------------------------------------------------------------------------- retention model
def _design(channel: str, need: str, cohort_index: int) -> tuple[np.ndarray, np.ndarray]:
    build, partner = float(need == "build_skill"), float(channel == "partner")
    trend = (cohort_index - 11.5) / 11.5
    return np.array([1.0, build, partner, trend]), np.array([1.0, build, partner])


PRIOR_MEAN = np.array([-2.5, 0, 0, 0, np.log(4), 0, 0])  # report priors (Table 21)
PRIOR_SD = np.array([1.0, 0.5, 0.5, 0.5, 1.0, 0.5, 0.5])


def _hazard(params: np.ndarray, xm: np.ndarray, xc: np.ndarray, t: np.ndarray) -> np.ndarray:
    mu = expit(xm @ params[:4])
    phi = np.exp(xc @ params[4:])
    alpha, beta = mu * phi, (1 - mu) * phi
    return alpha / (alpha + beta + t - 1)


def fit_retention(cas: pd.DataFrame) -> dict:
    """MAP shifted-Beta-Geometric with need/channel/cohort-trend mean and need/channel concentration."""
    cell = cas.sort_values("age_month").copy()
    cell["prev"] = cell.groupby(["cohort_month", "channel", "primary_need"])["n_retained"].shift()
    trans = cell[(cell.age_month >= 1) & (cell.prev > 0)]
    if len(trans):
        xm = np.vstack([_design(c, n, i)[0] for c, n, i in zip(trans.channel, trans.primary_need, trans.cohort_index)])
        xc = np.vstack([_design(c, n, i)[1] for c, n, i in zip(trans.channel, trans.primary_need, trans.cohort_index)])
        t, n_at_risk, k = trans.age_month.to_numpy(float), trans.prev.to_numpy(float), trans.n_retained.to_numpy(float)
    else:
        xm = xc = t = n_at_risk = k = None

    def neg_log_post(p):
        lp = -0.5 * np.sum(((p - PRIOR_MEAN) / PRIOR_SD) ** 2)
        if xm is not None:
            h = np.clip(_hazard(p, xm, xc, t), 1e-12, 1 - 1e-12)
            lp += np.sum(k * np.log1p(-h) + (n_at_risk - k) * np.log(h))
        return -lp

    res = minimize(neg_log_post, PRIOR_MEAN.copy(), method="L-BFGS-B")
    return {"params": res.x, "n_transitions": int(0 if trans is None else len(trans)),
            "renewal_trials": int(0 if xm is None else n_at_risk.sum()), "prior_only": xm is None}


def survival_path(params: np.ndarray, channel: str, need: str, cohort_index: int,
                  last_age: int, last_n: float, to_age: int) -> dict[int, float]:
    """Expected retained members for ages last_age+1..to_age, conditional on last observed count."""
    xm, xc = _design(channel, need, cohort_index)
    out, n = {}, float(last_n)
    for age in range(last_age + 1, to_age + 1):
        n *= 1 - float(_hazard(params, xm[None, :], xc[None, :], np.array([age]))[0])
        out[age] = n
    return out


# --------------------------------------------------------------------------- contribution per member
def contribution_curves(cas: pd.DataFrame, to_age: int) -> dict[tuple[str, str], dict[int, float]]:
    """Contribution per retained member by cell and age, pooled over cohorts observed at that age.

    Ages past the cell's oldest observed age repeat the mean of its last three
    observed renewal ages (flat extrapolation; age 0 is used only when no renewal
    has been observed yet)."""
    curves = {}
    for ch, nd in CELLS:
        g = cas[(cas.channel == ch) & (cas.primary_need == nd) & (cas.n_retained > 0)]
        agg = g.groupby("age_month")[["contribution", "n_retained"]].sum()
        cpr = (agg.contribution / agg.n_retained).to_dict()
        renewal = [a for a in sorted(cpr) if a >= 1]
        tail = np.mean([cpr[a] for a in renewal[-3:]]) if renewal else cpr.get(0, 0.0)
        curves[(ch, nd)] = {a: cpr.get(a, tail) if a <= max(cpr, default=0) else tail
                            for a in range(0, to_age + 1)}
    return curves


# --------------------------------------------------------------------------- main entry point
@lru_cache(maxsize=None)
def compute(as_of: str) -> dict:
    """Return every dashboard table using only information available by the end of ``as_of``."""
    obs = _observed_tables(as_of)
    cas = obs["cohort_age_summary"]
    model = fit_retention(cas)
    to_age = max(HORIZON - 1, int(cas.age_month.max()))
    curves = contribution_curves(cas, to_age)

    # ---- cell-level paths: observed ages, then forecasts to the 12-receipt horizon
    rows = []
    for (cm, ci, ch, nd), g in cas.groupby(["cohort_month", "cohort_index", "channel", "primary_need"]):
        g = g.sort_values("age_month")
        n_acq = int(g.n_acquired.iloc[0])
        for r in g.itertuples():
            rows.append((cm, ci, ch, nd, r.age_month, n_acq, float(r.n_retained), float(r.net_revenue),
                         float(r.contribution), "observed"))
        last = g.iloc[-1]
        if last.age_month < HORIZON - 1:
            path = survival_path(model["params"], ch, nd, ci, int(last.age_month), last.n_retained, HORIZON - 1)
            for age, n in path.items():
                rows.append((cm, ci, ch, nd, age, n_acq, n, np.nan, n * curves[(ch, nd)][age], "forecast"))
    cells = pd.DataFrame(rows, columns=["cohort_month", "cohort_index", "channel", "primary_need", "age_month",
                                        "n_acquired", "n_retained", "net_revenue", "contribution", "status"])
    cells["discounted_contribution"] = cells.contribution / (1 + MONTHLY_DISCOUNT) ** (cells.age_month + 1)

    # ---- acquisition cost (historical average CAC, recorded spend / acquired customers)
    cac_cell = obs["cohort_acquisition_costs"][["cohort_month", "channel", "primary_need", "acquisition_spend"]]
    spend = obs["monthly_spend"].rename(columns={"calendar_month": "cohort_month"})

    def value_table(keys: list[str], spend_df: pd.DataFrame) -> pd.DataFrame:
        h = cells[cells.age_month < HORIZON]
        n = cells.drop_duplicates(keys + ["channel", "primary_need"]).groupby(keys).n_acquired.sum()
        part = h.pivot_table(index=keys, columns="status", values="discounted_contribution",
                             aggfunc="sum", fill_value=0.0)
        for s in ("observed", "forecast"):
            if s not in part:
                part[s] = 0.0
        t = pd.DataFrame({"n_acquired": n}).join(part).reset_index()
        t["ltv_observed"] = t.observed / t.n_acquired
        t["ltv_forecast"] = t.forecast / t.n_acquired
        t["ltv_before_cac"] = t.ltv_observed + t.ltv_forecast
        t["forecast_share"] = np.where(t.ltv_before_cac != 0, t.ltv_forecast / t.ltv_before_cac, np.nan)
        t["observed_receipts"] = t.cohort_month.map(
            cells[cells.status == "observed"].groupby("cohort_month").age_month.max() + 1).clip(upper=HORIZON)
        t = t.merge(spend_df, on=keys, how="left")
        t["cac"] = t.acquisition_spend / t.n_acquired
        t["net_ltv"] = t.ltv_before_cac - t.cac
        return t.drop(columns=["observed", "forecast"])

    ltv_cohort = value_table(["cohort_month"], spend)
    ltv_cell = value_table(["cohort_month", "channel", "primary_need"], cac_cell)

    # ---- cash after acquisition (undiscounted) and payback, cohort level and cell level
    def cash_table(keys: list[str], value: pd.DataFrame) -> pd.DataFrame:
        c = cells.groupby(keys + ["age_month", "status"], as_index=False).contribution.sum()
        c = c.sort_values(keys + ["age_month"]).merge(value[keys + ["n_acquired", "cac"]], on=keys)
        c["cumulative_contribution_per_customer"] = c.groupby(keys).contribution.cumsum() / c.n_acquired
        c["cash_per_customer"] = c.cumulative_contribution_per_customer - c.cac
        return c

    def add_payback(value: pd.DataFrame, cash: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
        hit = cash[cash.cash_per_customer >= 0].sort_values("age_month").groupby(keys).first()
        first = hit[["age_month", "status"]].rename(columns={"age_month": "payback_age",
                                                             "status": "payback_status"}).reset_index()
        merged = value.merge(first, on=keys, how="left")
        merged["payback_month"] = merged.payback_age + 1   # payment number, 1 = joining month
        merged["payback_status"] = merged.payback_status.fillna("not within 12 payments")
        return merged

    cash_cohort = cash_table(["cohort_month"], ltv_cohort)
    cash_cell = cash_table(["cohort_month", "channel", "primary_need"], ltv_cell)
    ltv_cohort = add_payback(ltv_cohort, cash_cohort, ["cohort_month"])
    ltv_cell = add_payback(ltv_cell, cash_cell, ["cohort_month", "channel", "primary_need"])

    # ---- retention triangle (cohort level)
    ret = cells.groupby(["cohort_month", "age_month", "status"], as_index=False).agg(
        n_retained=("n_retained", "sum"), n_acquired=("n_acquired", "sum"))
    ret["retained_share"] = ret.n_retained / ret.n_acquired

    # ---- segment mix
    mix = cas[cas.age_month == 0].groupby(["cohort_month", "channel", "primary_need"], as_index=False).n_acquired.sum()
    mix["share_of_cohort"] = mix.n_acquired / mix.groupby("cohort_month").n_acquired.transform("sum")
    seg_rows = []
    for ch, nd in CELLS:
        a5 = cas[(cas.channel == ch) & (cas.primary_need == nd) & (cas.age_month == 5)]
        g0 = cas[(cas.channel == ch) & (cas.primary_need == nd) & (cas.age_month == 0)]
        seg_rows.append({"channel": ch, "primary_need": nd, "customers": int(g0.n_acquired.sum()),
                         "share_of_customers": g0.n_acquired.sum() / mix.n_acquired.sum(),
                         "cohorts_with_six_receipts": int(len(a5)),
                         "retained_at_sixth_payment": a5.n_retained.sum() / a5.n_acquired.sum() if len(a5) else np.nan})
    segments = pd.DataFrame(seg_rows)

    # ---- acquisition tests and the channel decision
    tests = obs["channel_cac"].copy()
    tests["enrollment_month"] = tests.test_month
    decision = _decision(as_of, ltv_cell, cash_cell, cells, tests)

    # ---- company series and headline KPIs
    company = obs["company_totals"].rename(columns={"n_retained": "active_members"})
    latest = company[company.calendar_month == as_of].iloc[0]
    kpis = {
        "as_of": as_of, "cutoff_exclusive": f"{cutoff_for(as_of):%Y-%m-%d}",
        "customers_acquired": int(mix.n_acquired.sum()), "cohorts": int(mix.cohort_month.nunique()),
        "active_members": int(latest.active_members),
        "month_contribution": float(latest.contribution), "month_acquisition_spend": float(latest.acquisition_spend),
        "completed_holdout_tests": int(len(tests)),
        "renewal_trials_in_model": model["renewal_trials"], "model_prior_only": model["prior_only"],
    }
    kpis.update(_matched_comparison(as_of, cas, cash_cohort))

    return {"kpis": kpis, "retention": ret, "mix": mix, "segments": segments,
            "ltv_cohort": ltv_cohort, "ltv_cell": ltv_cell, "cash_cohort": cash_cohort,
            "cash_cell": cash_cell, "tests": tests, "decision": decision, "company": company,
            "cells": cells, "model_params": dict(zip(
                ["mean_intercept", "mean_build_skill", "mean_partner", "mean_cohort_trend",
                 "conc_intercept", "conc_build_skill", "conc_partner"], model["params"].round(4)))}


def _matched_comparison(as_of: str, cas: pd.DataFrame, cash_cohort: pd.DataFrame) -> dict:
    """Report headline: Jan-Jun joiners one year apart at the sixth payment (age 5), when observable."""
    a5 = cas[cas.age_month == 5].groupby("cohort_month")[["n_acquired", "n_retained"]].sum()
    cash5 = cash_cohort[(cash_cohort.age_month == 5) & (cash_cohort.status == "observed")].set_index("cohort_month")
    out = {}
    # compare the same joining months one year apart: only Jan-Jun months observed in BOTH years
    matched = [m for m in range(1, 7) if f"2025-{m:02d}" in a5.index and f"2024-{m:02d}" in a5.index]
    if not matched:
        return out
    out["age5_matched_months"] = len(matched)
    for year in (2024, 2025):
        cohorts = [f"{year}-{m:02d}" for m in matched]
        if cohorts:
            w = a5.loc[cohorts]
            out[f"age5_retention_{year}_janjun"] = w.n_retained.sum() / w.n_acquired.sum()
            out[f"age5_cash_{year}_janjun"] = float(np.average(cash5.loc[cohorts, "cash_per_customer"],
                                                               weights=cash5.loc[cohorts, "n_acquired"]))
            out[f"age5_cohorts_{year}"] = len(cohorts)
    return out


def _decision(as_of, ltv_cell, cash_cell, cells, tests) -> pd.DataFrame:
    """Pair each cell's value benchmark with its latest completed acquisition-cost evidence."""
    # benchmark: latest cohort with six observed receipts (age 5) in all four cells
    obs5 = cells[(cells.status == "observed") & (cells.age_month == 5)]
    full = obs5.groupby("cohort_month").apply(lambda g: len(g[["channel", "primary_need"]].drop_duplicates()),
                                              include_groups=False)
    full = full[full == len(CELLS)]
    if full.empty:
        return pd.DataFrame()
    bench = full.index.max()
    latest = tests.sort_values(["followup_end_at", "test_id"]).groupby(["channel", "primary_need"]).tail(1)
    rows = []
    for ch, nd in CELLS:
        v = ltv_cell[(ltv_cell.cohort_month == bench) & (ltv_cell.channel == ch) & (ltv_cell.primary_need == nd)].iloc[0]
        t = latest[(latest.channel == ch) & (latest.primary_need == nd)]
        tested = len(t) == 1
        has_test = tested and pd.notna(t.icac.iloc[0])
        # course rule: a completed test with nonpositive lift makes iCAC undefined (unbounded cost);
        # never fall back to an older or historical estimate in that case
        cost = float(t.icac.iloc[0]) if has_test else (np.inf if tested else float(v.cac))
        path = cash_cell[(cash_cell.cohort_month == bench) & (cash_cell.channel == ch) & (cash_cell.primary_need == nd)]
        cum = path.cumulative_contribution_per_customer.to_numpy()
        crossing = np.nonzero(cum[:HORIZON] >= cost)[0]
        rows.append({
            "channel": ch, "primary_need": nd, "benchmark_cohort": bench,
            "value_before_cac": float(v.ltv_before_cac), "value_forecast_share": float(v.forecast_share),
            "historical_cac": float(v.cac),
            "cost_basis": ("latest completed iCAC" if has_test else
                           "latest test: no positive lift (iCAC undefined)" if tested else
                           "historical CAC (no holdout test yet)"),
            "test_id": t.test_id.iloc[0] if has_test else None,
            "test_enrollment_month": t.test_month.iloc[0] if has_test else None,
            "cost": cost,
            "icac_ci_lower": float(t.icac_ci_lower.iloc[0]) if has_test else np.nan,
            "icac_ci_upper": float(t.icac_ci_upper.iloc[0]) if has_test else np.nan,
            "value_less_cost": float(v.ltv_before_cac) - cost,
            "break_even_value_share": cost / float(v.ltv_before_cac),
            "payback_month_vs_cost": int(crossing[0]) + 1 if len(crossing) else None,
        })
    d = pd.DataFrame(rows).sort_values("value_less_cost", ascending=False).reset_index(drop=True)
    d["rank"] = d.index + 1
    return d


def recommendation_evidence(as_of: str) -> dict:
    """Does the evidence available at ``as_of`` support 'expand Search / build skill'?

    Three conditions, all required:
      1. incremental cost evidence exists (a completed holdout test for the cell);
      2. Search / build skill has the largest value less iCAC of the four cells;
      3. its whole 95% iCAC interval lies below its value benchmark.
    """
    d = compute(as_of)["decision"]
    if d.empty:
        return {"as_of": as_of, "supported": False, "reason": "no cohort has six observed receipts yet"}
    rec = d[(d.channel == RECOMMENDED[0]) & (d.primary_need == RECOMMENDED[1])].iloc[0]
    has_icac = rec.cost_basis.startswith("latest completed iCAC")
    top = int(rec["rank"]) == 1
    interval_clear = has_icac and rec.icac_ci_upper < rec.value_before_cac
    return {"as_of": as_of, "supported": bool(has_icac and top and interval_clear),
            "has_icac": has_icac, "ranked_first": top, "icac_interval_below_value": bool(interval_clear),
            "leader": f"{d.iloc[0].channel} / {d.iloc[0].primary_need}",
            "value_less_cost": float(rec.value_less_cost)}


def evidence_timeline() -> pd.DataFrame:
    """recommendation_evidence for every dashboard month."""
    return pd.DataFrame([recommendation_evidence(m) for m in months()])


# --------------------------------------------------------------------------- precomputed cache for the app
CACHE = ROOT / "cache" / "asof.pkl"


def _data_fingerprint() -> str:
    import hashlib
    h = hashlib.sha256()
    for p in sorted(DATA_DIR.glob("*.csv")) + [VIEWS_SQL, Path(__file__)]:
        h.update(p.read_bytes())
    return h.hexdigest()


def build_cache() -> dict:
    """Compute all 24 months once (about 3 minutes) and save them for the dashboard."""
    import pickle
    bundle = {"fingerprint": _data_fingerprint(), "months": {m: compute(m) for m in months()},
              "timeline": evidence_timeline()}
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_bytes(pickle.dumps(bundle))
    return bundle


def load_all() -> dict:
    """Return {'months': {YYYY-MM: compute(...)}, 'timeline': DataFrame}; rebuilds the cache if stale."""
    import pickle
    if CACHE.exists():
        bundle = pickle.loads(CACHE.read_bytes())
        if bundle.get("fingerprint") == _data_fingerprint():
            return bundle
    return build_cache()


if __name__ == "__main__":
    b = build_cache()
    print(f"Saved {len(b['months'])} months to {CACHE.relative_to(ROOT)}")
    print(b["timeline"][["as_of", "supported", "leader", "has_icac", "ranked_first",
                         "icac_interval_below_value"]].to_string(index=False))
