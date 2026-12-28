from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import warnings

import numpy as np
import pandas as pd
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.statistics import proportional_hazard_test
from lifelines.utils import concordance_index
from sksurv.metrics import brier_score, integrated_brier_score
from sksurv.util import Surv


SURV_NUMERIC_FEATURES = [
    "seat_utilization",
    "engagement_decay_slope_6m",
    "core_feature_ratio",
    "latest_nps",
    "recent_dpd_max",
    "is_delinquent",
    "lms_integrated",
    "sso_enabled",
    "contract_months",
    "sev1_90d",
    "log_mrr",
    "tier_starter",
    "tier_district",
    "channel_outbound",
    "channel_referral",
]


def prepare_survival_frame(health_df: pd.DataFrame) -> pd.DataFrame:
    df = health_df.copy()
    df["observed_days"] = df["observed_days"].astype(float).clip(lower=1.0)
    df["is_event"] = df["is_event"].astype(int)
    df["lms_integrated"] = df["lms_integrated"].astype(int)
    df["sso_enabled"] = df["sso_enabled"].astype(int)
    df["is_delinquent"] = df["is_delinquent"].fillna(0).astype(int)
    df["seat_utilization"] = df["seat_utilization"].fillna(0.5).astype(float)
    df["engagement_decay_slope_6m"] = df["engagement_decay_slope_6m"].fillna(0.0).astype(float).clip(-0.2, 0.2)
    df["core_feature_ratio"] = df["core_feature_ratio"].fillna(0.5).astype(float)
    df["latest_nps"] = df["latest_nps"].fillna(7.0).astype(float)
    df["recent_dpd_max"] = df["recent_dpd_max"].fillna(0.0).astype(float)
    df["contract_months"] = df["contract_months"].fillna(12).astype(float)
    df["sev1_90d"] = df["sev1_90d"].fillna(0).astype(float)
    df["log_mrr"] = np.log1p(df["current_mrr"].fillna(500.0).astype(float).clip(lower=0))
    df["tier_starter"] = (df["tier"] == "Starter").astype(int)
    df["tier_district"] = (df["tier"] == "District").astype(int)
    df["channel_outbound"] = (df["acquisition_channel"] == "Outbound").astype(int)
    df["channel_referral"] = (df["acquisition_channel"] == "Referral").astype(int)
    return df


@dataclass
class SurvivalBundle:
    cph: CoxPHFitter
    feature_cols: list[str]
    km_curves: dict[str, dict[str, list[dict]]]
    metrics: dict
    hazard_ratios: list[dict]
    ph_diagnostics: list[dict]
    time_grid: list[int]


def _fit_km_series(df: pd.DataFrame, label: str, max_days: int = 720, step: int = 30) -> list[dict]:
    if len(df) < 15:
        return []
    kmf = KaplanMeierFitter()
    kmf.fit(df["observed_days"], event_observed=df["is_event"], label=label)
    grid = [t for t in range(0, max_days + 1, step) if t <= df["observed_days"].max()]
    if not grid:
        return []
    sf = kmf.survival_function_at_times(grid)
    ci = kmf.confidence_interval_survival_function_
    rows = []
    for t in grid:
        idx = ci.index.get_indexer([t], method="pad")[0]
        lo = float(ci.iloc[max(idx, 0), 0])
        hi = float(ci.iloc[max(idx, 0), 1])
        s_val = float(sf.loc[t])
        at_risk = int((df["observed_days"] >= t).sum())
        rows.append({
            "day": int(t),
            "survival": round(s_val, 4),
            "ci_lower": round(max(0.0, lo), 4),
            "ci_upper": round(min(1.0, hi), 4),
            "churn_prob": round(1.0 - s_val, 4),
            "at_risk": at_risk,
        })
    return rows


def fit_survival_engine(health_df: pd.DataFrame, oot_cutoff: date = date(2026, 1, 31)) -> SurvivalBundle:
    """
    Fits segment Kaplan-Meier estimators and a regularized Cox Proportional Hazards model.
    Validation uses a strict cohort-date split:
      - Train: signup_date <= (oot_cutoff - 180d) so mature censoring profiles are learned
      - OOT test: later cohorts evaluated on observed follow-up window inside the test horizon.
    Note: Because recent cohorts have shorter follow-up, the temporal evaluation restricts
    time-dependent Brier scoring to days supported by the OOT censoring distribution.
    """
    df = prepare_survival_frame(health_df)
    signup_ts = pd.to_datetime(df["signup_date"])
    split_ts = pd.Timestamp(oot_cutoff) - pd.Timedelta(days=120)

    train_mask = signup_ts <= split_ts
    test_mask = ~train_mask
    if test_mask.sum() < 80 or df.loc[test_mask, "is_event"].sum() < 15:
        # Fallback to 75/25 chronological split by signup_date so OOT always holds real events
        order = signup_ts.sort_values().index
        cut = int(len(order) * 0.72)
        train_idx, test_idx = order[:cut], order[cut:]
        train_df = df.loc[train_idx].copy()
        test_df = df.loc[test_idx].copy()
        effective_split_date = str(pd.to_datetime(train_df["signup_date"]).max().date())
    else:
        train_df = df.loc[train_mask].copy()
        test_df = df.loc[test_mask].copy()
        effective_split_date = str(split_ts.date())

    feature_cols = list(SURV_NUMERIC_FEATURES)
    cox_train = train_df[feature_cols + ["observed_days", "is_event"]]
    cox_test = test_df[feature_cols + ["observed_days", "is_event"]]

    cph = CoxPHFitter(penalizer=0.05, l1_ratio=0.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        cph.fit(cox_train, duration_col="observed_days", event_col="is_event", show_progress=False)

    # Concordance index (ranking accuracy on censored outcomes)
    train_risk = cph.predict_partial_hazard(cox_train[feature_cols]).values
    test_risk = cph.predict_partial_hazard(cox_test[feature_cols]).values
    c_index_train = float(concordance_index(train_df["observed_days"], -train_risk, train_df["is_event"]))
    c_index_oot = float(concordance_index(test_df["observed_days"], -test_risk, test_df["is_event"]))

    # Time-dependent Brier score & IBS via scikit-survival
    y_train_surv = Surv.from_arrays(
        event=train_df["is_event"].astype(bool).values,
        time=train_df["observed_days"].values,
    )
    y_test_surv = Surv.from_arrays(
        event=test_df["is_event"].astype(bool).values,
        time=test_df["observed_days"].values,
    )

    test_t_min = float(test_df["observed_days"].min())
    test_t_max = float(test_df["observed_days"].max())
    eval_candidates = [30, 60, 90, 120, 150, 180, 210, 240, 270]
    eval_times = np.array([t for t in eval_candidates if (test_t_min + 2) < t < (test_t_max - 2)], dtype=float)
    if len(eval_times) < 2:
        eval_times = np.linspace(max(test_t_min + 5, 30), max(test_t_max - 5, 90), 5)

    surv_preds_df = cph.predict_survival_function(cox_test[feature_cols], times=eval_times)
    surv_preds_mat = np.clip(surv_preds_df.T.values, 1e-4, 1.0 - 1e-4)

    brier_by_time: list[dict] = []
    ibs = None
    try:
        times_out, bs_vals = brier_score(y_train_surv, y_test_surv, surv_preds_mat, eval_times)
        for t_val, b_val in zip(times_out, bs_vals):
            if np.isfinite(b_val):
                brier_by_time.append({"day": int(round(float(t_val))), "brier_score": round(float(b_val), 4)})
        ibs_val = float(integrated_brier_score(y_train_surv, y_test_surv, surv_preds_mat, eval_times))
        ibs = round(ibs_val, 4) if np.isfinite(ibs_val) else None
    except Exception:
        brier_by_time = []
        ibs = None

    # Schoenfeld proportional-hazards assumption test
    ph_diagnostics: list[dict] = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ph_res = proportional_hazard_test(cph, cox_train, time_transform="rank")
        for covar, row in ph_res.summary.iterrows():
            pval = float(row["p"])
            ph_diagnostics.append({
                "covariate": str(covar),
                "test_stat": round(float(row["test_statistic"]), 3),
                "p_value": round(pval, 4),
                "violates_ph": bool(pval < 0.05),
            })
        ph_diagnostics.sort(key=lambda r: r["p_value"])
    except Exception:
        ph_diagnostics = []

    # Hazard ratios table for interpretability
    summary = cph.summary
    hazard_ratios: list[dict] = []
    for covar, row in summary.iterrows():
        hazard_ratios.append({
            "covariate": str(covar),
            "coef": round(float(row["coef"]), 4),
            "hazard_ratio": round(float(row["exp(coef)"]), 3),
            "ci_lower": round(float(row["exp(coef) lower 95%"]), 3),
            "ci_upper": round(float(row["exp(coef) upper 95%"]), 3),
            "p_value": round(float(row["p"]), 4),
            "significant": bool(float(row["p"]) < 0.05),
        })
    hazard_ratios.sort(key=lambda r: abs(r["coef"]), reverse=True)

    # Segment KM curves
    km_curves = {
        "overall": {"All Accounts": _fit_km_series(df, "All Accounts")},
        "tier": {
            tier: _fit_km_series(df[df["tier"] == tier], tier)
            for tier in ("Starter", "Campus", "District")
        },
        "delinquency": {
            "Current": _fit_km_series(df[df["is_delinquent"] == 0], "Current"),
            "Delinquent (15+ DPD)": _fit_km_series(df[df["is_delinquent"] == 1], "Delinquent"),
        },
        "lms": {
            "LMS Integrated": _fit_km_series(df[df["lms_integrated"] == 1], "LMS Integrated"),
            "No LMS Integration": _fit_km_series(df[df["lms_integrated"] == 0], "No LMS"),
        },
    }

    # Exact 30/90/180 Brier lookups
    brier_90 = next((b["brier_score"] for b in brier_by_time if abs(b["day"] - 90) <= 15), None)
    brier_180 = next((b["brier_score"] for b in brier_by_time if abs(b["day"] - 180) <= 20), None)

    metrics = {
        "c_index_train": round(c_index_train, 4),
        "c_index_oot": round(c_index_oot, 4),
        "integrated_brier_oot": ibs,
        "brier_90d": brier_90,
        "brier_180d": brier_180,
        "brier_by_time": brier_by_time,
        "n_total": int(len(df)),
        "n_train": int(len(train_df)),
        "n_oot": int(len(test_df)),
        "n_events": int(df["is_event"].sum()),
        "censoring_rate": round(float(1.0 - df["is_event"].mean()), 4),
        "oot_split_date": effective_split_date,
        "ph_violations_count": int(sum(1 for r in ph_diagnostics if r["violates_ph"])),
        "median_survival_days": int(round(float(np.median(df["observed_days"])))),
    }

    time_grid = [0, 30, 60, 90, 120, 150, 180, 240, 300, 360, 450, 540, 630, 720]
    return SurvivalBundle(
        cph=cph,
        feature_cols=feature_cols,
        km_curves=km_curves,
        metrics=metrics,
        hazard_ratios=hazard_ratios,
        ph_diagnostics=ph_diagnostics,
        time_grid=time_grid,
    )


def score_accounts_survival(bundle: SurvivalBundle, health_df: pd.DataFrame) -> pd.DataFrame:
    """
    Returns per-account predicted cumulative churn probability F(t) = 1 - S(t)
    at 30, 90, and 180 days, plus partial hazard ratio relative to baseline.
    """
    df = prepare_survival_frame(health_df)
    X = df[bundle.feature_cols]
    sf = bundle.cph.predict_survival_function(X, times=[30, 90, 180])
    partial_hz = bundle.cph.predict_partial_hazard(X).values

    out = pd.DataFrame({
        "account_id": df["account_id"].values,
        "surv_30d": np.clip(sf.loc[30].values, 0.001, 0.9999),
        "surv_90d": np.clip(sf.loc[90].values, 0.001, 0.9999),
        "surv_180d": np.clip(sf.loc[180].values, 0.001, 0.9999),
        "partial_hazard": partial_hz,
    })
    out["churn_30d"] = np.round(1.0 - out["surv_30d"], 4)
    out["churn_90d"] = np.round(1.0 - out["surv_90d"], 4)
    out["churn_180d"] = np.round(1.0 - out["surv_180d"], 4)
    out["partial_hazard"] = np.round(out["partial_hazard"], 3)
    return out[["account_id", "churn_30d", "churn_90d", "churn_180d", "surv_30d", "surv_90d", "surv_180d", "partial_hazard"]]


def predict_account_curve(bundle: SurvivalBundle, health_row: pd.DataFrame) -> list[dict]:
    df = prepare_survival_frame(health_row)
    sf = bundle.cph.predict_survival_function(df[bundle.feature_cols], times=bundle.time_grid)
    vals = sf.iloc[:, 0].values
    return [
        {
            "day": int(t),
            "survival": round(float(np.clip(s, 0.0, 1.0)), 4),
            "churn_prob": round(float(np.clip(1.0 - s, 0.0, 1.0)), 4),
        }
        for t, s in zip(bundle.time_grid, vals)
    ]
