export function fmtCurrency(val, compact = false) {
  if (val == null || Number.isNaN(Number(val))) return "—";
  const n = Number(val);
  if (compact) {
    if (Math.abs(n) >= 1_000_000) return `$${(n / 1_000_000).toFixed(2)}M`;
    if (Math.abs(n) >= 1_000) return `$${(n / 1_000).toFixed(1)}k`;
  }
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(n);
}

export function fmtPct(val, digits = 1) {
  if (val == null || Number.isNaN(Number(val))) return "—";
  return `${(Number(val) * 100).toFixed(digits)}%`;
}

export function fmtSignedPp(val, digits = 1) {
  if (val == null || Number.isNaN(Number(val))) return "—";
  const pct = Number(val) * 100;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(digits)} pp`;
}

export function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(11, 19);
  return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function quadrantClass(quadrant) {
  if (quadrant === "Persuadable") return "persuadable";
  if (quadrant === "Sure Thing") return "sure";
  if (quadrant === "Sleeping Dog") return "dog";
  return "lost";
}

export function prettyCovar(name) {
  const map = {
    seat_utilization: "Seat utilization",
    engagement_decay_slope_6m: "6m decay slope",
    core_feature_ratio: "Core feature ratio",
    latest_nps: "Latest NPS",
    recent_dpd_max: "Recent max DPD",
    is_delinquent: "Delinquent (15+ DPD)",
    lms_integrated: "LMS integrated",
    sso_enabled: "SSO enabled",
    contract_months: "Contract length (mo)",
    sev1_90d: "Sev-1 tickets (90d)",
    log_mrr: "Log MRR",
    tier_starter: "Tier: Starter",
    tier_campus: "Tier: Campus",
    tier_district: "Tier: District",
    channel_outbound: "Channel: Outbound",
    channel_referral: "Channel: Referral",
    util_ma_3m: "3m avg utilization",
    util_delta_3m: "3m utilization Δ",
    tickets_90d: "Support tickets (90d)",
    current_tenure_month: "Tenure (months)",
  };
  return map[name] || name;
}

export function heatColor(value, metric) {
  if (value == null) return { background: "#f0ede6", color: "transparent" };
  if (metric === "monthly_hazard_rate") {
    const h = Math.max(0, Math.min(0.22, Number(value))) / 0.22;
    if (h < 0.08) return { background: "#edf3f0", color: "#2b4b3d" };
    if (h < 0.25) return { background: "#f7eed8", color: "#63480f" };
    if (h < 0.5) return { background: "#efcfc4", color: "#73281a" };
    return { background: "#b4412d", color: "#ffffff" };
  }
  // NRR or Logo retention
  const v = Number(value);
  if (v >= 1.03) return { background: "#144b39", color: "#ffffff" };
  if (v >= 0.96) return { background: "#1b5e48", color: "#ffffff" };
  if (v >= 0.88) return { background: "#4d8672", color: "#ffffff" };
  if (v >= 0.78) return { background: "#9dc0b3", color: "#122b22" };
  if (v >= 0.65) return { background: "#e2d7be", color: "#4a3b1b" };
  if (v >= 0.50) return { background: "#e8bfb3", color: "#612115" };
  return { background: "#c9624e", color: "#ffffff" };
}
