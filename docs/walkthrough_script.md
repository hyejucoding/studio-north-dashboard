# Walkthrough video script (about 2.5 minutes)

**Before recording:** run `uv run streamlit run app.py` and wait until the page loads. Start screen recording with the browser at full width, showing **January 2024**.

---

**0:00–0:20  Open the dashboard**
> "This is our Studio North dashboard. The slider steps through every month from January 2024 to December 2025. At each month-end it rebuilds every number using only records available by then. Solid or filled marks are observed. Dashed, hatched or grey italic marks are model forecasts."

*(Point to the slider and the caption.)*

**0:20–0:45  January 2024: almost nothing is known**
> "In January 2024 we have a single cohort of 179 customers and no renewals. The blue note says every forecast rests on prior assumptions."

*(Retention triangle tab: one blue cell, eleven grey cells.)*

**0:45–1:15  Step through 2024 to mid-2025: the customer base improves**
*(Click Next a few times, then drag the slider to **June 2025**. Show the triangle filling, then the LTV & CAC tab.)*
> "As months pass, forecast cells turn into observed ones. Historical CAC falls from about $111 to the low $80s, while first-year contribution rises. By June 2025 we can compare the same joining month one year apart: 54% of January 2025 joiners reached their sixth payment, versus 51% a year earlier."
>
> "The strip at the top is light blue in June and December 2024, when Search / build skill briefly leads. But until July 2025 there is no holdout test. We only know the historical average cost, not the cost of an *additional* customer, so none of those months counts as support."

**1:15–2:05  July to December 2025: when the evidence turns**
*(Acquisition decision tab. Step July → December one month at a time.)*

- **July:**
  > "The first holdout wave closes. Partner / build skill looks best: its iCAC is $169."
- **August and September:**
  > "Partner still leads."
- **October:**
  > "Search / build skill moves ahead for the first time. But its 95% iCAC interval reaches $316, which is above its $284 value, so the strip is only light blue."
- **November:**
  > "With a newer value benchmark, Partner leads again. The ranking is not yet stable."
- **December:**
  > "The December wave closes on January 1st. Search / build skill's iCAC drops to $151. Its whole interval, $116 to $215, sits below its $280 first-year value, and it ranks first on value less cost. All three checks turn green."
  >
  > "So the evidence first supports our recommendation, to expand Search / build skill, at the end of December 2025. Earlier, the leader kept changing."

**2:05–2:35  Checks and close**
*(Method & checks tab.)*
> "We verified two things.
> First, we recomputed an early month, June 2024, independently from the raw records. Every observed number matched, and nothing from later months leaked in. That check passes for all 24 months.
> Second, December 2025 matches our Part I report on all 51 items we compared. Model-based values are within 2%, because the dashboard refits a lighter version of the model at every month.
> Search / build skill gets the next measured expansion, and the monthly holdouts keep testing it."

---

**Numbers used above** come from `docs/evidence_timeline.csv` and the dashboard itself. Re-check them on screen if anything changes.
