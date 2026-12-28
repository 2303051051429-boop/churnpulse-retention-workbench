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
  BarChart,
  Bar,
} from "recharts";
import { api } from "../lib/api";
import { fmtPct, prettyCovar } from "../lib/format";

const PALETTE = ["#1b5e48", "#2b4e7d", "#b4412d", "#9f6c10"];

export default function SurvivalView() {
  const [groupBy, setGroupBy] = useState("tier");
  const [data, setData] = useState(null);

  useEffect(() => {
    let alive = true;
    api.survival(groupBy).then((res) => {
      if (alive) setData(res);
    });
    return () => { alive = false; };
  }, [groupBy]);

  if (!data) return <div className="loading-bar">Loading Kaplan-Meier & CoxPH diagnostics…</div>;
  const { curves, metrics, hazard_ratios, ph_diagnostics } = data;
  const seriesNames = Object.keys(curves);

  // Merge KM curves onto shared day axis
  const dayMap = new Map();
  seriesNames.forEach((name) => {
    (curves[name] || []).forEach((pt) => {
      if (!dayMap.has(pt.day)) dayMap.set(pt.day, { day: pt.day });
      dayMap.get(pt.day)[name] = pt.survival;
    });
  });
  const kmData = Array.from(dayMap.values()).sort((a, b) => a.day - b.day);

  // Forest plot scale for log hazard ratios
  const minLogHr = -1.6;
  const maxLogHr = 1.6;
  const toPct = (logVal) => {
    const clamped = Math.max(minLogHr, Math.min(maxLogHr, logVal));
    return ((clamped - minLogHr) / (maxLogHr - minLogHr)) * 100;
  };
  const zeroPct = toPct(0);

  return (
    <div>
      <div className="kpi-strip" style={{ gridTemplateColumns: "repeat(5, minmax(0, 1fr))" }}>
        <div className="kpi-cell">
          <div className="kpi-label">C-Index (OOT)</div>
          <div className="kpi-value pine">{metrics.c_index_oot.toFixed(4)}</div>
          <div className="kpi-note">Train {metrics.c_index_train.toFixed(4)}</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">Integrated Brier</div>
          <div className="kpi-value">{metrics.integrated_brier_oot?.toFixed(4) ?? "—"}</div>
          <div className="kpi-note">Lower is better</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">OOT Split Date</div>
          <div className="kpi-value" style={{ fontSize: 16 }}>{metrics.oot_split_date}</div>
          <div className="kpi-note">{metrics.n_train} train / {metrics.n_oot} OOT</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">Censoring Rate</div>
          <div className="kpi-value">{fmtPct(metrics.censoring_rate)}</div>
          <div className="kpi-note">{metrics.n_events} observed churns</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">PH Assumption</div>
          <div className={`kpi-value ${metrics.ph_violations_count > 0 ? "terracotta" : "pine"}`}>
            {metrics.ph_violations_count} flagged
          </div>
          <div className="kpi-note">Schoenfeld p &lt; 0.05</div>
        </div>
      </div>

      <div className="grid-asym">
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Kaplan-Meier Survival Curves S(t)</h2>
              <p className="card-sub">Right-censored ongoing subscriptions handled natively via Greenwood estimator</p>
            </div>
            <div className="seg-group">
              {[
                ["tier", "Tier"],
                ["delinquency", "Delinquency"],
                ["lms", "LMS"],
                ["overall", "All"],
              ].map(([k, lbl]) => (
                <button key={k} className={`seg-btn ${groupBy === k ? "active" : ""}`} onClick={() => setGroupBy(k)}>
                  {lbl}
                </button>
              ))}
            </div>
          </div>
          <div style={{ height: 270 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={kmData} margin={{ top: 8, right: 16, left: -4, bottom: 0 }}>
                <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="day" tickFormatter={(d) => `${d}d`} tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={{ stroke: "#dfddd4" }} tickLine={false} />
                <YAxis domain={[0, 1]} tickFormatter={(v) => `${Math.round(v * 100)}%`} tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11.5, fontFamily: "IBM Plex Mono" }}
                  formatter={(v, name) => [fmtPct(v), name]}
                  labelFormatter={(d) => `Day ${d} (Churn prob = ${fmtPct(1 - (kmData.find((x) => x.day === d)?.[seriesNames[0]] ?? 1))})`}
                />
                <Legend wrapperStyle={{ fontSize: 11.5 }} />
                {seriesNames.map((name, i) => (
                  <Line key={name} type="stepAfter" dataKey={name} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2.1} dot={false} />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Time-Dependent Brier Score (OOT)</h2>
              <p className="card-sub">IPCW-weighted probability calibration across follow-up days</p>
            </div>
          </div>
          <div style={{ height: 225 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={metrics.brier_by_time} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="day" tickFormatter={(d) => `${d}d`} tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={{ stroke: "#dfddd4" }} tickLine={false} />
                <YAxis domain={[0, "auto"]} tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11.5, fontFamily: "IBM Plex Mono" }}
                  labelFormatter={(d) => `Horizon: ${d} days`}
                />
                <Bar dataKey="brier_score" fill="#2b4e7d" radius={[2, 2, 0, 0]} maxBarSize={28} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="callout" style={{ marginTop: 10 }}>
            Brier &lt; 0.25 indicates informative calibration; evaluated strictly on chronological out-of-time cohorts.
          </div>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">CoxPH Hazard Ratio Forest Plot</h2>
              <p className="card-sub">Right of dashed line (&gt;1.0×) increases churn hazard; left (&lt;1.0×) is protective</p>
            </div>
          </div>
          <div style={{ paddingTop: 4 }}>
            {hazard_ratios.slice(0, 12).map((hr) => {
              const lo = toPct(Math.log(Math.max(0.05, hr.ci_lower)));
              const hi = toPct(Math.log(Math.min(20, hr.ci_upper)));
              const mid = toPct(Math.log(Math.max(0.05, Math.min(20, hr.hazard_ratio))));
              const color = hr.hazard_ratio >= 1 ? "#b4412d" : "#1b5e48";
              return (
                <div key={hr.covariate} className="forest-row">
                  <div style={{ fontWeight: hr.significant ? 600 : 400 }}>{prettyCovar(hr.covariate)}</div>
                  <div className="forest-track">
                    <div className="forest-zero" style={{ left: `${zeroPct}%` }} />
                    <div className="forest-bar" style={{ left: `${lo}%`, width: `${Math.max(1, hi - lo)}%`, background: color, opacity: 0.65 }} />
                    <div className="forest-dot" style={{ left: `${mid}%`, background: color }} />
                  </div>
                  <div className="mono" style={{ textAlign: "right", fontSize: 10.5, color: "#4c525d" }}>
                    {hr.hazard_ratio.toFixed(2)}× {hr.significant ? "*" : ""}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Proportional-Hazards Assumption Check</h2>
              <p className="card-sub">Schoenfeld residuals rank-time test (<span className="mono">lifelines</span>)</p>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Covariate</th>
                  <th className="num">χ² Stat</th>
                  <th className="num">p-value</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {ph_diagnostics.slice(0, 10).map((r) => (
                  <tr key={r.covariate}>
                    <td>{prettyCovar(r.covariate)}</td>
                    <td className="num">{r.test_stat.toFixed(2)}</td>
                    <td className="num">{r.p_value.toFixed(4)}</td>
                    <td>
                      <span className={`tag ${r.violates_ph ? "warn" : "persuadable"}`}>
                        {r.violates_ph ? "Non-PH" : "Holds"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {metrics.ph_violations_count > 0 && (
            <div className="callout warn" style={{ marginTop: 12 }}>
              Flagged covariates shift hazard strength over tenure (e.g., billing delinquency spikes sharply right before renewal). Documented mitigation: stratification or time-interaction terms in v2.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
