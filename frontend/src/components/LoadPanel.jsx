import React, { useRef, useState } from "react";

export default function LoadPanel({ onUpload, onDrive, drive, onDriveLogout, onDelete, current, disabled, retention, browser }) {
  const input = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [names, setNames] = useState("");
  const [showNames, setShowNames] = useState(false);

  const pick = (files) => {
    if (files && files[0]) onUpload(files[0], names.trim() || undefined);
  };

  return (
    <section className="card">
      <div className="card-head">
        <h2>1. Load your data</h2>
        {current && (
          <span className="pill">
            {current.name} · {current.n_rows?.toLocaleString()} rows · {current.n_cols} columns
            {current.source === "google_drive" ? " · from Google Drive" : ""}
          </span>
        )}
        {current && onDelete && (
          <button className="btn ghost danger" disabled={disabled} onClick={onDelete}>Delete my data</button>
        )}
      </div>
      <div className="load-grid">
        <div
          className={`drop ${dragging ? "drag" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files); }}
          onClick={() => !disabled && input.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => e.key === "Enter" && input.current?.click()}
        >
          <strong>Drop a CSV or Excel file here</strong>
          <span>or click to choose a file (up to 100 MB{browser ? "; a million rows take about two minutes here" : ""})</span>
          <input ref={input} type="file" accept=".csv,.tsv,.txt,.xlsx" hidden
                 onChange={(e) => { pick(e.target.files); e.target.value = ""; }} />
        </div>
        {browser ? (
          <div className="drive">
            <strong>Private by design</strong>
            <span className="muted">This version runs PlotPilot's Python code inside your browser. Your file is
              never uploaded anywhere. Google Drive import needs the server version (see README).</span>
          </div>
        ) : (
        <div className="drive">
          <strong>Google Drive</strong>
          {!drive.configured && <span className="muted">Not set up on this server (see README).</span>}
          {drive.configured && !drive.signed_in && (
            <>
              <span className="muted">PlotPilot only sees files you pick.</span>
              <a className="btn" href="/api/auth/google/login">Connect Google Drive</a>
            </>
          )}
          {drive.configured && drive.signed_in && (
            <>
              <button className="btn" disabled={disabled} onClick={() => onDrive(names.trim() || undefined)}>
                Choose from Google Drive
              </button>
              <button className="link" onClick={onDriveLogout}>Disconnect</button>
            </>
          )}
        </div>
        )}
      </div>
      {retention && <p className="muted small">{retention}</p>}
      <button className="link small" onClick={() => setShowNames(!showNames)}>
        {showNames ? "Hide" : "File has no header row?"}
      </button>
      {showNames && (
        <label className="names">
          Column names, separated by commas (optional; PlotPilot names them column_1, column_2… otherwise)
          <input value={names} onChange={(e) => setNames(e.target.value)} placeholder="age,workclass,income" />
        </label>
      )}
    </section>
  );
}
