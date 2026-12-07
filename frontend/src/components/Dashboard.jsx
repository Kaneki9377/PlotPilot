import React, { useMemo, useState } from "react";
import { api } from "../api.js";
import ChartCard from "./ChartCard.jsx";
import KpiCards from "./KpiCards.jsx";
import Presentation from "./Presentation.jsx";
import { dashboardHtml, downloadText } from "../export.js";

export const MAX_CHARTS = 8;

// The interactive dashboard: KPI cards, then labeled sections of charts in the layout template's order.
export default function Dashboard({ datasetId, name, dash, setDash, drive, onError, onNotice, onRegenerate, busy }) {
  const [editing, setEditing] = useState(false);
  const [presenting, setPresenting] = useState(false);
  const charts = dash.charts;

  const sections = useMemo(() => dash.section_order
    .map((sec) => ({ id: sec, title: dash.section_titles[sec], charts: charts.filter((c) => c.section === sec) }))
    .filter((s) => s.charts.length), [dash]);
  const ordered = sections.flatMap((s) => s.charts);

  // a chart keeps its slot when it is swapped or drilled into, so its Back history survives
  const replace = (id, spec) => setDash({ ...dash, charts: charts.map((c) => (c.id === id ? { ...spec, slot: c.slot ?? c.id } : c)) });
  const remove = (id) => setDash({ ...dash, charts: charts.filter((c) => c.id !== id) });
  const move = (id, dir) => {
    const sec = charts.find((c) => c.id === id).section;
    const same = charts.filter((c) => c.section === sec);
    const i = same.findIndex((c) => c.id === id), j = i + dir;
    if (j < 0 || j >= same.length) return;
    const a = same[i], b = same[j];
    setDash({ ...dash, charts: charts.map((c) => (c.id === a.id ? b : c.id === b.id ? a : c)) });
  };

  async function changeTemplate(template) {
    try {
      const next = await api.dashboard(datasetId, { template, charts: charts.map((c) => c.params) });
      setDash(next);
    } catch (e) {
      onError(e.message);
    }
  }

  const html = () => dashboardHtml({ name, kpis: dash.kpis, sections: sections.map((s) => ({ title: s.title, charts: s.charts.map((c) => c.id) })), charts });
  const stem = name.replace(/\.[^.]+$/, "");

  return (
    <section className="dashboard">
      <div className="dash-toolbar">
        <label>Layout
          <select value={dash.template} onChange={(e) => changeTemplate(e.target.value)} disabled={busy}>
            {dash.templates.map((t) => (
              <option key={t.id} value={t.id}>{t.label}{t.id === dash.auto_template ? " (chosen from the data)" : ""}</option>
            ))}
          </select>
        </label>
        <button className={"btn ghost" + (editing ? " on" : "")} onClick={() => setEditing(!editing)} aria-pressed={editing}>
          {editing ? "Done editing" : "Edit layout"}
        </button>
        <button className="btn" onClick={() => setPresenting(true)} disabled={!charts.length}>Present</button>
        <button className="btn ghost" onClick={() => downloadText(html(), `${stem}_dashboard.html`)}>Download dashboard</button>
        {drive.signed_in && (
          <button className="btn ghost" disabled={busy} onClick={async () => {
            try {
              const res = await api.saveDashboardToDrive(datasetId, html());
              onNotice(`Saved to the PlotPilot folder in your Google Drive: ${res.saved.map((f) => f.name).join(", ")}`);
            } catch (e) { onError(e.message); }
          }}>Save to Drive</button>
        )}
        <button className="link" onClick={onRegenerate} disabled={busy}>Rebuild automatically</button>
      </div>

      {(dash.settings?.weight || dash.settings?.excluded_flagged > 0) && (
        <p className="muted small">
          {dash.settings.weight && <>Totals, averages and counts are weighted by <b>{dash.settings.weight}</b>. </>}
          {dash.settings.excluded_flagged > 0 &&
            <>{dash.settings.excluded_flagged.toLocaleString()} flagged values are left out of totals and averages (the cleaned file still has them).</>}
        </p>
      )}
      <KpiCards kpis={dash.kpis} />

      {sections.map((sec) => (
        <div key={sec.id} className="dash-section">
          <h3 className="section-title">{sec.title}</h3>
          <div className="chart-grid">
            {sec.charts.map((c, k) => (
              <ChartCard key={c.slot ?? c.id} datasetId={datasetId} spec={c} onChange={(s) => replace(c.id, s)} onError={onError}
                extra={editing && (
                  <div className="edit-actions">
                    <button className="link" disabled={k === 0} onClick={() => move(c.id, -1)} aria-label="Move earlier">Earlier</button>
                    <button className="link" disabled={k === sec.charts.length - 1} onClick={() => move(c.id, 1)} aria-label="Move later">Later</button>
                    <button className="link danger" onClick={() => remove(c.id)}>Remove</button>
                  </div>
                )} />
            ))}
          </div>
        </div>
      ))}
      {!charts.length && <p className="muted">No charts on the dashboard. Add some from the Recommended charts tab.</p>}

      {presenting && (
        <Presentation title={name} kpis={dash.kpis} charts={ordered} onClose={() => setPresenting(false)} />
      )}
    </section>
  );
}
