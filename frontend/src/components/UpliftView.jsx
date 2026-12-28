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
  Cell,
} from "recharts";
import { api } from "../lib/api";
import { fmtPct, prettyCovar } from "../lib/format";

export default function UpliftView() {
  const [data, setData] = useState(null);

  useEffect(() => {
    let alive = true;
    api.uplift().then((res) => {
      if (alive) setData(res);
    });
    return () => { alive = false; };
  }, []);

  if (!data) return <div className="loading-bar">Evaluating LightGBM T-Learner vs X-Learner on OOT holdout…</div>;
  const { metrics, qini_t_learner, qini_x_learner, feature_importance, distribution } = data;

  const qiniMerged = qini_t_learner.map((pt, idx) => ({
    pct_targeted: pt.pct_targeted,
    t_learner: pt.qini_gain,
    x_learner: qini_x_learner[idx]?.qini_gain ?? 0,
    random: pt.random_gain,
  }));

  const tl = metrics.t_learner;
  const xl = metrics.x_learner;

  return (
    <div>
      <div className="kpi-strip" style={{ gridTemplateColumns: "repeat(5, minmax(0, 1fr))" }}>
        <div className="kpi-cell">
          <div className="kpi-label">T-Learner Qini</div>
          <div className="kpi-value pine">{tl.qini_coefficient.toFixed(4)}</div>
          <div className="kpi-note">AUUC {tl.auuc.toFixed(4)}</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">X-Learner Qini</div>
          <div className="kpi-value">{xl.qini_coefficient.toFixed(4)}</div>
          <div className="kpi-note">AUUC {xl.auuc.toFixed(4)}</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">Uplift @ Top 10%</div>
          <div className="kpi-value pine">{fmtPct(tl.uplift_at_k.top_10pct)}</div>
          <div className="kpi-note">T-Learner OOT</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">Uplift @ Top 20%</div>
          <div className="kpi-value pine">{fmtPct(tl.uplift_at_k.top_20pct)}</div>
          <div className="kpi-note">T-Learner OOT</div>
        </div>
        <div className="kpi-cell">
          <div className="kpi-label">Holdout Balance</div>
          <div className="kpi-value">{fmtPct(metrics.treated_share_oot, 0)}</div>
          <div className="kpi-note">{metrics.n_oot} OOT accounts</div>
        </div>
      </div>

      <div className="grid-asym">
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Cumulative Qini / Uplift Curve (OOT Holdout)</h2>
              <p className="card-sub">Incremental accounts saved vs random targeting as outreach expands</p>
            </div>
          </div>
          <div style={{ height: 270 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={qiniMerged} margin={{ top: 8, right: 18, left: -6, bottom: 0 }}>
                <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="pct_targeted" tickFormatter={(v) => `${v}%`} tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={{ stroke: "#dfddd4" }} tickLine={false} />
                <YAxis tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11.5, fontFamily: "IBM Plex Mono" }}
                  labelFormatter={(v) => `Top ${v}% targeted`}
                />
                <Legend wrapperStyle={{ fontSize: 11.5 }} />
                <Line type="monotone" dataKey="t_learner" name="LightGBM T-Learner" stroke="#1b5e48" strokeWidth={2.3} dot={{ r: 2.5 }} />
                <Line type="monotone" dataKey="x_learner" name="LightGBM X-Learner" stroke="#2b4e7d" strokeWidth={2} dot={false} />
                <Line type="linear" dataKey="random" name="Random Baseline" stroke="#8f959f" strokeWidth={1.5} strokeDasharray="5 4" dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Predicted Uplift Distribution</h2>
              <p className="card-sub">Negative buckets highlight Sleeping Dogs to suppress</p>
            </div>
          </div>
          <div style={{ height: 270 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={distribution} margin={{ top: 8, right: 8, left: -16, bottom: 18 }}>
                <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="bucket" angle={-28} textAnchor="end" interval={0} tick={{ fontSize: 9.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={{ stroke: "#dfddd4" }} tickLine={false} />
                <YAxis tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11.5, fontFamily: "IBM Plex Mono" }}
                />
                <Bar dataKey="count" radius={[2, 2, 0, 0]}>
                  {distribution.map((entry) => (
                    <Cell
                      key={entry.bucket}
                      fill={entry.mid < 0 ? "#b4412d" : entry.mid >= 0.06 ? "#1b5e48" : "#9ba3ae"}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">T-Learner Driver Importance</h2>
              <p className="card-sub">Mean normalized split count across treated & control arms</p>
            </div>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {feature_importance.map((f) => (
              <div key={f.feature} style={{ display: "grid", gridTemplateColumns: "165px 1fr 48px", gap: 10, alignItems: "center", fontSize: 12 }}>
                <div>{prettyCovar(f.feature)}</div>
                <div style={{ height: 8, background: "#f0ede5", borderRadius: 2, overflow: "hidden" }}>
                  <div style={{ height: "100%", width: `${Math.min(100, f.importance * 360)}%`, background: "#2b4e7d" }} />
                </div>
                <div className="mono" style={{ textAlign: "right", fontSize: 11, color: "#4c525d" }}>{fmtPct(f.importance, 1)}</div>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h2 className="card-title">Causal Modeling Notes</h2>
              <p className="card-sub">Methodological choices made for observational SaaS data</p>
            </div>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 12.5, color: "#3d424b" }}>
            <div className="callout pine">
              <strong>T-Learner primary scorer:</strong> Estimates <span className="mono">τ(x) = P(churn|T=0,x) − P(churn|T=1,x)</span> with regularized LightGBM arms, strictly avoiding post-treatment features.
            </div>
            <div className="callout">
              <strong>X-Learner benchmark:</strong> Re-weights imputed treatment residuals using an L2 logistic propensity score <span className="mono">e(x)</span>. Useful when CSM outreach favors one tier unevenly.
            </div>
            <div className="callout warn">
              <strong>Sleeping Dogs suppression:</strong> Observed control vs treated churn in healthy long-term contracts reveals negative uplift from discount pings. Default simulator rules hold them out automatically.
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
