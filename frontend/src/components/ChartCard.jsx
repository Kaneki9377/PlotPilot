import React, { useState } from "react";
import { api } from "../api.js";
import Chart from "./Chart.jsx";
import DetailsPanel from "./DetailsPanel.jsx";
import { AGG_LABEL } from "../format.js";

const GRAN_LABEL = { year: "Year", quarter: "Quarter", month: "Month", week: "Week", day: "Day" };

// One chart with its title, caption, quality warnings and controls. Each chart is interactive on
// its own (charts are not linked): tooltips, click for details, drill-down with a Back button,
// and switching the chart type, aggregation, time level or number of categories. Every change
// asks the server for the new chart data.
export default function ChartCard({ datasetId, spec, onChange, onError, height = 300, extra, footer, explain }) {
  const [stack, setStack] = useState([]);       // previous specs while drilled down
  const [target, setTarget] = useState(null);   // clicked element for the details panel
  const [loading, setLoading] = useState(false);

  async function rebuild(params, swapTo, push = false) {
    setLoading(true);
    try {
      const next = await api.chart(datasetId, params, swapTo);
      if (push) setStack((s) => [...s, spec]);
      else setStack([]);
      onChange(next);
    } catch (e) {
      onError?.(e.message);
    } finally {
      setLoading(false);
    }
  }

  const back = () => {
    const prev = stack[stack.length - 1];
    setStack((s) => s.slice(0, -1));
    onChange(prev);
  };

  const p = spec.params, m = spec.meta;
  const drill = m.drill;
  let drillLabel = null, drillFn = null;
  if (target && drill?.kind === "period" && target.period) {
    drillLabel = `Show ${drill.next_gran}s of ${target.period.label}`;
    drillFn = () => rebuild({ ...p, gran: drill.next_gran, period: target.period }, null, true);
  } else if (target && drill?.kind === "hierarchy" && target.value !== undefined && target.filters?.length === 1) {
    drillLabel = `Show ${drill.child} inside ${target.value}`;
    drillFn = () => {
      const { top, ...rest } = p;
      rebuild({ ...rest, x: drill.child, filter: { ...(p.filter || {}), [p.x]: target.value } }, null, true);
    };
  }

  const onClick = (t) => {
    if (t.swap) return rebuild({ ...t.swap }, null, true);   // correlation cell -> scatter plot of that pair
    setTarget(t);
  };

  return (
    <article className={"chart-card" + (loading ? " loading" : "")} aria-busy={loading}>
      <header className="chart-head">
        <div>
          <h3 className="chart-title">{spec.title}</h3>
          <p className="chart-sub">{spec.subtitle}</p>
        </div>
        {extra}
      </header>
      <div className="chart-controls">
        {stack.length > 0 && <button className="link" onClick={back}>Back</button>}
        {spec.alternatives?.length > 1 && (
          <label>Chart
            <select value={spec.type} onChange={(e) => rebuild(p, e.target.value)}>
              {spec.alternatives.map((a) => <option key={a.type} value={a.type}>{a.label}</option>)}
            </select>
          </label>
        )}
        {m.agg_options?.length > 1 && (
          <label>Show
            <select value={m.agg} onChange={(e) => rebuild({ ...p, agg: e.target.value })}>
              {m.agg_options.map((a) => <option key={a} value={a}>{AGG_LABEL[a]}</option>)}
            </select>
          </label>
        )}
        {m.gran_options?.length > 1 && (
          <label>By
            <select value={m.gran} onChange={(e) => rebuild({ ...p, gran: e.target.value })}>
              {m.gran_options.map((g) => <option key={g} value={g}>{GRAN_LABEL[g]}</option>)}
            </select>
          </label>
        )}
        {m.top_options && (
          <label>Categories
            <select value={p.top || "all"} onChange={(e) => rebuild({ ...p, top: e.target.value === "all" ? undefined : +e.target.value })}>
              {m.top_options.map((n) => <option key={n} value={n}>Top {n}</option>)}
              {m.levels <= 50 && <option value="all">All {m.levels}</option>}
            </select>
          </label>
        )}
      </div>
      <Chart spec={spec} height={height} onClick={onClick} fileName={spec.title?.slice(0, 60)} />
      {m.note && <p className="chart-note">{m.note}</p>}
      {spec.caption && <p className="caption">{spec.caption}</p>}
      {spec.warnings?.length > 0 && (
        <ul className="warnings">
          {spec.warnings.map((w) => <li key={w}><span className="badge flag">Data note</span> {w}</li>)}
        </ul>
      )}
      {explain && <p className="explanation">{spec.explanation}</p>}
      <p className="hint small muted">
        Hover for exact values. Click {spec.type === "corr_heatmap" ? "a cell to open its scatter plot" : "an element for details"}.
      </p>
      {footer}
      {target && (
        <DetailsPanel datasetId={datasetId} target={target} drillLabel={drillLabel}
                      onDrill={drillFn && (() => { setTarget(null); drillFn(); })} onClose={() => setTarget(null)} />
      )}
    </article>
  );
}
