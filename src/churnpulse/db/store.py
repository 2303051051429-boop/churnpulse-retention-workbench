from __future__ import annotations

from datetime import datetime
from pathlib import Path
import threading

import duckdb
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from churnpulse.config import Settings, get_settings
from churnpulse.data.synth import SyntheticDataset, generate_dataset


class DataStore:
    """
    Unified read/write store supporting DuckDB (zero-config local execution)
    and PostgreSQL 16 (docker-compose / production deployment).
    Both backends execute identical cohort & account-health window-function marts.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.backend = self.settings.db_backend.lower()
        self._lock = threading.RLock()
        self._duck_conn: duckdb.DuckDBPyConnection | None = None
        self._pg_engine: Engine | None = None

        if self.backend == "duckdb":
            self.settings.duckdb_path.parent.mkdir(parents=True, exist_ok=True)
            self._duck_conn = duckdb.connect(str(self.settings.duckdb_path))
        elif self.backend == "postgres":
            if not self.settings.database_url:
                raise ValueError("DATABASE_URL / CHURNPULSE_DATABASE_URL required when db_backend='postgres'")
            self._pg_engine = create_engine(self.settings.database_url, pool_pre_ping=True, future=True)
        else:
            raise ValueError(f"Unsupported db_backend: {self.backend}")

    def close(self) -> None:
        with self._lock:
            if self._duck_conn is not None:
                self._duck_conn.close()
                self._duck_conn = None
            if self._pg_engine is not None:
                self._pg_engine.dispose()
                self._pg_engine = None

    def _run_sql_file(self, path: Path) -> None:
        sql = path.read_text(encoding="utf-8")
        if self.backend == "duckdb":
            assert self._duck_conn is not None
            self._duck_conn.execute(sql)
        else:
            assert self._pg_engine is not None
            with self._pg_engine.begin() as conn:
                conn.execute(text(sql))

    def init_schema(self) -> None:
        sql_dir = self.settings.sql_dir
        with self._lock:
            self._run_sql_file(sql_dir / "001_schema.sql")
            self._run_sql_file(sql_dir / "002_marts.sql")

    def row_count(self, table: str) -> int:
        allowed = {"accounts", "usage_monthly", "billing_events", "interventions", "telemetry_events"}
        if table not in allowed:
            raise ValueError(f"Unknown table: {table}")
        with self._lock:
            df = self.query_df(f"SELECT COUNT(*) AS n FROM {table}")
            return int(df.iloc[0]["n"])

    def query_df(self, sql: str, params: list | dict | None = None) -> pd.DataFrame:
        with self._lock:
            if self.backend == "duckdb":
                assert self._duck_conn is not None
                if params is not None:
                    return self._duck_conn.execute(sql, params).df()
                return self._duck_conn.execute(sql).df()
            assert self._pg_engine is not None
            with self._pg_engine.connect() as conn:
                return pd.read_sql(text(sql), conn, params=params)

    def execute(self, sql: str, params: list | dict | None = None) -> None:
        with self._lock:
            if self.backend == "duckdb":
                assert self._duck_conn is not None
                if params is not None:
                    self._duck_conn.execute(sql, params)
                else:
                    self._duck_conn.execute(sql)
            else:
                assert self._pg_engine is not None
                with self._pg_engine.begin() as conn:
                    conn.execute(text(sql), params or {})

    def seed_if_empty(self, force: bool = False) -> bool:
        self.init_schema()
        if not force and self.row_count("accounts") > 0:
            return False

        ds = generate_dataset(
            n_accounts=self.settings.n_accounts,
            seed=self.settings.seed,
            as_of_date=self.settings.as_of_date,
            oot_cutoff=self.settings.oot_cutoff,
        )
        self.load_dataset(ds)
        return True

    def load_dataset(self, ds: SyntheticDataset) -> None:
        with self._lock:
            if self.backend == "duckdb":
                assert self._duck_conn is not None
                for tbl in ("telemetry_events", "interventions", "billing_events", "usage_monthly", "accounts"):
                    self._duck_conn.execute(f"DELETE FROM {tbl}")
                for name, df in (
                    ("accounts", ds.accounts),
                    ("usage_monthly", ds.usage_monthly),
                    ("billing_events", ds.billing_events),
                    ("interventions", ds.interventions),
                ):
                    self._duck_conn.register("_tmp_df", df)
                    self._duck_conn.execute(f"INSERT INTO {name} SELECT * FROM _tmp_df")
                    self._duck_conn.unregister("_tmp_df")
            else:
                assert self._pg_engine is not None
                with self._pg_engine.begin() as conn:
                    conn.execute(text(
                        "TRUNCATE telemetry_events, interventions, billing_events, usage_monthly, accounts RESTART IDENTITY CASCADE"
                    ))
                    for name, df in (
                        ("accounts", ds.accounts),
                        ("usage_monthly", ds.usage_monthly),
                        ("billing_events", ds.billing_events),
                        ("interventions", ds.interventions),
                    ):
                        df.to_sql(name, conn, if_exists="append", index=False, method="multi", chunksize=1000)

    def get_cohort_retention(self) -> pd.DataFrame:
        return self.query_df("SELECT * FROM v_cohort_retention ORDER BY cohort_month, tenure_month")

    def get_account_health_mart(self) -> pd.DataFrame:
        return self.query_df("SELECT * FROM v_account_health_mart ORDER BY account_id")

    def get_interventions_with_features(self) -> pd.DataFrame:
        """
        Point-in-time feature join strictly using usage & billing snapshots on or before
        `intervention_date` to avoid post-treatment leakage into uplift arms.
        """
        sql = """
        WITH usage_features AS (
            SELECT
                u.*,
                AVG(u.seat_utilization) OVER (
                    PARTITION BY u.account_id ORDER BY u.usage_month
                    ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
                ) AS util_ma_3m,
                LAG(u.seat_utilization, 3) OVER (
                    PARTITION BY u.account_id ORDER BY u.usage_month
                ) AS util_lag_3,
                SUM(u.support_tickets) OVER (
                    PARTITION BY u.account_id ORDER BY u.usage_month
                    ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
                ) AS tickets_90d,
                SUM(u.sev1_tickets) OVER (
                    PARTITION BY u.account_id ORDER BY u.usage_month
                    ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
                ) AS sev1_90d,
                REGR_SLOPE(u.seat_utilization, u.tenure_month) OVER (
                    PARTITION BY u.account_id ORDER BY u.usage_month
                    ROWS BETWEEN 5 PRECEDING AND CURRENT ROW
                ) AS engagement_decay_slope_6m
            FROM usage_monthly u
        ),
        pit_usage AS (
            SELECT
                i.intervention_id,
                uf.seat_utilization,
                uf.util_ma_3m,
                COALESCE(uf.seat_utilization - uf.util_lag_3, 0) AS util_delta_3m,
                COALESCE(uf.engagement_decay_slope_6m, 0) AS engagement_decay_slope_6m,
                uf.core_feature_ratio,
                COALESCE(uf.tickets_90d, 0) AS tickets_90d,
                COALESCE(uf.sev1_90d, 0) AS sev1_90d,
                COALESCE(uf.nps_score, 7) AS latest_nps,
                uf.tenure_month AS current_tenure_month,
                uf.mrr AS current_mrr,
                uf.active_seats AS current_seats,
                ROW_NUMBER() OVER (PARTITION BY i.intervention_id ORDER BY uf.usage_month DESC) AS rn
            FROM interventions i
            JOIN usage_features uf
              ON uf.account_id = i.account_id
             AND uf.usage_month <= i.intervention_date
        ),
        pit_billing AS (
            SELECT
                i.intervention_id,
                MAX(b.days_past_due) AS recent_dpd_max,
                MAX(CASE WHEN b.status IN ('past_due', 'failed') AND b.days_past_due >= 15 THEN 1 ELSE 0 END) AS is_delinquent,
                MAX(CASE WHEN b.status = 'failed' THEN 1 ELSE 0 END) AS has_failed_payment
            FROM interventions i
            LEFT JOIN billing_events b
              ON b.account_id = i.account_id
             AND b.invoice_date <= i.intervention_date
             AND b.invoice_date >= i.intervention_date - INTERVAL '120 days'
            GROUP BY i.intervention_id
        )
        SELECT
            i.intervention_id,
            i.account_id,
            i.intervention_date,
            i.channel,
            i.treated,
            i.offer_cost,
            i.propensity_score,
            i.outcome_churn_90d,
            i.eval_split,
            i.true_ite,
            a.tier,
            a.region,
            a.segment_type,
            a.acquisition_channel,
            a.contract_months,
            a.lms_integrated,
            a.sso_enabled,
            a.initial_seats,
            COALESCE(pu.current_seats, a.initial_seats) AS current_seats,
            COALESCE(pu.current_mrr, a.initial_mrr) AS current_mrr,
            ROUND(COALESCE(pu.current_mrr, a.initial_mrr) * 12, 2) AS current_arr,
            COALESCE(pu.seat_utilization, 0.5) AS seat_utilization,
            COALESCE(pu.util_ma_3m, pu.seat_utilization, 0.5) AS util_ma_3m,
            COALESCE(pu.util_delta_3m, 0) AS util_delta_3m,
            COALESCE(pu.engagement_decay_slope_6m, 0) AS engagement_decay_slope_6m,
            COALESCE(pu.core_feature_ratio, 0.5) AS core_feature_ratio,
            COALESCE(pu.tickets_90d, 0) AS tickets_90d,
            COALESCE(pu.sev1_90d, 0) AS sev1_90d,
            COALESCE(pu.latest_nps, 7) AS latest_nps,
            COALESCE(pb.recent_dpd_max, 0) AS recent_dpd_max,
            COALESCE(pb.recent_dpd_max, 0) AS max_days_past_due,
            COALESCE(pb.is_delinquent, 0) AS is_delinquent,
            COALESCE(pb.has_failed_payment, 0) AS has_failed_payment,
            COALESCE(pu.current_tenure_month, 3) AS current_tenure_month
        FROM interventions i
        JOIN accounts a ON a.account_id = i.account_id
        LEFT JOIN pit_usage pu ON pu.intervention_id = i.intervention_id AND pu.rn = 1
        LEFT JOIN pit_billing pb ON pb.intervention_id = i.intervention_id
        ORDER BY i.intervention_date, i.intervention_id
        """
        return self.query_df(sql)

    def get_account_usage_history(self, account_id: str) -> pd.DataFrame:
        if self.backend == "duckdb":
            return self.query_df(
                "SELECT * FROM usage_monthly WHERE account_id = ? ORDER BY usage_month",
                [account_id],
            )
        return self.query_df(
            "SELECT * FROM usage_monthly WHERE account_id = :aid ORDER BY usage_month",
            {"aid": account_id},
        )

    def get_account_billing_history(self, account_id: str) -> pd.DataFrame:
        if self.backend == "duckdb":
            return self.query_df(
                "SELECT * FROM billing_events WHERE account_id = ? ORDER BY invoice_date DESC LIMIT 24",
                [account_id],
            )
        return self.query_df(
            "SELECT * FROM billing_events WHERE account_id = :aid ORDER BY invoice_date DESC LIMIT 24",
            {"aid": account_id},
        )

    def apply_live_event_mutation(
        self,
        event_id: str,
        account_id: str,
        event_ts: datetime,
        event_kind: str,
        severity: str,
        summary: str,
        delta_utilization: float = 0.0,
        delta_dpd: int = 0,
        prev_churn_90d: float | None = None,
        new_churn_90d: float | None = None,
        uplift_delta: float | None = None,
        connect_lms: bool = False,
        add_sev1: bool = False,
    ) -> None:
        with self._lock:
            if abs(delta_utilization) > 1e-6 or add_sev1:
                if self.backend == "duckdb":
                    self.execute(
                        """
                        UPDATE usage_monthly
                        SET seat_utilization = GREATEST(0.05, LEAST(0.99, seat_utilization + ?)),
                            sev1_tickets = sev1_tickets + ?,
                            support_tickets = support_tickets + ?
                        WHERE account_id = ?
                          AND usage_month = (SELECT MAX(usage_month) FROM usage_monthly WHERE account_id = ?)
                        """,
                        [delta_utilization, 1 if add_sev1 else 0, 1 if add_sev1 else 0, account_id, account_id],
                    )
                else:
                    self.execute(
                        """
                        UPDATE usage_monthly
                        SET seat_utilization = GREATEST(0.05, LEAST(0.99, seat_utilization + :du)),
                            sev1_tickets = sev1_tickets + :s1,
                            support_tickets = support_tickets + :s1
                        WHERE account_id = :aid
                          AND usage_month = (SELECT MAX(usage_month) FROM usage_monthly WHERE account_id = :aid)
                        """,
                        {"du": delta_utilization, "s1": 1 if add_sev1 else 0, "aid": account_id},
                    )

            if delta_dpd != 0:
                status_val = "failed" if event_kind == "invoice_failed" else ("paid" if event_kind == "invoice_recovered" else "past_due")
                if self.backend == "duckdb":
                    self.execute(
                        """
                        UPDATE billing_events
                        SET days_past_due = GREATEST(0, days_past_due + ?),
                            status = ?
                        WHERE event_id = (
                            SELECT event_id FROM billing_events
                            WHERE account_id = ?
                            ORDER BY invoice_date DESC, event_id DESC
                            LIMIT 1
                        )
                        """,
                        [delta_dpd, status_val, account_id],
                    )
                else:
                    self.execute(
                        """
                        UPDATE billing_events
                        SET days_past_due = GREATEST(0, days_past_due + :dd),
                            status = :st
                        WHERE event_id = (
                            SELECT event_id FROM billing_events
                            WHERE account_id = :aid
                            ORDER BY invoice_date DESC, event_id DESC
                            LIMIT 1
                        )
                        """,
                        {"dd": delta_dpd, "st": status_val, "aid": account_id},
                    )

            if connect_lms:
                if self.backend == "duckdb":
                    self.execute("UPDATE accounts SET lms_integrated = TRUE WHERE account_id = ?", [account_id])
                else:
                    self.execute("UPDATE accounts SET lms_integrated = TRUE WHERE account_id = :aid", {"aid": account_id})

            if self.backend == "duckdb":
                self.execute(
                    """
                    INSERT INTO telemetry_events (
                        event_id, account_id, event_ts, event_kind, severity, summary,
                        delta_utilization, delta_dpd, prev_churn_90d, new_churn_90d, uplift_delta
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        event_id, account_id, event_ts, event_kind, severity, summary,
                        delta_utilization, delta_dpd, prev_churn_90d, new_churn_90d, uplift_delta,
                    ],
                )
            else:
                self.execute(
                    """
                    INSERT INTO telemetry_events (
                        event_id, account_id, event_ts, event_kind, severity, summary,
                        delta_utilization, delta_dpd, prev_churn_90d, new_churn_90d, uplift_delta
                    ) VALUES (
                        :eid, :aid, :ets, :ek, :sev, :sum, :du, :dd, :pc, :nc, :ud
                    )
                    """,
                    {
                        "eid": event_id, "aid": account_id, "ets": event_ts, "ek": event_kind,
                        "sev": severity, "sum": summary, "du": delta_utilization, "dd": delta_dpd,
                        "pc": prev_churn_90d, "nc": new_churn_90d, "ud": uplift_delta,
                    },
                )

    def get_recent_telemetry(self, limit: int = 30) -> pd.DataFrame:
        if self.backend == "duckdb":
            return self.query_df(
                """
                SELECT t.*, a.account_name, a.tier
                FROM telemetry_events t
                JOIN accounts a ON a.account_id = t.account_id
                ORDER BY t.event_ts DESC
                LIMIT ?
                """,
                [limit],
            )
        return self.query_df(
            """
            SELECT t.*, a.account_name, a.tier
            FROM telemetry_events t
            JOIN accounts a ON a.account_id = t.account_id
            ORDER BY t.event_ts DESC
            LIMIT :lim
            """,
            {"lim": limit},
        )
