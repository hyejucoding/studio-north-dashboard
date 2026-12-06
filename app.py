"""Studio North monthly dashboard.

Run:  uv run streamlit run app.py

Step through January 2024 - December 2025. Every number on screen is computed
by metrics.compute(<month>) from records available by that month's end.
Solid / filled = observed. Dashed / hatched / faded = model forecast.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import metrics

st.set_page_config(page_title="Studio North Monthly Dashboard", layout="wide")

# ---------------------------------------------------------------- palette (dataviz reference instance)
CELL_COLORS = {  # fixed categorical order; colour follows the segment, never its rank
    ("search", "build_skill"): "#257de0",
    ("partner", "build_skill"): "#f47230",
    ("search", "save_time"): "#00b894",
    ("partner", "save_time"): "#f2a600",
}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
GOOD, CRITICAL = "#0aac23", "#dc3c3d"
SEQ_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]


def cell_name(ch: str, nd: str) -> str:
    return f"{ch.title()} / {nd.replace('_', ' ')}"


def money(x: float, decimals: int = 0) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"-${abs(x):,.{decimals}f}" if x < 0 else f"${x:,.{decimals}f}"


def style(fig: go.Figure, height: int = 380, **kw) -> go.Figure:
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="white",
                      paper_bgcolor="white", font=dict(family="Pretendard, sans-serif", color=INK, size=12),
                      hoverlabel=dict(bgcolor="white", font=dict(family="Pretendard, sans-serif")),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0), **kw)
    fig.update_xaxes(showgrid=False, linecolor=GRID, tickfont=dict(color=INK2))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor=GRID, tickfont=dict(color=INK2))
    return fig


@st.cache_resource(show_spinner="Loading all 24 months (first run builds the cache, about 3 minutes)…")
def load():
    return metrics.load_all()


bundle = load()
MONTHS = metrics.months()
timeline = bundle["timeline"].set_index("as_of")

# ---------------------------------------------------------------- month stepper
if "month" not in st.session_state:
    st.session_state.month = MONTHS[0]


def step(delta: int) -> None:
    i = MONTHS.index(st.session_state.month) + delta
    st.session_state.month = MONTHS[min(max(i, 0), len(MONTHS) - 1)]


st.title("Studio North Customer Economics by Month")
st.caption("Each view uses only records available by the end of the selected month. "
           "**Solid / filled = observed.  Dashed / hatched / faded = model forecast.**")

c1, c2, c3 = st.columns([1, 10, 1], vertical_alignment="bottom")
c1.button("◀ Prev", on_click=step, args=(-1,), width="stretch", disabled=st.session_state.month == MONTHS[0])
c3.button("Next ▶", on_click=step, args=(1,), width="stretch", disabled=st.session_state.month == MONTHS[-1])
c2.select_slider("Month-end", options=MONTHS, key="month",
                 format_func=lambda m: pd.Period(m, "M").strftime("%b %Y"))
month = st.session_state.month
r = bundle["months"][month]
k = r["kpis"]
label = pd.Period(month, "M").strftime("%B %Y")

# ---------------------------------------------------------------- recommendation evidence banner
ev = timeline.loc[month]
first_supported = timeline[timeline.supported].index.min()
if ev.supported:
    st.success(f"**Evidence supports the recommendation at {label}: expand Search / build skill.** "
               f"First month this holds: **{pd.Period(first_supported, 'M').strftime('%B %Y')}**.", icon="✅")
else:
    st.warning(f"**At {label} the evidence does not yet support 'expand Search / build skill'.**", icon="⏳")


def tick(flag) -> str:
    return "✅" if flag is True or flag == 1 else ("❌" if flag is False or flag == 0 else "—")


b1, b2, b3, b4 = st.columns(4)
b1.markdown(f"**Leading segment** (value − cost)  \n{ev.leader.replace('_', ' ').title() if isinstance(ev.leader, str) else '— (no cohort with 6 payments yet)'}")
b2.markdown(f"{tick(ev.has_icac)} **Incremental cost measured**  \nholdout test completed")
b3.markdown(f"{tick(ev.ranked_first)} **Search / build skill ranks first**  \non value less cost")
b4.markdown(f"{tick(ev.icac_interval_below_value)} **Whole 95% iCAC interval**  \nbelow its value")

# 24-month evidence strip
strip = timeline.reset_index()
strip["state"] = np.where(strip.supported, "supported",
                          np.where(strip.leader.fillna("").str.startswith("search / build"), "Search/build leads, not yet robust",
                                   np.where(strip.leader.isna(), "no 6-payment cohort yet", "another segment leads")))
state_color = {"supported": GOOD, "Search/build leads, not yet robust": "#9dc8f7",
               "another segment leads": "#d9d9d9", "no 6-payment cohort yet": "#f2f2f2"}
strip["label"] = [pd.Period(m, "M").strftime("%b %y") for m in strip.as_of]
fig = go.Figure()
fig.add_bar(x=strip.label, y=[1] * len(strip), showlegend=False,
            marker=dict(color=[state_color[s] for s in strip.state],
                        line=dict(color=[INK if m == month else "white" for m in strip.as_of],
                                  width=[3 if m == month else 2 for m in strip.as_of])),
            customdata=strip.state, hovertemplate="%{x}: %{customdata}<extra></extra>")
for s, col in state_color.items():  # legend entries
    fig.add_bar(x=[None], y=[None], marker=dict(color=col), name=s)
fig = style(fig, height=130, bargap=0.08, showlegend=True)
fig.update_yaxes(visible=False, range=[0, 1])
fig.update_xaxes(type="category", categoryorder="array", categoryarray=list(strip.label), tickangle=0,
                 tickfont=dict(size=10, color=INK2))
fig.update_layout(margin=dict(l=10, r=10, t=30, b=10))
st.caption("Month-by-month evidence for the recommendation (the outlined bar is the selected month).")
st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

# ---------------------------------------------------------------- KPI row
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Active members", f"{k['active_members']:,}")
m2.metric(f"Contribution, {pd.Period(month, 'M').strftime('%b')}", money(k["month_contribution"]))
m3.metric(f"Acquisition spend, {pd.Period(month, 'M').strftime('%b')}", money(k["month_acquisition_spend"]))
m4.metric("Customers acquired to date", f"{k['customers_acquired']:,}", help=f"{k['cohorts']} monthly cohorts")
m5.metric("Completed holdout tests", k["completed_holdout_tests"],
          help="Monthly channel tests start July 2025; each counts only after its 31-day window closes.")
if k["model_prior_only"]:
    st.info("No renewal has been observed yet, so every forecast this month rests on the model's prior "
            "assumptions. Treat forecasts as placeholders.", icon="ℹ️")

tabs = st.tabs(["Retention triangle", "Segment mix", "Contribution LTV & CAC", "Payback",
                "Acquisition decision", "Method & checks"])

# ---------------------------------------------------------------- 1. retention triangle
with tabs[0]:
    ret = r["retention"].copy()
    ret["payment"] = ret.age_month + 1
    cohorts = sorted(ret.cohort_month.unique())
    max_pay = int(ret.payment.max())
    pays = list(range(1, max_pay + 1))
    obs = ret[ret.status == "observed"].pivot(index="cohort_month", columns="payment", values="retained_share")
    fc = ret[ret.status == "forecast"].pivot(index="cohort_month", columns="payment", values="retained_share")
    obs, fc = obs.reindex(index=cohorts, columns=pays), fc.reindex(index=cohorts, columns=pays)
    fig = go.Figure()
    common = dict(x=pays, y=cohorts, zmin=0.15, zmax=1, xgap=2, ygap=2, showscale=False)
    def labels(df: pd.DataFrame, italic: bool = False) -> np.ndarray:
        return df.map(lambda v: "" if pd.isna(v) else (f"<i>{v * 100:.0f}</i>" if italic else f"{v * 100:.0f}")).values

    blues = [[0, SEQ_BLUE[0]], [0.5, SEQ_BLUE[3]], [1, SEQ_BLUE[6]]]
    dark = obs.where(obs >= 0.5)    # same colour scale; text ink switches for contrast
    light = obs.where(obs < 0.5)
    fig.add_heatmap(z=dark.values, text=labels(dark), texttemplate="%{text}", textfont=dict(size=11, color="white"),
                    colorscale=blues, hovertemplate="Cohort %{y}, payment %{x}<br>Observed: %{z:.1%}<extra></extra>",
                    **common)
    fig.add_heatmap(z=light.values, text=labels(light), texttemplate="%{text}", textfont=dict(size=11, color=INK),
                    colorscale=blues, hovertemplate="Cohort %{y}, payment %{x}<br>Observed: %{z:.1%}<extra></extra>",
                    **common)
    fig.add_heatmap(z=fc.values, text=labels(fc, italic=True), texttemplate="%{text}",
                    textfont=dict(color=INK2, size=11), colorscale=[[0, "#f4f4f4"], [1, "#d6d6d6"]],
                    hovertemplate="Cohort %{y}, payment %{x}<br>Forecast: %{z:.1%}<extra></extra>", **common)
    fig = style(fig, height=26 * len(cohorts) + 110)
    fig.update_yaxes(autorange="reversed", title="Joining cohort", type="category", gridcolor="white")
    fig.update_xaxes(title="Monthly payment (1 = joining month)", dtick=1, side="top")
    st.markdown(f"**Share of each joining cohort still paying.** Blue cells are observed by {label}; "
                "grey italic cells are forecasts out to the 12th payment.")
    st.plotly_chart(fig, width="stretch")
    if "age5_matched_months" in k:
        n_m = k["age5_matched_months"]
        span = "Jan" if n_m == 1 else f"Jan–{pd.Period(f'2025-{n_m:02d}', 'M').strftime('%b')}"
        st.markdown(f"Same joining months one year apart, at the **6th payment** ({span}, {n_m} of 6 months observed): "
                    f"2024 joiners **{k['age5_retention_2024_janjun']:.1%}** vs 2025 joiners "
                    f"**{k['age5_retention_2025_janjun']:.1%}** retained; cash after acquisition "
                    f"**{money(k['age5_cash_2024_janjun'])}** vs **{money(k['age5_cash_2025_janjun'])}** per customer.")
    else:
        st.caption("Matched year-over-year comparison appears once a 2025 joining cohort reaches its 6th payment (June 2025).")

# ---------------------------------------------------------------- 2. segment mix
with tabs[1]:
    mix = r["mix"]
    fig = go.Figure()
    for (ch, nd), col in CELL_COLORS.items():
        d = mix[(mix.channel == ch) & (mix.primary_need == nd)]
        fig.add_bar(x=d.cohort_month, y=d.n_acquired, name=cell_name(ch, nd),
                    marker=dict(color=col, line=dict(color="white", width=1)),
                    customdata=d.share_of_cohort,
                    hovertemplate=cell_name(ch, nd) + "<br>%{x}: %{y} customers (%{customdata:.0%})<extra></extra>")
    fig = style(fig, height=380, barmode="stack", bargap=0.25)
    fig.update_layout(legend_traceorder="normal")
    fig.update_yaxes(title="Customers acquired")
    fig.update_xaxes(type="category")
    st.markdown("**Who joined each month, by acquisition channel and stated need** (observed).")
    st.plotly_chart(fig, width="stretch")
    seg = r["segments"].copy()
    seg.insert(0, "Segment", [cell_name(c, n) for c, n in zip(seg.channel, seg.primary_need)])
    seg = seg.drop(columns=["channel", "primary_need"]).rename(columns={
        "customers": "Customers", "share_of_customers": "Share", "cohorts_with_six_receipts": "Cohorts with 6 payments",
        "retained_at_sixth_payment": "Retained at 6th payment"})
    st.dataframe(seg.style.format({"Share": "{:.1%}", "Retained at 6th payment": "{:.1%}"}, na_rep="not yet observed"),
                 hide_index=True, width="stretch")

# ---------------------------------------------------------------- 3. LTV and CAC
with tabs[2]:
    lc = r["ltv_cohort"]
    fig = go.Figure()
    fig.add_bar(x=lc.cohort_month, y=lc.ltv_observed, name="Observed contribution (12-payment value)",
                marker=dict(color=SEQ_BLUE[4], line=dict(color="white", width=1)),
                hovertemplate="%{x}<br>Observed: $%{y:.0f}<extra></extra>")
    fig.add_bar(x=lc.cohort_month, y=lc.ltv_forecast, name="Forecast remainder",
                marker=dict(color="#dbe9fb", line=dict(color=SEQ_BLUE[4], width=1),
                            pattern=dict(shape="/", fgcolor=SEQ_BLUE[3], size=6)),
                customdata=lc.forecast_share,
                hovertemplate="%{x}<br>Forecast: $%{y:.0f} (%{customdata:.0%} of value)<extra></extra>")
    fig.add_scatter(x=lc.cohort_month, y=lc.cac, name="Historical average CAC", mode="lines+markers",
                    line=dict(color=INK, width=2), marker=dict(size=8, color=INK, line=dict(color="white", width=2)),
                    hovertemplate="%{x}<br>CAC: $%{y:.0f}<extra></extra>")
    fig = style(fig, height=400, barmode="stack", bargap=0.25)
    fig.update_yaxes(title="$ per acquired customer", tickprefix="$")
    fig.update_xaxes(type="category")
    st.markdown("**First-year contribution value per customer** (12 payments, discounted 1%/month) "
                "against **historical average CAC**. The gap is net value.")
    st.plotly_chart(fig, width="stretch")
    t = lc[["cohort_month", "n_acquired", "cac", "ltv_observed", "ltv_forecast", "ltv_before_cac", "net_ltv",
            "forecast_share"]].rename(columns={
        "cohort_month": "Cohort", "n_acquired": "Customers", "cac": "CAC", "ltv_observed": "Observed value",
        "ltv_forecast": "Forecast value", "ltv_before_cac": "Value before CAC", "net_ltv": "Net value",
        "forecast_share": "Forecast share"})
    st.dataframe(t.style.format({c: money for c in ["CAC", "Observed value", "Forecast value",
                                                         "Value before CAC", "Net value"]} | {"Forecast share": "{:.0%}"}),
                 hide_index=True, width="stretch", height=300)

# ---------------------------------------------------------------- 4. payback
with tabs[3]:
    cash = r["cash_cohort"].copy()
    cash["payment"] = cash.age_month + 1
    cohorts = sorted(cash.cohort_month.unique())
    n = len(cohorts)
    fig = go.Figure()
    for i, cm in enumerate(cohorts):
        col = SEQ_BLUE[1 + round(5 * i / max(n - 1, 1))]
        d = cash[cash.cohort_month == cm].sort_values("payment")
        o, f = d[d.status == "observed"], d[d.status == "forecast"]
        fig.add_scatter(x=o.payment, y=o.cash_per_customer, mode="lines", line=dict(color=col, width=2),
                        name=cm, legendgroup=cm, showlegend=False,
                        hovertemplate=f"Cohort {cm}<br>payment %{{x}}: %{{y:$.0f}} (observed)<extra></extra>")
        if len(f):
            f = pd.concat([o.tail(1), f])
            fig.add_scatter(x=f.payment, y=f.cash_per_customer, mode="lines", line=dict(color=col, width=2, dash="dot"),
                            name=cm, legendgroup=cm, showlegend=False,
                            hovertemplate=f"Cohort {cm}<br>payment %{{x}}: %{{y:$.0f}} (forecast)<extra></extra>")
    fig.add_hline(y=0, line=dict(color=INK, width=1))
    for nm, dash in (("observed", "solid"), ("forecast", "dot")):
        fig.add_scatter(x=[None], y=[None], mode="lines", line=dict(color=INK2, width=2, dash=dash), name=nm)
    fig = style(fig, height=420)
    fig.update_yaxes(title="Cumulative contribution − CAC ($ per customer)", tickprefix="$")
    fig.update_xaxes(title="Monthly payment (1 = joining month)", dtick=1)
    st.markdown("**Cash after acquisition cost.** A cohort has paid back when its line crosses zero. "
                "Lighter lines are older cohorts, darker lines newer ones.")
    st.plotly_chart(fig, width="stretch")
    pb = r["ltv_cohort"][["cohort_month", "cac", "payback_month", "payback_status"]].rename(columns={
        "cohort_month": "Cohort", "cac": "CAC", "payback_month": "Payback (payment #)", "payback_status": "Basis"})
    st.dataframe(pb.style.format({"CAC": "${:,.0f}", "Payback (payment #)": "{:.0f}"}, na_rep="—"),
                 hide_index=True, width="stretch", height=280)

# ---------------------------------------------------------------- 5. acquisition decision
with tabs[4]:
    d = r["decision"]
    tests = r["tests"]
    if d.empty:
        st.info("No joining cohort has six observed payments in all four segments yet, so there is no value "
                "benchmark to compare with acquisition cost. The first one appears in June 2024.")
    else:
        bench = pd.Period(d.benchmark_cohort.iloc[0], "M").strftime("%B %Y")
        st.markdown(f"**Value benchmark:** the {bench} cohort, the latest with six observed payments in every segment. "
                    "**Cost:** the latest completed holdout iCAC, or historical CAC before the tests begin.")
        fig = go.Figure()
        for row in d.itertuples():
            col = CELL_COLORS[(row.channel, row.primary_need)]
            name = cell_name(row.channel, row.primary_need)
            fig.add_bar(y=[name], x=[row.value_before_cac], orientation="h", name="First-year value",
                        marker=dict(color=col, line=dict(color="white", width=2)), showlegend=False,
                        hovertemplate=f"{name}<br>Value: $%{{x:.0f}}<extra></extra>")
            has_ci = np.isfinite(row.icac_ci_upper) if row.icac_ci_upper is not None else False
            fig.add_scatter(y=[name], x=[row.cost], mode="markers", showlegend=False,
                            marker=dict(symbol="line-ns", size=26, line=dict(width=3, color=INK)),
                            error_x=dict(type="data", symmetric=False, color=INK, thickness=1.5,
                                         array=[row.icac_ci_upper - row.cost] if has_ci else [0],
                                         arrayminus=[row.cost - row.icac_ci_lower] if has_ci else [0]),
                            hovertemplate=f"{name}<br>Cost: $%{{x:.0f}} ({row.cost_basis})<extra></extra>")
        fig.add_bar(x=[None], y=[None], name="Bar: first-year contribution value (benchmark cohort)",
                    marker=dict(color="#bdbdbd"))
        fig.add_scatter(x=[None], y=[None], mode="markers", name="Tick: cost, whisker: 95% iCAC interval",
                        marker=dict(symbol="line-ns", size=14, line=dict(width=3, color=INK)))
        fig = style(fig, height=300)
        fig.update_xaxes(title="$ per additional customer", tickprefix="$", rangemode="tozero", showgrid=True,
                         gridcolor=GRID)
        fig.update_yaxes(autorange="reversed", gridcolor="white")
        st.plotly_chart(fig, width="stretch")
        d = d.assign(payback_month_vs_cost=[
            "beyond 12" if pd.isna(p) else f"payment {int(p)}" for p in d.payback_month_vs_cost])
        tb = d.assign(Segment=[cell_name(c, n) for c, n in zip(d.channel, d.primary_need)])[[
            "rank", "Segment", "value_before_cac", "value_forecast_share", "cost", "cost_basis", "icac_ci_lower",
            "icac_ci_upper", "value_less_cost", "break_even_value_share", "payback_month_vs_cost"]].rename(columns={
            "rank": "Rank", "value_before_cac": "First-year value", "value_forecast_share": "Forecast share",
            "cost": "Cost", "cost_basis": "Cost basis", "icac_ci_lower": "iCAC 95% low", "icac_ci_upper": "iCAC 95% high",
            "value_less_cost": "Value − cost", "break_even_value_share": "Break-even value share",
            "payback_month_vs_cost": "Payback vs cost (payment #)"})
        st.dataframe(tb.style.format({"First-year value": money, "Cost": money, "iCAC 95% low": money,
                                      "iCAC 95% high": money, "Value − cost": money,
                                      "Forecast share": "{:.0%}", "Break-even value share": "{:.0%}"}, na_rep="—"),
                     hide_index=True, width="stretch")
    st.markdown("**Holdout test history:** incremental cost per additional buyer, by enrollment wave (observed).")
    if tests.empty:
        st.caption("No holdout test has closed yet. The first wave enrolls in July 2025 and closes on 1 August 2025.")
    else:
        fig = go.Figure()
        for (ch, nd), col in CELL_COLORS.items():
            t = tests[(tests.channel == ch) & (tests.primary_need == nd)].sort_values("enrollment_month")
            fig.add_scatter(x=t.enrollment_month, y=t.icac, mode="lines+markers", name=cell_name(ch, nd),
                            line=dict(color=col, width=2), marker=dict(size=9, color=col, line=dict(color="white", width=2)),
                            customdata=np.c_[t.icac_ci_lower, t.icac_ci_upper],
                            hovertemplate=cell_name(ch, nd) + "<br>%{x}: iCAC $%{y:.0f} "
                                          "(95% $%{customdata[0]:.0f}–$%{customdata[1]:.0f})<extra></extra>")
        fig = style(fig, height=340)
        fig.update_yaxes(title="iCAC ($ per additional buyer)", tickprefix="$")
        fig.update_xaxes(type="category", title="Enrollment wave")
        st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------- 6. method and checks
with tabs[5]:
    st.markdown(f"""
**What "available by month-end" means.** For {label} the cutoff is **{k['cutoff_exclusive']}** (exclusive):
payments and refunds before it, renewal cycles due before it, spending dated before it, and holdout tests
whose 31-day window closed by it. The filtered records pass through the course's canonical SQL unchanged.

**Observed vs forecast.** Observed values are recorded outcomes. Forecasts extend each cohort to its 12th payment:
retention from a shifted-Beta-Geometric model refit at this cutoff ({k['renewal_trials_in_model']:,} renewal trials),
contribution from observed contribution per retained member by segment and age.

**Checks** (in `checks/`):
- *Early month:* an independent pandas recomputation matches every observed number, and the same cells are unchanged
  when later data arrive (no look-ahead). It passes for all 24 months.
- *Final month:* December 2025 matches the Part I report on 51 of 51 items; forecast-based values are within 2%.
  See `docs/reconciliation.md`.
""")
    st.dataframe(pd.DataFrame([r["model_params"]]), hide_index=True)
