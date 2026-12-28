import React, { useEffect, useState } from "react";
import { Download, ArrowUpDown, Radio, Play, Pause, Zap } from "lucide-react";
import { api } from "../lib/api";
import { fmtCurrency, fmtPct, fmtSignedPp, fmtTime, quadrantClass } from "../lib/format";

export default function AccountsView({
  onSelectAccount,
  events,
  streamEnabled,
  onToggleStream,
  onEmitEvent,
  refreshTick,
}) {
  const [filters, setFilters] = useState({
    search: "",
    tier: "",
    quadrant: "",
    status: "active",
    delinquent_only: false,
    sort_by: "est_arr_saved",
    sort_dir: "desc",
    page: 1,
    page_size: 16,
  });
  const [data, setData] = useState(null);

  useEffect(() => {
    let alive = true;
    api.accounts(filters).then((res) => {
      if (alive) setData(res);
    });
    return () => { alive = false; };
  }, [filters, refreshTick]);

  const toggleSort = (col) => {
    setFilters((f) => ({
      ...f,
      sort_by: col,
      sort_dir: f.sort_by === col && f.sort_dir === "desc" ? "asc" : "desc",
      page: 1,
    }));
  };

  const handleExportCsv = (e) => {
    if (!api.isSnapshotMode()) return;
    e.preventDefault();
    const rows = data?.items || [];
    if (!rows.length) return;
    const cols = ["account_id", "account_name", "tier", "region", "csm_owner", "current_arr", "seat_utilization", "recent_dpd_max", "churn_30d", "churn_90d", "churn_180d", "uplift_t", "quadrant", "recommended_channel", "est_arr_saved"];
    const csv = [cols.join(","), ...rows.map((r) => cols.map((c) => JSON.stringify(r[c] ?? "")).join(","))].join("\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "churnpulse_priority_accounts.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.total / filters.page_size)) : 1;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card">
        <div className="card-header" style={{ flexWrap: "wrap" }}>
          <div>
            <h2 className="card-title">Scored Account Health Registry</h2>
            <p className="card-sub">
              Click any row for survival curve, utilization decay & billing history ·{" "}
              <span className="mono">{data ? data.total.toLocaleString() : "—"}</span> matching accounts
            </p>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            <input
              className="input"
              placeholder="Search school, ID, CSM…"
              value={filters.search}
              onChange={(e) => setFilters((f) => ({ ...f, search: e.target.value, page: 1 }))}
              style={{ width: 185 }}
            />
            <select className="select" value={filters.tier} onChange={(e) => setFilters((f) => ({ ...f, tier: e.target.value, page: 1 }))}>
              <option value="">All tiers</option>
              <option value="Starter">Starter</option>
              <option value="Campus">Campus</option>
              <option value="District">District</option>
            </select>
            <select className="select" value={filters.quadrant} onChange={(e) => setFilters((f) => ({ ...f, quadrant: e.target.value, page: 1 }))}>
              <option value="">All quadrants</option>
              <option value="Persuadable">Persuadable</option>
              <option value="Sure Thing">Sure Thing</option>
              <option value="Lost Cause">Lost Cause</option>
              <option value="Sleeping Dog">Sleeping Dog</option>
            </select>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 11.5, color: "#4c525d" }}>
              <input
                type="checkbox"
                checked={filters.delinquent_only}
                onChange={(e) => setFilters((f) => ({ ...f, delinquent_only: e.target.checked, page: 1 }))}
              />
              15+ DPD
            </label>
            <a
              className="btn sm"
              href={`/api/export/accounts.csv?status=${encodeURIComponent(filters.status)}&quadrant=${encodeURIComponent(filters.quadrant)}`}
              onClick={handleExportCsv}
              style={{ textDecoration: "none" }}
            >
              <Download size={13} /> Export CSV
            </a>
          </div>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Account</th>
                <th>Tier</th>
                <th className="num sortable" onClick={() => toggleSort("current_arr")}>
                  ARR <ArrowUpDown size={10} />
                </th>
                <th className="num sortable" onClick={() => toggleSort("seat_utilization")}>
                  Util <ArrowUpDown size={10} />
                </th>
                <th className="num sortable" onClick={() => toggleSort("recent_dpd_max")}>
                  DPD <ArrowUpDown size={10} />
                </th>
                <th className="num sortable" onClick={() => toggleSort("churn_30d")}>
                  30d <ArrowUpDown size={10} />
                </th>
                <th className="num sortable" onClick={() => toggleSort("churn_90d")}>
                  90d <ArrowUpDown size={10} />
                </th>
                <th className="num sortable" onClick={() => toggleSort("churn_180d")}>
                  180d <ArrowUpDown size={10} />
                </th>
                <th className="num sortable" onClick={() => toggleSort("uplift_t")}>
                  Uplift <ArrowUpDown size={10} />
                </th>
                <th>Quadrant</th>
                <th className="num sortable" onClick={() => toggleSort("est_arr_saved")}>
                  Est. Saved <ArrowUpDown size={10} />
                </th>
              </tr>
            </thead>
            <tbody>
              {(data?.items || []).map((row) => (
                <tr key={row.account_id} className="clickable" onClick={() => onSelectAccount(row.account_id)}>
                  <td>
                    <div style={{ fontWeight: 500 }}>{row.account_name}</div>
                    <div className="mono" style={{ fontSize: 10.5, color: "#767d88" }}>
                      {row.account_id} · {row.csm_owner}
                    </div>
                  </td>
                  <td>{row.tier}</td>
                  <td className="num">{fmtCurrency(row.current_arr)}</td>
                  <td className="num">{fmtPct(row.seat_utilization, 0)}</td>
                  <td className="num" style={{ color: row.recent_dpd_max >= 15 ? "#b4412d" : "#4c525d" }}>
                    {row.recent_dpd_max}d
                  </td>
                  <td className="num">{fmtPct(row.churn_30d, 1)}</td>
                  <td className="num" style={{ fontWeight: 600, color: row.churn_90d >= 0.35 ? "#b4412d" : "#16181d" }}>
                    {fmtPct(row.churn_90d, 1)}
                  </td>
                  <td className="num">{fmtPct(row.churn_180d, 1)}</td>
                  <td className="num" style={{ color: row.uplift_t < 0 ? "#b4412d" : row.uplift_t >= 0.06 ? "#1b5e48" : "#4c525d" }}>
                    {fmtSignedPp(row.uplift_t, 1)}
                  </td>
                  <td><span className={`tag ${quadrantClass(row.quadrant)}`}>{row.quadrant}</span></td>
                  <td className="num" style={{ fontWeight: 600 }}>{fmtCurrency(row.est_arr_saved)}</td>
                </tr>
              ))}
              {!data && (
                <tr>
                  <td colSpan={11} className="loading-bar">Loading live account table…</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 12, fontSize: 11.5, color: "#59606b" }}>
          <div className="mono">
            Page {filters.page} of {totalPages}
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <button className="btn sm" disabled={filters.page <= 1} onClick={() => setFilters((f) => ({ ...f, page: f.page - 1 }))}>
              Prev
            </button>
            <button className="btn sm" disabled={filters.page >= totalPages} onClick={() => setFilters((f) => ({ ...f, page: f.page + 1 }))}>
              Next
            </button>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 7 }}>
              <Radio size={14} color={streamEnabled ? "#1b5e48" : "#9f6c10"} /> Live Operational Event Stream
            </h2>
            <p className="card-sub">Every incoming event writes to the SQL mart and triggers immediate CoxPH + LightGBM re-scoring</p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn sm" onClick={onEmitEvent}>
              <Zap size={12} /> Emit event now
            </button>
            <button className="btn sm primary" onClick={onToggleStream}>
              {streamEnabled ? <><Pause size={12} /> Pause stream</> : <><Play size={12} /> Resume stream</>}
            </button>
          </div>
        </div>
        <div className="feed-list">
          {events.slice(0, 12).map((evt) => {
            const dpp = evt.churn_delta_pp ?? 0;
            return (
              <div key={evt.event_id} className="feed-item" style={{ gridTemplateColumns: "74px 100px 1fr 120px" }}>
                <div className="feed-time">{fmtTime(evt.event_ts)}</div>
                <div>
                  <span className={`tag ${evt.severity}`}>{evt.event_kind}</span>
                </div>
                <div>
                  <strong style={{ cursor: "pointer" }} onClick={() => onSelectAccount(evt.account_id)}>
                    {evt.account_name || evt.account_id}
                  </strong>{" "}
                  <span style={{ color: "#59606b" }}>— {evt.summary}</span>
                </div>
                <div style={{ textAlign: "right" }}>
                  <span className={`feed-delta ${dpp > 0 ? "up" : dpp < 0 ? "down" : ""}`}>
                    90d {dpp === 0 ? "±0.00pp" : `${dpp > 0 ? "+" : ""}${dpp.toFixed(2)}pp`}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
