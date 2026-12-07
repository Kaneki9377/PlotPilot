"""Run the PlotPilot API inside the web browser, with no server.

The GitHub Pages version of PlotPilot loads Python compiled to WebAssembly (Pyodide) in a background
worker of the page. This module gives that worker the same FastAPI app the server uses: the page sends
each API call here instead of over the network, and `handle` passes it to the app as an ASGI request.
So the browser version runs exactly the same cleaning, analysis and chart code as the server, and the
uploaded file never leaves the user's computer.

Differences from the server:
- Pyodide has no threads, so FastAPI's plain (non-async) endpoints are called directly.
- Files are kept in the browser tab's memory only and are gone when the tab is closed.
- Google Drive is off (it needs a server to hold the sign-in), and there is one session.
"""
from __future__ import annotations

import os
import sys
from urllib.parse import urlsplit

os.environ.setdefault("PLOTPILOT_RETENTION_HOURS", "0")    # memory only; nothing outlives the tab
os.environ.setdefault("PLOTPILOT_PARALLEL", "0")           # WebAssembly has no worker processes


async def _call_directly(func, *args, **kwargs):
    return func(*args, **kwargs)


def _no_threads() -> None:
    """Replace 'run this in a worker thread' with 'run it now' in anyio, Starlette and FastAPI."""
    import anyio.to_thread
    anyio.to_thread.run_sync = _call_directly
    for name, mod in list(sys.modules.items()):
        if (name.startswith(("starlette", "fastapi"))) and hasattr(mod, "run_in_threadpool"):
            mod.run_in_threadpool = _call_directly


_no_threads()

from . import drive  # noqa: E402
from .main import SESSION_COOKIE, create_app  # noqa: E402

_no_threads()      # again, for modules that create_app's imports loaded
app = create_app("/tmp/plotpilot", drive.Settings())
_COOKIE = f"{SESSION_COOKIE}=browser"


async def handle(method: str, url: str, content_type: str | None, body) -> tuple[int, list, bytes]:
    """One API call: method, path with query string, the body's content type and the body
    (bytes or a JavaScript Uint8Array). Returns (status, headers, body bytes)."""
    if hasattr(body, "to_bytes"):
        body = body.to_bytes()
    body = bytes(body or b"")
    parts = urlsplit(url)
    headers = [(b"host", b"plotpilot.local"), (b"cookie", _COOKIE.encode()),
               (b"content-length", str(len(body)).encode())]
    if content_type:
        headers.append((b"content-type", content_type.encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method.upper(),
             "scheme": "http", "path": parts.path, "raw_path": parts.path.encode(), "root_path": "",
             "query_string": parts.query.encode(), "headers": headers,
             "client": ("127.0.0.1", 0), "server": ("plotpilot.local", 80)}
    incoming = [{"type": "http.request", "body": body, "more_body": False}]
    status, out_headers, chunks = 500, [], []

    async def receive():
        return incoming.pop(0) if incoming else {"type": "http.disconnect"}

    async def send(message):
        nonlocal status, out_headers
        if message["type"] == "http.response.start":
            status = message["status"]
            out_headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in message.get("headers", [])]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status, out_headers, b"".join(chunks)


# Packages loaded only when a setting needs them (scikit-learn: Isolation Forest and model-based filling)
_ON_DEMAND = {"sklearn": "scikit-learn", "scipy": "scipy"}


async def handle_with_loading(method: str, url: str, content_type: str | None, body):
    """`handle`, but a missing optional package is loaded from the site and the call is tried again."""
    if hasattr(body, "to_bytes"):
        body = body.to_bytes()
    for _ in range(3):
        try:
            return await handle(method, url, content_type, body)
        except ModuleNotFoundError as exc:
            top = (exc.name or "").split(".")[0]
            if top not in _ON_DEMAND:
                return _error(500, f"Python package '{top}' is not available in the browser version.")
            import pyodide_js
            await pyodide_js.loadPackage(_ON_DEMAND[top])
        except Exception as exc:   # the server would answer 500; show the reason instead of failing the page
            return _error(500, f"{type(exc).__name__}: {exc}")
    return _error(500, "Could not load the packages this setting needs.")


def _error(status: int, detail: str):
    import json
    return status, [("content-type", "application/json")], json.dumps({"detail": detail}).encode()
