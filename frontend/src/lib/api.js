const BASE = "/api";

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

export const api = {
  health: () => req("/health"),
  overview: () => req("/overview"),
  cohorts: (metric = "nrr_retention") => req(`/cohorts?metric=${encodeURIComponent(metric)}`),
  survival: (groupBy = "tier") => req(`/survival?group_by=${encodeURIComponent(groupBy)}`),
  uplift: () => req("/uplift"),
  accounts: (params) => {
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== "" && v != null && v !== false) sp.set(k, String(v));
    });
    return req(`/accounts?${sp.toString()}`);
  },
  accountDetail: (id) => req(`/accounts/${encodeURIComponent(id)}`),
  runSimulator: (payload) =>
    req("/simulator/run", { method: "POST", body: JSON.stringify(payload) }),
  recentTelemetry: (limit = 25) => req(`/telemetry/recent?limit=${limit}`),
  emitEvent: (payload = {}) =>
    req("/telemetry/emit", { method: "POST", body: JSON.stringify(payload) }),
  toggleStream: (enabled) =>
    req("/telemetry/toggle", { method: "POST", body: JSON.stringify({ enabled }) }),
  retrain: () => req("/admin/retrain", { method: "POST" }),
};
