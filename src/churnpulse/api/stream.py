from __future__ import annotations

import asyncio
import json
import random
import uuid
from datetime import datetime, timezone
from typing import Any

from churnpulse.pipeline import RuntimeState


EVENT_SPECS = [
    ("usage_drop", "warn", "Teacher weekly login utilization dropped sharply", -0.11, 0, False, False),
    ("usage_surge", "info", "District completed semester assessment rollout", 0.09, 0, False, False),
    ("invoice_failed", "critical", "Recurring ACH debit failed on renewal invoice", -0.02, 24, False, False),
    ("invoice_recovered", "info", "Overdue invoice settled via wire transfer", 0.01, -24, False, False),
    ("sev1_ticket", "critical", "Sev-1 gradebook sync outage escalated to support", -0.05, 0, False, True),
    ("lms_connected", "info", "Canvas LMS LTI 1.3 integration activated", 0.06, 0, True, False),
    ("outreach_sent", "info", "CSM logged structured renewal check-in call", 0.03, 0, False, False),
]


class TelemetryHub:
    """
    Background SSE event hub that emits realistic operational signals,
    writes them through to the SQL mart, incrementally re-scores the affected
    account with the live CoxPH + LightGBM models, and fans updates to browsers.
    """

    def __init__(self, state: RuntimeState, interval_sec: float = 4.0) -> None:
        self.state = state
        self.interval_sec = interval_sec
        self.enabled = True
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._task: asyncio.Task | None = None
        self._rng = random.Random(state.settings.seed + 99)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    async def _broadcast(self, payload: dict[str, Any]) -> None:
        stale: list[asyncio.Queue[dict[str, Any]]] = []
        for q in self._subscribers:
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                stale.append(q)
        for q in stale:
            self._subscribers.discard(q)

    def emit_once(self, account_id: str | None = None, event_kind: str | None = None) -> dict[str, Any]:
        with self.state.lock:
            active_df = self.state.scored_df[self.state.scored_df["status"] == "active"]
            if active_df.empty:
                active_df = self.state.scored_df

            if account_id is not None and account_id in set(self.state.scored_df["account_id"]):
                row = self.state.scored_df[self.state.scored_df["account_id"] == account_id].iloc[0]
            else:
                # Bias slightly toward larger/higher-visibility accounts so live feed feels authentic
                idx = self._rng.randrange(len(active_df))
                row = active_df.iloc[idx]

            aid = str(row["account_id"])
            prev_churn = float(row["churn_90d"])
            prev_uplift = float(row["uplift_t"])

            if event_kind:
                matches = [e for e in EVENT_SPECS if e[0] == event_kind]
                spec = matches[0] if matches else self._rng.choice(EVENT_SPECS)
            else:
                spec = self._rng.choice(EVENT_SPECS)

            ek, severity, summary, du, ddpd, connect_lms, add_sev1 = spec
            if ek == "lms_connected" and bool(row["lms_integrated"]):
                ek, severity, summary, du, ddpd, connect_lms, add_sev1 = EVENT_SPECS[1]
            if ek == "invoice_recovered" and int(row["recent_dpd_max"]) <= 0:
                ek, severity, summary, du, ddpd, connect_lms, add_sev1 = EVENT_SPECS[6]

            now = datetime.now(timezone.utc)
            eid = f"evt_{uuid.uuid4().hex[:10]}"

            self.state.store.apply_live_event_mutation(
                event_id=eid,
                account_id=aid,
                event_ts=now.replace(tzinfo=None) if self.state.store.backend == "duckdb" else now,
                event_kind=ek,
                severity=severity,
                summary=summary,
                delta_utilization=du,
                delta_dpd=ddpd,
                prev_churn_90d=round(prev_churn, 4),
                connect_lms=connect_lms,
                add_sev1=add_sev1,
            )

            updated = self.state.rescore_account(aid)
            new_churn = float(updated["churn_90d"]) if updated else prev_churn
            new_uplift = float(updated["uplift_t"]) if updated else prev_uplift
            uplift_delta = round(new_uplift - prev_uplift, 5)

            if self.state.store.backend == "duckdb":
                self.state.store.execute(
                    "UPDATE telemetry_events SET new_churn_90d = ?, uplift_delta = ? WHERE event_id = ?",
                    [round(new_churn, 4), uplift_delta, eid],
                )
            else:
                self.state.store.execute(
                    "UPDATE telemetry_events SET new_churn_90d = :nc, uplift_delta = :ud WHERE event_id = :eid",
                    {"nc": round(new_churn, 4), "ud": uplift_delta, "eid": eid},
                )

            return {
                "event_id": eid,
                "account_id": aid,
                "account_name": str(row["account_name"]),
                "tier": str(row["tier"]),
                "event_ts": now.isoformat(),
                "event_kind": ek,
                "severity": severity,
                "summary": summary,
                "delta_utilization": du,
                "delta_dpd": ddpd,
                "prev_churn_90d": round(prev_churn, 4),
                "new_churn_90d": round(new_churn, 4),
                "churn_delta_pp": round((new_churn - prev_churn) * 100.0, 2),
                "new_quadrant": str(updated["quadrant"]) if updated else str(row["quadrant"]),
                "uplift_delta": uplift_delta,
                "live_events_ingested": self.state.live_events_ingested,
            }

    async def emit_and_broadcast(self, account_id: str | None = None, event_kind: str | None = None) -> dict[str, Any]:
        payload = await asyncio.to_thread(self.emit_once, account_id, event_kind)
        await self._broadcast(payload)
        return payload

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.interval_sec)
            if self.enabled and self._subscribers:
                try:
                    await self.emit_and_broadcast()
                except Exception:
                    # Keep stream resilient during live retrains
                    continue

    @staticmethod
    def format_sse(payload: dict[str, Any]) -> str:
        return f"data: {json.dumps(payload)}\n\n"
