import React from "react";
import ChartCard from "./ChartCard.jsx";

// Recommend mode: the top charts as a ranked list, each with the rule that chose it.
export default function Recommend({ datasetId, rec, setRec, onAdd, inDashboard, onError, canAdd }) {
  const replace = (i, spec) => setRec({ ...rec, charts: rec.charts.map((c, k) => (k === i ? { ...spec, rank: c.rank, score: c.score } : c)) });
  return (
    <section className="recommend">
      <p className="lead">
        {rec.charts.length} charts chosen from {rec.candidates} candidates. Charts built on columns with many filled-in
        or flagged values are ranked lower and carry a data note.
      </p>
      <ol className="rec-list">
        {rec.charts.map((c, i) => (
          <li key={c.rank} className="rec-item">
            <div className="rec-rank" aria-label={`Rank ${c.rank}`}>{c.rank}</div>
            <ChartCard datasetId={datasetId} spec={c} onChange={(s) => replace(i, s)} onError={onError} explain height={280}
              extra={
                <div className="rec-side">
                  <span className="score" title="Ranking score after the quality-aware adjustment">
                    Score {(c.score ?? 0).toFixed(2)}
                    {c.reliability < 0.95 && <> · data reliability {Math.round(c.reliability * 100)}%</>}
                  </span>
                  {onAdd && (
                    inDashboard(c) ? <span className="badge fix">On dashboard</span>
                      : <button className="btn ghost" onClick={() => onAdd(c)} disabled={!canAdd}>Add to dashboard</button>
                  )}
                </div>
              } />
          </li>
        ))}
      </ol>
    </section>
  );
}
