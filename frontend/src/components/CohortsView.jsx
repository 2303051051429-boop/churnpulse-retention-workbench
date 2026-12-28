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
import { api } from "../lib/api";
import { fmtCurrency, fmtPct, heatColor } from "../lib/format";

export default function CohortsView() {
  const [metric, setMetric] = useState("nrr_retention");
  const [data, setData] = useState(null);
  const [hovered, setHovered] = useState(null);

  useEffect(() => {
    let alive = true;
    api.cohorts(metric).then((res) => {
      if (alive) setData(res);
    });
    return () => { alive = false; };
  }, [metric]);

  if (!data) return <div className="loading-bar">Querying SQL window-function cohort mart…</div>;
  const { rows, tenures, tenure_averages, summary } = data;

  return (
    <div>
      <div className="grid-2" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))", marginBottom: 16 }}>
        <div className="card" style={{ padding: "12px 14px" }}>
          <div className="kpi-label">Avg M6 NRR</div>
          <div className="kpi-value pine">{fmtPct(summary.avg_m6_nrr)}</div>
        </div>
        <div className="card" style={{ padding: "12px 14px" }}>
          <div className="kpi-label">Avg M6 Logo Ret.</div>
          <div className="kpi-value">{fmtPct(summary.avg_m6_logo)}</div>
        </div>
        <div className="card" style={{ padding: "12px 14px" }}>
          <div className="kpi-label">Avg M12 NRR</div>
          <div className="kpi-value pine">{fmtPct(summary.avg_m12_nrr)}</div>
        </div>
        <div className="card" style={{ padding: "12px 14px" }}>
          <div className="kpi-label">Avg M12 Logo Ret.</div>
          <div className="kpi-value">{fmtPct(summary.avg_m12_logo)}</div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-header">
          <div>
            <h2 className="card-title">Cohort Retention & Hazard Matrix</h2>
            <p className="card-sub">
              Computed directly in SQL (<span className="mono">v_cohort_retention</span>) using{" "}
              <span className="mono">LAG()</span> window functions. Upper-right empty cells reflect right-censoring.
            </p>
          </div>
          <div className="seg-group">
            <button className={`seg-btn ${metric === "nrr_retention" ? "active" : ""}`} onClick={() => setMetric("nrr_retention")}>
              NRR %
            </button>
            <button className={`seg-btn ${metric === "logo_retention" ? "active" : ""}`} onClick={() => setMetric("logo_retention")}>
              Logo %
            </button>
            <button className={`seg-btn ${metric === "monthly_hazard_rate" ? "active" : ""}`} onClick={() => setMetric("monthly_hazard_rate")}>
              MoM Hazard
            </button>
          </div>
        </div>

        <div className="table-wrap">
          <table className="heatmap-table">
            <thead>
              <tr>
                <th style={{ textAlign: "left" }}>Cohort</th>
                <th>Size</th>
                {tenures.map((t) => (
                  <th key={t}>M{t}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.cohort}>
                  <td className="cohort-label">{r.cohort}</td>
                  <td className="cohort-label" style={{ color: "#767d88", textAlign: "center" }}>{r.cohort_accounts}</td>
                  {tenures.map((t) => {
                    const cell = r.cells[t];
                    if (!cell) return <td key={t} className="heat-cell empty">—</td>;
                    const style = heatColor(cell.value, metric);
                    return (
                      <td
                        key={t}
                        className="heat-cell"
                        style={{ ...style, cursor: "default" }}
                        onMouseEnter={() => setHovered({ cohort: r.cohort, tenure: t, ...cell })}
                        onMouseLeave={() => setHovered(null)}
                      >
                        {fmtPct(cell.value, 0)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div style={{ marginTop: 12, minHeight: 24, display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 11.5, color: "#59606b" }}>
          {hovered ? (
            <div className="mono">
              {hovered.cohort} · M{hovered.tenure} — Active: <strong>{hovered.active_accounts}</strong> · MRR:{" "}
              <strong>{fmtCurrency(hovered.cohort_mrr)}</strong> · NRR: <strong>{fmtPct(hovered.nrr_retention)}</strong> ·
              Logo: <strong>{fmtPct(hovered.logo_retention)}</strong> · Hazard: <strong>{fmtPct(hovered.hazard)}</strong>
            </div>
          ) : (
            <div>Hover any cohort cell to inspect revenue-weighted NRR vs logo survival and monthly hazard.</div>
          )}
          <div className="mono" style={{ fontSize: 10.5, color: "#767d88" }}>
            {summary.n_cohorts} total signup cohorts
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">NRR vs Logo Retention Divergence (M0–M12)</h2>
            <p className="card-sub">
              Seat expansions in healthy Campus/District accounts keep revenue retention above raw account survival
            </p>
          </div>
        </div>
        <div style={{ height: 240 }}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={tenure_averages} margin={{ top: 8, right: 20, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="tenure_month" tickFormatter={(v) => `M${v}`} tick={{ fontSize: 11, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={{ stroke: "#dfddd4" }} tickLine={false} />
              <YAxis domain={[0.45, 1.05]} tickFormatter={(v) => `${Math.round(v * 100)}%`} tick={{ fontSize: 11, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={false} tickLine={false} />
              <Tooltip
                contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11.5, fontFamily: "IBM Plex Mono" }}
                formatter={(v, name) => [fmtPct(v), name === "avg_nrr" ? "Avg NRR" : "Avg Logo"]}
                labelFormatter={(l) => `Tenure Month ${l}`}
              />
              <Legend wrapperStyle={{ fontSize: 11.5 }} />
              <Line type="monotone" dataKey="avg_nrr" name="Avg NRR" stroke="#1b5e48" strokeWidth={2.2} dot={{ r: 3 }} />
              <Line type="monotone" dataKey="avg_logo" name="Avg Logo Retention" stroke="#2b4e7d" strokeWidth={2.2} strokeDasharray="4 3" dot={{ r: 3 }} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
