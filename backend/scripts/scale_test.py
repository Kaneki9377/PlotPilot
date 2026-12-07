"""How long each stage takes as a file grows (proposal: up to one million rows).

Builds larger copies of a test dataset by sampling its rows (keeping the 11 columns that matter for
charts, so a million rows stay under the 100 MB upload limit), varying sales and profit slightly so
the copies are not removed as duplicates, then times every stage in a separate process (so the memory
figure is that size's own peak).

Usage:
    python scripts/scale_test.py --data ../datasets/superstore.csv --sizes 100000 250000 500000 1000000
    python scripts/scale_test.py --files ../datasets/big/superstore_10000.csv ../datasets/big/superstore_100000.csv

--files times files that already exist (for example from datasets/make_big_files.py, or any CSV) instead of
building copies. --compare-cores times every file twice, once on one core and once on all cores
(plotpilot/parallel.py), and checks that both runs give the same cleaning report. Works on Windows, macOS and Linux.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


# Columns kept so that one million rows stay under the 100 MB upload limit from the proposal
NARROW = ["Order Date", "Ship Mode", "Segment", "State", "Region", "Category", "Sub-Category",
          "Sales", "Quantity", "Discount", "Profit"]


def make_copy(src: Path, n: int, out: Path, seed: int = 0, narrow: bool = True) -> Path:
    import numpy as np
    import pandas as pd
    df = pd.read_csv(src, encoding="latin-1")
    if narrow:
        df = df[[c for c in NARROW if c in df.columns]]
    rng = np.random.default_rng(seed)
    big = df.sample(n, replace=True, random_state=seed).reset_index(drop=True)
    if "Row ID" in big:
        big["Row ID"] = np.arange(1, n + 1)
    for col in ("Sales", "Profit"):
        if col in big:
            big[col] = (big[col] * rng.uniform(0.9, 1.1, n)).round(2)
    path = out / f"{src.stem}_{n}{'' if narrow else '_wide'}.csv"
    big.to_csv(path, index=False)
    return path


def peak_memory_mb() -> float | None:
    """Most memory this process has used so far (peak resident set / peak working set), in MB."""
    try:
        import resource   # Linux and macOS
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return rss / 1024 / 1024 if sys.platform == "darwin" else rss / 1024
    except ImportError:   # Windows
        try:
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

            kernel32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            c = Counters()
            c.cb = ctypes.sizeof(Counters)
            if psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return c.PeakWorkingSetSize / 1024 / 1024
        except Exception:
            pass
    return None


def line(r: dict) -> str:
    """One readable line per file for the console."""
    stages = ", ".join(f"{k} {r[k]:.2f}" for k in ("load", "profile", "clean", "analyze", "rank", "recommend",
                                                    "dashboard"))
    mem = f"{r['peak_memory_mb']:.0f} MB" if r.get("peak_memory_mb") is not None else "n/a"
    return (f"{r['rows']:>9,} rows | {r.get('cores', 1)} core{'s' if r.get('cores', 1) > 1 else ''} | "
            f"{r.get('file_mb', 0):5.1f} MB file | total {r['total']:6.2f} s "
            f"({stages}) | peak memory {mem}")


def run_one(path: str) -> dict:
    sys.path.insert(0, str(ROOT))
    from plotpilot.analysis import Context, analyze
    from plotpilot.charts import build, rank, recommend, _ins
    from plotpilot.cleaning import clean, json_safe, report
    from plotpilot.dashboard import assemble
    from plotpilot.loaders import read_table
    from plotpilot.profiling import profile_dataframe
    from plotpilot import parallel
    s = time.perf_counter()
    parallel.warm()           # start the worker processes first: a server keeps them running between files
    warm = time.perf_counter() - s
    t = {}
    s = time.perf_counter()
    data = Path(path).read_bytes()
    loaded = read_table(data, Path(path).name)
    t["load"] = time.perf_counter() - s
    s = time.perf_counter()
    profile_dataframe(loaded.df)
    t["profile"] = time.perf_counter() - s
    s = time.perf_counter()
    result = clean(loaded.df, {})
    t["clean"] = time.perf_counter() - s
    s = time.perf_counter()
    rep = report(result, {"name": Path(path).name})
    t["report"] = time.perf_counter() - s
    s = time.perf_counter()
    ctx = Context(result)
    analyze(ctx)
    t["analyze"] = time.perf_counter() - s
    s = time.perf_counter()
    ranked = rank(ctx)
    t["rank"] = time.perf_counter() - s
    s = time.perf_counter()
    top = recommend(ctx, ranked)
    rec = [build(ctx, c["params"], _ins(ctx, c["insight"]) if c["insight"] else None, c["quality"]) for c in top]
    t["recommend"] = time.perf_counter() - s
    s = time.perf_counter()
    dash = assemble(ctx, ranked, result.summary())
    t["dashboard"] = time.perf_counter() - s
    body = json.dumps(json_safe({"report": rep, "recommend": rec, "dashboard": dash}), default=str)
    out = {k: round(v, 2) for k, v in t.items()}
    import hashlib
    rep.pop("config", None)
    out.update(cores=parallel.workers(), worker_start=round(warm, 2),
               report_hash=hashlib.md5(json.dumps(json_safe(rep), sort_keys=True, default=str).encode()).hexdigest(),
               rows=len(loaded.df), rows_after_cleaning=len(result.df), candidates=len(ranked),
               dashboard_charts=len(dash["charts"]), template=dash["template"],
               response_mb=round(len(body) / 1e6, 2),
               peak_memory_mb=(round(peak_memory_mb(), 0) if peak_memory_mb() is not None else None),
               total=round(sum(t.values()), 2))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT.parent / "datasets" / "superstore.csv"))
    ap.add_argument("--sizes", nargs="+", type=int, default=[100_000, 250_000, 500_000, 1_000_000])
    ap.add_argument("--files", nargs="+", help="time these existing files instead of building copies")
    ap.add_argument("--tmp", default=str(ROOT.parent / "datasets" / "big"), help="where the copies are written")
    ap.add_argument("--all-columns", action="store_true", help="keep every column (wider files)")
    ap.add_argument("--compare-cores", action="store_true", help="time each file on one core and on all cores")
    ap.add_argument("--out")
    ap.add_argument("--one", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.one:
        print(json.dumps(run_one(a.one)))
        return
    if a.files:
        paths = [Path(f) for f in a.files]
    else:
        tmp = Path(a.tmp)
        tmp.mkdir(parents=True, exist_ok=True)
        paths = [make_copy(Path(a.data), n, tmp, narrow=not a.all_columns) for n in a.sizes]
    results = []
    modes = ["0", "1"] if a.compare_cores else [os.getenv("PLOTPILOT_PARALLEL", "1")]
    for path in paths:
        pair = []
        for mode in modes:
            # each file in its own process, so the memory figure is that file's own peak
            p = subprocess.run([sys.executable, __file__, "--one", str(path)], capture_output=True, text=True,
                               env={**os.environ, "PLOTPILOT_PARALLEL": mode})
            if p.returncode != 0:
                print(f"{path.name}: failed\n{p.stderr[-2000:]}")
                results.append({"file": path.name, "error": p.stderr[-2000:]})
                continue
            r = json.loads(p.stdout.strip().splitlines()[-1])
            r["file"] = path.name
            r["file_mb"] = round(path.stat().st_size / 1e6, 1)
            results.append(r)
            pair.append(r)
            print(line(r), flush=True)
        if len(pair) == 2:
            same = pair[0]["report_hash"] == pair[1]["report_hash"]
            print(f"    speed-up {pair[0]['total'] / pair[1]['total']:.2f}x "
                  f"(cleaning {pair[0]['clean'] / pair[1]['clean']:.2f}x); same cleaning report: {same}", flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
