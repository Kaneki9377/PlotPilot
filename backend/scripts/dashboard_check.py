"""End-to-end check of Dashboard and Recommend modes through the API.

For each file: upload it, run Dashboard mode, then exercise what a user can do with the result:
switch layout templates, swap every chart to each of its alternative types, change the aggregation,
and open details for one element of every chart. Every chart spec is also checked for empty data and
for text such as "nan" or "None" leaking into titles, captions or explanations.

Usage:
    python scripts/dashboard_check.py ../datasets/extra/*.csv --out results/dashboard_check.json
"""
import argparse
import json
import math
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient  # noqa: E402

from plotpilot.main import create_app  # noqa: E402

BAD_TEXT = re.compile(r"\b(nan|NaN|None|inf|null|undefined)\b|\{|\}")
NAMES = {"adult.csv": "age,workclass,fnlwgt,education,education-num,marital-status,occupation,relationship,"
                      "race,sex,capital-gain,capital-loss,hours-per-week,native-country,income"}


def has_data(data) -> bool:
    if data is None:
        return False
    if isinstance(data, dict):
        return any(has_data(v) for k, v in data.items() if k not in ("trend", "log_x", "log_y", "r"))
    if isinstance(data, list):
        return len(data) > 0
    return data not in ("", None)


def text_problems(spec) -> list[str]:
    out = []
    for field in ("title", "subtitle", "caption", "explanation"):
        v = spec.get(field)
        if v and BAD_TEXT.search(str(v)):
            out.append(f"{field}: {v}")
    for w in spec.get("warnings") or []:
        if BAD_TEXT.search(str(w)):
            out.append(f"warning: {w}")
    if not spec.get("title"):
        out.append("no title")
    if not spec.get("explanation"):
        out.append("no explanation")
    return out


def click_filters(spec):
    """One plausible click on the chart, built the same way the browser builds it."""
    c = (spec.get("meta") or {}).get("click") or {}
    d = spec.get("data") or {}
    kind = c.get("kind")
    if kind == "category":
        for key in ("labels", "x", "categories", "y"):
            vals = d.get(key)
            if isinstance(vals, list) and vals and not isinstance(vals[0], (int, float)) or \
                    (key == "labels" and isinstance(vals, list) and vals):
                return [{"column": c["column"], "value": vals[0]}]
        return None
    if kind == "period" and isinstance(d.get("x"), list) and d["x"]:
        start = d["x"][0]
        return [{"column": c["column"], "start": start, "end": d["x"][1] if len(d["x"]) > 1 else start}]
    if kind == "row" and d.get("rows"):
        return [{"row": d["rows"][0]}]
    if kind == "range" and d.get("edges"):
        return [{"column": spec["meta"]["x_title"], "min": d["edges"][0], "max": d["edges"][1]}]
    return None


def check_file(client: TestClient, path: Path) -> dict:
    out = {"file": path.name, "problems": []}
    t0 = time.perf_counter()
    with open(path, "rb") as fh:
        form = {"names": NAMES[path.name]} if path.name in NAMES else {}
        r = client.post("/api/datasets", files={"file": (path.name, fh, "text/csv")}, data=form)
    out["upload_s"] = round(time.perf_counter() - t0, 2)
    if r.status_code != 200:
        out["problems"].append(f"upload failed {r.status_code}: {r.text[:200]}")
        return out
    up = r.json()
    ds = up["dataset"]
    out.update(rows=ds["n_rows"], cols=ds["n_cols"],
               types={p["name"]: p.get("semantic_type") or p.get("type") for p in up["profiles"]},
               time_series=up["time_series"])
    t0 = time.perf_counter()
    r = client.post(f"/api/datasets/{ds['id']}/run", json={"mode": "dashboard"})
    out["dashboard_s"] = round(time.perf_counter() - t0, 2)
    if r.status_code != 200:
        out["problems"].append(f"dashboard failed {r.status_code}: {r.text[:300]}")
        return out
    res = r.json()
    dash, rec = res["dashboard"], res["recommend"]
    out["template"] = dash["template"]
    out["candidates"] = rec["candidates"]
    out["kpis"] = [f"{k.get('label')}: {k.get('display') or k.get('value')}" for k in dash["kpis"]]
    out["charts"] = [{"section": s["section"], "type": s["type"], "title": s["title"],
                      "warnings": len(s["warnings"] or [])} for s in dash["charts"]]
    out["recommend_top10"] = [f"{c['type']}: {c['title']}" for c in rec["charts"]]
    n = len(dash["charts"])
    if not 4 <= n <= 8:
        out["problems"].append(f"{n} charts on the dashboard")
    if len(dash["kpis"]) == 0:
        out["problems"].append("no KPI cards")
    specs = dash["charts"] + [c for c in rec["charts"] if c["id"] not in {s["id"] for s in dash["charts"]}]
    for s in specs:
        if not has_data(s.get("data")):
            out["problems"].append(f"empty data: {s['type']} {s['title']}")
        for p in text_problems(s):
            out["problems"].append(f"text in {s['type']} '{s['title']}': {p}")
    # interactions
    ok = {"templates": 0, "swaps": 0, "aggs": 0, "details": 0}
    for t in [x["id"] for x in dash["templates"]]:
        r = client.post(f"/api/datasets/{ds['id']}/dashboard", json={"template": t})
        if r.status_code == 200 and r.json()["charts"]:
            ok["templates"] += 1
        else:
            out["problems"].append(f"template {t}: {r.status_code} {r.text[:150]}")
    for s in dash["charts"]:
        for alt in s.get("alternatives") or []:
            alt_type = alt if isinstance(alt, str) else alt.get("type")
            if alt_type == s["type"]:
                continue
            r = client.post(f"/api/datasets/{ds['id']}/chart", json={"params": s["params"], "swap_to": alt_type})
            if r.status_code == 200 and has_data(r.json().get("data")):
                ok["swaps"] += 1
                for p in text_problems(r.json()):
                    out["problems"].append(f"text after swap to {alt_type}: {p}")
            else:
                out["problems"].append(f"swap {s['type']} -> {alt_type} ('{s['title']}'): {r.status_code} "
                                       f"{r.text[:150]}")
        for agg in (s.get("meta") or {}).get("agg_options") or []:
            r = client.post(f"/api/datasets/{ds['id']}/chart", json={"params": {**s["params"], "agg": agg}})
            if r.status_code == 200:
                ok["aggs"] += 1
            else:
                out["problems"].append(f"agg {agg} on '{s['title']}': {r.status_code} {r.text[:150]}")
        f = click_filters(s)
        if f:
            r = client.post(f"/api/datasets/{ds['id']}/details", json={"filters": f})
            if r.status_code == 200 and r.json().get("rows", 0) > 0:
                ok["details"] += 1
            else:
                out["problems"].append(f"details on '{s['title']}' {f}: {r.status_code} {r.text[:150]}")
    out["interactions_ok"] = ok
    for kind in ("cleaned.csv", "report.json"):
        r = client.get(f"/api/datasets/{ds['id']}/download/{kind}")
        if r.status_code != 200:
            out["problems"].append(f"download {kind}: {r.status_code}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        client = TestClient(create_app(data_dir=tmp))
        for f in a.files:
            res = check_file(client, Path(f))
            results.append(res)
            print(f"{res['file']}: {res.get('rows', '?')} rows, {res.get('template')}, "
                  f"{len(res.get('charts', []))} charts, {res.get('dashboard_s')} s, "
                  f"{len(res['problems'])} problems", flush=True)
            for p in res["problems"][:12]:
                print("   -", p)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(results, indent=2, default=str))


if __name__ == "__main__":
    main()
