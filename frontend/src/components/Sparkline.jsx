import React from "react";
import { fmt } from "../format.js";

// Small inline line (SVG) for KPI cards and detail panels; the last point is marked.
export default function Sparkline({ values, labels, width = 120, height = 32 }) {
  const v = (values || []).filter((x) => x !== null && x !== undefined);
  if (v.length < 2) return null;
  const min = Math.min(...v), max = Math.max(...v);
  const span = max - min || 1;
  const pts = v.map((y, i) => [(i / (v.length - 1)) * (width - 4) + 2, height - 3 - ((y - min) / span) * (height - 6)]);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  const last = pts[pts.length - 1];
  return (
    <svg className="spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img"
         aria-label={`Trend from ${fmt(v[0])} to ${fmt(v[v.length - 1])}`}>
      <title>{labels ? `${labels[0]}: ${fmt(v[0])}, ${labels[labels.length - 1]}: ${fmt(v[v.length - 1])}` : ""}</title>
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.6" />
      <circle cx={last[0]} cy={last[1]} r="2.6" fill="currentColor" />
    </svg>
  );
}
