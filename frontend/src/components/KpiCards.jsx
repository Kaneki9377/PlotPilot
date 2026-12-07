import React from "react";
import Sparkline from "./Sparkline.jsx";
import { pct } from "../format.js";

export default function KpiCards({ kpis, large = false }) {
  return (
    <div className={"kpis" + (large ? " large" : "")}>
      {kpis.map((k) => (
        <div key={k.label} className={`kpi kpi-${k.kind}`}>
          <span className="kpi-label">{k.label}</span>
          <strong className="kpi-value">{k.display}</strong>
          {k.change !== undefined && (
            <span className={"kpi-change " + (k.change >= 0 ? "up" : "down")}>
              <span aria-hidden="true">{k.change >= 0 ? "▲" : "▼"}</span> {pct(Math.abs(k.change))}
              <span className="muted"> {k.change_text?.replace(/^(up|down) \S+ /, "")}</span>
            </span>
          )}
          {k.sub && <span className="kpi-sub">{k.sub}</span>}
          {k.note && <span className="kpi-note" role="note">{k.note}</span>}
          {k.sparkline && <Sparkline values={k.sparkline} labels={k.spark_labels} width={large ? 220 : 140} height={large ? 48 : 30} />}
        </div>
      ))}
    </div>
  );
}
