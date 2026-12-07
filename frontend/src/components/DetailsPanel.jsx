import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { fmt, pct, AGG_LABEL } from "../format.js";
import Sparkline from "./Sparkline.jsx";

// "Details on demand": statistics for one clicked element, computed on the server.
export default function DetailsPanel({ datasetId, target, drillLabel, onDrill, onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    setData(null);
    api.details(datasetId, target.filters).then((d) => alive && setData(d)).catch((e) => alive && setError(e.message));
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      alive = false;
      window.removeEventListener("keydown", onKey);
    };
  }, [datasetId, JSON.stringify(target.filters)]);

  return (
    <div className="overlay" role="dialog" aria-modal="true" aria-label="Details" onClick={onClose}>
      <aside className="panel" onClick={(e) => e.stopPropagation()}>
        <div className="panel-head">
          <h3>{data?.title || "Details"}</h3>
          <button className="link" onClick={onClose} aria-label="Close details">Close</button>
        </div>
        {error && <p className="alert">{error}</p>}
        {!data && !error && <p className="muted">Loading…</p>}
        {data && (
          <>
            <p className="muted small">
              {fmt(data.rows)} rows ({pct(data.share_of_rows)} of all rows)
            </p>
            {onDrill && drillLabel && (
              <button className="btn" onClick={onDrill}>{drillLabel}</button>
            )}
            {data.measures.length > 0 && (
              <table className="details-table">
                <thead>
                  <tr><th>Measure</th><th className="num">Here</th><th className="num">All rows</th><th className="num">Rank</th></tr>
                </thead>
                <tbody>
                  {data.measures.map((m) => (
                    <tr key={m.column}>
                      <td>{AGG_LABEL[m.agg]} {m.column}</td>
                      <td className="num"><b>{m.display}</b>{m.share !== undefined && <span className="muted"> ({pct(m.share)})</span>}</td>
                      <td className="num">{m.overall_display}</td>
                      <td className="num">{m.rank ? `${m.rank} of ${m.of}` : ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {data.trend && (
              <div className="details-trend">
                <span className="small muted">{data.trend.column} over time</span>
                <Sparkline values={data.trend.values} labels={data.trend.labels} width={300} height={56} />
                <span className="small muted">{data.trend.labels[0]} to {data.trend.labels[data.trend.labels.length - 1]}</span>
              </div>
            )}
            {data.breakdowns.map((b) => (
              <div key={b.column} className="breakdown">
                <span className="small muted">Most common {b.column}</span>
                <ul>
                  {b.top.map((t) => (
                    <li key={t.value}><span>{t.value}</span><span className="muted">{pct(t.share)}</span></li>
                  ))}
                </ul>
              </div>
            ))}
            {data.sample && data.sample.rows.length > 0 && (
              <details className="sample">
                <summary className="small">First rows</summary>
                <div className="table-wrap">
                  <table>
                    <thead><tr>{data.sample.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                    <tbody>
                      {data.sample.rows.map((r, i) => (
                        <tr key={i}>{r.map((v, j) => <td key={j}>{v === null ? <span className="na">empty</span> : typeof v === "number" ? fmt(v) : String(v)}</td>)}</tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            )}
          </>
        )}
      </aside>
    </div>
  );
}
