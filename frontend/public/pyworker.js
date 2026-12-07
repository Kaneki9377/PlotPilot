/* PlotPilot in the browser (GitHub Pages version).
 *
 * This background worker runs the PlotPilot back end with Pyodide (Python compiled to WebAssembly).
 * The page sends each API call here (see src/api.js) instead of to a server; plotpilot/browser.py passes
 * it to the same FastAPI app the server uses. Files stay in this tab's memory and never leave the computer.
 *
 * Messages in:  { id, method, url, contentType, body (ArrayBuffer or null) }
 * Messages out: { id, status, headers, body (ArrayBuffer) } or { id, error }, and { status: "..." } while starting.
 */
import { loadPyodide } from "./pyodide/pyodide.mjs";

const BASE = self.location.href.replace(/[^/]*$/, "");          // the site's folder, also on github.io/<repo>/

const say = (text) => self.postMessage({ starting: text });

const ready = (async () => {
  say("Starting Python in your browser (the first visit downloads about 20 MB)…");
  const py = await loadPyodide({ indexURL: BASE + "pyodide/" });
  say("Loading pandas…");
  await py.loadPackage(["pandas", "fastapi"], { messageCallback: () => {} });
  say("Loading PlotPilot…");
  const zip = await fetch(BASE + "py/app.zip");
  if (!zip.ok) throw new Error("Could not download py/app.zip");
  py.unpackArchive(new Uint8Array(await zip.arrayBuffer()), "zip", { extractDir: "/home/pyodide/app" });
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide/app')");
  await py.runPythonAsync("import plotpilot.browser");
  const handle = py.pyimport("plotpilot.browser").handle_with_loading;
  say("");
  return handle;
})();
ready.catch((e) => say("PlotPilot could not start: " + e.message));

self.onmessage = async (e) => {
  const { id, method, url, contentType, body } = e.data;
  try {
    const handle = await ready;
    const res = await handle(method, url, contentType || null, body ? new Uint8Array(body) : null);
    const [status, headers, data] = res.toJs();
    res.destroy();
    const bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
    const copy = bytes.slice().buffer;
    self.postMessage({ id, status, headers, body: copy }, [copy]);
  } catch (err) {
    self.postMessage({ id, error: String(err && err.message ? err.message : err) });
  }
};
