const BASE = "/api";
let snapshotPromise = null;
let mode = "unknown"; // "live" | "snapshot"

async function getSnapshot() {
  if (!snapshotPromise) {
    snapshotPromise = fetch("/snapshot.json").then((r) => {
      if (!r.ok) throw new Error("Snapshot unavailable");
      return r.json();
    });
  }
  return snapshotPromise;
}

async function detectMode() {
  if (mode !== "unknown") return mode;
  try {
    const controller = new AbortController();
    const t = setTimeout(() => controller.abort(), 900);
    const res = await fetch(`${BASE}/health`, { signal: controller.signal });
    clearTimeout(t);
    if (res.ok) {
      const data = await res.json();
      if (data && data.status === "ok") {
        mode = "live";
        return mode;
      }
    }
  } catch {
    // Fall back to static trained-model snapshot when backend is not attached
  }
  mode = "snapshot";
  return mode;
}

async function req(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`API ${res.status}: ${text.slice(0, 160)}`);
  }
  return res.json();
}

function runClientSimulator(activeAccounts, payload) {
  const {
    budget = 60000,
    target_pct = 25,
    cost_per_outreach = null,
    gross_margin = 0.78,
    min_uplift = 0.02,
    exclude_sleeping_dogs = true,
  } = payload;

  const eligible = activeAccounts
    .filter((a) => (exclude_sleeping_dogs ? a.quadrant !== "Sleeping Dog" : true))
    .map((a) => {
      const sim_cost = cost_per_outreach != null ? Number(cost_per_outreach) : Number(a.est_intervention_cost || 0);
      const gross_arr_lift = Number(a.uplift_t || 0) * Number(a.current_arr || 0) * gross_margin;
      const lift_per_dollar = gross_arr_lift / Math.max(sim_cost, 1);
      return { ...a, sim_cost, gross_arr_lift, lift_per_dollar };
    })
    .sort((a, b) => b.lift_per_dollar - a.lift_per_dollar);

  const maxAccounts = Math.max(1, Math.round(activeAccounts.length * (target_pct / 100)));
  const selected = [];
  let spend = 0;
  for (const row of eligible) {
    if (selected.length >= maxAccounts) break;
    if (Number(row.uplift_t) < min_uplift) continue;
    if (spend + row.sim_cost > budget) continue;
    spend += row.sim_cost;
    selected.push(row);
  }

  const arrSaved = selected.reduce((s, r) => s + Number(r.uplift_t) * Number(r.current_arr), 0);
  const gpSaved = selected.reduce((s, r) => s + r.gross_arr_lift, 0);
  const netImpact = gpSaved - spend;
  const roiPct = spend > 0 ? (netImpact / spend) * 100 : 0;
  const accountsSaved = selected.reduce((s, r) => s + Number(r.uplift_t), 0);

  const naivePool = [...activeAccounts].sort((a, b) => Number(b.churn_90d) - Number(a.churn_90d)).slice(0, selected.length);
  const naiveCost =
    cost_per_outreach != null
      ? Number(cost_per_outreach) * naivePool.length
      : naivePool.reduce((s, r) => s + Number(r.est_intervention_cost || 0), 0);
  const naiveArrSaved = naivePool.reduce((s, r) => s + Number(r.uplift_t) * Number(r.current_arr), 0);
  const naiveGpSaved = naiveArrSaved * gross_margin;

  const frontier = [];
  let cumSpend = 0;
  let cumArr = 0;
  let cumGp = 0;
  const step = Math.max(1, Math.floor(eligible.length / 16));
  eligible.forEach((row, i) => {
    cumSpend += row.sim_cost;
    cumArr += Number(row.uplift_t) * Number(row.current_arr);
    cumGp += row.gross_arr_lift;
    if ((i + 1) % step === 0 || i + 1 === eligible.length) {
      frontier.push({
        accounts: i + 1,
        spend: Number(cumSpend.toFixed(2)),
        arr_saved: Number(cumArr.toFixed(2)),
        net_gp: Number((cumGp - cumSpend).toFixed(2)),
      });
    }
  });

  const tier_breakdown = {};
  for (const tier of ["Starter", "Campus", "District"]) {
    const sub = selected.filter((r) => r.tier === tier);
    tier_breakdown[tier] = {
      accounts: sub.length,
      spend: Number(sub.reduce((s, r) => s + r.sim_cost, 0).toFixed(2)),
      arr_saved: Number(sub.reduce((s, r) => s + Number(r.uplift_t) * Number(r.current_arr), 0).toFixed(2)),
    };
  }

  return {
    targeted_accounts: selected.length,
    total_active_accounts: activeAccounts.length,
    total_spend: Number(spend.toFixed(2)),
    projected_arr_saved: Number(arrSaved.toFixed(2)),
    projected_gross_profit_saved: Number(gpSaved.toFixed(2)),
    net_economic_impact: Number(netImpact.toFixed(2)),
    roi_pct: Number(roiPct.toFixed(1)),
    expected_accounts_saved: Number(accountsSaved.toFixed(1)),
    sleeping_dogs_avoided: exclude_sleeping_dogs ? activeAccounts.filter((a) => a.quadrant === "Sleeping Dog").length : 0,
    naive_risk_only: {
      accounts: naivePool.length,
      spend: Number(naiveCost.toFixed(2)),
      projected_arr_saved: Number(naiveArrSaved.toFixed(2)),
      net_economic_impact: Number((naiveGpSaved - naiveCost).toFixed(2)),
    },
    tier_breakdown,
    frontier,
  };
}

function buildFallbackDossier(snap, account) {
  const peerCurve = snap.survival.tier?.curves?.[account.tier] || [];
  const days = [0, 30, 60, 90, 120, 150, 180, 240, 300, 360, 450, 540, 630, 720];
  const s90 = Math.max(0.05, Math.min(0.999, 1 - Number(account.churn_90d || 0.1)));
  const lambda = -Math.log(s90) / 90;
  return {
    account,
    survival_curve: days.map((day) => {
      const s = Math.exp(-lambda * day);
      return { day, survival: Number(s.toFixed(4)), churn_prob: Number((1 - s).toFixed(4)) };
    }),
    peer_km_curve: peerCurve,
    usage_history: [{ usage_month: "Latest", seat_utilization: Number(account.seat_utilization || 0.5) }],
    billing_history: [],
  };
}

export const api = {
  isSnapshotMode: () => mode === "snapshot",
  health: async () => {
    if ((await detectMode()) === "live") return req("/health");
    const snap = await getSnapshot();
    return snap.health;
  },
  overview: async () => {
    if ((await detectMode()) === "live") return req("/overview");
    const snap = await getSnapshot();
    return snap.overview;
  },
  cohorts: async (metric = "nrr_retention") => {
    if ((await detectMode()) === "live") return req(`/cohorts?metric=${encodeURIComponent(metric)}`);
    const snap = await getSnapshot();
    return snap.cohorts[metric] || snap.cohorts.nrr_retention;
  },
  survival: async (groupBy = "tier") => {
    if ((await detectMode()) === "live") return req(`/survival?group_by=${encodeURIComponent(groupBy)}`);
    const snap = await getSnapshot();
    return snap.survival[groupBy] || snap.survival.tier;
  },
  uplift: async () => {
    if ((await detectMode()) === "live") return req("/uplift");
    const snap = await getSnapshot();
    return snap.uplift;
  },
  accounts: async (params) => {
    if ((await detectMode()) === "live") {
      const sp = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => {
        if (v !== "" && v != null && v !== false) sp.set(k, String(v));
      });
      return req(`/accounts?${sp.toString()}`);
    }
    const snap = await getSnapshot();
    let rows = [...snap.accounts];
    if (params.tier) rows = rows.filter((r) => r.tier === params.tier);
    if (params.quadrant) rows = rows.filter((r) => r.quadrant === params.quadrant);
    if (params.delinquent_only) rows = rows.filter((r) => r.is_delinquent === 1);
    if (params.search && params.search.trim()) {
      const q = params.search.trim().toLowerCase();
      rows = rows.filter(
        (r) =>
          String(r.account_name || "").toLowerCase().includes(q) ||
          String(r.account_id || "").toLowerCase().includes(q) ||
          String(r.csm_owner || "").toLowerCase().includes(q)
      );
    }
    const sortBy = params.sort_by || "est_arr_saved";
    const dir = (params.sort_dir || "desc") === "asc" ? 1 : -1;
    rows.sort((a, b) => ((Number(a[sortBy] ?? 0) - Number(b[sortBy] ?? 0)) * dir));
    const page = Number(params.page || 1);
    const pageSize = Number(params.page_size || 20);
    const start = (page - 1) * pageSize;
    return { total: rows.length, page, page_size: pageSize, items: rows.slice(start, start + pageSize) };
  },
  accountDetail: async (id) => {
    if ((await detectMode()) === "live") return req(`/accounts/${encodeURIComponent(id)}`);
    const snap = await getSnapshot();
    if (snap.dossiers && snap.dossiers[id]) return snap.dossiers[id];
    const acc = snap.accounts.find((a) => a.account_id === id);
    if (!acc) throw new Error("Account not found");
    return buildFallbackDossier(snap, acc);
  },
  runSimulator: async (payload) => {
    if ((await detectMode()) === "live") {
      return req("/simulator/run", { method: "POST", body: JSON.stringify(payload) });
    }
    const snap = await getSnapshot();
    return runClientSimulator(snap.accounts, payload);
  },
  recentTelemetry: async (limit = 25) => {
    if ((await detectMode()) === "live") return req(`/telemetry/recent?limit=${limit}`);
    const snap = await getSnapshot();
    return { enabled: false, live_events_ingested: 0, items: (snap.telemetry || []).slice(0, limit) };
  },
  emitEvent: async (payload = {}) => {
    if ((await detectMode()) === "live") {
      return req("/telemetry/emit", { method: "POST", body: JSON.stringify(payload) });
    }
    return { skipped: true, reason: "snapshot_mode" };
  },
  toggleStream: async (enabled) => {
    if ((await detectMode()) === "live") {
      return req("/telemetry/toggle", { method: "POST", body: JSON.stringify({ enabled }) });
    }
    return { enabled: false };
  },
  retrain: async () => {
    if ((await detectMode()) === "live") return req("/admin/retrain", { method: "POST" });
    return { status: "snapshot_mode" };
  },
};
