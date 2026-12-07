"""Persistence: SQLite for metadata (as planned for development) and files on disk.

Tables
  datasets        one row per uploaded or imported file
  cleaning_runs   the current cleaning configuration for each dataset (undo state)
  google_tokens   Google OAuth credentials per browser session (kept server-side)
  oauth_states    short-lived OAuth state values
The original file bytes are stored unchanged so cleaning can always be replayed.
"""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    name TEXT NOT NULL,
    source TEXT NOT NULL,              -- 'upload' or 'google_drive'
    drive_file_id TEXT,
    created_at TEXT NOT NULL,
    n_rows INTEGER, n_cols INTEGER,
    file_path TEXT NOT NULL,
    load_info TEXT NOT NULL            -- JSON from the loader (encoding, delimiter, renamed columns)
);
CREATE TABLE IF NOT EXISTS cleaning_runs (
    dataset_id TEXT PRIMARY KEY REFERENCES datasets(id) ON DELETE CASCADE,
    config TEXT NOT NULL,              -- JSON CleaningConfig (disabled steps, overrides)
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS google_tokens (
    session_id TEXT PRIMARY KEY,
    token TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    code_verifier TEXT,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, data_dir: str | os.PathLike):
        self.dir = Path(data_dir)
        (self.dir / "files").mkdir(parents=True, exist_ok=True)
        self.db_path = self.dir / "plotpilot.db"
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.db_path)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # datasets
    def add_dataset(self, session_id: str, name: str, data: bytes, source: str, info: dict,
                    drive_file_id: str | None = None) -> str:
        ds_id = uuid.uuid4().hex[:12]
        safe = "".join(ch for ch in Path(name).suffix if ch.isalnum() or ch == ".")
        path = self.dir / "files" / f"{ds_id}{safe}"
        path.write_bytes(data)
        with self.conn() as c:
            c.execute("INSERT INTO datasets VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (ds_id, session_id, name, source, drive_file_id, _now(), info.get("rows"),
                       info.get("columns"), str(path), json.dumps(info)))
        return ds_id

    def get_dataset(self, ds_id: str) -> dict | None:
        with self.conn() as c:
            row = c.execute("SELECT * FROM datasets WHERE id = ?", (ds_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["load_info"] = json.loads(d["load_info"])
        return d

    def list_datasets(self, session_id: str) -> list[dict]:
        with self.conn() as c:
            rows = c.execute("SELECT id, name, source, created_at, n_rows, n_cols FROM datasets "
                             "WHERE session_id = ? ORDER BY created_at DESC", (session_id,)).fetchall()
        return [dict(r) for r in rows]

    def read_file(self, ds: dict) -> bytes:
        return Path(ds["file_path"]).read_bytes()

    def delete_dataset(self, ds_id: str) -> bool:
        """Remove an uploaded file and everything stored about it."""
        ds = self.get_dataset(ds_id)
        if not ds:
            return False
        Path(ds["file_path"]).unlink(missing_ok=True)
        with self.conn() as c:
            c.execute("DELETE FROM cleaning_runs WHERE dataset_id = ?", (ds_id,))
            c.execute("DELETE FROM datasets WHERE id = ?", (ds_id,))
        return True

    def purge_older_than(self, hours: float) -> int:
        """Delete datasets uploaded more than `hours` ago (uploads are not kept for long). Returns how many."""
        cutoff = datetime.now(timezone.utc).timestamp() - hours * 3600
        with self.conn() as c:
            rows = c.execute("SELECT id, created_at FROM datasets").fetchall()
        old = [r["id"] for r in rows if datetime.fromisoformat(r["created_at"]).timestamp() < cutoff]
        for ds_id in old:
            self.delete_dataset(ds_id)
        return len(old)

    # cleaning configuration
    def get_config(self, ds_id: str) -> dict:
        with self.conn() as c:
            row = c.execute("SELECT config FROM cleaning_runs WHERE dataset_id = ?", (ds_id,)).fetchone()
        return json.loads(row["config"]) if row else {}

    def save_config(self, ds_id: str, config: dict) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO cleaning_runs VALUES (?,?,?) ON CONFLICT(dataset_id) DO UPDATE SET "
                      "config = excluded.config, updated_at = excluded.updated_at",
                      (ds_id, json.dumps(config), _now()))

    # Google OAuth
    def save_token(self, session_id: str, token: dict) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO google_tokens VALUES (?,?,?) ON CONFLICT(session_id) DO UPDATE SET "
                      "token = excluded.token, updated_at = excluded.updated_at",
                      (session_id, json.dumps(token), _now()))

    def get_token(self, session_id: str) -> dict | None:
        with self.conn() as c:
            row = c.execute("SELECT token FROM google_tokens WHERE session_id = ?", (session_id,)).fetchone()
        return json.loads(row["token"]) if row else None

    def delete_token(self, session_id: str) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM google_tokens WHERE session_id = ?", (session_id,))

    def save_state(self, state: str, session_id: str, code_verifier: str | None) -> None:
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO oauth_states VALUES (?,?,?,?)",
                      (state, session_id, code_verifier, _now()))

    def pop_state(self, state: str) -> dict | None:
        with self.conn() as c:
            row = c.execute("SELECT * FROM oauth_states WHERE state = ?", (state,)).fetchone()
            c.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
        return dict(row) if row else None
