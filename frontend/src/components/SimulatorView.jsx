import React, { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ReferenceLine,
} from "recharts";
import { api } from "../lib/api";
import { fmtCurrency, fmtPct } from "../lib/format";

export default function SimulatorView() {
  const [params, setParams] = useState({
    budget: 65000,
    target_pct: 30,
    gross_margin: 0.78,
    min_uplift: 0.03,
    use_custom_cost: false,
    cost_per_outreach: 240,
    exclude_sleeping_dogs: true,
  });
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    const timer = setTimeout(() => {
      setBusy(true);
      api
        .runSimulator({
          budget: params.budget,
          target_pct: params.target_pct,
          gross_margin: params.gross_margin,
          min_uplift: params.min_uplift,
          cost_per_outreach: params.use_custom_cost ? params.cost_per_outreach : null,
          exclude_sleeping_dogs: params.exclude_sleeping_dogs,
        })
        .then((res) => {
          if (alive) setResult(res);
        })
        .finally(() => {
          if (alive) setBusy(false);
        });
    }, 120);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [params]);

  const set = (k, v) => setParams((p) => ({ ...p, [k]: v }));

  return (
    <div className="grid-sim">
      <div className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Campaign Policy Controls</h2>
            <p className="card-sub">Ranks live active accounts by expected gross ARR saved per dollar spent</p>
          </div>
        </div>

        <div className="slider-row">
          <div className="slider-top">
            <span className="slider-label">Outreach budget cap</span>
            <span className="slider-val">{fmtCurrency(params.budget)}</span>
          </div>
          <input type="range" min={10000} max={250000} step={5000} value={params.budget} onChange={(e) => set("budget", Number(e.target.value))} />
        </div>

        <div className="slider-row">
          <div className="slider-top">
            <span className="slider-label">Max active portfolio reached</span>
            <span className="slider-val">{params.target_pct}%</span>
          </div>
          <input type="range" min={5} max={80} step={1} value={params.target_pct} onChange={(e) => set("target_pct", Number(e.target.value))} />
        </div>

        <div className="slider-row">
          <div className="slider-top">
            <span className="slider-label">Min uplift threshold</span>
            <span className="slider-val">{fmtPct(params.min_uplift, 0)}</span>
          </div>
          <input type="range" min={0} max={0.22} step={0.01} value={params.min_uplift} onChange={(e) => set("min_uplift", Number(e.target.value))} />
        </div>

        <div className="slider-row">
          <div className="slider-top">
            <span className="slider-label">SaaS gross margin</span>
            <span className="slider-val">{fmtPct(params.gross_margin, 0)}</span>
          </div>
          <input type="range" min={0.5} max={0.95} step={0.01} value={params.gross_margin} onChange={(e) => set("gross_margin", Number(e.target.value))} />
        </div>

        <div style={{ borderTop: "1px solid #dfddd4", paddingTop: 12, marginTop: 8 }}>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, cursor: "pointer", marginBottom: 10 }}>
            <input type="checkbox" checked={params.use_custom_cost} onChange={(e) => set("use_custom_cost", e.target.checked)} />
            Override channel cost with flat cost/account
          </label>
          {params.use_custom_cost && (
            <div className="slider-row">
              <div className="slider-top">
                <span className="slider-label">Flat cost per outreach</span>
                <span className="slider-val">{fmtCurrency(params.cost_per_outreach)}</span>
              </div>
              <input type="range" min={40} max={1200} step={20} value={params.cost_per_outreach} onChange={(e) => set("cost_per_outreach", Number(e.target.value))} />
            </div>
          )}

          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, cursor: "pointer" }}>
            <input type="checkbox" checked={params.exclude_sleeping_dogs} onChange={(e) => set("exclude_sleeping_dogs", e.target.checked)} />
            Suppress Sleeping Dogs (negative uplift)
          </label>
        </div>

        <div className="callout" style={{ marginTop: 16 }}>
          {busy ? "Recalculating frontier…" : "Simulation runs server-side over live scored active accounts."}
        </div>
      </div>

      <div>
        {!result ? (
          <div className="loading-bar">Computing campaign economics…</div>
        ) : (
          <>
            <div className="kpi-strip" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
              <div className="kpi-cell">
                <div className="kpi-label">Projected ARR Saved</div>
                <div className="kpi-value pine">{fmtCurrency(result.projected_arr_saved, true)}</div>
                <div className="kpi-note">~{result.expected_accounts_saved} accounts retained</div>
              </div>
              <div className="kpi-cell">
                <div className="kpi-label">Campaign Spend</div>
                <div className="kpi-value">{fmtCurrency(result.total_spend, true)}</div>
                <div className="kpi-note">{result.targeted_accounts} targeted</div>
              </div>
              <div className="kpi-cell">
                <div className="kpi-label">Net GP Impact</div>
                <div className="kpi-value pine">{fmtCurrency(result.net_economic_impact, true)}</div>
                <div className="kpi-note">Margin-adjusted</div>
              </div>
              <div className="kpi-cell">
                <div className="kpi-label">Campaign ROI</div>
                <div className="kpi-value pine">{result.roi_pct.toFixed(0)}%</div>
                <div className="kpi-note">{result.sleeping_dogs_avoided} dogs suppressed</div>
              </div>
            </div>

            <div className="card" style={{ marginBottom: 16 }}>
              <div className="card-header">
                <div>
                  <h2 className="card-title">Diminishing Returns Frontier: Spend vs ARR Saved</h2>
                  <p className="card-sub">Ordered strictly by expected gross profit lift per outreach dollar</p>
                </div>
              </div>
              <div style={{ height: 255 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={result.frontier} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="#eae7df" strokeDasharray="3 3" vertical={false} />
                    <XAxis
                      dataKey="spend"
                      tickFormatter={(v) => `$${Math.round(v / 1000)}k`}
                      tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }}
                      axisLine={{ stroke: "#dfddd4" }}
                      tickLine={false}
                    />
                    <YAxis
                      tickFormatter={(v) => `$${Math.round(v / 1000)}k`}
                      tick={{ fontSize: 10.5, fill: "#69707a", fontFamily: "IBM Plex Mono" }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      contentStyle={{ background: "#fff", border: "1px solid #c8c5b9", borderRadius: 4, fontSize: 11.5, fontFamily: "IBM Plex Mono" }}
                      formatter={(v, name) => [fmtCurrency(v), name === "arr_saved" ? "ARR Saved" : "Net GP"]}
                      labelFormatter={(s) => `Spend: ${fmtCurrency(s)}`}
                    />
                    <ReferenceLine x={result.total_spend} stroke="#b4412d" strokeDasharray="4 3" label={{ value: "Active cutoff", position: "insideTopRight", fill: "#b4412d", fontSize: 10.5 }} />
                    <Area type="monotone" dataKey="arr_saved" stroke="#1b5e48" fill="#e7f1ed" strokeWidth={2.2} />
                    <Area type="monotone" dataKey="net_gp" stroke="#2b4e7d" fill="transparent" strokeWidth={1.8} strokeDasharray="4 3" />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="grid-2">
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">Uplift Targeting vs Naive Risk-Only</h2>
                    <p className="card-sub">Same number of contacted accounts ({result.targeted_accounts})</p>
                  </div>
                </div>
                <table>
                  <thead>
                    <tr>
                      <th>Strategy</th>
                      <th className="num">Spend</th>
                      <th className="num">ARR Saved</th>
                      <th className="num">Net GP</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td><span className="tag persuadable">Uplift T-Learner</span></td>
                      <td className="num">{fmtCurrency(result.total_spend)}</td>
                      <td className="num" style={{ color: "#1b5e48", fontWeight: 600 }}>{fmtCurrency(result.projected_arr_saved)}</td>
                      <td className="num" style={{ fontWeight: 600 }}>{fmtCurrency(result.net_economic_impact)}</td>
                    </tr>
                    <tr>
                      <td><span className="tag lost">Naive Risk-Only</span></td>
                      <td className="num">{fmtCurrency(result.naive_risk_only.spend)}</td>
                      <td className="num">{fmtCurrency(result.naive_risk_only.projected_arr_saved)}</td>
                      <td className="num">{fmtCurrency(result.naive_risk_only.net_economic_impact)}</td>
                    </tr>
                    <tr>
                      <td style={{ fontWeight: 600 }}>Incremental Advantage</td>
                      <td className="num">{fmtCurrency(result.total_spend - result.naive_risk_only.spend)}</td>
                      <td className="num" style={{ color: "#1b5e48", fontWeight: 600 }}>
                        {fmtCurrency(result.projected_arr_saved - result.naive_risk_only.projected_arr_saved)}
                      </td>
                      <td className="num" style={{ color: "#1b5e48", fontWeight: 600 }}>
                        {fmtCurrency(result.net_economic_impact - result.naive_risk_only.net_economic_impact)}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">Allocation by Tier</h2>
                    <p className="card-sub">Budget concentration across selected accounts</p>
                  </div>
                </div>
                <table>
                  <thead>
                    <tr>
                      <th>Tier</th>
                      <th className="num">Selected</th>
                      <th className="num">Spend</th>
                      <th className="num">ARR Saved</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(result.tier_breakdown).map(([tier, stats]) => (
                      <tr key={tier}>
                        <td style={{ fontWeight: 600 }}>{tier}</td>
                        <td className="num">{stats.accounts}</td>
                        <td className="num">{fmtCurrency(stats.spend)}</td>
                        <td className="num" style={{ color: "#1b5e48" }}>{fmtCurrency(stats.arr_saved)}</td>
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
