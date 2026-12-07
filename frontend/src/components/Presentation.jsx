import React, { useEffect, useRef, useState } from "react";
import KpiCards from "./KpiCards.jsx";
import Chart from "./Chart.jsx";

// Full-screen presentation: the KPI cards first, then one chart at a time with its caption.
export default function Presentation({ title, kpis, charts, onClose }) {
  const [i, setI] = useState(0);
  const ref = useRef(null);
  const slides = [{ kind: "kpis" }, ...charts.map((c) => ({ kind: "chart", chart: c }))];
  const n = slides.length;

  useEffect(() => {
    const el = ref.current;
    el?.requestFullscreen?.().catch(() => {});
    const onKey = (e) => {
      if (e.key === "ArrowRight" || e.key === " " || e.key === "PageDown") setI((x) => Math.min(n - 1, x + 1));
      if (e.key === "ArrowLeft" || e.key === "PageUp") setI((x) => Math.max(0, x - 1));
      if (e.key === "Escape") onClose();
    };
    const onFs = () => { if (!document.fullscreenElement) onClose(); };
    window.addEventListener("keydown", onKey);
    document.addEventListener("fullscreenchange", onFs);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("fullscreenchange", onFs);
      if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
    };
  }, [n]);

  const s = slides[i];
  return (
    <div className="present" ref={ref} role="dialog" aria-modal="true" aria-label="Presentation">
      <div className="present-top">
        <span className="muted">{title}</span>
        <span className="muted">{i + 1} / {n}</span>
        <button className="link" onClick={onClose}>Exit (Esc)</button>
      </div>
      <div className="present-body">
        {s.kind === "kpis" ? (
          <>
            <h2 className="present-title">Key figures</h2>
            <KpiCards kpis={kpis} large />
          </>
        ) : (
          <>
            <h2 className="present-title">{s.chart.title}</h2>
            <p className="present-sub">{s.chart.subtitle}</p>
            <div className="present-chart"><Chart key={s.chart.id} spec={s.chart} height={Math.round(window.innerHeight * 0.58)} /></div>
            {s.chart.caption && <p className="present-caption">{s.chart.caption}</p>}
            {s.chart.warnings?.length > 0 && <p className="present-note">{s.chart.warnings[0]}</p>}
          </>
        )}
      </div>
      <div className="present-nav">
        <button className="btn ghost" disabled={i === 0} onClick={() => setI(i - 1)}>Previous</button>
        <button className="btn ghost" disabled={i === n - 1} onClick={() => setI(i + 1)}>Next</button>
      </div>
    </div>
  );
}
