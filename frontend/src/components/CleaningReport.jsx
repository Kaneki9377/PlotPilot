import React, { useMemo, useState } from "react";
import { fmt } from "./ProfileTable.jsx";

const CATEGORY = {
  placeholders: "Placeholders", whitespace: "Extra spaces", empty: "Empty rows", formats: "Formats",
  duplicates: "Duplicates", labels: "Labels", missing: "Missing values", outliers: "Outliers",
  invalid: "Invalid values", cross_column: "Cross-column checks",
};
const ACTION = { fix: "Fixed", flag: "Flagged", suggest: "Suggestion", info: "Note" };
const NUM_METHODS = ["auto", "median", "mean", "group_median", "interpolate", "ffill", "bfill", "knn", "iterative", "none"];
const CAT_METHODS = ["auto", "mode", "unknown", "none"];
const METHOD_LABEL = {
  auto: "Automatic", median: "Median", mean: "Mean", group_median: "Group median",
  interpolate: "Neighbor average (interpolation)", ffill: "Forward fill", bfill: "Backward fill",
  knn: "Smart fill (KNN)", iterative: "Smart fill (iterative)", none: "Don't fill",
  mode: "Most frequent", unknown: "'Unknown'",
};

function Summary({ s }) {
  const items = [
    ["Rows", `${s.rows_before.toLocaleString()} → ${s.rows_after.toLocaleString()}`],
    ["Fixes applied", s.fixes_applied],
    ["Cells fixed", s.cells_fixed.toLocaleString()],
    ["Cells filled", s.cells_filled.toLocaleString()],
    ["Cells flagged", s.flags.toLocaleString()],
    ["Suggestions", s.suggestions],
  ];
  return (
    <div className="stats">
      {items.map(([k, v]) => (
        <div className="stat" key={k}><span>{k}</span><strong>{v}</strong></div>
      ))}
    </div>
  );
}

function Step({ step, types, current, onToggle, onConfig, disabled }) {
  const isFill = step.category === "missing" && step.key.startsWith("missing:fill:");
  const methods = types[step.column] === "numeric" ? NUM_METHODS : CAT_METHODS;
  return (
    <li className={`step ${step.action} ${step.enabled ? "" : "off"}`}>
      <div className="step-main">
        <span className={`badge ${step.action}`}>{ACTION[step.action]}</span>
        {step.column && <span className="mono col">{step.column}</span>}
        <span className="reason">{step.reason}</span>
        {step.cells > 0 && <span className="count">{step.cells.toLocaleString()} {step.category === "duplicates" && !step.column ? "rows" : "cells"}</span>}
      </div>
      {step.examples?.length > 0 && step.action !== "info" && (
        <div className="examples">
          {step.examples.slice(0, 3).map((e, i) => (
            <span key={i}>
              row {e.row}: {"before" in e
                ? <><code>{e.before === null ? "(missing)" : String(e.before)}</code> → <code>{e.after === null ? "(removed)" : fmt(e.after)}</code></>
                : <code>{e.value === null ? "(missing)" : String(e.value)}</code>}
            </span>
          ))}
        </div>
      )}
      <div className="step-actions">
        {isFill && (
          <label>
            Method{" "}
            <select disabled={disabled} value={current ?? "auto"}
                    onChange={(e) => onConfig({ missing_methods: { [step.column]: e.target.value } })}>
              {methods.map((m) => <option key={m} value={m}>{METHOD_LABEL[m]}</option>)}
            </select>
          </label>
        )}
        {step.action === "fix" && (
          <button className="link" disabled={disabled} onClick={() => onToggle(step, !step.enabled)}>
            {step.enabled ? "Undo" : "Redo"}
          </button>
        )}
        {step.action === "suggest" && (
          <button className="link" disabled={disabled} onClick={() => onToggle(step, !step.enabled)}>
            {step.enabled ? "Reject" : "Accept"}
          </button>
        )}
        {step.action === "flag" && (
          <button className="link" disabled={disabled} onClick={() => onToggle(step, !step.enabled)}>
            {step.enabled ? "Hide flags" : "Show flags"}
          </button>
        )}
      </div>
    </li>
  );
}

function Preview({ preview }) {
  const cls = (col, i) => {
    if (preview.filled[col]?.includes(i)) return "filled";
    if (preview.flagged[col]?.includes(i)) return "flagged";
    if (preview.changed[col]?.includes(i)) return "changed";
    return "";
  };
  return (
    <div className="table-wrap preview">
      <table>
        <thead>
          <tr><th>Row</th>{preview.columns.map((c) => <th key={c}>{c}</th>)}</tr>
        </thead>
        <tbody>
          {preview.rows.map((r, i) => (
            <tr key={i}>
              <td className="muted num">{preview.row_numbers[i]}</td>
              {r.map((v, j) => (
                <td key={j} className={cls(preview.columns[j], i)}>{v === null ? <span className="na">–</span> : fmt(v)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function CleaningReport({ report, drive, downloadUrl, onDownload, onToggle, onConfig, onReset, onSaveToDrive, disabled, embedded, browser }) {
  const [tab, setTab] = useState("steps");
  const types = useMemo(() => Object.fromEntries(report.profiles.map((p) => [p.name, p.semantic_type])), [report]);
  const grouped = useMemo(() => {
    const g = {};
    report.steps.forEach((s) => (g[s.category] ||= []).push(s));
    return Object.entries(g).sort(([a], [b]) => Object.keys(CATEGORY).indexOf(a) - Object.keys(CATEGORY).indexOf(b));
  }, [report]);
  const cfg = report.config;
  const ts = report.time_series;

  return (
    <section className={embedded ? "report-embedded" : "card"}>
      <div className="card-head">
        {embedded ? <h3 className="sub-head">Cleaning report</h3> : <h2>4. Cleaning report</h2>}
        <div className="downloads">
          {[["cleaned.csv", "Cleaned data (CSV)"], ["report.json", "Report"], ["flags.csv", "Flags"],
            ["cleaning_script.py", "Python script"]].map(([kind, label], i) => (
            <a key={kind} className={i ? "btn ghost" : "btn"} href={downloadUrl(kind)}
               onClick={onDownload ? (e) => { e.preventDefault(); onDownload(kind); } : undefined}>{label}</a>
          ))}
          {drive.signed_in && <button className="btn ghost" disabled={disabled} onClick={onSaveToDrive}>Save to Drive</button>}
        </div>
      </div>
      <Summary s={report.summary} />
      {ts.is_time_series && (
        <p className="lead">Time series detected ({ts.frequency}{ts.group_column ? `, one series per ${ts.group_column}` : ""}):
          missing values are filled from neighboring time points, and outliers are judged against nearby values.</p>
      )}

      <details className="settings">
        <summary>Settings</summary>
        <div className="settings-grid">
          <label>Fill gaps up to
            <input type="number" min="1" max="30" defaultValue={cfg.max_gap} disabled={disabled}
                   onBlur={(e) => +e.target.value !== cfg.max_gap && onConfig({ max_gap: +e.target.value })} /> values in a row
          </label>
          <label>Don't fill columns with more than
            <input type="number" min="0" max="100" defaultValue={Math.round(cfg.fill_limit * 100)} disabled={disabled}
                   onBlur={(e) => +e.target.value / 100 !== cfg.fill_limit && onConfig({ fill_limit: +e.target.value / 100 })} />% missing
          </label>
          <label className="check">
            <input type="checkbox" checked={cfg.isolation_forest} disabled={disabled}
                   onChange={(e) => onConfig({ isolation_forest: e.target.checked })} />
            Also look for unusual combinations of values (Isolation Forest)
          </label>
          <label className="check">
            <input type="checkbox" checked={!!cfg.exclude_flagged} disabled={disabled}
                   onChange={(e) => onConfig({ exclude_flagged: e.target.checked })} />
            Leave flagged values (outliers, impossible values) out of chart totals and averages.
            The cleaned file keeps them either way.
          </label>
          <label>Weight column (survey weights or row counts)
            <select value={cfg.weight || ""} disabled={disabled} onChange={(e) => onConfig({ weight: e.target.value })}>
              <option value="">None: every row counts once</option>
              {report.profiles.filter((p) => p.semantic_type === "numeric").map((p) => (
                <option key={p.name} value={p.name}>{p.name}</option>
              ))}
            </select>
          </label>
          {"parallel" in cfg && !browser && (
            <label className="check">
              <input type="checkbox" checked={!!cfg.parallel} disabled={disabled}
                     onChange={(e) => onConfig({ parallel: e.target.checked })} />
              Use all processor cores for large files
            </label>
          )}
          <button className="link" disabled={disabled} onClick={onReset}>Reset all changes</button>
        </div>
      </details>

      <div className="tabs" role="tablist">
        {[["steps", "Steps"], ["preview", "Data preview"], ["quality", "Column quality"]].map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>

      {tab === "steps" && (
        grouped.length === 0 ? <p className="lead">No problems found. The data looks clean.</p> :
        grouped.map(([cat, steps]) => (
          <details key={cat} className="group" open={steps.some((s) => s.action === "fix" || s.action === "suggest")}>
            <summary>
              <h3>{CATEGORY[cat] ?? cat}</h3>
              <span className="group-counts">
                {["fix", "suggest", "flag", "info"].map((a) => {
                  const n = steps.filter((s) => s.action === a).length;
                  return n ? <span key={a} className={`badge ${a}`}>{n} {ACTION[a].toLowerCase()}</span> : null;
                })}
              </span>
            </summary>
            <ul className="step-list">
              {steps.map((s) => (
                <Step key={s.key} step={s} types={types} current={cfg.missing_methods?.[s.column]}
                      onToggle={onToggle} onConfig={onConfig} disabled={disabled} />
              ))}
            </ul>
          </details>
        ))
      )}

      {tab === "preview" && (
        <>
          <p className="legend">
            <span className="changed">changed</span><span className="filled">filled</span><span className="flagged">flagged</span>
            First {report.preview.rows.length} rows after cleaning.
          </p>
          <Preview preview={report.preview} />
        </>
      )}

      {tab === "quality" && (
        <div className="table-wrap">
          <table>
            <thead><tr><th>Column</th><th>Filled</th><th>Flagged</th><th>Still missing</th><th>Reliability</th></tr></thead>
            <tbody>
              {Object.entries(report.quality).map(([c, q]) => (
                <tr key={c}>
                  <td className="mono">{c}</td>
                  <td className="num">{q.filled.toLocaleString()}</td>
                  <td className="num">{q.flagged.toLocaleString()}</td>
                  <td className="num">{q.missing.toLocaleString()}</td>
                  <td>
                    <div className="meter" title={`${Math.round(q.score * 100)}%`}>
                      <div style={{ width: `${q.score * 100}%` }} className={q.score < 0.8 ? "low" : ""} />
                    </div>
                    <span className="small">{Math.round(q.score * 100)}%</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">Reliability = share of cells that were not filled, flagged or left missing. Later stages use it to rank and label charts.</p>
        </div>
      )}
    </section>
  );
}
