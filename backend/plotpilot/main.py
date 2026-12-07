"""PlotPilot web API (FastAPI).

Run:  uvicorn plotpilot.main:app --reload --port 8000
"""
from __future__ import annotations

import io
import json
import os
import secrets
from collections import OrderedDict
from pathlib import Path

import pandas as pd
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, drive
from .analysis import Context, analyze
from .charts import ChartError, _ins, build, rank, recommend, swap, validate
from .cleaning import CleaningConfig, clean, export_script, json_safe, report, to_export_frame
from .dashboard import assemble, details
from .loaders import MAX_UPLOAD_BYTES, LoadError, read_table
from .profiling import profile_dataframe
from .storage import Store

SESSION_COOKIE = "pp_session"
MODES = [
    {"id": "dashboard", "label": "Dashboard", "default": True, "available": True,
     "note": "Cleans and analyzes the data, then builds an interactive dashboard with KPI cards and 4 to 8 charts."},
    {"id": "recommend", "label": "Recommend charts", "default": False, "available": True,
     "note": "Ranked list of the top 10 charts with explanations; any chart can be added to a dashboard."},
    {"id": "clean", "label": "Clean only", "default": False, "available": True,
     "note": "Returns the cleaned dataset and a cleaning report."},
]
CONFIG_KEYS = {"type_overrides", "missing_methods", "fill_limit", "max_gap", "iqr_k", "hampel_window",
               "hampel_k", "rare_share", "isolation_forest", "exclude_flagged", "weight", "parallel"}
RETENTION_HOURS = float(os.getenv("PLOTPILOT_RETENTION_HOURS", "24"))   # uploads are deleted after this


def _names(form_names: str | None):
    if not form_names:
        return None
    names = [n.strip() for n in form_names.split(",")]
    return names if all(names) else None


def create_app(data_dir: str | os.PathLike | None = None, settings: drive.Settings | None = None) -> FastAPI:
    app = FastAPI(title="PlotPilot API", version=__version__)
    store = Store(data_dir or os.getenv("PLOTPILOT_DATA", Path(__file__).resolve().parents[1] / "data"))
    if RETENTION_HOURS > 0:
        store.purge_older_than(RETENTION_HOURS)
    gsettings = settings or drive.Settings.from_env()
    cache: OrderedDict = OrderedDict()  # (dataset_id, config) -> CleanResult
    acache: OrderedDict = OrderedDict()  # (dataset_id, config) -> (Context, ranked charts)

    app.add_middleware(CORSMiddleware, allow_origins=[gsettings.frontend_url], allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def session_cookie(request: Request, call_next):
        sid = request.cookies.get(SESSION_COOKIE)
        new = sid is None
        request.state.session_id = sid or secrets.token_urlsafe(24)
        response = await call_next(request)
        if new:
            response.set_cookie(SESSION_COOKIE, request.state.session_id, httponly=True, samesite="lax",
                                max_age=60 * 60 * 24 * 30)
        return response

    # ---------- helpers ----------
    def dataset_or_404(request: Request, ds_id: str) -> dict:
        ds = store.get_dataset(ds_id)
        if not ds or ds["session_id"] != request.state.session_id:
            raise HTTPException(404, "Dataset not found.")
        return ds

    def load_raw(ds: dict) -> pd.DataFrame:
        names = ds["load_info"].get("names")
        return read_table(store.read_file(ds), ds["name"], names=names).df

    def run_clean(ds: dict, config: dict):
        key = (ds["id"], json.dumps(config, sort_keys=True, default=list))
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        result = clean(load_raw(ds), config)
        cache[key] = result
        if len(cache) > 8:
            cache.popitem(last=False)
        return result

    def run_analysis(ds: dict):
        config = store.get_config(ds["id"])
        key = (ds["id"], json.dumps(config, sort_keys=True, default=list))
        result = run_clean(ds, config)
        if key in acache and acache[key][0].result is result:
            acache.move_to_end(key)
            return result, *acache[key]
        ctx = Context(result)
        analyze(ctx)
        ranked = rank(ctx)
        acache[key] = (ctx, ranked)
        if len(acache) > 8:
            acache.popitem(last=False)
        return result, ctx, ranked

    def recommendations(ctx, ranked) -> dict:
        top = recommend(ctx, ranked)
        return {"charts": [build(ctx, c["params"], _ins(ctx, c["insight"]) if c["insight"] else None, c["quality"])
                           | {"score": c["score"], "rank": i + 1} for i, c in enumerate(top)],
                "insights": [i.to_dict() for i in ctx.insights[:15]], "candidates": len(ranked)}

    def summary(ds: dict) -> dict:
        return {k: ds[k] for k in ("id", "name", "source", "created_at", "n_rows", "n_cols")} | {
            "load_info": ds["load_info"]}

    def new_dataset(request: Request, data: bytes, name: str, source: str, names=None, drive_id=None) -> dict:
        try:
            loaded = read_table(data, name, names=names)
        except LoadError as exc:
            raise HTTPException(400, str(exc)) from exc
        info = dict(loaded.info)
        if names:
            info["names"] = names
        ds_id = store.add_dataset(request.state.session_id, name, data, source, info, drive_id)
        ds = store.get_dataset(ds_id)
        profiles, ts = profile_dataframe(loaded.df)
        head = loaded.df.head(20).astype(object).where(loaded.df.head(20).notna(), None)
        return json_safe({"dataset": summary(ds), "profiles": [p.to_dict() for p in profiles],
                          "time_series": ts.to_dict(),
                          "raw_preview": {"columns": list(head.columns), "rows": head.values.tolist()}})

    def cleaning_report(ds: dict) -> dict:
        config = store.get_config(ds["id"])
        result = run_clean(ds, config)
        return report(result, summary(ds))

    # ---------- general ----------
    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__}

    @app.get("/api/modes")
    def modes():
        return MODES

    # ---------- datasets ----------
    @app.post("/api/datasets")
    async def upload(request: Request, file: UploadFile = File(...), names: str | None = Form(None)):
        data = await file.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File is larger than the 100 MB limit.")
        if RETENTION_HOURS > 0 and store.purge_older_than(RETENTION_HOURS):
            for c in (cache, acache):
                for k in [k for k in c if store.get_dataset(k[0]) is None]:
                    c.pop(k, None)
        return new_dataset(request, data, file.filename or "upload.csv", "upload", _names(names))

    @app.get("/api/datasets")
    def list_datasets(request: Request):
        return store.list_datasets(request.state.session_id)

    @app.delete("/api/datasets/{ds_id}")
    def delete_dataset(request: Request, ds_id: str):
        """'Delete my data': remove the uploaded file, its settings and any cached results."""
        dataset_or_404(request, ds_id)
        store.delete_dataset(ds_id)
        for c in (cache, acache):
            for k in [k for k in c if k[0] == ds_id]:
                c.pop(k, None)
        return {"deleted": ds_id}

    @app.get("/api/datasets/{ds_id}")
    def get_dataset(request: Request, ds_id: str):
        ds = dataset_or_404(request, ds_id)
        profiles, ts = profile_dataframe(load_raw(ds))
        return json_safe({"dataset": summary(ds), "profiles": [p.to_dict() for p in profiles],
                          "time_series": ts.to_dict()})

    @app.post("/api/datasets/{ds_id}/run")
    def run(request: Request, ds_id: str, body: dict = Body(default={})):
        ds = dataset_or_404(request, ds_id)
        mode = body.get("mode", "clean")
        info = next((m for m in MODES if m["id"] == mode), None)
        if info is None:
            raise HTTPException(400, f"Unknown mode '{mode}'.")
        if not info["available"]:
            raise HTTPException(501, f"{info['label']} mode is not built yet. {info['note']}")
        if "config" in body:
            store.save_config(ds_id, CleaningConfig.from_dict(body["config"]).to_dict())
        rep = cleaning_report(ds)
        if mode == "clean":
            return rep
        result, ctx, ranked = run_analysis(ds)
        out = {"mode": mode, "report": rep, "recommend": recommendations(ctx, ranked)}
        if mode == "dashboard":
            out["dashboard"] = assemble(ctx, ranked, result.summary(), body.get("template"))
        return json_safe(out)

    @app.post("/api/datasets/{ds_id}/chart")
    def chart(request: Request, ds_id: str, body: dict = Body(...)):
        """Build one chart from parameters: used to swap the chart type, drill down, change the
        aggregation or the number of categories. Everything is computed here, not in the browser."""
        ds = dataset_or_404(request, ds_id)
        _, ctx, _ = run_analysis(ds)
        try:
            params = validate(ctx, body.get("params") or {})
            if body.get("swap_to"):
                params = validate(ctx, swap(ctx, params, body["swap_to"]))
            return json_safe(build(ctx, params))
        except (ChartError, KeyError, ValueError, TypeError) as exc:
            raise HTTPException(400, f"Cannot build this chart: {exc}") from exc

    @app.post("/api/datasets/{ds_id}/details")
    def chart_details(request: Request, ds_id: str, body: dict = Body(...)):
        """Statistics for a clicked bar, period, region, value range or point."""
        ds = dataset_or_404(request, ds_id)
        _, ctx, _ = run_analysis(ds)
        filters = body.get("filters")
        if not isinstance(filters, list) or not filters:
            raise HTTPException(400, "Missing filters.")
        try:
            return json_safe(details(ctx, filters))
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/datasets/{ds_id}/dashboard")
    def rebuild_dashboard(request: Request, ds_id: str, body: dict = Body(default={})):
        """Change the layout template, or rebuild the dashboard from the charts the user kept."""
        ds = dataset_or_404(request, ds_id)
        result, ctx, ranked = run_analysis(ds)
        chosen = None
        if body.get("charts") is not None:
            try:
                chosen = [validate(ctx, p) for p in body["charts"]][:12]
            except ChartError as exc:
                raise HTTPException(400, str(exc)) from exc
        return json_safe(assemble(ctx, ranked, result.summary(), body.get("template"), chosen))

    @app.patch("/api/datasets/{ds_id}/steps")
    def toggle_step(request: Request, ds_id: str, body: dict = Body(...)):
        """Undo / redo a fix, or accept / reject a suggestion."""
        ds = dataset_or_404(request, ds_id)
        key, enabled = body.get("key"), bool(body.get("enabled"))
        if not key:
            raise HTTPException(400, "Missing step key.")
        cfg = CleaningConfig.from_dict(store.get_config(ds_id))
        if body.get("suggestion"):
            (cfg.accepted.add if enabled else cfg.accepted.discard)(key)
        else:
            (cfg.disabled.discard if enabled else cfg.disabled.add)(key)
        store.save_config(ds_id, cfg.to_dict())
        return cleaning_report(ds)

    @app.patch("/api/datasets/{ds_id}/config")
    def update_config(request: Request, ds_id: str, body: dict = Body(...)):
        """Change settings such as the fill method for one column or the maximum gap length."""
        ds = dataset_or_404(request, ds_id)
        unknown = set(body) - CONFIG_KEYS
        if unknown:
            raise HTTPException(400, f"Unknown settings: {', '.join(sorted(unknown))}.")
        if body.get("weight") not in (None, ""):
            cols = list(load_raw(ds).columns)
            if body["weight"] not in cols:
                raise HTTPException(400, f"'{body['weight']}' is not a column of this file.")
        if body.get("weight") == "":
            body["weight"] = None
        cfg = store.get_config(ds_id)
        for k, v in body.items():
            if isinstance(v, dict):
                merged = dict(cfg.get(k, {}))
                for col, val in v.items():
                    if val in (None, "auto"):
                        merged.pop(col, None)
                    else:
                        merged[col] = val
                cfg[k] = merged
            else:
                cfg[k] = v
        store.save_config(ds_id, CleaningConfig.from_dict(cfg).to_dict())
        return cleaning_report(ds)

    @app.post("/api/datasets/{ds_id}/reset")
    def reset(request: Request, ds_id: str):
        ds = dataset_or_404(request, ds_id)
        store.save_config(ds_id, {})
        return cleaning_report(ds)

    @app.get("/api/datasets/{ds_id}/download/{kind}")
    def download(request: Request, ds_id: str, kind: str):
        ds = dataset_or_404(request, ds_id)
        config = store.get_config(ds_id)
        result = run_clean(ds, config)
        stem = Path(ds["name"]).stem
        if kind == "cleaned.csv":
            body = to_export_frame(result.df).to_csv(index=False).encode()
            return Response(body, media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{stem}_cleaned.csv"'})
        if kind == "report.json":
            body = json.dumps(report(result, summary(ds), preview_rows=0), indent=2, default=str).encode()
            return Response(body, media_type="application/json",
                            headers={"Content-Disposition": f'attachment; filename="{stem}_cleaning_report.json"'})
        if kind == "flags.csv":
            flags = result.flags.assign(row=result.flags["row"] + 1) if len(result.flags) else result.flags
            return Response(flags.to_csv(index=False).encode(), media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{stem}_flags.csv"'})
        if kind == "cleaning_script.py":
            script = export_script(ds["name"], CleaningConfig.from_dict(config), ds["load_info"].get("names"))
            return Response(script.encode(), media_type="text/x-python",
                            headers={"Content-Disposition": f'attachment; filename="{stem}_cleaning.py"'})
        raise HTTPException(404, "Unknown download.")

    # ---------- Google Drive ----------
    def creds_for(request: Request):
        token = store.get_token(request.state.session_id)
        if not token:
            raise HTTPException(401, "Sign in with Google first.")
        try:
            creds, updated = drive.fresh_credentials(token)
        except Exception as exc:
            store.delete_token(request.state.session_id)
            raise HTTPException(401, "Google sign-in expired. Please sign in again.") from exc
        store.save_token(request.state.session_id, updated)
        return creds, updated

    @app.get("/api/drive/status")
    def drive_status(request: Request):
        return {"configured": gsettings.configured,
                "signed_in": store.get_token(request.state.session_id) is not None}

    @app.get("/api/auth/google/login")
    def google_login(request: Request):
        if not gsettings.configured:
            raise HTTPException(503, "Google Drive upload")
        flow = drive.make_flow(gsettings)
        url, state = flow.authorization_url(access_type="offline", include_granted_scopes="true", prompt="consent")
        store.save_state(state, request.state.session_id, getattr(flow, "code_verifier", None))
        return RedirectResponse(url)

    @app.get("/api/auth/google/callback")
    def google_callback(request: Request, state: str, code: str | None = None, error: str | None = None):
        saved = store.pop_state(state)
        if not saved or saved["session_id"] != request.state.session_id:
            raise HTTPException(400, "Sign-in state did not match. Please try again.")
        if error or not code:
            return RedirectResponse(f"{gsettings.frontend_url}/?drive=denied")
        flow = drive.make_flow(gsettings, state=state, code_verifier=saved.get("code_verifier"))
        flow.fetch_token(code=code)
        store.save_token(request.state.session_id, json.loads(flow.credentials.to_json()))
        return RedirectResponse(f"{gsettings.frontend_url}/?drive=connected")

    @app.post("/api/auth/google/logout")
    def google_logout(request: Request):
        store.delete_token(request.state.session_id)
        return {"signed_in": False}

    @app.get("/api/drive/picker-token")
    def picker_token(request: Request):
        """Short-lived access token so the Google Picker can show the user's files."""
        creds, _ = creds_for(request)
        return {"access_token": creds.token, "api_key": gsettings.api_key, "app_id": gsettings.app_id,
                "client_id": gsettings.client_id}

    @app.post("/api/drive/import")
    def drive_import(request: Request, body: dict = Body(...)):
        file_id = body.get("file_id")
        if not file_id:
            raise HTTPException(400, "Missing file_id.")
        creds, _ = creds_for(request)
        try:
            data, name = drive.download_file(drive.build_service(creds), file_id, MAX_UPLOAD_BYTES)
        except drive.DriveError as exc:
            raise HTTPException(400, str(exc)) from exc
        return new_dataset(request, data, name, "google_drive", _names(body.get("names")), drive_id=file_id)

    @app.post("/api/datasets/{ds_id}/save-to-drive")
    def save_to_drive(request: Request, ds_id: str):
        ds = dataset_or_404(request, ds_id)
        creds, _ = creds_for(request)
        result = run_clean(ds, store.get_config(ds_id))
        stem = Path(ds["name"]).stem
        files = [(f"{stem}_cleaned.csv", to_export_frame(result.df).to_csv(index=False).encode(), "text/csv"),
                 (f"{stem}_cleaning_report.json",
                  json.dumps(report(result, summary(ds), preview_rows=0), indent=2, default=str).encode(),
                  "application/json")]
        saved = drive.upload_files(drive.build_service(creds), files)
        return {"saved": saved}

    @app.post("/api/datasets/{ds_id}/save-dashboard-to-drive")
    def save_dashboard_to_drive(request: Request, ds_id: str, body: dict = Body(...)):
        """Save the exported dashboard page (built in the browser from the charts on screen) and
        the cleaned data to the PlotPilot folder in the user's Drive."""
        ds = dataset_or_404(request, ds_id)
        html = body.get("html")
        if not isinstance(html, str) or not html.startswith("<!DOCTYPE html>") or len(html) > 20_000_000:
            raise HTTPException(400, "Missing or invalid dashboard page.")
        creds, _ = creds_for(request)
        result = run_clean(ds, store.get_config(ds_id))
        stem = Path(ds["name"]).stem
        files = [(f"{stem}_dashboard.html", html.encode(), "text/html"),
                 (f"{stem}_cleaned.csv", to_export_frame(result.df).to_csv(index=False).encode(), "text/csv")]
        saved = drive.upload_files(drive.build_service(creds), files)
        return {"saved": saved}

    @app.exception_handler(LoadError)
    async def load_error(_, exc: LoadError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app()
