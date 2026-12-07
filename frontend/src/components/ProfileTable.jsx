import React from "react";

const TYPE_LABEL = {
  numeric: "Number", categorical: "Category", datetime: "Date / time", latitude: "Latitude",
  longitude: "Longitude", region: "Place", identifier: "ID", text: "Text",
};

function describe(p) {
  const s = p.stats || {};
  if (s.mean !== undefined) return `${fmt(s.min)} to ${fmt(s.max)}, median ${fmt(s.median)}`;
  if (s.min !== undefined) return `${s.min} to ${s.max}${s.ambiguous ? " (day/month ambiguous)" : ""}`;
  if (p.top_values?.length) return p.top_values.slice(0, 3).map(([v, c]) => `${v} (${c})`).join(", ");
  return "";
}

export function fmt(v) {
  if (v === null || v === undefined) return "";
  if (typeof v !== "number") return String(v);
  if (Math.abs(v) >= 1e6) return v.toExponential(2);
  return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 3 });
}

export default function ProfileTable({ profiles, timeSeries, dataset }) {
  const renamed = Object.entries(dataset.load_info?.renamed_columns || {});
  const personal = profiles.filter((p) => p.pii);
  return (
    <section className="card">
      <div className="card-head"><h2>2. What PlotPilot found</h2></div>
      <p className="lead">
        {timeSeries?.is_time_series
          ? <>This is a <b>time series</b>: {timeSeries.reason}{timeSeries.frequency ? `, measured ${timeSeries.frequency}` : ""}.
              Gaps will be filled in time order{timeSeries.group_column ? `, separately for each ${timeSeries.group_column}` : ""}.</>
          : <>Rows are treated as separate records ({timeSeries?.reason}).</>}
        {dataset.load_info?.header === false && " The file had no header row."}
        {renamed.length > 0 && ` ${renamed.length} column name${renamed.length > 1 ? "s were" : " was"} tidied.`}
      </p>
      {personal.length > 0 && (
        <div className="notice" role="note">
          <span>
            <b>Personal data:</b> {personal.map((p) => `${p.name} (${p.pii})`).join(", ")} may identify people.
            PlotPilot never charts these columns, but they stay in the cleaned file. Remove them before sharing it,
            and use <b>Delete my data</b> above when you are done.
          </span>
        </div>
      )}
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>Column</th><th>Type</th><th>Missing</th><th>Distinct</th><th>Summary</th></tr>
          </thead>
          <tbody>
            {profiles.map((p) => (
              <tr key={p.name}>
                <td className="mono">{p.name}{p.pii && <span className="badge flag pii" title={`Looks like a ${p.pii}`}>Personal</span>}</td>
                <td><span className={`type t-${p.semantic_type}`} title={p.reason}>{TYPE_LABEL[p.semantic_type]}</span></td>
                <td className="num">{p.missing ? `${p.missing.toLocaleString()} (${p.missing_pct}%)` : "–"}</td>
                <td className="num">{p.unique.toLocaleString()}</td>
                <td className="muted">{describe(p)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">Missing values shown here are before cleaning; placeholders such as “?” are counted once cleaning runs.</p>
    </section>
  );
}
