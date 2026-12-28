from __future__ import annotations

import asyncio
import csv
import io
import math
from contextlib import asynccontextmanager
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from churnpulse import __version__
from churnpulse.api.schemas import EmitEventRequest, SimulatorRequest, StreamToggleRequest
from churnpulse.api.stream import TelemetryHub
from churnpulse.config import get_settings
from churnpulse.models.survival import predict_account_curve
from churnpulse.models.uplift import simulate_retention_campaign
from churnpulse.pipeline import RuntimeState


def _clean_val(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (float,)):
        if math.isnan(v) or math.isinf(v):
            return None
        return v
    if hasattr(v, "item"):
        return _clean_val(v.item())
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def _df_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return [{k: _clean_val(v) for k, v in row.items()} for row in df.to_dict(orient="records")]


def create_app(bootstrap_on_start: bool = True) -> FastAPI:
    settings = get_settings()
    state = RuntimeState(settings)
    hub = TelemetryHub(state, interval_sec=settings.stream_interval_sec)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if bootstrap_on_start:
            state.bootstrap(force_reseed=False)
            # Emit 4 initial telemetry events so the live feed is populated on first load
            if state.store.row_count("telemetry_events") == 0:
                for _ in range(4):
                    hub.emit_once()
        hub.start()
        yield
        await hub.stop()
        state.store.close()

    app = FastAPI(
        title="ChurnPulse API",
        version=__version__,
        description="Cohort survival modeling, LightGBM uplift attribution & real-time retention simulator.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.runtime = state
    app.state.hub = hub

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "db_backend": state.store.backend,
            "seed": settings.seed,
            "oot_cutoff": settings.oot_cutoff.isoformat(),
            "as_of_date": settings.as_of_date.isoformat(),
            "last_trained_at": state.last_trained_at,
            "stream_enabled": hub.enabled,
            "live_events_ingested": state.live_events_ingested,
            "accounts": int(len(state.scored_df)),
        }

    @app.get("/api/overview")
    def overview() -> dict[str, Any]:
        with state.lock:
            assert state.survival is not None and state.uplift is not None
            df = state.scored_df
            active = df[df["status"] == "active"]
            total_arr = float(active["current_arr"].sum())
            arr_at_risk_90d = float((active["current_arr"] * active["churn_90d"]).sum())
            delinquent_active = int((active["is_delinquent"] == 1).sum())
            persuadables = active[active["quadrant"] == "Persuadable"]
            sleeping_dogs = active[active["quadrant"] == "Sleeping Dog"]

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

            # Monthly churn trend from accounts
            churned = df[df["churn_date"].notna()].copy()
            churned["churn_month"] = pd.to_datetime(churned["churn_date"]).dt.to_period("M").astype(str)
            trend_df = (
                churned.groupby("churn_month", as_index=False)
                .agg(churned_accounts=("account_id", "count"), churned_arr=("current_arr", "sum"))
                .sort_values("churn_month")
                .tail(14)
            )
            # Flag active summer trough note honestly
            top_risk = (
                active.sort_values("est_arr_saved", ascending=False)
                .head(6)[[
                    "account_id", "account_name", "tier", "current_arr", "churn_90d",
                    "uplift_t", "quadrant", "recommended_channel", "est_arr_saved", "is_delinquent",
                ]]
            )

            return {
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
                    "delinquent_active": delinquent_active,
                    "c_index_oot": state.survival.metrics["c_index_oot"],
                    "integrated_brier_oot": state.survival.metrics["integrated_brier_oot"],
                    "qini_t_learner": state.uplift.metrics["t_learner"]["qini_coefficient"],
                    "qini_x_learner": state.uplift.metrics["x_learner"]["qini_coefficient"],
                },
                "quadrants": quad_rows,
                "tiers": tier_rows,
                "monthly_churn_trend": _df_records(trend_df),
                "top_opportunities": _df_records(top_risk),
                "live_events_ingested": state.live_events_ingested,
                "stream_enabled": hub.enabled,
                "db_backend": state.store.backend,
                "last_trained_at": state.last_trained_at,
            }

    @app.get("/api/cohorts")
    def cohorts(metric: str = Query(default="nrr_retention", pattern="^(nrr_retention|logo_retention|monthly_hazard_rate)$")) -> dict[str, Any]:
        cohort_df = state.store.get_cohort_retention()
        if cohort_df.empty:
            return {"cohorts": [], "max_tenure": 0, "metric": metric, "summary": {}}

        cohort_df["cohort_label"] = pd.to_datetime(cohort_df["cohort_month"]).dt.strftime("%Y-%m")
        # Keep up to 16 most readable cohorts x 13 tenure months (0..12)
        recent_labels = sorted(cohort_df["cohort_label"].unique())[-16:]
        sub = cohort_df[(cohort_df["cohort_label"].isin(recent_labels)) & (cohort_df["tenure_month"] <= 12)]

        matrix = []
        for label in recent_labels:
            cdf = sub[sub["cohort_label"] == label].sort_values("tenure_month")
            cells = {}
            for row in cdf.itertuples(index=False):
                val = getattr(row, metric)
                cells[int(row.tenure_month)] = {
                    "value": _clean_val(val),
                    "active_accounts": int(row.active_accounts),
                    "cohort_mrr": _clean_val(row.cohort_mrr),
                    "logo_retention": _clean_val(row.logo_retention),
                    "nrr_retention": _clean_val(row.nrr_retention),
                    "hazard": _clean_val(row.monthly_hazard_rate),
                }
            first_row = cdf.iloc[0]
            matrix.append({
                "cohort": label,
                "cohort_accounts": int(first_row["cohort_accounts"]),
                "cohort_initial_mrr": _clean_val(first_row["cohort_initial_mrr"]),
                "cells": cells,
            })

        # Aggregate retention averages by tenure month across all cohorts
        avg_df = (
            cohort_df[cohort_df["tenure_month"] <= 12]
            .groupby("tenure_month", as_index=False)
            .agg(
                avg_nrr=("nrr_retention", "mean"),
                avg_logo=("logo_retention", "mean"),
                avg_hazard=("monthly_hazard_rate", "mean"),
            )
        )
        m12 = avg_df[avg_df["tenure_month"] == 12]
        m6 = avg_df[avg_df["tenure_month"] == 6]

        return {
            "metric": metric,
            "tenures": list(range(0, 13)),
            "rows": matrix,
            "tenure_averages": _df_records(avg_df.round(4)),
            "summary": {
                "avg_m6_nrr": round(float(m6.iloc[0]["avg_nrr"]), 4) if len(m6) else None,
                "avg_m6_logo": round(float(m6.iloc[0]["avg_logo"]), 4) if len(m6) else None,
                "avg_m12_nrr": round(float(m12.iloc[0]["avg_nrr"]), 4) if len(m12) else None,
                "avg_m12_logo": round(float(m12.iloc[0]["avg_logo"]), 4) if len(m12) else None,
                "n_cohorts": int(cohort_df["cohort_label"].nunique()),
            },
        }

    @app.get("/api/survival")
    def survival(group_by: str = Query(default="tier", pattern="^(overall|tier|delinquency|lms)$")) -> dict[str, Any]:
        with state.lock:
            assert state.survival is not None
            return {
                "group_by": group_by,
                "curves": state.survival.km_curves[group_by],
                "metrics": state.survival.metrics,
                "hazard_ratios": state.survival.hazard_ratios,
                "ph_diagnostics": state.survival.ph_diagnostics,
            }

    @app.get("/api/uplift")
    def uplift() -> dict[str, Any]:
        with state.lock:
            assert state.uplift is not None
            active = state.scored_df[state.scored_df["status"] == "active"]
            hist_vals = active["uplift_t"].dropna().values
            bins = [-0.30, -0.15, -0.05, 0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50]
            hist = []
            for lo, hi in zip(bins[:-1], bins[1:]):
                cnt = int(((hist_vals >= lo) & (hist_vals < hi)).sum())
                hist.append({"bucket": f"{lo*100:+.0f}% to {hi*100:+.0f}%", "mid": round((lo + hi) / 2, 3), "count": cnt})

            return {
                "metrics": state.uplift.metrics,
                "qini_t_learner": state.uplift.qini_curve_t,
                "qini_x_learner": state.uplift.qini_curve_x,
                "feature_importance": state.uplift.feature_importance,
                "distribution": hist,
            }

    @app.get("/api/accounts")
    def list_accounts(
        search: str = "",
        tier: str = "",
        quadrant: str = "",
        status: str = "active",
        delinquent_only: bool = False,
        sort_by: str = "est_arr_saved",
        sort_dir: str = "desc",
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=5, le=100),
    ) -> dict[str, Any]:
        allowed_sort = {
            "account_id", "account_name", "current_arr", "seat_utilization",
            "churn_30d", "churn_90d", "churn_180d", "uplift_t", "est_arr_saved",
            "est_roi_x", "recent_dpd_max", "engagement_decay_slope_6m",
        }
        if sort_by not in allowed_sort:
            sort_by = "est_arr_saved"

        with state.lock:
            df = state.scored_df.copy()
            if status in ("active", "churned"):
                df = df[df["status"] == status]
            if tier in ("Starter", "Campus", "District"):
                df = df[df["tier"] == tier]
            if quadrant in ("Persuadable", "Sure Thing", "Lost Cause", "Sleeping Dog"):
                df = df[df["quadrant"] == quadrant]
            if delinquent_only:
                df = df[df["is_delinquent"] == 1]
            if search.strip():
                q = search.strip().lower()
                df = df[
                    df["account_name"].str.lower().str.contains(q, na=False)
                    | df["account_id"].str.lower().str.contains(q, na=False)
                    | df["csm_owner"].str.lower().str.contains(q, na=False)
                ]

            total = int(len(df))
            df = df.sort_values(sort_by, ascending=(sort_dir.lower() == "asc"), na_position="last")
            start = (page - 1) * page_size
            slice_df = df.iloc[start : start + page_size]

            cols = [
                "account_id", "account_name", "tier", "region", "segment_type", "csm_owner",
                "status", "signup_date", "current_mrr", "current_arr", "current_seats",
                "contract_months", "lms_integrated", "seat_utilization", "util_delta_3m",
                "engagement_decay_slope_6m", "latest_nps", "recent_dpd_max", "is_delinquent",
                "churn_30d", "churn_90d", "churn_180d", "partial_hazard",
                "uplift_t", "uplift_x", "quadrant", "recommended_channel",
                "est_intervention_cost", "est_arr_saved", "est_roi_x",
            ]
            return {
                "total": total,
                "page": page,
                "page_size": page_size,
                "items": _df_records(slice_df[cols]),
            }

    @app.get("/api/accounts/{account_id}")
    def account_detail(account_id: str) -> dict[str, Any]:
        with state.lock:
            assert state.survival is not None
            match = state.scored_df[state.scored_df["account_id"] == account_id]
            if match.empty:
                raise HTTPException(status_code=404, detail="Account not found")
            curve = predict_account_curve(state.survival, match)
            tier_val = str(match.iloc[0]["tier"])
            peer_curve = state.survival.km_curves["tier"].get(tier_val, [])
            summary = _df_records(match.drop(columns=["true_archetype"], errors="ignore"))[0]

        usage_df = state.store.get_account_usage_history(account_id)
        billing_df = state.store.get_account_billing_history(account_id)
        return {
            "account": summary,
            "survival_curve": curve,
            "peer_km_curve": peer_curve,
            "usage_history": _df_records(usage_df),
            "billing_history": _df_records(billing_df),
        }

    @app.post("/api/simulator/run")
    def run_simulator(req: SimulatorRequest) -> dict[str, Any]:
        with state.lock:
            active = state.scored_df[state.scored_df["status"] == "active"]
            return simulate_retention_campaign(
                active,
                budget=req.budget,
                target_pct=req.target_pct,
                cost_per_outreach=req.cost_per_outreach,
                gross_margin=req.gross_margin,
                min_uplift=req.min_uplift,
                exclude_sleeping_dogs=req.exclude_sleeping_dogs,
            )

    @app.get("/api/telemetry/recent")
    def recent_telemetry(limit: int = Query(default=25, ge=5, le=100)) -> dict[str, Any]:
        df = state.store.get_recent_telemetry(limit=limit)
        items = _df_records(df)
        for item in items:
            if item.get("prev_churn_90d") is not None and item.get("new_churn_90d") is not None:
                item["churn_delta_pp"] = round((item["new_churn_90d"] - item["prev_churn_90d"]) * 100.0, 2)
        return {
            "enabled": hub.enabled,
            "live_events_ingested": state.live_events_ingested,
            "items": items,
        }

    @app.post("/api/telemetry/emit")
    async def emit_event(req: EmitEventRequest) -> dict[str, Any]:
        return await hub.emit_and_broadcast(account_id=req.account_id, event_kind=req.event_kind)

    @app.post("/api/telemetry/toggle")
    def toggle_stream(req: StreamToggleRequest) -> dict[str, Any]:
        hub.enabled = req.enabled
        return {"enabled": hub.enabled}

    @app.get("/api/telemetry/stream")
    async def telemetry_stream() -> StreamingResponse:
        q = hub.subscribe()

        async def event_gen():
            try:
                yield f"data: {pd.io.json.dumps({'type': 'connected', 'enabled': hub.enabled})}\n\n"
                while True:
                    try:
                        payload = await asyncio.wait_for(q.get(), timeout=15.0)
                        yield hub.format_sse(payload)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                hub.unsubscribe(q)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/admin/retrain")
    def retrain_models() -> dict[str, Any]:
        state.retrain()
        assert state.survival is not None and state.uplift is not None
        return {
            "status": "retrained",
            "last_trained_at": state.last_trained_at,
            "c_index_oot": state.survival.metrics["c_index_oot"],
            "qini_t_learner": state.uplift.metrics["t_learner"]["qini_coefficient"],
        }

    @app.get("/api/export/accounts.csv")
    def export_accounts_csv(quadrant: str = "", status: str = "active") -> StreamingResponse:
        with state.lock:
            df = state.scored_df.copy()
            if status in ("active", "churned"):
                df = df[df["status"] == status]
            if quadrant in ("Persuadable", "Sure Thing", "Lost Cause", "Sleeping Dog"):
                df = df[df["quadrant"] == quadrant]
            cols = [
                "account_id", "account_name", "tier", "region", "segment_type", "csm_owner",
                "current_arr", "seat_utilization", "engagement_decay_slope_6m", "recent_dpd_max",
                "churn_30d", "churn_90d", "churn_180d", "uplift_t", "uplift_x",
                "quadrant", "recommended_channel", "est_intervention_cost", "est_arr_saved", "est_roi_x",
            ]
            df = df.sort_values("est_arr_saved", ascending=False)[cols]

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(cols)
        for row in df.itertuples(index=False, name=None):
            writer.writerow(row)
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="churnpulse_priority_accounts.csv"'},
        )

    return app


app = create_app()
