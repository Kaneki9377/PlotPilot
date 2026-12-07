"""Run independent column-by-column work on all processor cores.

pandas runs on one core. Type detection and column profiling look at one column at a time, so each
column can go to a separate worker process. Results come back in column order, so the output is
identical to a one-core run; only the time changes.

Small tables stay on one core, because sending columns to workers costs more than it saves. Where
worker processes are not available (the browser version runs Python in WebAssembly, which has no
processes) or a worker fails, the same work runs on one core.

The setting can be switched off per dataset (cleaning settings) or for the whole server with the
environment variable PLOTPILOT_PARALLEL=0.
"""
from __future__ import annotations

import atexit
import multiprocessing
import os
import sys
import threading
from concurrent.futures import ProcessPoolExecutor

MIN_CELLS = 1_000_000      # rows x columns below which one core is faster
MAX_WORKERS = 8

_pool: ProcessPoolExecutor | None = None
_lock = threading.Lock()


def cores() -> int:
    return os.cpu_count() or 1


def available() -> bool:
    return (sys.platform not in ("emscripten", "wasi") and cores() > 1
            and os.getenv("PLOTPILOT_PARALLEL", "1") != "0")


def workers() -> int:
    return min(cores(), MAX_WORKERS) if available() else 1


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    with _lock:
        if _pool is None:
            # 'spawn' behaves the same on Windows, macOS and Linux and is safe in a server with threads
            _pool = ProcessPoolExecutor(max_workers=workers(), mp_context=multiprocessing.get_context("spawn"))
            atexit.register(shutdown)
        return _pool


def shutdown() -> None:
    global _pool
    with _lock:
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
            _pool = None


def _noop(x):
    return x


def warm() -> None:
    """Start the worker processes ahead of the first large file (each one imports pandas once)."""
    if available():
        try:
            list(_get_pool().map(_noop, range(workers())))
        except Exception:
            shutdown()


def use_parallel(enabled: bool, n_items: int, cells: int) -> bool:
    return bool(enabled) and available() and n_items > 1 and cells >= MIN_CELLS


def pmap(fn, *iterables, enabled: bool = True, cells: int = 0) -> list:
    """[fn(*args) for args in zip(*iterables)], on several cores when that pays off."""
    args = list(zip(*iterables))
    if use_parallel(enabled, len(args), cells):
        try:
            return list(_get_pool().map(fn, *zip(*args), chunksize=1))
        except Exception:
            shutdown()     # a broken or unavailable pool: fall back to one core below
    return [fn(*a) for a in args]
