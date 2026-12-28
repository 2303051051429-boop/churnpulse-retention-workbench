from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from churnpulse.api.app import create_app
from churnpulse.config import Settings
from churnpulse.data.synth import generate_dataset
from churnpulse.db.store import DataStore
from churnpulse.models.survival import fit_survival_engine, score_accounts_survival
from churnpulse.models.uplift import fit_uplift_engine, score_accounts_uplift, simulate_retention_campaign


def test_synthetic_dataset_is_deterministic() -> None:
    ds_a = generate_dataset(n_accounts=220, seed=42)
    ds_b = generate_dataset(n_accounts=220, seed=42)
    assert ds_a.accounts.equals(ds_b.accounts)
    assert ds_a.usage_monthly.equals(ds_b.usage_monthly)
    assert ds_a.billing_events.equals(ds_b.billing_events)
    assert ds_a.interventions.equals(ds_b.interventions)


def test_right_censoring_and_data_contracts() -> None:
    as_of = date(2026, 6, 30)
    ds = generate_dataset(n_accounts=360, seed=20260417, as_of_date=as_of)
    acc = ds.accounts

    assert acc["account_id"].is_unique
    assert (acc["observed_days"] >= 1).all()
    assert set(acc["is_event"].unique()).issubset({0, 1})
    assert set(acc["status"].unique()) == {"active", "churned"}

    # Active accounts must be right-censored (no churn_date, is_event=0)
    active = acc[acc["status"] == "active"]
    assert active["churn_date"].isna().all()
    assert (active["is_event"] == 0).all()

    # Churned accounts must have churn_date <= as_of
    churned = acc[acc["status"] == "churned"]
    assert churned["churn_date"].notna().all()
    assert (churned["churn_date"] <= as_of).all()
    assert (churned["is_event"] == 1).all()

    # Dataset must contain meaningful right-censoring and Sleeping Dogs
    censor_rate = 1.0 - acc["is_event"].mean()
    assert 0.25 <= censor_rate <= 0.85
    assert (acc["true_archetype"] == "sleeping_dog").sum() >= 10
    assert (acc["true_archetype"] == "persuadable").sum() >= 40


def test_sql_cohort_mart_and_model_pipeline(tmp_path: Path) -> None:
    settings = Settings(
        db_backend="duckdb",
        duckdb_path=tmp_path / "test_cp.duckdb",
        n_accounts=420,
        seed=20260417,
    )
    store = DataStore(settings)
    try:
        assert store.seed_if_empty() is True
        cohorts = store.get_cohort_retention()
        assert not cohorts.empty
        assert (cohorts["logo_retention"].between(0.0, 1.0)).all()
        assert (cohorts["nrr_retention"] > 0).all()

        health = store.get_account_health_mart()
        assert len(health) == 420
        assert health["account_id"].is_unique
        assert health["seat_utilization"].between(0.0, 1.0).all()

        surv = fit_survival_engine(health, oot_cutoff=settings.oot_cutoff)
        assert 0.55 < surv.metrics["c_index_oot"] < 0.99
        scored_s = score_accounts_survival(surv, health)
        # Monotonic cumulative churn probabilities across 30/90/180d
        assert (scored_s["churn_30d"] <= scored_s["churn_90d"] + 1e-4).all()
        assert (scored_s["churn_90d"] <= scored_s["churn_180d"] + 1e-4).all()

        ints = store.get_interventions_with_features()
        assert set(ints["eval_split"].unique()) == {"train", "oot"}
        uplift = fit_uplift_engine(ints, seed=settings.seed)
        scored_u = score_accounts_uplift(uplift, health)
        assert set(scored_u["quadrant"].unique()).intersection({"Persuadable", "Sure Thing", "Lost Cause"})

        merged = health.merge(scored_s, on="account_id").merge(scored_u, on="account_id")
        sim = simulate_retention_campaign(merged[merged["status"] == "active"], budget=35000.0, target_pct=30.0)
        assert sim["total_spend"] <= 35000.0
        assert sim["targeted_accounts"] >= 0
    finally:
        store.close()


def test_api_smoke_and_live_mutation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CHURNPULSE_DB_BACKEND", "duckdb")
    monkeypatch.setenv("CHURNPULSE_DUCKDB_PATH", str(tmp_path / "api_cp.duckdb"))
    monkeypatch.setenv("CHURNPULSE_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("CHURNPULSE_N_ACCOUNTS", "360")

    from churnpulse import config
    config.get_settings.cache_clear()

    app = create_app(bootstrap_on_start=True)
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        ov = client.get("/api/overview")
        assert ov.status_code == 200
        assert ov.json()["kpis"]["total_accounts"] == 360

        coh = client.get("/api/cohorts?metric=nrr_retention")
        assert coh.status_code == 200
        assert len(coh.json()["rows"]) > 0

        surv = client.get("/api/survival?group_by=tier")
        assert surv.status_code == 200
        assert "Starter" in surv.json()["curves"]

        up = client.get("/api/uplift")
        assert up.status_code == 200
        assert len(up.json()["qini_t_learner"]) > 5

        sim = client.post("/api/simulator/run", json={"budget": 40000, "target_pct": 25})
        assert sim.status_code == 200
        assert sim.json()["total_spend"] <= 40000

        evt = client.post("/api/telemetry/emit", json={"event_kind": "usage_drop"})
        assert evt.status_code == 200
        assert "new_churn_90d" in evt.json()

        csv_res = client.get("/api/export/accounts.csv")
        assert csv_res.status_code == 200
        assert "account_id,account_name" in csv_res.text

    config.get_settings.cache_clear()
