from __future__ import annotations

from pydantic import BaseModel, Field


class SimulatorRequest(BaseModel):
    budget: float = Field(default=60000.0, ge=1000.0, le=2000000.0)
    target_pct: float = Field(default=25.0, ge=1.0, le=100.0)
    cost_per_outreach: float | None = Field(default=None, ge=0.0, le=25000.0)
    gross_margin: float = Field(default=0.78, ge=0.10, le=1.0)
    min_uplift: float = Field(default=0.02, ge=-0.2, le=0.5)
    exclude_sleeping_dogs: bool = True


class EmitEventRequest(BaseModel):
    account_id: str | None = None
    event_kind: str | None = None


class StreamToggleRequest(BaseModel):
    enabled: bool
