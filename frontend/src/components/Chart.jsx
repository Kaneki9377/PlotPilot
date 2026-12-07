import React, { useEffect, useRef, useState } from "react";
import { loadPlotly, PLOT_CONFIG } from "../plotly.js";
import { figure, clickTarget } from "../figures.js";
import { fmt, pct } from "../format.js";

// Draws one chart. All numbers arrive aggregated from the server; this only renders them.
export default function Chart({ spec, height = 320, onClick, fileName }) {
  const ref = useRef(null);
  const clickRef = useRef(onClick);
  clickRef.current = onClick;
  const [failed, setFailed] = useState("");

  useEffect(() => {
    if (spec.type === "table") return undefined;
    let alive = true;
    let plotly;
    const el = ref.current;
    loadPlotly()
      .then((Plotly) => {
        if (!alive || !el) return;
        plotly = Plotly;
        const fig = figure(spec);
        if (!fig) return setFailed("This chart type cannot be drawn.");
        Plotly.react(el, fig.data, { ...fig.layout, height, autosize: true },
          { ...PLOT_CONFIG, toImageButtonOptions: { filename: fileName || "plotpilot-chart", scale: 2 } });
        el.removeAllListeners?.("plotly_click");
        el.on("plotly_click", (ev) => {
          const target = clickTarget(spec, ev.points?.[0]);
          if (target && clickRef.current) clickRef.current(target);
        });
      })
      .catch((e) => {
        console.error(e);
        setFailed(`Could not draw this chart (${e?.message || "chart library not loaded"}).`);
      });
    return () => {
      alive = false;
      if (plotly && el) plotly.purge(el);
    };
  }, [spec, height]);

  if (spec.type === "table") return <TableChart spec={spec} onClick={onClick} />;
  if (failed) return <p className="muted small">{failed}</p>;
  return <div ref={ref} className="plot" style={{ minHeight: height }} />;
}

function TableChart({ spec, onClick }) {
  const { columns, rows, bar_max } = spec.data;
  return (
    <div className="table-wrap chart-table">
      <table>
        <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r[0]} onClick={() => onClick?.({ filters: [{ column: spec.meta.click.column, value: r[0] }], value: r[0] })}
                className="clickable">
              <td>{r[0]}</td>
              <td className="num">
                <span className="cell-bar" style={{ width: `${bar_max ? Math.max(2, (100 * r[1]) / bar_max) : 0}%` }} />
                <span className="cell-val">{fmt(r[1])}</span>
              </td>
              <td className="num">{r[2] === null ? "" : pct(r[2])}</td>
              {r.slice(3).map((v, i) => <td key={i} className="num">{fmt(v)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
