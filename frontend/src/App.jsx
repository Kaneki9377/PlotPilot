import React, { useEffect, useState } from "react";
import { api, BROWSER, onStarting, pickDriveFile } from "./api.js";
import LoadPanel from "./components/LoadPanel.jsx";
import ModePicker from "./components/ModePicker.jsx";
import ProfileTable from "./components/ProfileTable.jsx";
import CleaningReport from "./components/CleaningReport.jsx";
import Dashboard, { MAX_CHARTS } from "./components/Dashboard.jsx";
import Recommend from "./components/Recommend.jsx";

const TABS = {
  dashboard: [["dashboard", "Dashboard"], ["recommend", "Recommended charts"], ["clean", "Cleaning report"]],
  recommend: [["recommend", "Recommended charts"], ["clean", "Cleaning report"]],
  clean: [["clean", "Cleaning report"]],
};
const RETENTION = BROWSER
  ? "Your file stays in this browser tab and is gone when you close it, or right away with Delete my data."
  : "Uploaded files are deleted automatically after 24 hours, or right away with Delete my data.";
const BUSY = { dashboard: "Cleaning, analyzing and building the dashboard…", recommend: "Cleaning and choosing charts…",
               clean: "Cleaning…" };

export default function App() {
  const [modes, setModes] = useState([]);
  const [mode, setMode] = useState("dashboard");
  const [loaded, setLoaded] = useState(null);   // upload response: dataset + profiles
  const [result, setResult] = useState(null);   // { mode, report, recommend?, dashboard? }
  const [tab, setTab] = useState("clean");
  const [stale, setStale] = useState(false);    // cleaning changed after the charts were built
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [drive, setDrive] = useState({ configured: false, signed_in: false });
  const [starting, setStarting] = useState("");

  useEffect(() => onStarting(setStarting), []);

  useEffect(() => {
    api.modes().then((m) => {
      setModes(m);
      const def = m.find((x) => x.default && x.available);
      if (def) setMode(def.id);
    }).catch((e) => setError(e.message));
    api.driveStatus().then(setDrive).catch(() => {});
    const params = new URLSearchParams(window.location.search);
    if (params.get("drive") === "denied") setError("Google Drive access was not granted.");
    if (params.has("drive")) window.history.replaceState({}, "", window.location.pathname);
  }, []);

  async function act(label, fn) {
    setBusy(label);
    setError("");
    try {
      return await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  }

  const onLoaded = (res) => {
    if (!res) return;
    setLoaded(res);
    setResult(null);
  };

  const upload = (file, names) => act("Reading file…", async () => onLoaded(await api.upload(file, names)));
  const importFromDrive = (names) =>
    act("Opening Google Drive…", async () => {
      const fileId = await pickDriveFile();
      if (!fileId) return;
      setBusy("Importing from Google Drive…");
      onLoaded(await api.driveImport(fileId, names));
    });

  const id = loaded?.dataset.id;
  const run = (m = mode) =>
    act(BUSY[m], async () => {
      const res = await api.run(id, m);
      setResult(m === "clean" ? { mode: m, report: res } : res);
      setTab(TABS[m][0][0]);
      setStale(false);
    });

  // cleaning changes (undo, accept, settings) return a new cleaning report; charts must be rebuilt after them
  const updateReport = (fn) =>
    act("Updating…", async () => {
      const report = await fn();
      setResult((r) => ({ ...r, report }));
      if (result?.mode !== "clean") setStale(true);
    });

  const dash = result?.dashboard;
  const setDash = (d) => setResult((r) => ({ ...r, dashboard: d }));
  const inDashboard = (c) => !!dash?.charts.some((x) => x.id === c.id);
  const addToDashboard = (c) => {
    if (!dash) return;
    if (dash.charts.length >= MAX_CHARTS) return setError(`A dashboard holds at most ${MAX_CHARTS} charts. Remove one first.`);
    const { rank, score, ...spec } = c;
    setDash({ ...dash, charts: [...dash.charts, spec] });
    setNotice(`Added "${c.title}" to the dashboard.`);
  };

  const step = (n) => (result ? 4 : loaded ? 3 : 1) >= n;
  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <span className="logo" aria-hidden="true">◆</span>
          <div>
            <h1>PlotPilot</h1>
            <p>From a raw table to clean data, charts and a dashboard, without code.</p>
          </div>
        </div>
        <ol className="steps" aria-label="Progress">
          <li className={loaded ? "done" : "current"}>Load data</li>
          <li className={loaded ? "done" : ""}>Review columns</li>
          <li className={result ? "done" : loaded ? "current" : ""}>Choose mode</li>
          <li className={result ? "current" : ""}>Results</li>
        </ol>
      </header>

      {error && (
        <div className="alert" role="alert">
          {error}
          <button className="link" onClick={() => setError("")}>Dismiss</button>
        </div>
      )}
      {notice && (
        <div className="notice" role="status">
          {notice}
          <button className="link" onClick={() => setNotice("")}>Dismiss</button>
        </div>
      )}
      {(busy || starting) && <div className="busy" role="status">{starting || busy}</div>}

      <main>
        <LoadPanel
          onUpload={upload}
          onDrive={importFromDrive}
          drive={drive}
          onDriveLogout={() => api.driveLogout().then(() => setDrive({ ...drive, signed_in: false }))}
          onDelete={() => act("Deleting…", async () => {
            await api.remove(id);
            setLoaded(null);
            setResult(null);
            setNotice("Your file and everything PlotPilot stored about it were deleted.");
          })}
          retention={RETENTION}
          browser={BROWSER}
          current={loaded?.dataset}
          disabled={!!busy}
        />

        {loaded && step(2) && (
          <>
            <ProfileTable profiles={loaded.profiles} timeSeries={loaded.time_series} dataset={loaded.dataset} />
            <ModePicker modes={modes} mode={mode} onChange={setMode} onRun={() => run()} disabled={!!busy} />
          </>
        )}

        {result && (
          <section className="card results">
            <div className="card-head">
              <h2>4. Results</h2>
              {result.mode === "recommend" && (
                <button className="btn" onClick={() => run("dashboard")} disabled={!!busy}>Build the dashboard</button>
              )}
            </div>
            {stale && (
              <div className="notice" role="status">
                The cleaning changed, so the charts are out of date.
                <button className="btn ghost" onClick={() => run(result.mode)} disabled={!!busy}>Rebuild charts</button>
              </div>
            )}
            <div className="tabs" role="tablist">
              {TABS[result.mode].map(([k, label]) => (
                <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>
                  {label}
                </button>
              ))}
            </div>

            {tab === "dashboard" && dash && (
              <Dashboard datasetId={id} name={loaded.dataset.name} dash={dash} setDash={setDash} drive={drive}
                onError={setError} onNotice={setNotice} onRegenerate={() => run("dashboard")} busy={!!busy} />
            )}
            {tab === "recommend" && result.recommend && (
              <Recommend datasetId={id} rec={result.recommend} setRec={(r) => setResult((x) => ({ ...x, recommend: r }))}
                onAdd={dash ? addToDashboard : null} inDashboard={inDashboard} canAdd={!!dash} onError={setError} />
            )}
            {tab === "clean" && (
              <CleaningReport
                report={result.report}
                drive={drive}
                downloadUrl={(kind) => api.downloadUrl(id, kind)}
                onDownload={BROWSER ? (kind) => act("Preparing the download…", () => api.download(id, kind)) : null}
                browser={BROWSER}
                onToggle={(s, enabled) => updateReport(() => api.toggleStep(id, s.key, enabled, s.action === "suggest"))}
                onConfig={(changes) => updateReport(() => api.updateConfig(id, changes))}
                onReset={() => updateReport(() => api.reset(id))}
                onSaveToDrive={() =>
                  act("Saving to Google Drive…", async () => {
                    const res = await api.saveToDrive(id);
                    setNotice(`Saved to the PlotPilot folder in your Google Drive: ${res.saved.map((f) => f.name).join(", ")}`);
                  })}
                disabled={!!busy}
                embedded
              />
            )}
          </section>
        )}
      </main>
      <footer className="foot">PlotPilot · CPSC-59000 project · Week 7 build</footer>
    </div>
  );
}
