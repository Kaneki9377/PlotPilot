import React from "react";

export default function ModePicker({ modes, mode, onChange, onRun, disabled }) {
  const selected = modes.find((m) => m.id === mode);
  return (
    <section className="card">
      <div className="card-head"><h2>3. Choose what PlotPilot should do</h2></div>
      <div className="modes" role="radiogroup" aria-label="Mode">
        {modes.map((m) => (
          <button
            key={m.id}
            role="radio"
            aria-checked={mode === m.id}
            className={`mode ${mode === m.id ? "selected" : ""}`}
            disabled={!m.available}
            onClick={() => onChange(m.id)}
          >
            <span className="mode-title">
              {m.label}
              {m.default && <em> (default)</em>}
            </span>
            <span className="mode-note">{m.note}</span>
            {!m.available && <span className="badge soon">Coming soon</span>}
          </button>
        ))}
      </div>
      <button className="btn primary" disabled={disabled || !selected?.available} onClick={onRun}>
        Run {selected?.label ?? ""}
      </button>
    </section>
  );
}
