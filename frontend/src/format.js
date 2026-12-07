// One number format for the whole app (same rules as analysis.nice on the server): 1.2K, 3.4M, 45%.
export function fmt(x) {
  if (x === null || x === undefined || Number.isNaN(x)) return "n/a";
  if (typeof x !== "number") return String(x);
  const a = Math.abs(x);
  const units = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]];
  for (const [div, suf] of units) {
    if (a >= div) {
      const v = x / div;
      return (Math.abs(v) < 1000 ? +v.toPrecision(3) : Math.round(v)) + suf;
    }
  }
  if (a >= 100) return String(Math.round(x));
  if (a >= 10) return String(+x.toFixed(1));
  if (a >= 1) return String(+x.toPrecision(3));
  if (a === 0) return "0";
  return String(+x.toPrecision(2));
}

export function pct(x, signed = false) {
  if (x === null || x === undefined || Number.isNaN(x)) return "n/a";
  const v = Math.abs(x) >= 0.1 ? (x * 100).toFixed(0) : (x * 100).toFixed(1);
  return (signed && x > 0 ? "+" : "") + v + "%";
}

export const AGG_LABEL = { sum: "Total", mean: "Average", median: "Median", count: "Count" };
