// Turns a chart spec from the server (data already aggregated there) into a Plotly figure.
// Design rules from the proposal: color-blind-safe colors, one number format, sorted bars,
// an average reference line, minimal gridlines, and only the most important value highlighted.
import { fmt, pct } from "./format.js";

export function theme() {
  if (typeof document === "undefined") return LIGHT;
  const cs = getComputedStyle(document.documentElement);
  const v = (n, d) => cs.getPropertyValue(n).trim() || d;
  return {
    ink: v("--ink", LIGHT.ink), muted: v("--muted", LIGHT.muted), line: v("--line", LIGHT.line),
    brand: v("--chart-main", LIGHT.brand), soft: v("--chart-soft", LIGHT.soft), bg: "rgba(0,0,0,0)",
    font: v("--chart-font", LIGHT.font),
  };
}

export const LIGHT = {
  ink: "#1d2433", muted: "#5b6475", line: "#e2e5eb", brand: "#0072B2", soft: "#b9c6d8", bg: "#ffffff",
  font: "Inter, Segoe UI, system-ui, sans-serif",
};
const UP = "#009E73";
const DOWN = "#D55E00";

const TICK_FORMAT = { year: "%Y", quarter: "%Y Q%q", month: "%b %Y", week: "%d %b %Y", day: "%d %b %Y" };

function base(t, extra = {}) {
  return {
    paper_bgcolor: t.bg, plot_bgcolor: t.bg,
    font: { family: t.font, size: 12, color: t.ink },
    margin: { l: 56, r: 16, t: 8, b: 44 },
    hoverlabel: { bgcolor: "#1d2433", bordercolor: "#1d2433", font: { color: "#ffffff", size: 12 } },
    showlegend: false,
    ...extra,
  };
}

// SI suffixes (12k, 3.4M) only for large numbers; small ones keep their decimals (0.2, not 200m).
function sfmt(values) {
  const flat = (values || []).flat ? (values || []).flat(2) : values || [];
  let m = 0;
  for (const v of flat) if (typeof v === "number" && Math.abs(v) > m) m = Math.abs(v);
  return m >= 10000 ? "~s" : "";
}

const axis = (t, title, more = {}) => ({
  title: title ? { text: title, font: { size: 11, color: t.muted } } : undefined,
  gridcolor: t.line, zeroline: false, linecolor: t.line, tickfont: { color: t.muted }, automargin: true,
  separatethousands: true, ...more,
});

function avgLine(t, value, horizontal) {
  if (value === null || value === undefined) return {};
  const shape = horizontal
    ? { type: "line", xref: "x", yref: "paper", x0: value, x1: value, y0: 0, y1: 1 }
    : { type: "line", xref: "paper", yref: "y", x0: 0, x1: 1, y0: value, y1: value };
  return {
    shapes: [{ ...shape, line: { color: t.muted, width: 1, dash: "dot" } }],
    annotations: [horizontal
      ? { x: value, y: 1, xref: "x", yref: "paper", text: `Average ${fmt(value)}`, showarrow: false, yanchor: "bottom",
          font: { size: 10, color: t.muted } }
      : { x: 1, y: value, xref: "paper", yref: "y", text: `Average ${fmt(value)}`, showarrow: false, xanchor: "right",
          yanchor: "bottom", font: { size: 10, color: t.muted } }],
  };
}

export function figure(spec, t = theme()) {
  const fn = BUILD[spec.type];
  if (!fn) return null;
  return fn(spec, t);
}

function timeFig(spec, t) {
  const d = spec.data, m = spec.meta;
  const yName = m.y_title;
  const hover = d.y.map((v, i) => `${d.labels[i]}<br>${yName}: <b>${fmt(v)}</b>` +
    (d.change[i] !== null && i > 0 ? `<br>Change from previous: ${pct(d.change[i], true)}` : "") +
    `<br>Rows: ${fmt(d.n[i])}`);
  const custom = d.x.map((x, i) => [x, hover[i]]);
  const colors = d.y.map((_, i) => (i === d.highlight ? t.brand : t.soft));
  let trace;
  if (spec.type === "column") {
    trace = { type: "bar", x: d.x, y: d.y, marker: { color: colors }, customdata: custom,
              hovertemplate: "%{customdata[1]}<extra></extra>" };
  } else {
    trace = { type: "scatter", mode: d.x.length <= 60 ? "lines+markers" : "lines", x: d.x, y: d.y,
              line: { color: t.brand, width: 2 },
              marker: { size: d.y.map((_, i) => (i === d.highlight ? 9 : 5)), color: t.brand },
              fill: spec.type === "area" ? "tozeroy" : undefined, fillcolor: spec.type === "area" ? "rgba(0,114,178,0.15)" : undefined,
              customdata: custom, hovertemplate: "%{customdata[1]}<extra></extra>" };
  }
  return {
    data: [trace],
    layout: base(t, {
      xaxis: axis(t, m.x_title, { type: "date", tickformat: TICK_FORMAT[m.gran], showgrid: false }),
      yaxis: axis(t, yName, { tickformat: sfmt(d.y), rangemode: spec.type === "line" ? "normal" : "tozero" }),
      ...avgLine(t, d.avg, false),
    }),
  };
}

function multiFig(spec, t) {
  const m = spec.meta;
  const traces = spec.data.series.map((s) => ({
    type: "scatter", mode: "lines", name: s.name, x: s.x, y: s.y, line: { color: s.color, width: 2 },
    stackgroup: spec.type === "stacked_area" ? "one" : undefined,
    customdata: s.x.map((x, i) => [x, `${s.name}, ${s.labels[i]}<br>${m.y_title}: <b>${fmt(s.y[i])}</b>`]),
    hovertemplate: "%{customdata[1]}<extra></extra>",
  }));
  return {
    data: traces,
    layout: base(t, {
      showlegend: true, legend: { orientation: "h", y: -0.2, font: { size: 11 } },
      margin: { l: 56, r: 16, t: 8, b: 60 },
      xaxis: axis(t, null, { type: "date", tickformat: TICK_FORMAT[m.gran], showgrid: false }),
      yaxis: axis(t, m.y_title, { tickformat: sfmt(spec.data.series.map((x) => x.y)) }),
    }),
  };
}

function catHover(spec, i) {
  const d = spec.data, m = spec.meta;
  return `<b>${d.labels[i]}</b><br>${m.y_title}: <b>${fmt(d.values[i])}</b>` +
    (d.share ? `<br>Share of total: ${pct(d.share[i])}` : "") +
    `<br>Rank: ${d.rank[i]} of ${m.levels}` + (d.n ? `<br>Rows: ${fmt(d.n[i])}` : "");
}

function barFig(spec, t) {
  const d = spec.data, m = spec.meta;
  const custom = d.labels.map((l, i) => [l, catHover(spec, i)]);
  const colors = d.labels.map((_, i) => (i === d.highlight ? t.brand : t.soft));
  const h = m.horizontal;
  const trace = { type: "bar", orientation: h ? "h" : "v", x: h ? d.values : d.labels, y: h ? d.labels : d.values,
                  marker: { color: colors }, customdata: custom, hovertemplate: "%{customdata[1]}<extra></extra>" };
  return {
    data: [trace],
    layout: base(t, {
      xaxis: h ? axis(t, m.y_title, { tickformat: sfmt(d.values) }) : axis(t, null, { showgrid: false, type: "category" }),
      yaxis: h ? axis(t, null, { autorange: "reversed", showgrid: false, type: "category" })
               : axis(t, m.y_title, { tickformat: sfmt(d.values) }),
      margin: { l: h ? 8 : 56, r: 16, t: h ? 22 : 8, b: 44 },
      ...avgLine(t, d.avg, h),
    }),
  };
}

function donutFig(spec, t) {
  const d = spec.data;
  return {
    data: [{ type: "pie", hole: 0.55, labels: d.labels, values: d.values, sort: false, direction: "clockwise",
             marker: { colors: d.colors, line: { color: t.bg === "rgba(0,0,0,0)" ? "#fff" : t.bg, width: 1 } },
             textinfo: "percent", textfont: { color: "#fff" },
             customdata: d.labels.map((l, i) => [l, catHover(spec, i)]),
             hovertemplate: "%{customdata[0][1]}<extra></extra>" }],
    layout: base(t, { showlegend: true, legend: { orientation: "v", x: 1, y: 0.5, font: { size: 11 } },
                      margin: { l: 8, r: 8, t: 8, b: 8 } }),
  };
}

function treemapFig(spec, t) {
  const d = spec.data;
  if (!d.ids) {
    // one level: every label hangs from the root
    return {
      data: [{ type: "treemap", labels: d.labels, parents: d.labels.map(() => ""), values: d.values,
               marker: { colors: d.colors }, textinfo: "label+value", texttemplate: "%{label}<br>%{customdata[2]}",
               customdata: d.labels.map((l, i) => [l, catHover(spec, i), fmt(d.values[i])]),
               hovertemplate: "%{customdata[1]}<extra></extra>" }],
      layout: base(t, { margin: { l: 4, r: 4, t: 4, b: 4 } }),
    };
  }
  const total = d.values.filter((_, i) => d.parents[i] === "").reduce((a, b) => a + b, 0);
  const custom = d.ids.map((id, i) => [id, `<b>${d.labels[i]}</b><br>${fmt(d.values[i])}` +
    (total ? `<br>${pct(d.values[i] / total)} of the total` : ""), fmt(d.values[i])]);
  return {
    data: [{ type: spec.type, ids: d.ids, labels: d.labels, parents: d.parents, values: d.values,
             branchvalues: "total", marker: { colors: d.colors }, customdata: custom,
             texttemplate: "%{label}<br>%{customdata[2]}", hovertemplate: "%{customdata[1]}<extra></extra>",
             maxdepth: spec.type === "sunburst" ? 2 : undefined }],
    layout: base(t, { margin: { l: 4, r: 4, t: 4, b: 4 } }),
  };
}

function boxFig(spec, t) {
  const b = spec.data.boxes;
  return {
    data: [{ type: "box", x: b.map((x) => x.name), q1: b.map((x) => x.q1), median: b.map((x) => x.median),
             q3: b.map((x) => x.q3), lowerfence: b.map((x) => x.lowerfence), upperfence: b.map((x) => x.upperfence),
             mean: b.map((x) => x.mean), boxpoints: false, marker: { color: t.brand }, line: { color: t.brand },
             fillcolor: "rgba(0,114,178,0.15)", hoverinfo: "y" }],
    layout: base(t, {
      xaxis: axis(t, spec.meta.x_title, { showgrid: false, type: "category" }),
      yaxis: axis(t, spec.meta.y_title, { tickformat: sfmt(b.map((x) => [x.lowerfence, x.upperfence])) }),
    }),
  };
}

function histFig(spec, t) {
  const d = spec.data;
  const x0 = d.edges.slice(0, -1), x1 = d.edges.slice(1);
  const centers = x0.map((a, i) => (a + x1[i]) / 2), widths = x0.map((a, i) => x1[i] - a);
  const traces = [{ type: "bar", x: centers, y: d.counts, width: widths, marker: { color: t.brand, line: { width: 0 } },
                    customdata: x0.map((a, i) => [a, x1[i], `${fmt(a)} to ${fmt(x1[i])}<br>Rows: <b>${fmt(d.counts[i])}</b>`]),
                    hovertemplate: "%{customdata[2]}<extra></extra>" }];
  if (d.underflow) {
    const w = widths[0] || 1, xu = x0[0] - w;
    traces.push({ type: "bar", x: [xu], y: [d.underflow.count], width: [w], marker: { color: DOWN },
                  customdata: [[-1e308, d.underflow.to, `Below ${fmt(d.underflow.to)}<br>Rows: <b>${fmt(d.underflow.count)}</b>`]],
                  hovertemplate: "%{customdata[2]}<extra></extra>" });
  }
  if (d.overflow) {
    const w = widths[widths.length - 1] || 1, xo = x1[x1.length - 1] + w;
    traces.push({ type: "bar", x: [xo], y: [d.overflow.count], width: [w], marker: { color: DOWN },
                  customdata: [[d.overflow.from, 1e308, `Above ${fmt(d.overflow.from)}<br>Rows: <b>${fmt(d.overflow.count)}</b>`]],
                  hovertemplate: "%{customdata[2]}<extra></extra>" });
  }
  return {
    data: traces,
    layout: base(t, {
      bargap: 0.04, margin: { l: 56, r: 16, t: 22, b: 44 },
      xaxis: axis(t, spec.meta.x_title, { tickformat: sfmt(d.edges), showgrid: false }),
      yaxis: axis(t, spec.meta.y_title, { tickformat: sfmt(d.counts) }),
      ...avgLine(t, d.median, true),
      annotations: d.median !== null ? [{ x: d.median, y: 1, xref: "x", yref: "paper", text: `Median ${fmt(d.median)}`,
                                          showarrow: false, yanchor: "bottom", font: { size: 10, color: t.muted } }] : [],
    }),
  };
}

function scatterFig(spec, t) {
  const d = spec.data, m = spec.meta;
  const sizeMax = d.size ? Math.max(...d.size.map(Math.abs)) || 1 : 1;
  const traces = [{
    type: "scatter", mode: "markers", x: d.x, y: d.y,
    marker: d.size ? { size: d.size.map((s) => 6 + 30 * Math.sqrt(Math.abs(s) / sizeMax)), color: t.brand, opacity: 0.45,
                       line: { width: 0 } }
                   : { size: 6, color: t.brand, opacity: 0.45 },
    customdata: d.rows.map((r, i) => [r, `${m.x_title}: <b>${fmt(d.x[i])}</b><br>${m.y_title}: <b>${fmt(d.y[i])}</b>` +
      (d.size ? `<br>Size: ${fmt(d.size[i])}` : "") + `<br>Row ${r + 1}`]),
    hovertemplate: "%{customdata[1]}<extra></extra>",
  }];
  if (d.trend) traces.push({ type: "scatter", mode: "lines", x: d.trend.x, y: d.trend.y, hoverinfo: "skip",
                             line: { color: DOWN, width: 2, dash: "dash" } });
  return {
    data: traces,
    layout: base(t, {
      xaxis: axis(t, m.x_title, { type: d.log_x ? "log" : "linear", tickformat: sfmt(d.x) }),
      yaxis: axis(t, m.y_title, { type: d.log_y ? "log" : "linear", tickformat: sfmt(d.y) }),
    }),
  };
}

function corrFig(spec, t) {
  const d = spec.data;
  return {
    data: [{ type: "heatmap", x: d.labels, y: d.labels, z: d.z, zmin: -1, zmax: 1, zmid: 0,
             colorscale: [[0, "#B35806"], [0.5, "#F7F7F7"], [1, "#0072B2"]],
             text: d.z.map((r) => r.map((v) => (v === null ? "" : v.toFixed(2)))), texttemplate: "%{text}",
             textfont: { size: 10 }, hovertemplate: "%{y} and %{x}: %{z:.2f}<extra></extra>",
             colorbar: { thickness: 10, len: 0.8 } }],
    layout: base(t, { margin: { l: 8, r: 8, t: 8, b: 8 }, xaxis: axis(t, null, { showgrid: false, tickangle: -35 }),
                      yaxis: axis(t, null, { showgrid: false, autorange: "reversed" }) }),
  };
}

function twoDimFig(spec, t) {
  const d = spec.data, m = spec.meta;
  if (spec.type === "count_heatmap") {
    return {
      data: [{ type: "heatmap", x: d.y, y: d.x, z: d.z, colorscale: "Blues", reversescale: false,
               hovertemplate: `${m.x_title}: %{y}<br>%{x}<br>Rows: %{z:,}<extra></extra>`, colorbar: { thickness: 10 } }],
      layout: base(t, { margin: { l: 8, r: 8, t: 8, b: 8 }, xaxis: axis(t, null, { showgrid: false, tickangle: -30 }),
                        yaxis: axis(t, null, { showgrid: false, autorange: "reversed" }) }),
    };
  }
  return {
    data: d.series.map((s) => ({ type: "bar", name: s.name, x: d.x, y: s.y, marker: { color: s.color },
                                 hovertemplate: `%{x}, ${s.name}<br>Rows: %{y:,}<extra></extra>` })),
    layout: base(t, { barmode: "group", showlegend: true, legend: { orientation: "h", y: -0.25, font: { size: 11 } },
                      margin: { l: 56, r: 16, t: 8, b: 70 },
                      xaxis: axis(t, null, { showgrid: false, type: "category" }),
                      yaxis: axis(t, m.y_title, { tickformat: sfmt(d.series.map((x) => x.y)) }) }),
  };
}

function choroFig(spec, t) {
  const d = spec.data, m = spec.meta;
  const yTitle = (spec.subtitle || "").split(" by ")[0];
  return {
    data: [{ type: "choropleth", locations: d.locations, z: d.values, locationmode: d.locationmode,
             colorscale: [[0, "#DCEAF6"], [1, "#08519C"]], marker: { line: { color: "#ffffff", width: 0.5 } },
             customdata: d.locations.map((_, i) => [d.names[i], `<b>${d.names[i]}</b><br>${yTitle}: <b>${fmt(d.values[i])}</b>` +
               `<br>Rank: ${d.rank[i]} of ${d.locations.length}<br>Rows: ${fmt(d.n[i])}`]),
             hovertemplate: "%{customdata[1]}<extra></extra>", colorbar: { thickness: 10, len: 0.7, tickformat: sfmt(d.values) } }],
    layout: base(t, {
      margin: { l: 0, r: 0, t: 0, b: 0 },
      geo: { scope: d.scope, showframe: false, showcoastlines: false, bgcolor: "rgba(0,0,0,0)",
             projection: { type: d.scope === "usa" ? "albers usa" : "natural earth" },
             showland: true, landcolor: "#EEF1F5", lakecolor: "rgba(0,0,0,0)", countrycolor: "#ffffff" },
    }),
  };
}

function pointFig(spec, t) {
  const d = spec.data;
  return {
    data: [{ type: "scattergeo", lat: d.lat, lon: d.lon, mode: "markers",
             marker: { size: 6, color: d.value ?? t.brand, colorscale: "Viridis", opacity: 0.7,
                       colorbar: d.value ? { thickness: 10, len: 0.7 } : undefined },
             customdata: d.rows.map((r, i) => [r, `Row ${r + 1}` + (d.value ? `<br>Value: ${fmt(d.value[i])}` : "")]),
             hovertemplate: "%{customdata[1]}<extra></extra>" }],
    layout: base(t, { margin: { l: 0, r: 0, t: 0, b: 0 },
                      geo: { scope: d.scope, fitbounds: "locations", showland: true, landcolor: "#EEF1F5",
                             bgcolor: "rgba(0,0,0,0)" } }),
  };
}

function waterfallFig(spec, t) {
  const d = spec.data;
  return {
    data: [{ type: "waterfall", x: d.labels, y: d.values, measure: d.measure,
             increasing: { marker: { color: UP } }, decreasing: { marker: { color: DOWN } },
             totals: { marker: { color: t.brand } }, connector: { line: { color: t.line } },
             customdata: d.labels.map((l, i) => [l, `<b>${l}</b><br>${d.measure[i] === "relative" ? (d.values[i] >= 0 ? "+" : "") : ""}${fmt(d.values[i])}`]),
             hovertemplate: "%{customdata[1]}<extra></extra>" }],
    layout: base(t, { xaxis: axis(t, null, { showgrid: false, type: "category" }), yaxis: axis(t, null, { tickformat: sfmt(d.values) }) }),
  };
}

const BUILD = {
  line: timeFig, area: timeFig, column: timeFig, multiline: multiFig, stacked_area: multiFig,
  bar: barFig, donut: donutFig, treemap: treemapFig, sunburst: treemapFig, box: boxFig, histogram: histFig,
  scatter: scatterFig, bubble: scatterFig, corr_heatmap: corrFig, grouped_bar: twoDimFig, count_heatmap: twoDimFig,
  choropleth: choroFig, point_map: pointFig, waterfall: waterfallFig,
};

const PERIOD_MONTHS = { year: 12, quarter: 3, month: 1 };

// What a click on a chart element means: details for a category, a period, a region, a range or a row.
export function clickTarget(spec, point) {
  const c = spec.meta.click;
  if (!c || !point) return null;
  const cd = point.customdata;
  if (c.kind === "period") {
    const start = new Date(cd ? cd[0] : point.x);
    const end = new Date(start);
    if (PERIOD_MONTHS[c.gran]) end.setUTCMonth(end.getUTCMonth() + PERIOD_MONTHS[c.gran]);
    else end.setUTCDate(end.getUTCDate() + (c.gran === "week" ? 7 : 1));
    const iso = (x) => x.toISOString().slice(0, 10);
    const idx = spec.data.x ? spec.data.x.indexOf(iso(start)) : -1;
    const label = idx >= 0 && spec.data.labels ? spec.data.labels[idx] : iso(start);
    return { filters: [{ column: c.column, start: iso(start), end: iso(end), label }], value: label,
             period: { start: iso(start), end: iso(end), label } };
  }
  if (c.kind === "category") {
    const value = cd ? (Array.isArray(cd[0]) ? cd[0][0] : cd[0]) : point.label ?? point.x;
    return { filters: [{ column: c.column, value }], value };
  }
  if (c.kind === "hierarchy") {
    const id = point.id || (cd && cd[0]) || "";
    const parts = String(id).split("::");
    if (parts[0] === "p") return { filters: [{ column: c.parent, value: parts[1] }], value: parts[1] };
    if (parts[0] === "c") return { filters: [{ column: c.parent, value: parts[1] }, { column: c.child, value: parts[2] }],
                                   value: parts[2] };
    return null;
  }
  if (c.kind === "range" && cd) {
    return { filters: [{ column: spec.meta.x_title, min: cd[0], max: cd[1] }], value: `${fmt(cd[0])} to ${fmt(cd[1])}` };
  }
  if (c.kind === "row" && cd) return { filters: [{ row: cd[0] }], value: `Row ${cd[0] + 1}` };
  if (c.kind === "cell") {
    if (spec.type === "count_heatmap") return { filters: [{ column: c.columns[0], value: point.y }, { column: c.columns[1], value: point.x }] };
    return { filters: [{ column: c.columns[0], value: point.x }, { column: c.columns[1], value: point.data.name }] };
  }
  if (c.kind === "pair" && point.x !== point.y) return { swap: { type: "scatter", x: point.x, y: point.y } };
  return null;
}
