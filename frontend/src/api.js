// Small wrapper around the PlotPilot API.
//
// Two ways to run: with the Python server (cookies carry the session), or entirely in the browser
// (the GitHub Pages build, VITE_BROWSER=1), where public/pyworker.js runs the same Python back end with
// Pyodide and every call goes to that worker instead of over the network.
export const BROWSER = import.meta.env.VITE_BROWSER === "1";

let worker = null;
let nextId = 0;
const waiting = new Map();
const startListeners = new Set();
let startText = "";

function pyWorker() {
  if (!worker) {
    worker = new Worker(new URL("pyworker.js", document.baseURI), { type: "module" });
    worker.onerror = (e) => {
      startText = "PlotPilot could not start in this browser" + (e.message ? `: ${e.message}` : ".");
      startListeners.forEach((f) => f(startText));
      waiting.forEach((w) => w.reject(new Error(startText)));
      waiting.clear();
    };
    worker.onmessage = (e) => {
      if ("starting" in e.data) {
        startText = e.data.starting;
        startListeners.forEach((f) => f(startText));
        return;
      }
      const w = waiting.get(e.data.id);
      waiting.delete(e.data.id);
      if (e.data.error) w.reject(new Error(e.data.error));
      else w.resolve(e.data);
    };
  }
  return worker;
}

// Progress text while Python starts in the browser ("" when ready). Returns an unsubscribe function.
export function onStarting(f) {
  if (!BROWSER) return () => {};
  pyWorker();
  startListeners.add(f);
  f(startText);
  return () => startListeners.delete(f);
}

async function send(path, options = {}) {
  if (!BROWSER) return fetch(path, { credentials: "include", ...options });
  // A Request object encodes JSON and file-upload (multipart) bodies exactly as fetch would
  const req = new Request(new URL(path, "http://plotpilot.local"), options);
  const body = options.body ? await req.arrayBuffer() : null;
  const id = ++nextId;
  const res = await new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject });
    pyWorker().postMessage({ id, method: req.method, url: path, contentType: req.headers.get("content-type"), body },
                           body ? [body] : []);
  });
  return new Response(res.body, { status: res.status, headers: res.headers });
}

async function request(path, options = {}) {
  const res = await send(path, options);
  const isJson = res.headers.get("content-type")?.includes("application/json");
  const body = isJson ? await res.json() : await res.text();
  if (!res.ok) {
    const detail = isJson ? body.detail : body;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return body;
}

const json = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body ?? {}),
});

export const api = {
  modes: () => request("/api/modes"),
  upload: (file, names) => {
    const form = new FormData();
    form.append("file", file);
    if (names) form.append("names", names);
    return request("/api/datasets", { method: "POST", body: form });
  },
  run: (id, mode, config) => request(`/api/datasets/${id}/run`, json("POST", config ? { mode, config } : { mode })),
  toggleStep: (id, key, enabled, suggestion) =>
    request(`/api/datasets/${id}/steps`, json("PATCH", { key, enabled, suggestion })),
  updateConfig: (id, changes) => request(`/api/datasets/${id}/config`, json("PATCH", changes)),
  reset: (id) => request(`/api/datasets/${id}/reset`, { method: "POST" }),
  remove: (id) => request(`/api/datasets/${id}`, { method: "DELETE" }),
  downloadUrl: (id, kind) => `/api/datasets/${id}/download/${kind}`,
  // Save a download (cleaned CSV, report, flags, script) through whichever back end is in use
  download: async (id, kind) => {
    const res = await send(`/api/datasets/${id}/download/${kind}`);
    if (!res.ok) throw new Error(`Download failed (${res.status})`);
    const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") || "")?.[1] || kind;
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
  driveStatus: () => request("/api/drive/status"),
  pickerToken: () => request("/api/drive/picker-token"),
  driveImport: (fileId, names) => request("/api/drive/import", json("POST", { file_id: fileId, names })),
  saveToDrive: (id) => request(`/api/datasets/${id}/save-to-drive`, { method: "POST" }),
  driveLogout: () => request("/api/auth/google/logout", { method: "POST" }),
  chart: (id, params, swapTo) => request(`/api/datasets/${id}/chart`, json("POST", { params, swap_to: swapTo || undefined })),
  details: (id, filters) => request(`/api/datasets/${id}/details`, json("POST", { filters })),
  dashboard: (id, body) => request(`/api/datasets/${id}/dashboard`, json("POST", body)),
  saveDashboardToDrive: (id, html) => request(`/api/datasets/${id}/save-dashboard-to-drive`, json("POST", { html })),
};

// Load the Google Picker script once, then open the picker with a short-lived token from the server.
let pickerLoaded;
function loadPicker() {
  if (!pickerLoaded) {
    pickerLoaded = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = "https://apis.google.com/js/api.js";
      s.onload = () => window.gapi.load("picker", { callback: resolve, onerror: reject });
      s.onerror = () => reject(new Error("Could not load the Google Picker."));
      document.body.appendChild(s);
    });
  }
  return pickerLoaded;
}

export async function pickDriveFile() {
  const [{ access_token, api_key, app_id }] = await Promise.all([api.pickerToken(), loadPicker()]);
  const google = window.google;
  return new Promise((resolve) => {
    const view = new google.picker.DocsView(google.picker.ViewId.DOCS)
      .setMimeTypes([
        "text/csv",
        "application/vnd.google-apps.spreadsheet",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      ].join(","));
    const picker = new google.picker.PickerBuilder()
      .addView(view)
      .setOAuthToken(access_token)
      .setDeveloperKey(api_key)
      .setAppId(app_id)
      .setTitle("Choose a dataset")
      .setCallback((data) => {
        if (data.action === google.picker.Action.PICKED) resolve(data.docs[0].id);
        if (data.action === google.picker.Action.CANCEL) resolve(null);
      })
      .build();
    picker.setVisible(true);
  });
}
