# Studio North monthly dashboard

This dashboard lets a manager step through **January 2024 to December 2025**. Each month shows only what was known at that month's end:

- retention triangle
- channel-by-need segment mix
- contribution LTV
- CAC and iCAC
- payback

Observed values and model forecasts are labelled separately.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync --frozen
uv run streamlit run app.py          # opens the dashboard in your browser
```

`cache/asof.pkl` holds all 24 months precomputed, so the dashboard opens instantly. If the data or `metrics.py` change, the cache is rebuilt automatically, which takes about 3 minutes. You can also rebuild it yourself with `uv run python metrics.py`.

## Checks

```bash
uv run python checks/check_early_month.py 2024-06    # Check 1: independent recomputation of an early month
uv run python checks/reconcile_final_month.py        # Check 2: December 2025 vs the Part I report (51/51 match)
uv run python checks/run_all_checks.py               # every month: Check 1, SQL invariants, forecast sanity (~6 min)
```

Results and explanations are in [docs/reconciliation.md](docs/reconciliation.md).

## How "only data available by month-end" is enforced

For a selected month, the cutoff is the first instant of the next month (exclusive).

| Source | Included when |
|---|---|
| transactions | `occurred_at` < cutoff |
| subscription cycles | `renewal_due_at` < cutoff (outcome known) |
| campaign spend | `spend_date` < cutoff |
| channel holdout tests | `followup_end_at` ≤ cutoff (31-day window closed) |

The filtered records then pass through the course's canonical SQL (`canonical_views.sql`, unchanged), so observed numbers use the report's definitions. Forecasts come from refitting the retention model at each cutoff. See [docs/INTERFACE.md](docs/INTERFACE.md) for every table and column.

## Project layout

| Path | Contents |
|---|---|
| `app.py` | Streamlit dashboard: month slider, evidence strip, KPI cards, and tabs for the retention triangle, segment mix, LTV & CAC, payback, acquisition decision, and method |
| `.streamlit/config.toml` | Light theme, Pretendard font, usage statistics off |
| `static/fonts/` | Bundled Pretendard font (SIL Open Font License, see `Pretendard-LICENSE.txt`), so the dashboard looks the same offline |
| `metrics.py` | As-of calculation engine: `compute(month)`, `load_all()`, `recommendation_evidence(month)` |
| `canonical_views.sql` | Course SQL views, copied from `customer-economics-lab` |
| `checks/` | Check 1 and Check 2 |
| `docs/` | Interface, reconciliation, month-by-month evidence timeline, walkthrough script |
| `data/` | Public Studio North records (MIT licence, see `data/LICENSE-course-data`) |

Data source: [longxiutian/customer-economics-lab](https://github.com/longxiutian/customer-economics-lab), dataset 5.1.
