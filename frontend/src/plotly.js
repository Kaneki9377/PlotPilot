// Plotly is large (about 4.6 MB), so it is loaded only when the first chart is drawn.
let loading;
export function loadPlotly() {
  if (!loading) loading = import("plotly.js-dist-min").then((m) => m.default ?? m);
  return loading;
}

// Map outlines are served from /topojson (bundled from sane-topojson) so maps work without the Plotly CDN.
export const PLOT_CONFIG = {
  displaylogo: false,
  responsive: true,
  topojsonURL: new URL("topojson/", document.baseURI).href,   // relative to the site, also on github.io/<repo>/
  modeBarButtonsToRemove: ["select2d", "lasso2d", "autoScale2d", "toggleSpikelines", "hoverClosestCartesian",
    "hoverCompareCartesian"],
};
