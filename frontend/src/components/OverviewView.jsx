import React from "react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import { ArrowUpRight, Radio } from "lucide-react";
import { fmtCurrency, fmtPct, fmtSignedPp, fmtTime, quadrantClass } from "../lib/format";

export default function OverviewView({ data, events, onSelectAccount, onNavigate }) {
  if (!data) return <div className="loading-bar">Loading briefing snapshot…</div>;
  const { kpis, quadrants, tiers, monthly_churn_trend, top_opportunities } = data;

  return (
    <div>
      <div className="kpi-strip">
        <div className="kpi-cell">
          <div className="kpi-label">Active ARR</div>
          <div className="kpi-value">{fmtCurrency(kpis.active_arr, true)}</div>
          <div className="kpi-note">{kpis.active_accounts.toLocaleString()} live accounts</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">90d ARR at Risk</div>
          <div className="kpi-value terracotta">{fmtCurrency(kpis.arr_at_risk_90d, true)}</div>
          <div className="kpi-note">E[ARR × (1−S(90))]</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">Persuadable Lift</div>
          <div className="kpi-value pine">{fmtCurrency(kpis.persuadable_arr_lift, true)}</div>
          <div className="kpi-note">{kpis.persuadable_accounts} targetable accounts</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">C-Index (OOT)</div>
          <div className="kpi-value">{kpis.c_index_oot?.toFixed(3)}</div>
          <div className="kpi-note">IBS {kpis.integrated_brier_oot?.toFixed(3) ?? "—"}</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">Qini Coef (T)</div>
          <div className="kpi-value pine">{kpis.qini_t_learner?.toFixed(3)}</div>
          <div className="kpi-note">X-Learner {kpis.qini_x_learner?.toFixed(3)}</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">Right-Censored</div>
          <div className="kpi-value">{fmtPct(kpis.censoring_rate, 1)}</div>
          <div className="kpi-note">{kpis.delinquent_active} active 15+ DPD</div>
        </div>
      </div>

      <div className="grid-asym">
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Monthly Churned ARR & Logo Exits</h2>
              <p className="card-sub">Historical realized events prior to right-censoring cutoff</p>
            </div>
            <button className="btn sm" onClick={() => onNavigate("cohorts")}>
              Cohort matrix <ArrowUpRight size={13} />
            </button>
          </div>
          <div style={{ height: 225 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={monthly_churn_trend} margin={{ top: 6, right: 12, left: -6, bottom: 0 }}>
                <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="churn_month" tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={{ stroke: "#dfddd4" }} tickLine={false} />
                <YAxis tickFormatter={(v) => `$${Math.round(v / 1000)}k`} tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11.5, fontFamily: "IBM Plex Mono" }}
                  formatter={(v, name) => (name === "churned_arr" ? [fmtCurrency(v), "Churned ARR"] : [v, "Accounts"])}
                />
                <Bar dataKey="churned_arr" fill="#b4412d" radius={[2, 2, 0, 0]} maxBarSize={26} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Causal Uplift Segmentation</h2>
              <p className="card-sub">Active accounts classified by LightGBM T-Learner</p>
            </div>
            <button className="btn sm" onClick={() => onNavigate("uplift")}>
              Qini curves <ArrowUpRight size={13} />
            </button>
          </div>
          <div style={{ display: "flex", height: 12, borderRadius: 2, overflow: "hidden", marginBottom: 14, border: "1px solid #dfddd4" }}>
            {quadrants.map((q) => {
              const color =
                q.quadrant === "Persuadable" ? "#1b5e48" :
                q.quadrant === "Sure Thing" ? "#2b4e7d" :
                q.quadrant === "Sleeping Dog" ? "#b4412d" : "#b8b4a8";
              return <div key={q.quadrant} style={{ width: `${q.share * 100}%`, background: color }} title={`${q.quadrant}: ${q.accounts}`} />;
            })}
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Segment</th>
                  <th className="num">Accts</th>
                  <th className="num">ARR</th>
                  <th className="num">Avg Lift</th>
                </tr>
              </thead>
              <tbody>
                {quadrants.map((q) => (
                  <tr key={q.quadrant}>
                    <td><span className={`tag ${quadrantClass(q.quadrant)}`}>{q.quadrant}</span></td>
                    <td className="num">{q.accounts}</td>
                    <td className="num">{fmtCurrency(q.arr, true)}</td>
                    <td className="num">{fmtSignedPp(q.avg_uplift)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <div className="grid-asym">
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Highest Incremental-Lift Opportunities</h2>
              <p className="card-sub">Click any institution to inspect survival curve & live billing history</p>
            </div>
            <button className="btn sm" onClick={() => onNavigate("accounts")}>
              All accounts <ArrowUpRight size={13} />
            </button>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Account</th>
                  <th>Tier</th>
                  <th className="num">ARR</th>
                  <th className="num">90d Churn</th>
                  <th className="num">Uplift</th>
                  <th className="num">Est. Saved</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {top_opportunities.map((row) => (
                  <tr key={row.account_id} className="clickable" onClick={() => onSelectAccount(row.account_id)}>
                    <td>
                      <div style={{ fontWeight: 500 }}>{row.account_name}</div>
                      <div className="mono" style={{ fontSize: 10.5, color: "#767d88" }}>{row.account_id}</div>
                    </td>
                    <td>{row.tier}</td>
                    <td className="num">{fmtCurrency(row.current_arr)}</td>
                    <td className="num" style={{ color: row.churn_90d >= 0.35 ? "#b4412d" : "#16181d" }}>{fmtPct(row.churn_90d)}</td>
                    <td className="num" style={{ color: "#1b5e48" }}>{fmtSignedPp(row.uplift_t)}</td>
                    <td className="num" style={{ fontWeight: 600 }}>{fmtCurrency(row.est_arr_saved)}</td>
                    <td><span className="tag info">{row.recommended_channel}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Radio size={14} color="#1b5e48" /> Live Re-Scoring Feed
              </h2>
              <p className="card-sub">Incremental CoxPH + LightGBM updates over SSE</p>
            </div>
          </div>
          <div className="feed-list">
            {events.slice(0, 6).map((evt) => {
              const dpp = evt.churn_delta_pp ?? 0;
              return (
                <div key={evt.event_id} className="feed-item">
                  <div className="feed-time">{fmtTime(evt.event_ts)}</div>
                  <div>
                    <div style={{ fontWeight: 500, cursor: "pointer" }} onClick={() => onSelectAccount(evt.account_id)}>
                      {evt.account_name || evt.account_id}
                    </div>
                    <div style={{ color: "#59606b", fontSize: 11.5 }}>{evt.summary}</div>
                  </div>
                  <div className={`feed-delta ${dpp > 0 ? "up" : dpp < 0 ? "down" : ""}`}>
                    {dpp === 0 ? "0.0pp" : `${dpp > 0 ? "+" : ""}${dpp.toFixed(2)}pp`}
                  </div>
                </div>
              );
            })}
            {events.length === 0 && (
              <div style={{ color: "#767d88", fontSize: 12, padding: "16px 0" }}>Waiting for telemetry signals…</div>
            )}
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Exposure by Subscription Tier</h2>
            <p className="card-sub">Notice how District carries fewer logos but concentrates high renewal ARR risk</p>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Tier</th>
                <th className="num">Active Accounts</th>
                <th className="num">Active ARR</th>
                <th className="num">Avg 90d Churn Prob</th>
                <th className="num">90d ARR at Risk</th>
                <th className="num">Persuadables</th>
              </tr>
            </thead>
            <tbody>
              {tiers.map((t) => (
                <tr key={t.tier}>
                  <td style={{ fontWeight: 600 }}>{t.tier}</td>
                  <td className="num">{t.accounts}</td>
                  <td className="num">{fmtCurrency(t.arr)}</td>
                  <td className="num">{fmtPct(t.avg_churn_90d)}</td>
                  <td className="num" style={{ color: "#b4412d" }}>{fmtCurrency(t.arr_at_risk_90d)}</td>
                  <td className="num" style={{ color: "#1b5e48" }}>{t.persuadable_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
