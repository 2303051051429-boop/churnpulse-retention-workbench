import React, { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Legend,
} from "recharts";
import { X, Zap } from "lucide-react";
import { api } from "../lib/api";
import { fmtCurrency, fmtPct, fmtSignedPp, quadrantClass } from "../lib/format";

export default function AccountDrawer({ accountId, onClose, onEventApplied }) {
  const [detail, setDetail] = useState(null);
  const [simulating, setSimulating] = useState(false);

  const load = () => {
    api.accountDetail(accountId).then(setDetail);
  };

  useEffect(() => {
    setDetail(null);
    if (accountId) load();
  }, [accountId]);

  if (!accountId) return null;

  const triggerEvent = async (eventKind) => {
    setSimulating(true);
    try {
      await api.emitEvent({ account_id: accountId, event_kind: eventKind });
      load();
      onEventApplied?.();
    } finally {
      setSimulating(false);
    }
  };

  const acc = detail?.account;
  const curveData = detail
    ? detail.survival_curve.map((pt) => {
        const peer = detail.peer_km_curve.find((p) => p.day === pt.day);
        return {
          day: pt.day,
          account_surv: pt.survival,
          peer_surv: peer?.survival ?? null,
        };
      })
    : [];

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div>
            <div className="mono" style={{ fontSize: 11, color: "#767d88" }}>
              {accountId} {acc ? `· ${acc.tier} · ${acc.region} · ${acc.segment_type}` : ""}
            </div>
            <h2 style={{ margin: "3px 0 4px", fontSize: 19, letterSpacing: "-0.02em" }}>
              {acc ? acc.account_name : "Loading account…"}
            </h2>
            {acc && (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <span className={`tag ${quadrantClass(acc.quadrant)}`}>{acc.quadrant}</span>
                <span className="tag info">{acc.recommended_channel}</span>
                {acc.is_delinquent === 1 && <span className="tag critical">Delinquent {acc.recent_dpd_max}d DPD</span>}
                {acc.lms_integrated && <span className="tag persuadable">LMS Synced</span>}
              </div>
            )}
          </div>
          <button className="btn sm" onClick={onClose}><X size={14} /></button>
        </div>

        {!detail ? (
          <div className="loading-bar">Fetching CoxPH survival curve & billing ledger…</div>
        ) : (
          <>
            <div className="mini-stats">
              <div className="mini-stat">
                <div className="mini-stat-label">Annual Revenue</div>
                <div className="mini-stat-val">{fmtCurrency(acc.current_arr)}</div>
              </div>
              <div className="mini-stat">
                <div className="mini-stat-label">30d / 90d / 180d Churn</div>
                <div className="mini-stat-val" style={{ fontSize: 12, color: acc.churn_90d >= 0.35 ? "#b4412d" : "#16181d" }}>
                  {fmtPct(acc.churn_30d, 0)} / {fmtPct(acc.churn_90d, 0)} / {fmtPct(acc.churn_180d, 0)}
                </div>
              </div>
              <div className="mini-stat">
                <div className="mini-stat-label">T-Learner Uplift</div>
                <div className="mini-stat-val" style={{ color: acc.uplift_t < 0 ? "#b4412d" : "#1b5e48" }}>
                  {fmtSignedPp(acc.uplift_t)}
                </div>
              </div>
              <div className="mini-stat">
                <div className="mini-stat-label">Est. ARR Saved</div>
                <div className="mini-stat-val pine">{fmtCurrency(acc.est_arr_saved)}</div>
              </div>
            </div>

            <div className="card" style={{ marginBottom: 14 }}>
              <div className="card-header">
                <div>
                  <h3 className="card-title">Inject Real-Time Event & Re-Score</h3>
                  <p className="card-sub">Mutates the SQL mart and immediately recomputes CoxPH & LightGBM scores</p>
                </div>
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button className="btn sm" disabled={simulating} onClick={() => triggerEvent("usage_drop")}>
                  <Zap size={12} /> Usage drop (−11%)
                </button>
                <button className="btn sm" disabled={simulating} onClick={() => triggerEvent("invoice_failed")}>
                  <Zap size={12} /> Invoice failed (+24 DPD)
                </button>
                <button className="btn sm" disabled={simulating} onClick={() => triggerEvent("sev1_ticket")}>
                  <Zap size={12} /> Sev-1 ticket
                </button>
                <button className="btn sm pine" disabled={simulating} onClick={() => triggerEvent("lms_connected")}>
                  <Zap size={12} /> Activate LMS
                </button>
              </div>
            </div>

            <div className="card" style={{ marginBottom: 14 }}>
              <div className="card-header">
                <div>
                  <h3 className="card-title">Predicted Survival Curve S(t) vs {acc.tier} KM Peer Benchmark</h3>
                  <p className="card-sub">Cumulative churn probability at horizon t equals 1 − S(t)</p>
                </div>
              </div>
              <div style={{ height: 210 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={curveData} margin={{ top: 6, right: 12, left: -8, bottom: 0 }}>
                    <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="day" tickFormatter={(d) => `${d}d`} tick={{ fontSize: 10, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={{ stroke: "#dfddd4" }} tickLine={false} />
                    <YAxis domain={[0, 1]} tickFormatter={(v) => `${Math.round(v * 100)}%`} tick={{ fontSize: 10, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={false} tickLine={false} />
                    <Tooltip
                      contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11, fontFamily: "IBM Plex Mono" }}
                      formatter={(v, name) => [fmtPct(v), name]}
                      labelFormatter={(d) => `Day ${d}`}
                    />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Line type="monotone" dataKey="account_surv" name="Account CoxPH S(t)" stroke="#b4412d" strokeWidth={2.2} dot={{ r: 2 }} />
                    <Line type="stepAfter" dataKey="peer_surv" name={`${acc.tier} KM Benchmark`} stroke="#2b4e7d" strokeWidth={1.8} strokeDasharray="4 3" dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card" style={{ marginBottom: 14 }}>
              <div className="card-header">
                <div>
                  <h3 className="card-title">Monthly Seat Utilization History</h3>
                  <p className="card-sub">6m slope: <span className="mono">{acc.engagement_decay_slope_6m}</span> · NPS: <span className="mono">{acc.latest_nps}/10</span></p>
                </div>
              </div>
              <div style={{ height: 170 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={detail.usage_history} margin={{ top: 6, right: 12, left: -12, bottom: 0 }}>
                    <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="usage_month" tick={{ fontSize: 10, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={{ stroke: "#dfddd4" }} tickLine={false} />
                    <YAxis domain={[0, 1]} tickFormatter={(v) => `${Math.round(v * 100)}%`} tick={{ fontSize: 10, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={false} tickLine={false} />
                    <Tooltip
                      contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11, fontFamily: "IBM Plex Mono" }}
                      formatter={(v) => [fmtPct(v), "Seat utilization"]}
                    />
                    <Line type="monotone" dataKey="seat_utilization" stroke="#1b5e48" strokeWidth={2} dot={{ r: 2 }} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card">
              <h3 className="card-title" style={{ marginBottom: 8 }}>Recent Billing Ledger</h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Invoice Date</th>
                      <th>Type</th>
                      <th className="num">Amount</th>
                      <th className="num">DPD</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.billing_history.slice(0, 8).map((b) => (
                      <tr key={b.event_id}>
                        <td className="mono">{b.invoice_date}</td>
                        <td>{b.event_type}</td>
                        <td className="num">{fmtCurrency(b.amount)}</td>
                        <td className="num">{b.days_past_due}d</td>
                        <td>
                          <span className={`tag ${b.status === "paid" ? "persuadable" : b.status === "failed" ? "critical" : "warn"}`}>
                            {b.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
