from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

from churnpulse.config import get_settings
from churnpulse.models.survival import predict_account_curve
from churnpulse.pipeline import RuntimeState

ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = ROOT / "frontend" / "public" / "snapshot.json"


def clean(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return v
    if hasattr(v, "item"):
        return clean(v.item())
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return [{k: clean(v) for k, v in row.items()} for row in df.to_dict(orient="records")]


def main() -> None:
    settings = get_settings()
    state = RuntimeState(settings)
    state.bootstrap(force_reseed=False)
    assert state.survival is not None and state.uplift is not None

    df = state.scored_df
    active = df[df["status"] == "active"]
    total_arr = float(active["current_arr"].sum())
    arr_at_risk_90d = float((active["current_arr"] * active["churn_90d"]).sum())

    quad_rows = []
    for q in ("Persuadable", "Sure Thing", "Lost Cause", "Sleeping Dog"):
        sub = active[active["quadrant"] == q]
        quad_rows.append({
            "quadrant": q,
            "accounts": int(len(sub)),
            "share": round(float(len(sub) / max(1, len(active))), 4),
            "arr": round(float(sub["current_arr"].sum()), 2),
            "avg_uplift": round(float(sub["uplift_t"].mean()), 4) if len(sub) else 0.0,
            "avg_churn_90d": round(float(sub["churn_90d"].mean()), 4) if len(sub) else 0.0,
        })

    tier_rows = []
    for t in ("Starter", "Campus", "District"):
        sub = active[active["tier"] == t]
        tier_rows.append({
            "tier": t,
            "accounts": int(len(sub)),
            "arr": round(float(sub["current_arr"].sum()), 2),
            "arr_at_risk_90d": round(float((sub["current_arr"] * sub["churn_90d"]).sum()), 2),
            "avg_churn_90d": round(float(sub["churn_90d"].mean()), 4) if len(sub) else 0.0,
            "persuadable_count": int((sub["quadrant"] == "Persuadable").sum()),
        })

    churned = df[df["churn_date"].notna()].copy()
    churned["churn_month"] = pd.to_datetime(churned["churn_date"]).dt.to_period("M").astype(str)
    trend_df = (
        churned.groupby("churn_month", as_index=False)
        .agg(churned_accounts=("account_id", "count"), churned_arr=("current_arr", "sum"))
        .sort_values("churn_month")
        .tail(14)
    )

    top_risk = (
        active.sort_values("est_arr_saved", ascending=False)
        .head(6)[[
            "account_id", "account_name", "tier", "current_arr", "churn_90d",
            "uplift_t", "quadrant", "recommended_channel", "est_arr_saved", "is_delinquent",
        ]]
    )

    persuadables = active[active["quadrant"] == "Persuadable"]
    sleeping_dogs = active[active["quadrant"] == "Sleeping Dog"]

    overview = {
        "kpis": {
            "total_accounts": int(len(df)),
            "active_accounts": int(len(active)),
            "churned_accounts": int(len(df) - len(active)),
            "censoring_rate": state.survival.metrics["censoring_rate"],
            "active_arr": round(total_arr, 2),
            "arr_at_risk_90d": round(arr_at_risk_90d, 2),
            "persuadable_accounts": int(len(persuadables)),
            "persuadable_arr_lift": round(float(persuadables["est_arr_saved"].sum()), 2),
            "sleeping_dogs_count": int(len(sleeping_dogs)),
            "delinquent_active": int((active["is_delinquent"] == 1).sum()),
            "c_index_oot": state.survival.metrics["c_index_oot"],
            "integrated_brier_oot": state.survival.metrics["integrated_brier_oot"],
            "qini_t_learner": state.uplift.metrics["t_learner"]["qini_coefficient"],
            "qini_x_learner": state.uplift.metrics["x_learner"]["qini_coefficient"],
        },
        "quadrants": quad_rows,
        "tiers": tier_rows,
        "monthly_churn_trend": records(trend_df),
        "top_opportunities": records(top_risk),
        "live_events_ingested": 0,
        "stream_enabled": False,
        "db_backend": "snapshot",
        "last_trained_at": state.last_trained_at,
    }

    # Cohorts for all 3 metrics
    cohort_df = state.store.get_cohort_retention()
    cohort_df["cohort_label"] = pd.to_datetime(cohort_df["cohort_month"]).dt.strftime("%Y-%m")
    recent_labels = sorted(cohort_df["cohort_label"].unique())[-16:]
    sub_c = cohort_df[(cohort_df["cohort_label"].isin(recent_labels)) & (cohort_df["tenure_month"] <= 12)]
    avg_df = (
        cohort_df[cohort_df["tenure_month"] <= 12]
        .groupby("tenure_month", as_index=False)
        .agg(avg_nrr=("nrr_retention", "mean"), avg_logo=("logo_retention", "mean"), avg_hazard=("monthly_hazard_rate", "mean"))
    )
    m12 = avg_df[avg_df["tenure_month"] == 12]
    m6 = avg_df[avg_df["tenure_month"] == 6]
    cohorts_by_metric = {}
    for metric in ("nrr_retention", "logo_retention", "monthly_hazard_rate"):
        matrix = []
        for label in recent_labels:
            cdf = sub_c[sub_c["cohort_label"] == label].sort_values("tenure_month")
            cells = {}
            for row in cdf.itertuples(index=False):
                cells[str(int(row.tenure_month))] = {
                    "value": clean(getattr(row, metric)),
                    "active_accounts": int(row.active_accounts),
                    "cohort_mrr": clean(row.cohort_mrr),
                    "logo_retention": clean(row.logo_retention),
                    "nrr_retention": clean(row.nrr_retention),
                    "hazard": clean(row.monthly_hazard_rate),
                }
            first_row = cdf.iloc[0]
            matrix.append({
                "cohort": label,
                "cohort_accounts": int(first_row["cohort_accounts"]),
                "cohort_initial_mrr": clean(first_row["cohort_initial_mrr"]),
                "cells": cells,
            })
        cohorts_by_metric[metric] = {
            "metric": metric,
            "tenures": list(range(0, 13)),
            "rows": matrix,
            "tenure_averages": records(avg_df.round(4)),
            "summary": {
                "avg_m6_nrr": round(float(m6.iloc[0]["avg_nrr"]), 4) if len(m6) else None,
                "avg_m6_logo": round(float(m6.iloc[0]["avg_logo"]), 4) if len(m6) else None,
                "avg_m12_nrr": round(float(m12.iloc[0]["avg_nrr"]), 4) if len(m12) else None,
                "avg_m12_logo": round(float(m12.iloc[0]["avg_logo"]), 4) if len(m12) else None,
                "n_cohorts": int(cohort_df["cohort_label"].nunique()),
            },
        }

    # Survival
    survival_by_group = {
        g: {
            "group_by": g,
            "curves": state.survival.km_curves[g],
            "metrics": state.survival.metrics,
            "hazard_ratios": state.survival.hazard_ratios,
            "ph_diagnostics": state.survival.ph_diagnostics,
        }
        for g in ("overall", "tier", "delinquency", "lms")
    }

    # Uplift
    hist_vals = active["uplift_t"].dropna().values
    bins = [-0.30, -0.15, -0.05, 0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50]
    hist = [
        {"bucket": f"{lo*100:+.0f}% to {hi*100:+.0f}%", "mid": round((lo + hi) / 2, 3), "count": int(((hist_vals >= lo) & (hist_vals < hi)).sum())}
        for lo, hi in zip(bins[:-1], bins[1:])
    ]
    uplift = {
        "metrics": state.uplift.metrics,
        "qini_t_learner": state.uplift.qini_curve_t,
        "qini_x_learner": state.uplift.qini_curve_x,
        "feature_importance": state.uplift.feature_importance,
        "distribution": hist,
    }

    # Compact active accounts table for client-side filter/sort/simulate
    acct_cols = [
        "account_id", "account_name", "tier", "region", "segment_type", "csm_owner",
        "status", "signup_date", "current_mrr", "current_arr", "current_seats",
        "contract_months", "lms_integrated", "seat_utilization", "util_delta_3m",
        "engagement_decay_slope_6m", "latest_nps", "recent_dpd_max", "is_delinquent",
        "churn_30d", "churn_90d", "churn_180d", "partial_hazard",
        "uplift_t", "uplift_x", "quadrant", "recommended_channel",
        "est_intervention_cost", "est_arr_saved", "est_roi_x",
    ]
    accounts_list = records(active.sort_values("est_arr_saved", ascending=False)[acct_cols])

    # Pre-compute dossiers for top 40 accounts (survival curves + usage + billing)
    dossiers: dict[str, Any] = {}
    for aid in [a["account_id"] for a in accounts_list[:40]]:
        match = df[df["account_id"] == aid]
        if match.empty:
            continue
        curve = predict_account_curve(state.survival, match)
        tier_val = str(match.iloc[0]["tier"])
        peer = state.survival.km_curves["tier"].get(tier_val, [])
        usage = records(state.store.get_account_usage_history(aid)[["usage_month", "seat_utilization"]])
        billing = records(state.store.get_account_billing_history(aid).head(8)[["event_id", "invoice_date", "event_type", "amount", "days_past_due", "status"]])
        dossiers[aid] = {
            "account": records(match.drop(columns=["true_archetype"], errors="ignore"))[0],
            "survival_curve": curve,
            "peer_km_curve": peer,
            "usage_history": usage,
            "billing_history": billing,
        }

    telemetry = records(state.store.get_recent_telemetry(limit=20))
    for item in telemetry:
        if item.get("prev_churn_90d") is not None and item.get("new_churn_90d") is not None:
            item["churn_delta_pp"] = round((item["new_churn_90d"] - item["prev_churn_90d"]) * 100.0, 2)

    snapshot = {
        "health": {
            "status": "ok",
            "version": "0.4.2",
            "db_backend": "snapshot",
            "seed": settings.seed,
            "oot_cutoff": settings.oot_cutoff.isoformat(),
            "as_of_date": settings.as_of_date.isoformat(),
            "last_trained_at": state.last_trained_at,
            "stream_enabled": False,
            "live_events_ingested": 0,
            "accounts": int(len(df)),
        },
        "overview": overview,
        "cohorts": cohorts_by_metric,
        "survival": survival_by_group,
        "uplift": uplift,
        "accounts": accounts_list,
        "dossiers": dossiers,
        "telemetry": telemetry,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(snapshot, separators=(",", ":")), encoding="utf-8")
    size_kb = OUT_PATH.stat().st_size / 1024.0
    print(f"Exported {OUT_PATH} ({size_kb:.1f} KB, {len(accounts_list)} active accounts, {len(dossiers)} full dossiers)")
    state.store.close()


if __name__ == "__main__":
    main()
