# ChurnPulse — Analytical Methodology & Engineering Notes

## 1. Why Binary Churn Models Fall Short

Standard SaaS churn pipelines treat retention as a static classification task (`churned_next_90d ∈ {0, 1}`). That approach fails in two operational ways:

1. **Right-censoring bias:** Active subscriptions have not yet churned; dropping them or forcing them to `0` regardless of tenure distorts retention curves across staggered signup cohorts.
2. **Intervention blind spot:** Ranking accounts by churn probability conflates *high-risk* with *persuadable*. Spending discount budget on Lost Causes wastes margin; contacting healthy self-serve accounts ("Sleeping Dogs") can actively remind them to cancel.

ChurnPulse couples a **time-to-event survival engine** with a **causal uplift estimator** over a single SQL cohort data mart, then exposes an interactive budget-constrained simulator and live Server-Sent Events (SSE) re-scoring loop.

---

## 2. Data Model & Synthetic DGP (`src/churnpulse/data/synth.py`)

The generator produces a deterministic EdTech B2B SaaS portfolio (`seed = 20260417`, `n = 2,400` schools, private academies, and districts) with realistic quirks intentionally baked in:

- **Staggered cohorts & right-censoring:** Signups span Jan 2024 – Apr 2026 evaluated as of `2026-06-30`. Active accounts remain right-censored (`is_event = 0`).
- **Seasonal engagement dip:** K-12 public and private academy usage dips during June–July summer break without increasing churn hazard, penalizing naive threshold rules.
- **Expansion & contraction:** Healthy accounts expand seats on 6-month marks while struggling accounts contract, keeping **Net Revenue Retention (NRR)** meaningfully distinct from **logo retention**.
- **Confounded outreach assignment:** Historical CSM outreach (`onboarding_call`, `renewal_discount`, `exec_qbr`) favors delinquent and low-utilization accounts, mimicking observational SaaS logs rather than an idealized 50/50 A/B test.
- **Heterogeneous treatment effects (HTE):** True individual treatment effects cover all four causal quadrants—including **Sleeping Dogs** (healthy long-term accounts whose 90-day churn probability *rises* when pinged with unsolicited renewal discounts). Ground-truth labels (`true_archetype`, `true_ite`) are strictly excluded from all training features.

---

## 3. SQL Cohort & Account Health Mart (`sql/postgres/002_marts.sql`)

Two window-function views drive both the dashboard and feature pipelines (mirrored in `sql/duckdb/002_marts.sql` for zero-config local runs):

- **`v_cohort_retention`:** Separates `logo_retention`, `nrr_retention`, `mom_nrr`, and discrete `monthly_hazard_rate` using `LAG()` partitioned by `cohort_month`.
- **`v_account_health_mart`:** Computes trailing 3-month utilization average (`ROWS BETWEEN 2 PRECEDING AND CURRENT ROW`), 3-month delta, 6-month OLS engagement decay slope (`REGR_SLOPE`), rolling 90-day ticket/Sev-1 counts, and billing delinquency flags (`15+ DPD`).

---

## 4. Time-to-Event Engine (`src/churnpulse/models/survival.py`)

- **Kaplan-Meier (Greenwood CIs):** Stratified curves by `tier`, `delinquency`, and `lms_integrated` plus the global cohort curve.
- **Cox Proportional Hazards (`lifelines`):** L2-regularized (`penalizer=0.05`) to stabilize correlated product & billing covariates.
- **Temporal validation:** Chronological out-of-time (OOT) cohort split prevents future follow-up leakage. We report:
  - **Concordance Index (C-index)** on train and OOT holdout
  - **Time-dependent Brier score & Integrated Brier Score (IBS)** via `scikit-survival` (IPCW-weighted over horizons supported by the OOT censoring distribution)
- **Terminology note:** Account cards explicitly display **cumulative churn probability** $F(t) = 1 - S(t)$ at 30, 90, and 180 days rather than conflating it with the instantaneous hazard rate $h(t)$.
- **PH assumption check:** Schoenfeld residual rank-time tests flag covariates whose hazard ratio drifts across tenure (e.g., billing delinquency spikes sharply near renewal). Next-step mitigation is stratification or time-interaction terms (`CoxTimeVaryingFitter`).

---

## 5. Causal Uplift Engine (`src/churnpulse/models/uplift.py`)

- **Primary scorer — LightGBM T-Learner:** Fits regularized separate models for $\hat{\mu}_0(x) = P(\text{churn}_{90d}=1 \mid T=0, x)$ and $\hat{\mu}_1(x) = P(\text{churn}_{90d}=1 \mid T=1, x)$, yielding predicted churn-reduction uplift $\hat{\tau}(x) = \hat{\mu}_0(x) - \hat{\mu}_1(x)$.
- **Benchmark — LightGBM X-Learner:** Re-weights imputed treatment residuals using an L2 logistic propensity score $\hat{e}(x)$ for comparison when treatment/control sizes are imbalanced.
- **Point-in-time feature join (leakage prevention):** `get_interventions_with_features()` restricts usage and billing covariates strictly to `usage_month <= intervention_date` and `invoice_date <= intervention_date` so post-treatment decay never leaks into uplift training arms.
- **Validation:** Both models train strictly on `eval_split = 'train'` and are evaluated on `eval_split = 'oot'` using **Qini curves, Qini coefficient, AUUC, and Uplift@Top-10%/20%/30%**. Because CSM outreach has slight observational tilt toward at-risk accounts, the propensity-weighted **X-Learner** (`Qini = +0.0092`) modestly outperforms the vanilla **T-Learner** (`Qini = +0.0029`) on the holdout—a textbook result under imbalanced observational arms.
- **Operational policy:** Suppresses Sleeping Dogs (`τ ≤ −0.02`) by default and routes Persuadables (`τ ≥ +0.06`) to channel-appropriate outreach (`Executive QBR`, `Onboarding Call`, or `Renewal Discount (15%)`).

---

## 6. Real-Time Re-Scoring & Simulator Economics

FastAPI runs a lightweight SSE telemetry hub (`src/churnpulse/api/stream.py`). Incoming events (usage drops/surges, failed ACH invoices, recoveries, Sev-1 tickets, LMS activations) mutate the SQL tables directly, pull the refreshed row from `v_account_health_mart`, incrementally re-score the account against the live CoxPH + LightGBM models, and broadcast deltas to connected browsers.

The **What-If ROI Simulator** sorts active eligible accounts by expected margin-adjusted gross profit lift per outreach dollar, respects budget and max-portfolio caps, and benchmarks against a naive risk-only targeting baseline.

---

## 7. Security, Contracts & Practical SLOs

- **Input validation & SQL safety:** All API inputs validate via Pydantic v2 bounds; all dynamic SQL queries are parameterized and sort/table identifiers use strict allowlists.
- **Non-root container:** `docker/api.Dockerfile` runs under `appuser` with minimal `python:3.11-slim` base layers and health checks.
- **CORS & secrets:** Configurable origin allowlist and `.env`-driven DB credentials (`docker-compose.yml` uses env substitution with no hardcoded prod keys).
- **Target local SLOs:** API simulation endpoint p95 `< 150 ms`; single-account re-score `< 80 ms`; cold start (seed + train 1,200 accounts) `< 15 s`.
- **Known limitations:** Single-node in-memory model state (no Redis pub/sub for horizontal SSE scaling yet); static-snapshot CoxPH rather than time-varying panel CoxPH; no authentication middleware included in this local workbench build.
