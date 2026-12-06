# Checks: an early month, and the final month against the report

## Check 1: an early month recomputed independently

`uv run python checks/check_early_month.py 2024-06`

This check rebuilds June 2024 directly from the raw CSVs with pandas, without the SQL engine. It keeps only records dated before 1 July 2024 and compares the results with the dashboard.

| Check | Result |
|---|---|
| Retention triangle (21 observed cells) | identical |
| Cash after acquisition per customer | identical (gap < 1e-13) |
| Historical average CAC per cohort | identical |
| Active members, June 2024 | 793 = 793 |
| Contribution, June 2024 | $20,067.00 = $20,067.00 |
| Holdout results visible | 0 (the first test closes 1 Aug 2025) |
| Same observed cells computed again from Dec 2025 data | identical: no later record leaks into June 2024 |

The same script also passes for 2025-09. Only 8 holdout tests are visible then (the July and August waves). The September wave closes on 2 October 2025, so it is correctly excluded.

## Check 2: December 2025 against the Part I executive report

`uv run python checks/reconcile_final_month.py` writes `docs/reconciliation_dec2025.csv`.

**51 of 51 items match.**

- **Observed quantities match the printed values to the report's rounding.** These include active members, December contribution and spend, matched six-payment retention (52.2% → 61.6%), CAC ($108 → $85), cash ($-1 → $46), triangle cells, the fully observed net values ($56, $106), historical CAC by cell, and the latest iCAC and its interval.
- **Forecast-based quantities are within 2% of the report.** These are first-year value, forecast share and break-even share for the July 2025 benchmark. For example, Search / build skill is $280 vs $284.
- **The decision-relevant results are identical.** iCAC payback is at payment 6 and 9, and beyond 12 for both save-time cells. Search / build skill ranks first.

### Why forecast-based values differ slightly

The report uses the full hierarchical NumPyro model, fitted once with data through December 2025. The dashboard has to refit at each of 24 cutoffs, so it uses a lighter version of the same model:

| | Report | Dashboard |
|---|---|---|
| Retention | sBG, NUTS posterior, per-cohort random effects | Same sBG likelihood and priors, MAP estimate, no per-cohort random effect |
| Revenue / contribution | Gamma revenue model × observed contribution shares | Pooled observed contribution per retained member by cell and age; flat beyond the oldest observed age |
| Refit | once, at 2026-01-01 | at every month-end cutoff |

The retention coefficients at December 2025 are nearly the same as the report's posterior means in Table 21:

| Coefficient | Report | Dashboard |
|---|---|---|
| mean intercept | −1.353 | −1.349 |
| build skill | −0.883 | −0.880 |
| cohort trend | −0.366 | −0.362 |

The remaining 1–2% gap in value comes from the forecast tail, which is 37–46% of the benchmark value. Observed contribution is identical.

### All cohorts against the course reference model (December 2025)

For the 11 cohorts that still need a forecast, the dashboard's 12-payment value is between 0.1% and 3.7% below the reference model's posterior mean. The gap grows with the cohort's forecast share:

| Cohort | Forecast share | Gap |
|---|---|---|
| Feb 2025 | 7% | −0.1% |
| Dec 2025 | 90% | −3.7% |

Forecast payback matches for 10 of the 11 cohorts. The exception is the newest cohort, December 2025, which is 90% forecast: the dashboard says payment 4 and the reference says payment 3. The dashboard is therefore slightly conservative for the youngest cohorts.

### Forecast accuracy on a historical origin

Standing at December 2024 with only data available then, the dashboard forecast the 12-payment value of the 11 incomplete 2024 cohorts. Compared with the values realised later, the mean absolute error is **$3.93 per customer**. For comparison, the report's model scores $4.01 and the naive baseline $24.67 (Table 24). The largest miss is the December 2024 cohort (+$18), which had only its joining month observed.

## Full sweep

`uv run python checks/run_all_checks.py` runs about 6 minutes. For **every one of the 24 months** it checks:

- Check 1
- the course SQL invariants (unique customer-months, retention never rises, ledger and spend reconcile, nothing after the cutoff)
- forecast sanity (forecasts only after the last observed month, membership never rises, value = observed + forecast, no missing values)
- holdout timing

It runs with pandas and numpy warnings treated as errors. Result: 24 × 35 checks passed, Check 2 51/51.

Note: `data/channel_holdouts.csv` mixes two timestamp spellings (`2025-08-01 00:00:00` and `2025-09-01T00:00:00`). The dashboard reads it with DuckDB, which handles both, and the checks parse it as ISO 8601.
