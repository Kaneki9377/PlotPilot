// Builds a standalone HTML page of the current dashboard: KPI cards, every chart with its title,
// caption and data notes. Charts stay interactive (tooltips, zoom) through Plotly loaded from a CDN;
// detail panels and drill-down need the PlotPilot server and are not part of the export.
import { figure, LIGHT } from "./figures.js";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const PLOTLY_CDN = "https://cdn.jsdelivr.net/npm/plotly.js-dist-min@3.7.0/plotly.min.js";
const TOPO_CDN = "https://cdn.jsdelivr.net/npm/sane-topojson@4.0.0/dist/";

export function dashboardHtml({ name, kpis, sections, charts }) {
  const byId = Object.fromEntries(charts.map((c) => [c.id, c]));
  const figs = {};
  const kpiHtml = kpis.map((k) => `
    <div class="kpi"><span class="l">${esc(k.label)}</span><b>${esc(k.display)}</b>
      ${k.change_text ? `<span class="${k.change >= 0 ? "up" : "down"}">${esc(k.change_text)}</span>` : ""}
      ${k.sub ? `<span class="s">${esc(k.sub)}</span>` : ""}${k.note ? `<span class="s">${esc(k.note)}</span>` : ""}</div>`).join("");
  const body = sections.map((sec) => `
    <h2>${esc(sec.title)}</h2><div class="grid">${sec.charts.map((id) => {
      const c = byId[id];
      if (!c) return "";
      let inner;
      if (c.type === "table") {
        inner = `<table><tr>${c.data.columns.map((h) => `<th>${esc(h)}</th>`).join("")}</tr>${c.data.rows.map((r) =>
          `<tr>${r.map((v) => `<td>${esc(typeof v === "number" ? v.toLocaleString() : v ?? "")}</td>`).join("")}</tr>`).join("")}</table>`;
      } else {
        figs[id] = figure(c, LIGHT);
        inner = `<div class="plot" id="p_${id}"></div>`;
      }
      return `<section class="card"><h3>${esc(c.title)}</h3><p class="sub">${esc(c.subtitle)}</p>${inner}
        ${c.caption ? `<p class="cap">${esc(c.caption)}</p>` : ""}
        ${(c.warnings || []).map((w) => `<p class="warn">Data note: ${esc(w)}</p>`).join("")}</section>`;
    }).join("")}</div>`).join("");

  return `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(name)} dashboard (PlotPilot)</title>
<style>
body{margin:0;background:#f6f7f9;color:#1d2433;font-family:Inter,Segoe UI,system-ui,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px}
h1{font-size:24px;margin:0 0 4px}.meta{color:#5b6475;margin:0 0 18px}
h2{font-size:14px;text-transform:uppercase;letter-spacing:.04em;color:#5b6475;margin:24px 0 10px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.kpi{background:#fff;border:1px solid #e2e5eb;border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:4px}
.kpi b{font-size:26px}.kpi .l,.kpi .s{color:#5b6475;font-size:13px}.up{color:#007a5a}.down{color:#b34700}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:14px}
.card{background:#fff;border:1px solid #e2e5eb;border-radius:12px;padding:14px}
.card h3{margin:0;font-size:16px}.sub{color:#5b6475;margin:2px 0 8px;font-size:13px}
.cap{font-size:14px;margin:8px 0 0}.warn{font-size:13px;color:#a35200;margin:4px 0 0}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border-bottom:1px solid #e2e5eb;padding:6px;text-align:left}
footer{color:#5b6475;font-size:12px;margin-top:24px}
@media(max-width:520px){.grid{grid-template-columns:1fr}}
</style></head><body><main>
<h1>${esc(name)}</h1><p class="meta">Dashboard built by PlotPilot on ${new Date().toLocaleDateString()}</p>
<div class="kpis">${kpiHtml}</div>${body}
<footer>Hover over a chart for exact values. Charts need an internet connection to load Plotly.</footer>
</main>
<script src="${PLOTLY_CDN}"></script>
<script>
var FIGS=${JSON.stringify(figs).replace(/</g, "\\u003c")};
for (var id in FIGS){var f=FIGS[id];f.layout.height=320;
Plotly.newPlot("p_"+id,f.data,f.layout,{displaylogo:false,responsive:true,topojsonURL:"${TOPO_CDN}"});}
</script></body></html>`;
}

export function downloadText(text, filename, type = "text/html") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
