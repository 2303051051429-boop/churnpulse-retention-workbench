from __future__ import annotations

import json
import threading
from datetime import datetime, timezone

import pandas as pd

from churnpulse.config import Settings, get_settings
from churnpulse.db.store import DataStore
from churnpulse.models.survival import SurvivalBundle, fit_survival_engine, score_accounts_survival
from churnpulse.models.uplift import UpliftBundle, fit_uplift_engine, score_accounts_uplift


class RuntimeState:
    """
    Holds the active DataStore, fitted statistical bundles, and live-updated
    account score table. Thread-safe so SSE event ingestion and API reads stay consistent.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.store = DataStore(self.settings)
        self.lock = threading.RLock()
        self.survival: SurvivalBundle | None = None
        self.uplift: UpliftBundle | None = None
        self.scored_df: pd.DataFrame = pd.DataFrame()
        self.last_trained_at: str | None = None
        self.live_events_ingested: int = 0

    def bootstrap(self, force_reseed: bool = False) -> None:
        with self.lock:
            self.store.seed_if_empty(force=force_reseed)
            self.retrain()

    def retrain(self) -> None:
        with self.lock:
            health_df = self.store.get_account_health_mart()
            interventions_df = self.store.get_interventions_with_features()

            self.survival = fit_survival_engine(health_df, oot_cutoff=self.settings.oot_cutoff)
            self.uplift = fit_uplift_engine(interventions_df, seed=self.settings.seed)
            self.scored_df = self._score_frame(health_df)
            self.last_trained_at = datetime.now(timezone.utc).isoformat()
            self._persist_summary()

    def _score_frame(self, health_df: pd.DataFrame) -> pd.DataFrame:
        assert self.survival is not None and self.uplift is not None
        surv_scores = score_accounts_survival(self.survival, health_df)
        uplift_scores = score_accounts_uplift(self.uplift, health_df)
        merged = (
            health_df.merge(surv_scores, on="account_id", how="left")
            .merge(uplift_scores, on="account_id", how="left")
        )
        return merged

    def rescore_account(self, account_id: str) -> dict | None:
        """Incremental single-account rescore after a real-time telemetry event."""
        with self.lock:
            assert self.survival is not None and self.uplift is not None
            if self.store.backend == "duckdb":
                row_df = self.store.query_df(
                    "SELECT * FROM v_account_health_mart WHERE account_id = ?", [account_id]
                )
            else:
                row_df = self.store.query_df(
                    "SELECT * FROM v_account_health_mart WHERE account_id = :aid", {"aid": account_id}
                )
            if row_df.empty:
                return None

            rescored = self._score_frame(row_df)
            idx = self.scored_df.index[self.scored_df["account_id"] == account_id]
            if len(idx) > 0:
                for col in rescored.columns:
                    self.scored_df.loc[idx[0], col] = rescored.iloc[0][col]
            self.live_events_ingested += 1
            return rescored.iloc[0].to_dict()

    def _persist_summary(self) -> None:
        assert self.survival is not None and self.uplift is not None
        self.settings.artifacts_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated_at": self.last_trained_at,
            "db_backend": self.store.backend,
            "seed": self.settings.seed,
            "survival_metrics": self.survival.metrics,
            "uplift_metrics": self.uplift.metrics,
        }
        (self.settings.artifacts_dir / "metrics_summary.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )


def main() -> None:
    state = RuntimeState()
    state.bootstrap(force_reseed=True)
    assert state.survival is not None and state.uplift is not None
    print("Seeded & trained ChurnPulse:")
    print(f"  Accounts:        {len(state.scored_df)} (censoring={state.survival.metrics['censoring_rate']:.1%})")
    print(f"  CoxPH C-index:   {state.survival.metrics['c_index_oot']:.4f} (OOT)")
    print(f"  IBS (OOT):       {state.survival.metrics['integrated_brier_oot']}")
    print(f"  T-Learner Qini:  {state.uplift.metrics['t_learner']['qini_coefficient']:.4f}")
    print(f"  X-Learner Qini:  {state.uplift.metrics['x_learner']['qini_coefficient']:.4f}")


if __name__ == "__main__":
    main()
