import React, { useEffect, useState, useCallback } from "react";
import {
  LayoutDashboard,
  Grid3x3,
  Activity,
  TrendingUp,
  SlidersHorizontal,
  Building2,
  RefreshCw,
} from "lucide-react";
import { api } from "./lib/api";
import OverviewView from "./components/OverviewView";
import CohortsView from "./components/CohortsView";
import SurvivalView from "./components/SurvivalView";
import UpliftView from "./components/UpliftView";
import SimulatorView from "./components/SimulatorView";
import AccountsView from "./components/AccountsView";
import AccountDrawer from "./components/AccountDrawer";

const NAV_ITEMS = [
  { id: "overview", label: "Briefing", sub: "Retention & risk snapshot", icon: LayoutDashboard },
  { id: "cohorts", label: "Cohorts", sub: "PostgreSQL window-function mart", icon: Grid3x3 },
  { id: "survival", label: "Survival", sub: "Kaplan-Meier & CoxPH diagnostics", icon: Activity },
  { id: "uplift", label: "Uplift", sub: "LightGBM T-Learner vs X-Learner", icon: TrendingUp },
  { id: "simulator", label: "ROI Simulator", sub: "Budget-constrained targeting economics", icon: SlidersHorizontal },
  { id: "accounts", label: "Accounts & Live", sub: "Priority registry & SSE telemetry", icon: Building2 },
];

export default function App() {
  const [view, setView] = useState("overview");
  const [health, setHealth] = useState(null);
  const [overview, setOverview] = useState(null);
  const [events, setEvents] = useState([]);
  const [streamEnabled, setStreamEnabled] = useState(true);
  const [selectedAccount, setSelectedAccount] = useState(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [retraining, setRetraining] = useState(false);

  const loadSnapshot = useCallback(() => {
    api.health().then((h) => {
      setHealth(h);
      setStreamEnabled(Boolean(h.stream_enabled));
    });
    api.overview().then(setOverview);
    api.recentTelemetry(20).then((r) => setEvents(r.items || []));
  }, []);

  useEffect(() => {
    loadSnapshot();
  }, [loadSnapshot]);

  // Connect live SSE telemetry stream only when live FastAPI backend is reachable
  useEffect(() => {
    if (!health || health.db_backend === "snapshot") return undefined;
    const es = new EventSource("/api/telemetry/stream");
    es.onmessage = (msg) => {
      try {
        const data = JSON.parse(msg.data);
        if (data.type === "connected") {
          setStreamEnabled(Boolean(data.enabled));
          return;
        }
        setEvents((prev) => [data, ...prev].slice(0, 30));
        setRefreshTick((t) => t + 1);
      } catch {
        // ignore keepalives
      }
    };
    return () => es.close();
  }, [health?.db_backend]);

  // Light refresh of overview KPIs whenever several live events arrive
  useEffect(() => {
    if (refreshTick > 0 && refreshTick % 2 === 0) {
      api.overview().then(setOverview);
    }
  }, [refreshTick]);

  const handleToggleStream = async () => {
    const res = await api.toggleStream(!streamEnabled);
    setStreamEnabled(res.enabled);
  };

  const handleEmitEvent = async () => {
    await api.emitEvent({});
  };

  const handleRetrain = async () => {
    setRetraining(true);
    try {
      await api.retrain();
      loadSnapshot();
      setRefreshTick((t) => t + 1);
    } finally {
      setRetraining(false);
    }
  };

  const activeNav = NAV_ITEMS.find((n) => n.id === view) || NAV_ITEMS[0];

  return (
    <div className="app-shell">
      <aside className="rail">
        <div className="brand">
          <div className="brand-mark">
            <span className="brand-word">ChurnPulse</span>
            <span className="brand-ver">v{health?.version || "0.4.2"}</span>
          </div>
          <div className="brand-sub">Survival &amp; uplift analytics</div>
        </div>

        <div className="nav-section-label">Workbench</div>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              className={`nav-btn ${view === item.id ? "active" : ""}`}
              onClick={() => setView(item.id)}
            >
              <span className="nav-btn-left">
                <Icon size={15} strokeWidth={1.6} />
                {item.label}
              </span>
              {item.id === "accounts" && (
                <span className={`nav-badge ${streamEnabled ? "live" : ""}`}>
                  {streamEnabled ? "LIVE" : "PAUSE"}
                </span>
              )}
            </button>
          );
        })}

        <div className="rail-footer">
          <div className="stream-indicator">
            <span className={`pulse-dot ${streamEnabled ? "live" : "paused"}`} />
            {streamEnabled ? "SSE Stream Active" : "Stream Paused"}
          </div>
          <div className="mono" style={{ fontSize: 10, color: "#767d88", lineHeight: 1.55 }}>
            DB: {(health?.db_backend || "duckdb").toUpperCase()}
            <br />
            OOT: {health?.oot_cutoff || "2026-01-31"}
            <br />
            Seed: {health?.seed || "20260417"}
            <br />
            Events: {events.length} logged
          </div>
        </div>
      </aside>

      <div className="main-col">
        <header className="topbar">
          <div className="topbar-title">
            <h1>{activeNav.label}</h1>
            <span className="topbar-sub">{activeNav.sub}</span>
          </div>
          <div className="topbar-meta">
            <span className="chip pine">As of {health?.as_of_date || "2026-06-30"}</span>
            <span className="chip">{(health?.db_backend || "duckdb").toUpperCase()} Mart</span>
            <button className="btn sm" onClick={handleRetrain} disabled={retraining}>
              <RefreshCw size={12} className={retraining ? "spin" : ""} />
              {retraining ? "Refitting…" : "Refit models"}
            </button>
          </div>
        </header>

        <main className="content">
          {view === "overview" && (
            <OverviewView
              data={overview}
              events={events}
              onSelectAccount={setSelectedAccount}
              onNavigate={setView}
            />
          )}
          {view === "cohorts" && <CohortsView />}
          {view === "survival" && <SurvivalView />}
          {view === "uplift" && <UpliftView />}
          {view === "simulator" && <SimulatorView />}
          {view === "accounts" && (
            <AccountsView
              onSelectAccount={setSelectedAccount}
              events={events}
              streamEnabled={streamEnabled}
              onToggleStream={handleToggleStream}
              onEmitEvent={handleEmitEvent}
              refreshTick={refreshTick}
            />
          )}
        </main>
      </div>

      {selectedAccount && (
        <AccountDrawer
          accountId={selectedAccount}
          onClose={() => setSelectedAccount(null)}
          onEventApplied={() => {
            api.overview().then(setOverview);
            setRefreshTick((t) => t + 1);
          }}
        />
      )}
    </div>
  );
}
