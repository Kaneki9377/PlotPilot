"""Load CSV and Excel files into a raw, all-text DataFrame.

Every value is kept as the original text so that the cleaning step can report
exactly what it changed (for example "$1,200" -> 1200). The loader only:
  * detects the text encoding, delimiter and whether there is a header row,
  * trims and de-duplicates column names.
Everything else (placeholders, types, formats) is done by the cleaning engine.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB, as in the proposal
TEXT_EXTENSIONS = {".csv", ".tsv", ".txt"}
EXCEL_EXTENSIONS = {".xlsx", ".xlsm"}
_ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")
_NUMBER_RE = re.compile(r"^[-+]?\d+(\.\d+)?$")


class LoadError(ValueError):
    """Raised when a file cannot be read as a table."""


@dataclass
class LoadResult:
    df: pd.DataFrame
    info: dict = field(default_factory=dict)


def _decode(data: bytes) -> tuple[str, str]:
    for enc in _ENCODINGS:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise LoadError("Could not decode the file as text.")


def _sniff_delimiter(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _looks_headerless(first_row: list[str]) -> bool:
    """A header row is made of names; if a quarter or more of its cells are plain
    numbers, the first row is almost certainly data."""
    cells = [c.strip() for c in first_row if c.strip()]
    if not cells:
        return False
    numeric = sum(bool(_NUMBER_RE.match(c)) for c in cells)
    return numeric / len(cells) >= 0.25


def clean_column_names(names: list) -> tuple[list[str], dict[str, str]]:
    """Trim names, collapse inner spaces, name blanks and make duplicates unique."""
    seen: dict[str, int] = {}
    out, renamed = [], {}
    for i, raw in enumerate(names):
        name = re.sub(r"\s+", " ", str(raw)).strip()
        if not name or name.lower().startswith("unnamed:"):
            name = f"column_{i + 1}"
        base, n = name, seen.get(name.lower(), 0)
        if n:
            name = f"{base}_{n + 1}"
        seen[base.lower()] = n + 1
        if name != str(raw):
            renamed[str(raw)] = name
        out.append(name)
    return out, renamed


def read_table(data: bytes, filename: str, names: list[str] | None = None) -> LoadResult:
    """Read uploaded bytes into an all-text DataFrame."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise LoadError(f"File is larger than the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
    ext = Path(filename).suffix.lower()
    info: dict = {"filename": filename, "bytes": len(data)}

    if ext in EXCEL_EXTENSIONS:
        try:
            df = pd.read_excel(io.BytesIO(data), dtype=str, header=None if names else 0)
        except Exception as exc:  # openpyxl raises many types
            raise LoadError(f"Could not read the Excel file: {exc}") from exc
        df = df.astype("object").where(df.notna(), "")
        info.update(format="excel", header=names is None)
    elif ext in TEXT_EXTENSIONS or ext == "":
        text, enc = _decode(data)
        sample = text[:20000]
        delim = "\t" if ext == ".tsv" else _sniff_delimiter(sample)
        first = next(csv.reader(io.StringIO(sample), delimiter=delim), [])
        headerless = names is not None or _looks_headerless(first)
        try:
            df = pd.read_csv(io.StringIO(text), sep=delim, dtype=str, keep_default_na=False,
                             header=None if headerless else 0, skipinitialspace=False)
        except Exception as exc:
            raise LoadError(f"Could not read the file as a table: {exc}") from exc
        info.update(format="csv", encoding=enc, delimiter=delim, header=not headerless)
    else:
        raise LoadError(f"Unsupported file type '{ext}'. Upload a CSV or Excel (.xlsx) file.")

    if df.shape[1] == 0 or df.shape[0] == 0:
        raise LoadError("The file has no data rows.")

    if names is not None:
        if len(names) != df.shape[1]:
            raise LoadError(f"Expected {len(names)} column names, file has {df.shape[1]} columns.")
        df.columns = names
    elif not info.get("header", True):
        df.columns = [f"column_{i + 1}" for i in range(df.shape[1])]

    cols, renamed = clean_column_names(list(df.columns))
    df.columns = cols
    df = df.astype("object")
    info.update(rows=int(df.shape[0]), columns=int(df.shape[1]), renamed_columns=renamed)
    return LoadResult(df=df.reset_index(drop=True), info=info)


def read_table_path(path: str | Path, names: list[str] | None = None) -> LoadResult:
    p = Path(path)
    return read_table(p.read_bytes(), p.name, names=names)
