# Calculation interface for the dashboard UI

```python
import metrics
bundle = metrics.load_all()            # ~0.1 s from cache/asof.pkl (rebuilds in ~3 min if data/code changed)
r = bundle["months"]["2025-06"]        # everything known by 30 June 2025
timeline = bundle["timeline"]          # one row per month: does the evidence support the recommendation?
```

`metrics.months()` returns the 24 selectable months, `"2024-01"` … `"2025-12"`.
`metrics.compute(month)` gives the same dictionary without the cache.

Every table that mixes actuals and projections has a `status` column: `observed` or `forecast`.
Draw observed values solid and forecast values dashed or hatched.

## Keys of `r`

| Key | Grain | Main columns | Dashboard use |
|---|---|---|---|
| `kpis` | dict | `as_of`, `cutoff_exclusive`, `active_members`, `month_contribution`, `month_acquisition_spend`, `customers_acquired`, `completed_holdout_tests`, `model_prior_only`, `age5_retention_2024_janjun` / `_2025_janjun`, `age5_cash_…` | Header KPI cards |
| `retention` | cohort × age × status | `cohort_month`, `age_month` (0 = joining month; payment = age + 1), `retained_share`, `n_retained`, `n_acquired`, `status` | **Retention triangle**: observed cells, plus forecast cells out to payment 12 |
| `mix` | cohort × channel × need | `n_acquired`, `share_of_cohort` | **Channel-by-need segment mix** (stacked bars by cohort) |
| `segments` | channel × need | `customers`, `share_of_customers`, `retained_at_sixth_payment`, `cohorts_with_six_receipts` | Segment summary table |
| `ltv_cohort` | cohort | `ltv_observed`, `ltv_forecast`, `ltv_before_cac`, `forecast_share`, `cac` (historical average), `net_ltv`, `payback_month`, `payback_status` | **Contribution LTV**, **CAC**, **payback** by cohort |
| `ltv_cell` | cohort × channel × need | same columns | Segment-level LTV and CAC |
| `cash_cohort` | cohort × age × status | `cumulative_contribution_per_customer`, `cash_per_customer` (after historical CAC) | **Payback**: cash triangle and curves |
| `cash_cell` | cohort × cell × age × status | same columns | Segment payback curves |
| `tests` | completed holdout test | `test_id`, `enrollment_month`, `channel`, `primary_need`, `icac`, `icac_ci_lower`, `icac_ci_upper`, `credited_cac`, `incremental_buyers` | **iCAC** history. Empty before July 2025 |
| `decision` | channel × need | `benchmark_cohort`, `value_before_cac`, `value_forecast_share`, `historical_cac`, `cost_basis`, `cost`, `icac_ci_lower/upper`, `value_less_cost`, `break_even_value_share`, `payback_month_vs_cost`, `rank` | **Acquisition decision** table. Empty before June 2024 |
| `company` | calendar month | `active_members`, `net_revenue`, `contribution`, `acquisition_spend` | Company trend lines |
| `model_params` | dict | sBG MAP coefficients | Technical note |

## Recommendation evidence (`timeline`)

`metrics.recommendation_evidence(month)` tests the report's recommendation,
"expand Search / build skill", using only that month's evidence. It is supported when all three hold:

1. `has_icac`: a completed holdout test measures the incremental cost.
2. `ranked_first`: Search / build skill has the largest value less iCAC.
3. `icac_interval_below_value`: its entire 95% iCAC interval lies below its value benchmark.

The first month with `supported == True` is **2025-12**. The December test closes on 1 January 2026, which is the cutoff for December.
