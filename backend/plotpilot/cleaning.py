"""Type-aware automatic cleaning with a step log and undo.

The engine runs a fixed sequence of rules over the raw (all-text) table:

    1. placeholders   "?", "NA", "-" ... become missing
    2. whitespace     extra spaces are trimmed
    3. empty rows     rows with no values are removed
    4. types          each column gets a semantic type (profiling.py)
    5. formats        numbers stored as text, mixed date formats, ZIP leading zeros
    6. duplicates     exact duplicate rows removed; duplicate IDs flagged
    7. labels         spelling variants of the same category merged
    8. missing        filled with a method chosen from the column type
    9. outliers       flagged (never deleted) with a type-specific rule
   10. invalid        impossible values flagged
   11. cross-column   values that are only wrong in combination flagged

Every rule produces a Step with a stable key. A step that changes data is a
"fix"; one that only marks cells is a "flag"; a low-confidence fix is a
"suggest" and is only applied when the user accepts it. Undo works by
re-running the whole pipeline from the original file with that step's key
disabled, so the result is always reproducible from (file, config).
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .parallel import pmap
from .parsing import map_unique, parse_dates, parse_numbers
from .profiling import (ColumnProfile, TimeSeriesInfo, detect_time_series, detect_types,
                        profile_column, time_values, _YEAR_HINT, _ZIP_HINT)

PLACEHOLDERS = {"?", "na", "n/a", "#n/a", "nan", "null", "none", "-", "--", "missing", "unknown?", "(blank)"}
CATEGORIES = ["placeholders", "whitespace", "empty", "formats", "duplicates", "labels",
              "missing", "outliers", "invalid", "cross_column"]

_NONNEG = re.compile(r"(price|cost|sales|revenue|amount|quantity|qty|units|count|volume|age$|^age|population|"
                     r"weight|height|income|salary|deaths|measles|obs_count)", re.I)
_PERCENT = re.compile(r"(percent|pct|perc_|_perc|%|complete)", re.I)
_DISCOUNT = re.compile(r"discount", re.I)
_SPACES = re.compile(r"\s{2,}")
_PLAIN_NUMBER = re.compile(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?")
_STEP_LIKE = re.compile(r"(price|close|open|high|low|adj|level|balance|rate)", re.I)
_EMAIL = re.compile(r"e-?mail", re.I)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

US_STATES = {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware",
    "district of columbia", "florida", "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas",
    "kentucky", "louisiana", "maine", "maryland", "massachusetts", "michigan", "minnesota", "mississippi",
    "missouri", "montana", "nebraska", "nevada", "new hampshire", "new jersey", "new mexico", "new york",
    "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
    "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont", "virginia", "washington",
    "west virginia", "wisconsin", "wyoming", "puerto rico"}
US_STATE_CODES = {
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "dc", "fl", "ga", "hi", "id", "il", "in", "ia", "ks", "ky",
    "la", "me", "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh",
    "ok", "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "pr"}

# Pairs of columns that must keep an order: (pattern for A, pattern for B, description). A <= B.
CROSS_RULES = [
    (r"order", r"ship|deliver", "{b} is before {a}"),
    (r"start|begin|from|admi", r"end|finish|to$|until|discharg", "{b} is before {a}"),
    (r"(^|[^a-z])low($|[^a-z])", r"(^|[^a-z])high($|[^a-z])", "{b} is below {a}"),
    (r"(^|[^a-z])min", r"(^|[^a-z])max", "{a} is above {b}"),
    (r"infant", r"under.?five|under.?5", "{a} is greater than {b}"),
    (r"profit", r"sales|revenue", "{a} is greater than {b}"),
]

MISSING_METHODS = {
    "numeric": ["auto", "median", "mean", "group_median", "interpolate", "ffill", "bfill", "knn", "iterative", "none"],
    "categorical": ["auto", "mode", "unknown", "none"],
}


_DEMOGRAPHIC = re.compile(r"(sex|gender|race|ethnic|nationalit|native|citizen|religio|marital|"
                          r"country|origin|disabilit|orientation)", re.I)

@dataclass
class CleaningConfig:
    disabled: set = field(default_factory=set)          # step keys the user undid
    accepted: set = field(default_factory=set)          # suggestion keys the user accepted
    type_overrides: dict = field(default_factory=dict)  # column -> semantic type
    missing_methods: dict = field(default_factory=dict) # column -> fill method
    fill_limit: float = 0.30      # never fill a column with more than this share missing
    max_gap: int = 3              # longest run of missing time-series values that is filled
    iqr_k: float = 3.0            # Tukey fence for numeric outliers ("far out" values)
    hampel_window: int = 7        # rolling window for time-series outliers
    hampel_k: float = 3.0
    rare_share: float = 0.01      # rare-label threshold
    isolation_forest: bool = False
    today: str | None = None      # ISO date used for "future date" checks (tests set this)
    exclude_flagged: bool = False # leave flagged (unusual or invalid) numbers out of totals and averages
    weight: str | None = None     # a weight column (e.g. a survey weight): totals and averages are weighted
    parallel: bool = True         # run column-by-column work on all CPU cores for large files

    @classmethod
    def from_dict(cls, d: dict | None) -> "CleaningConfig":
        d = dict(d or {})
        for k in ("disabled", "accepted"):
            d[k] = set(d.get(k, []))
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})

    def to_dict(self) -> dict:
        d = asdict(self)
        d["disabled"] = sorted(self.disabled)
        d["accepted"] = sorted(self.accepted)
        return d


@dataclass
class Step:
    key: str
    category: str
    action: str          # fix | flag | suggest | info
    rule: str
    column: str | None
    reason: str
    cells: int
    enabled: bool = True
    params: dict = field(default_factory=dict)
    examples: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CleanResult:
    df: pd.DataFrame
    steps: list[Step]
    flags: pd.DataFrame          # row, column, category, rule, value, key
    profiles: list[ColumnProfile]
    types: dict
    time_series: TimeSeriesInfo
    quality: dict
    changed: dict                # column -> set of row labels changed by fixes
    filled: dict                 # column -> set of row labels filled
    config: CleaningConfig

    def summary(self) -> dict:
        applied = [s for s in self.steps if s.enabled and s.action == "fix"]
        return {
            "rows_before": int(self.quality.get("_rows_before", 0)),
            "rows_after": int(len(self.df)),
            "fixes_applied": len(applied),
            "cells_fixed": int(sum(s.cells for s in applied if s.category != "duplicates" and s.category != "empty")),
            "rows_removed": int(sum(s.cells for s in applied if s.category in ("duplicates", "empty"))),
            "cells_filled": int(sum(len(v) for v in self.filled.values())),
            "flags": int(len(self.flags)),
            "suggestions": len([s for s in self.steps if s.action == "suggest" and not s.enabled]),
        }


def _fmt(v):
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT:
        return None
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.strftime("%Y-%m-%d") if v.hour == 0 and v.minute == 0 else v.isoformat()
    if isinstance(v, (np.floating, float)):
        return float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    return str(v)


class Cleaner:
    def __init__(self, raw: pd.DataFrame, config: CleaningConfig):
        self.df = raw.copy()
        self.cfg = config
        self.steps: list[Step] = []
        self.flag_rows: list[dict] = []
        self.changed: dict[str, set] = {}
        self.filled: dict[str, set] = {}
        self.types: dict[str, tuple[str, str]] = {}
        self.ts = TimeSeriesInfo()
        self.today = pd.Timestamp(config.today) if config.today else pd.Timestamp(datetime.now().date())
        self._blank_cells = self._blank_cols = 0
        self._keys = None
        self.max_flag_share = 0.02  # outliers are rare by definition; wider fences if a rule flags more

    # ---------- bookkeeping ----------
    def fix(self, category, rule, column, reason, new: pd.Series, mask: pd.Series, params=None,
            suggest=False, key=None):
        mask = mask.reindex(self.df.index, fill_value=False).astype(bool)
        cells = int(mask.sum())
        if cells == 0:
            return False
        key = key or f"{category}:{rule}:{column}"
        if suggest:
            enabled = key in self.cfg.accepted
            action = "suggest"
        else:
            enabled = key not in self.cfg.disabled
            action = "fix"
        idx = list(self.df.index[mask][:5])
        examples = [{"row": int(i) + 1, "before": _fmt(self.df.at[i, column]), "after": _fmt(new.at[i])} for i in idx]
        if enabled:
            target = self.df[column]
            if target.dtype == object or pd.api.types.is_string_dtype(target):
                col = target.astype(object)
                col[mask] = new[mask].astype(object)
                self.df[column] = col
            else:
                self.df.loc[mask, column] = new[mask]
            self.changed.setdefault(column, set()).update(self.df.index[mask])
        self.steps.append(Step(key, category, action, rule, column, reason, cells, enabled, params or {}, examples))
        return enabled

    def drop_rows(self, category, rule, reason, mask: pd.Series, params=None):
        cells = int(mask.sum())
        if cells == 0:
            return
        key = f"{category}:{rule}:*"
        enabled = key not in self.cfg.disabled
        examples = [{"row": int(i) + 1, "before": "row removed", "after": None} for i in self.df.index[mask][:5]]
        if enabled:
            self.df = self.df.loc[~mask]
        self.steps.append(Step(key, category, "fix", rule, None, reason, cells, enabled, params or {}, examples))

    def flag(self, category, rule, column, reason, mask: pd.Series, params=None, values: pd.Series | None = None):
        mask = mask.reindex(self.df.index, fill_value=False).astype(bool)
        cells = int(mask.sum())
        if cells == 0:
            return
        key = f"{category}:{rule}:{column}"
        enabled = key not in self.cfg.disabled
        src = values if values is not None else (self.df[column] if column in self.df.columns else None)
        idx = self.df.index[mask]
        examples = [{"row": int(i) + 1, "value": _fmt(src.at[i]) if src is not None else None} for i in idx[:5]]
        if enabled:
            for i in idx:
                self.flag_rows.append({"row": int(i), "column": column, "category": category, "rule": rule,
                                       "value": _fmt(src.at[i]) if src is not None else None, "key": key})
        self.steps.append(Step(key, category, "flag", rule, column, reason, cells, enabled, params or {}, examples))

    def info(self, category, rule, column, reason, params=None):
        self.steps.append(Step(f"{category}:{rule}:{column}", category, "info", rule, column, reason, 0, True,
                               params or {}))

    def cols_of(self, *types):
        return [c for c, (t, _) in self.types.items() if t in types and c in self.df.columns]

    # ---------- 1-3: text-level clean-up ----------
    def placeholders(self):
        for col in self.df.columns:
            s = self.df[col]
            low = map_unique(s, lambda v: str(v).strip().lower())
            mask = low.isin(PLACEHOLDERS) | (low == "")
            mask &= s.notna()
            blank = mask & (low == "")
            ph = mask & (low != "")
            if blank.any():
                self.df.loc[blank, col] = np.nan
                self._blank_cells += int(blank.sum())
                self._blank_cols += 1
            if ph.any():
                found = sorted(set(s[ph].astype(str).str.strip()))[:5]
                self.fix("placeholders", "to_missing", col,
                         f"placeholder values {', '.join(repr(x) for x in found)} mean 'missing'",
                         pd.Series(np.nan, index=self.df.index, dtype=object), ph)
        if self._blank_cells:
            self.info("placeholders", "blank_cells", None,
                      f"{self._blank_cells} blank cells in {self._blank_cols} columns read as missing")

    def whitespace(self):
        for col in self.df.columns:
            s = self.df[col]
            nn = s.notna()
            stripped = s.where(~nn, map_unique(s, lambda v: _SPACES.sub(" ", str(v).strip())))
            mask = nn & (stripped.astype(str) != s.astype(str))
            self.fix("whitespace", "trim", col, "extra spaces removed", stripped, mask)

    def empty(self):
        mask = self.df.isna().all(axis=1)
        self.drop_rows("empty", "empty_rows", "rows with no values removed", mask)
        for col in self.df.columns:
            if self.df[col].isna().all():
                self.info("empty", "empty_column", col, "column has no values; it is kept but not charted")

    # ---------- 5: formats ----------
    def formats(self):
        for col in self.cols_of("numeric", "latitude", "longitude"):
            s = self.df[col]
            nums, _ = parse_numbers(s)
            nn = s.notna()
            plain = map_unique(s.astype(str), lambda v: bool(_PLAIN_NUMBER.fullmatch(v))).astype(bool)
            texty = nn & nums.notna() & ~plain
            if texty.any():
                ex = sorted(set(s[texty].astype(str)))[:3]
                self.fix("formats", "number_text", col,
                         f"numbers stored as text converted (e.g. {', '.join(repr(x) for x in ex)})", nums, texty)
            bad = nn & nums.isna()
            if bad.any():
                self.flag("invalid", "not_a_number", col, "value is not a number in a numeric column", bad,
                          values=s.copy())
                if self.fix("formats", "unreadable_number", col, "unreadable values in a numeric column set to missing",
                            pd.Series(np.nan, index=s.index), bad):
                    pass
            textual = self.df[col].dtype == object or pd.api.types.is_string_dtype(self.df[col])
            self.df[col] = parse_numbers(self.df[col])[0] if textual else self.df[col]

        for col in self.cols_of("datetime"):
            s = self.df[col]
            if _YEAR_HINT.match(col.strip()):
                self.df[col] = parse_numbers(s)[0]
                continue
            dates, _, det = parse_dates(s)
            nn = s.notna()
            used = det["formats"]
            if used:
                main = max(used, key=used.get)
                fmt_of = {}
                for v in pd.unique(s.dropna().astype(str).str.strip()):
                    for f in used:
                        try:
                            datetime.strptime(v, f)
                            fmt_of[v] = f
                            break
                        except ValueError:
                            continue
                other = nn & s.astype(str).str.strip().map(lambda v: fmt_of.get(v, main) != main)
                if other.any():
                    self.fix("formats", "date_format", col,
                             f"dates written in a different format standardized to the column's main format ({main})",
                             dates, other, params={"main_format": main, "day_first": det["day_first"]})
                if det["ambiguous"]:
                    self.info("formats", "ambiguous_dates", col,
                              "day and month could not be told apart; month-first was assumed",
                              {"assumed": "month-first"})
            bad = nn & dates.isna()
            if bad.any():
                self.flag("invalid", "impossible_date", col, "value is not a valid date (e.g. Feb 30)", bad,
                          values=s.copy())
            final = dates.copy()
            if used and f"formats:date_format:{col}" in self.cfg.disabled:
                final[other] = pd.NaT  # undo: values in the other format are not converted
            self.df[col] = final

        for col in self.cols_of("region"):
            if not _ZIP_HINT.search(col):
                continue
            s = self.df[col]
            short = s.notna() & s.astype(str).str.fullmatch(r"\d{3,4}")
            if short.any():
                self.fix("formats", "zip_leading_zero", col,
                         "ZIP codes that lost their leading zero padded to five digits",
                         s.astype(str).str.zfill(5), short)

    # ---------- 6: duplicates ----------
    def duplicates(self):
        dup = self.df.duplicated(keep="first")
        share = dup.mean() if len(dup) else 0
        if self.df.shape[1] >= 3 and share <= 0.3:
            self.drop_rows("duplicates", "exact_rows", "exact duplicate rows removed (first copy kept)", dup)
        else:
            # With only one or two columns, or when most rows repeat, repeats are normal, not errors
            self.flag("duplicates", "repeated_rows", None,
                      "repeated rows kept: the table has too few columns (or too many repeats) for them to be errors",
                      dup, values=pd.Series("row", index=self.df.index))
        for col in self.cols_of("identifier"):
            s = self.df[col]
            if s.nunique() / max(s.notna().sum(), 1) < 0.9:
                continue  # IDs that repeat by design (e.g. order lines)
            rep = s.notna() & s.duplicated(keep=False)
            if rep.any():
                self.flag("duplicates", "duplicate_id", col,
                          "same ID appears on rows with different data", rep)

    # ---------- 7: labels ----------
    @staticmethod
    def _norm(v: str) -> str:
        """Lower-case and drop spaces and light punctuation ('N.Y.' == 'ny'), but keep
        symbols that change meaning, such as '<=50K' vs '>50K'."""
        return re.sub(r"[\s.\-_'’,]", "", str(v).lower())

    @staticmethod
    def _edits(a: str, b: str) -> int:
        """Edit distance where swapping two neighboring characters counts as one edit
        (optimal string alignment); labels are short, so a simple table is fast enough."""
        if abs(len(a) - len(b)) > 3:
            return 99
        rows = [list(range(len(b) + 1))]
        for i, ca in enumerate(a, 1):
            cur = [i]
            for j, cb in enumerate(b, 1):
                d = min(rows[-1][j] + 1, cur[j - 1] + 1, rows[-1][j - 1] + (ca != cb))
                if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                    d = min(d, rows[-2][j - 2] + 1)
                cur.append(d)
            rows.append(cur)
        return rows[-1][-1]

    @staticmethod
    def _letter_swap(a: str, b: str) -> bool:
        """True if b is a with two neighboring letters swapped ('hsrgad' vs 'hsgrad').
        Swapped digits are not included: '12' and '21' are different numbers, not a typo."""
        if len(a) != len(b) or a == b:
            return False
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]]
                and a[diff[1]] == b[diff[0]] and a[diff[0]].isalpha() and a[diff[1]].isalpha())

    def labels(self):
        for col in self.cols_of("categorical", "region"):
            if _ZIP_HINT.search(col):
                continue
            s = self.df[col]
            if s.dropna().map(type).eq(str).mean() < 1 or s.nunique() > 500:
                continue
            counts = s.value_counts()
            # a) same label after ignoring case, spaces and punctuation
            groups: dict[str, list] = {}
            for v in counts.index:
                groups.setdefault(self._norm(v), []).append(v)
            mapping = {}
            for variants in groups.values():
                if len(variants) > 1:
                    canon = max(variants, key=lambda v: counts[v])
                    mapping.update({v: canon for v in variants if v != canon})
            if mapping:
                mask = s.isin(mapping)
                ex = list(mapping.items())[:3]
                self.fix("labels", "normalize", col,
                         "spelling variants merged: " + "; ".join(f"'{a}' -> '{b}'" for a, b in ex),
                         s.map(lambda v: mapping.get(v, v)), mask, params={"mapping": mapping})
            # b) likely typos of a much more common label
            s = self.df[col]
            counts = s.value_counts()
            labels = list(counts.index)
            norms = {v: self._norm(v) for v in labels}
            sure, maybe = {}, {}
            for rare in labels:
                rc = counts[rare]
                if len(norms[rare]) < 4:
                    continue
                for common in labels:
                    if common == rare or counts[common] < max(5, 20 * rc):
                        continue
                    a, b = norms[rare], norms[common]
                    nb = re.sub(r"\D", "", b)
                    if nb and re.sub(r"\D", "", a) != nb:
                        continue  # 'Store 15' vs 'Store 16': different numbers mean different things
                    r = difflib.SequenceMatcher(None, a, b).ratio()
                    if r < 0.8:
                        continue
                    e = self._edits(a, b)
                    allowed = 1 if len(a) < 7 else 2
                    if (r >= 0.85 and e <= allowed) or self._letter_swap(a, b):
                        sure[rare] = common
                        break
                    if e <= allowed + 1 and rare not in maybe:
                        maybe[rare] = common
            if sure:
                mask = s.isin(sure)
                self.fix("labels", "typo", col,
                         "rare labels merged into a near-identical common label: " +
                         "; ".join(f"'{a}' -> '{b}'" for a, b in list(sure.items())[:3]),
                         s.map(lambda v: sure.get(v, v)), mask, params={"mapping": sure})
            maybe = {k: v for k, v in maybe.items() if k not in sure}
            if maybe:
                s = self.df[col]
                self.fix("labels", "possible_typo", col,
                         "possible typos (accept to merge): " +
                         "; ".join(f"'{a}' -> '{b}'" for a, b in list(maybe.items())[:3]),
                         s.map(lambda v: maybe.get(v, v)), s.isin(maybe), params={"mapping": maybe}, suggest=True)
            # c) values outside a known list (U.S. states)
            if re.search(r"state", col, re.I):
                low = self.df[col].dropna().astype(str).str.strip().str.lower()
                known = US_STATES if low.str.len().mean() > 2.5 else US_STATE_CODES
                if len(low) and low.isin(known).mean() >= 0.9:
                    bad = self.df[col].notna() & ~self.df[col].astype(str).str.strip().str.lower().isin(known)
                    self.flag("invalid", "unknown_state", col, "not a U.S. state name or code", bad)

    # ---------- 8: missing values ----------
    def _group_column_for(self, col):
        """A categorical column that explains much of this measure's variation (eta squared >= 0.1)."""
        best, best_eta = None, 0.1
        y = self.df[col]
        if y.notna().sum() < 30:
            return None
        total = ((y - y.mean()) ** 2).sum()
        if total == 0:
            return None
        for g in self.cols_of("categorical", "region"):
            k = self.df[g].nunique()
            if not 2 <= k <= 30:
                continue
            grp = y.groupby(self.df[g])
            if grp.count().min() < 5:
                continue
            between = (grp.count() * (grp.mean() - y.mean()) ** 2).sum()
            eta = between / total
            if eta > 0.999:
                continue  # the group just restates the measure (e.g. education vs education-num)
            if eta > best_eta:
                best, best_eta = g, eta
        return best

    def _ts_order(self):
        if self._keys is not None and self._keys.index.equals(self.df.index):
            return self._keys
        t = time_values(self.ts.time_column, self.df[self.ts.time_column])
        keys = pd.DataFrame({"t": t}, index=self.df.index)
        keys["g"] = self.df[self.ts.group_column].astype(str) if self.ts.group_column else ""
        self._keys = keys
        return keys

    def _lag1_corr(self, col):
        """Correlation between each value and the previous one in the same series."""
        keys = self._ts_order().dropna(subset=["t"]).sort_values(["g", "t"])
        y = self.df.loc[keys.index, col].astype(float)
        prev = y.groupby(keys["g"]).shift(1)
        pair = pd.DataFrame({"y": y, "p": prev}).dropna()
        if len(pair) < 10 or pair["y"].std() == 0 or pair["p"].std() == 0:
            return None
        # Rank (Spearman) correlation: a few extreme values must not hide a strong year-to-year link
        return float(pair["y"].corr(pair["p"], method="spearman"))

    def _fill_ts(self, col, method):
        """Fill short gaps in a time series in time order, within each group."""
        keys = self._ts_order()
        y = self.df[col].astype(float)
        out = y.copy()
        filled = pd.Series(False, index=y.index)
        max_gap = int(self.cfg.max_gap)
        for _, g in keys.dropna(subset=["t"]).sort_values(["g", "t"]).groupby("g", sort=False):
            idx = g.index
            v = y.loc[idx].to_numpy()
            na = np.isnan(v)
            if not na.any() or na.all():
                continue
            x = g["t"].astype("int64").to_numpy() / 86400e9
            # run lengths of consecutive missing values
            i, n = 0, len(v)
            while i < n:
                if not na[i]:
                    i += 1
                    continue
                j = i
                while j < n and na[j]:
                    j += 1
                run = j - i
                has_prev, has_next = i > 0, j < n
                if run <= max_gap:
                    if method == "interpolate" and has_prev and has_next:
                        vals = np.interp(x[i:j], [x[i - 1], x[j]], [v[i - 1], v[j]])
                    elif method in ("ffill", "interpolate") and has_prev:
                        vals = np.full(run, v[i - 1])
                    elif method in ("bfill", "interpolate", "ffill") and has_next:
                        vals = np.full(run, v[j])
                    else:
                        vals = None
                    if vals is not None:
                        out.loc[idx[i:j]] = vals
                        filled.loc[idx[i:j]] = True
                i = j
        return out, filled

    def _fill_model(self, col, method):
        from sklearn.preprocessing import StandardScaler
        nums = [c for c in self.cols_of("numeric") if self.df[c].notna().mean() > 0.5]
        if col not in nums:
            nums.append(col)
        X = self.df[nums].astype(float)
        scaler = StandardScaler()
        Xs = scaler.fit_transform(X)
        if method == "knn":
            from sklearn.impute import KNNImputer
            imp = KNNImputer(n_neighbors=5)
        else:
            from sklearn.experimental import enable_iterative_imputer  # noqa: F401
            from sklearn.impute import IterativeImputer
            imp = IterativeImputer(max_iter=10, random_state=0)
        Xf = scaler.inverse_transform(imp.fit_transform(Xs))
        return pd.Series(Xf[:, nums.index(col)], index=self.df.index)

    def missing(self):
        n = len(self.df)
        ts_cols = set(self.cols_of("numeric")) if self.ts.is_time_series else set()
        for col in self.df.columns:
            t = self.types[col][0]
            s = self.df[col]
            na = s.isna()
            k = int(na.sum())
            if k == 0:
                continue
            share = k / max(n, 1)
            if t in ("datetime", "identifier", "text", "latitude", "longitude") or \
                    (t == "region" and _ZIP_HINT.search(col)):
                self.flag("missing", "left_empty", col,
                          f"missing {t} values are never invented; left empty", na)
                continue
            if share > self.cfg.fill_limit:
                self.flag("missing", "too_many_missing", col,
                          f"{share:.0%} missing is above the {self.cfg.fill_limit:.0%} limit; not filled", na)
                continue
            method = self.cfg.missing_methods.get(col, "auto")
            if t == "numeric":
                y = s.astype(float)
                group = None
                lag_note = ""
                if method == "auto" and col in ts_cols:
                    r1 = self._lag1_corr(col)
                    if r1 is not None and r1 < 0.5:
                        lag_note = (f" (consecutive values are only weakly related, lag-1 correlation {r1:.2f} by "
                                    "rank correlation, so neighbors would not be better guesses)")
                        ts_cols = ts_cols - {col}
                if method == "auto":
                    if col in ts_cols:
                        method = "ffill" if _STEP_LIKE.search(col) else "interpolate"
                    else:
                        group = self._group_column_for(col)
                        skew = y.skew()
                        method = "group_median" if group else ("median" if abs(skew) > 1 else "mean")
                elif method == "group_median":
                    group = self._group_column_for(col)
                if method == "none":
                    self.flag("missing", "left_empty", col, "filling turned off for this column", na)
                    continue
                if method in ("interpolate", "ffill", "bfill"):
                    if not self.ts.is_time_series:
                        method = "median"
                    else:
                        new, filled = self._fill_ts(col, method)
                        left = na & ~filled
                        how = {"interpolate": "the average of the neighboring values (linear interpolation)",
                               "ffill": "the last known value (forward fill)",
                               "bfill": "the next known value (backward fill)"}[method]
                        grp = f" within each {self.ts.group_column}" if self.ts.group_column else ""
                        self.fix("missing", method, col,
                                 f"short gaps (up to {self.cfg.max_gap} in a row) filled with {how}, in "
                                 f"{self.ts.time_column} order{grp}", new, filled,
                                 params={"method": method, "max_gap": self.cfg.max_gap}, key=f"missing:fill:{col}")
                        self._record_fill(col, filled)
                        if left.any():
                            self.flag("missing", "long_gap", col,
                                      f"gaps longer than {self.cfg.max_gap} values (or with no neighbor) left empty",
                                      left)
                        continue
                if method in ("knn", "iterative"):
                    new = self._fill_model(col, method)
                    reason = ("predicted from the 5 most similar rows (KNN imputation)" if method == "knn" else
                              "predicted from the other numeric columns (iterative imputation)")
                elif method == "group_median" and group:
                    med = y.groupby(self.df[group]).transform("median")
                    new = med.fillna(y.median())
                    reason = f"filled with the median of its '{group}' group"
                elif method == "mean":
                    new = pd.Series(y.mean(), index=y.index)
                    reason = "filled with the mean (values are roughly symmetric)"
                else:
                    method = "median"
                    new = pd.Series(y.median(), index=y.index)
                    reason = "filled with the median (values are skewed)"
                reason += lag_note
                mask = na & new.notna()
                self.fix("missing", method, col, reason, new, mask, params={"method": method},
                         key=f"missing:fill:{col}")
                self._record_fill(col, mask)
            elif t in ("categorical", "region"):
                if method == "none":
                    self.flag("missing", "left_empty", col, "filling turned off for this column", na)
                    continue
                sensitive = t == "region" or _DEMOGRAPHIC.search(col)
                if method == "auto":
                    # places and people's characteristics (sex, race, country of origin ...) are never guessed
                    # from the most common label: that would add the missing people to the largest group
                    method = "unknown" if sensitive or share > 0.05 else "mode"
                if method == "mode":
                    new = pd.Series(s.mode().iloc[0], index=s.index)
                    reason = "filled with the most frequent label (few values missing)"
                elif sensitive:
                    new = pd.Series("Unknown", index=s.index)
                    reason = ("filled with 'Unknown': a place or a personal characteristic is never guessed from "
                              "the most common label")
                else:
                    new = pd.Series("Unknown", index=s.index)
                    reason = "filled with 'Unknown' so the label distribution is not distorted"
                self.fix("missing", method, col, reason, new, na, params={"method": method},
                         key=f"missing:fill:{col}")
                self._record_fill(col, na)

    def _record_fill(self, col, mask):
        if f"missing:fill:{col}" in self.cfg.disabled:
            return
        self.filled.setdefault(col, set()).update(self.df.index[mask.reindex(self.df.index, fill_value=False)])

    # ---------- 9: outliers ----------
    def outliers(self):
        cfg = self.cfg
        orig = lambda col: self.df[col].astype(float).where(
            ~self.df.index.isin(list(self.filled.get(col, set()))))
        ts_cols = set(self.cols_of("numeric")) if self.ts.is_time_series else set()
        for col in self.cols_of("numeric"):
            y = orig(col)
            if y.notna().sum() < 10:
                continue
            # A series that is zero most of the time (daily rainfall, sales of a slow item) jumps whenever
            # it is not zero; those values are checked with the fence on the non-zero values below instead.
            if col in ts_cols and float((y.dropna() == 0).mean()) <= 0.5:
                keys = self._ts_order()
                dev = pd.Series(0.0, index=y.index)
                for _, g in keys.dropna(subset=["t"]).sort_values(["g", "t"]).groupby("g", sort=False):
                    v = y.loc[g.index]
                    if v.notna().sum() < 5:
                        continue
                    med = v.rolling(cfg.hampel_window, center=True, min_periods=3).median()
                    mad = (v - med).abs().rolling(cfg.hampel_window, center=True, min_periods=3).median()
                    scale = 1.4826 * mad
                    floor = 0.01 * v.abs().median() + 1e-9
                    dev.loc[g.index] = (v - med).abs() / scale.clip(lower=floor)
                k = cfg.hampel_k
                while (dev > k).sum() > self.max_flag_share * y.notna().sum() and k < cfg.hampel_k * 16:
                    k *= 2
                widened = f"; fence widened to {k:g} because the series is very jumpy" if k != cfg.hampel_k else ""
                self.flag("outliers", "local_spike", col,
                          f"value far from its neighbors in time (more than {k:g} robust deviations from "
                          f"the rolling median of {cfg.hampel_window} points){widened}", dev > k,
                          params={"window": cfg.hampel_window, "k": k})
                continue
            v = y
            log = bool(v.min() >= 0 and v.skew() > 1)
            vt = np.log1p(v) if log else v
            group = self._group_column_for(col)
            dist, checked = self._spread_distance(vt, self.df[group] if group else None)
            if not checked and group:
                group = None
                dist, checked = self._spread_distance(vt, None)
            zero_inflated = False
            if checked and float((v.dropna() == 0).mean()) > 0.5:
                checked = False   # mostly zeros (daily rainfall): judge the other values among themselves
            if not checked:
                # Mostly one value (e.g. capital-gain is 0 for most people): check only the other values
                mode = v.mode().iloc[0]
                rest = v[(v != mode) & v.notna()]
                if len(rest) >= 20:
                    rlog = bool(rest.min() >= 0 and rest.skew() > 1)
                    dist, checked = self._spread_distance(np.log1p(rest) if rlog else rest, None)
                    dist = dist.reindex(v.index, fill_value=0.0)
                    zero_inflated, log = checked, rlog
            if not checked:
                self.info("outliers", "not_checked", col,
                          "most values are identical and the rest are too few to check")
                continue
            k = cfg.iqr_k
            while (dist > k).sum() > self.max_flag_share * v.notna().sum() and k < cfg.iqr_k * 16:
                k *= 2
            parts = ["outside", f"{k:g} x IQR beyond the middle half of the values"]
            if log:
                parts.append("on a log scale (values are skewed)")
            if group:
                parts.append(f"within each '{group}'")
            if zero_inflated:
                parts.append(f"(checked among the values other than the most common one, {fmt_num(v.mode().iloc[0])})")
            reason = " ".join(parts)
            if k != cfg.iqr_k:
                reason += f"; fence widened from {cfg.iqr_k:g} because many values sit outside a narrow middle"
            self.flag("outliers", "iqr", col, reason, dist > k,
                      params={"k": k, "log_scale": log, "group": group})

        for col in self.cols_of("categorical", "region"):
            s = self.df[col]
            n = s.notna().sum()
            if n < 200 or s.nunique() > 200 or s.nunique() < 3:
                continue
            counts = s.value_counts()
            low = s.dropna().astype(str).str.strip().str.lower()
            if re.search(r"state", col, re.I) and (low.isin(US_STATES) | low.isin(US_STATE_CODES)).mean() >= 0.9:
                continue  # valid names from a known list are not typos
            if counts.median() < 30:
                continue  # many labels are naturally small, so a small count is not suspicious
            rare = counts[(counts / n < cfg.rare_share) & (counts <= 3)]
            # a rare label is only suspicious when it is close to a common one ('Calfornia' next to
            # 'California'); a real but rare value, such as a small country, is not an error
            common = [self._norm(c) for c in counts[counts >= max(5, cfg.rare_share * n)].index]
            rare = rare[[any(self._edits(self._norm(r), c) <= 2 for c in common) for r in rare.index]]
            if len(rare):
                self.flag("outliers", "rare_label", col,
                          f"label appears in under {cfg.rare_share:.0%} of rows, only a few times, and is one or two "
                          f"letters away from a common label; possible typo",
                          s.isin(rare.index))

        for col in self.cols_of("datetime"):
            if _YEAR_HINT.match(col.strip()):
                yrs = self.df[col].astype(float)
            else:
                yrs = pd.to_datetime(self.df[col], errors="coerce").dt.year.astype(float)
            p = yrs.dropna()
            if len(p) < 10:
                continue
            q1, q3 = p.quantile(0.25), p.quantile(0.75)
            iqr = max(q3 - q1, 1)
            self.flag("outliers", "far_year", col, "year far outside the rest of the column",
                      (yrs < q1 - 3 * iqr) | (yrs > q3 + 3 * iqr))

        lat, lon = self.cols_of("latitude"), self.cols_of("longitude")
        if lat and lon:
            la, lo = self.df[lat[0]].astype(float), self.df[lon[0]].astype(float)
            ok = la.between(-90, 90) & lo.between(-180, 180)
            d = np.sqrt((la - la[ok].median()) ** 2 + (lo - lo[ok].median()) ** 2)
            dd = d[ok].dropna()
            if len(dd) >= 10:
                q1, q3 = dd.quantile(0.25), dd.quantile(0.75)
                far = ok & (d > max(q3 + 3 * (q3 - q1), 1.0))
                self.flag("outliers", "far_point", lat[0], "location far from all other points", far)

        if cfg.isolation_forest:
            from sklearn.ensemble import IsolationForest
            nums = [c for c in self.cols_of("numeric") if self.df[c].notna().mean() > 0.5]
            if len(nums) >= 2 and len(self.df) >= 50:
                X = self.df[nums].astype(float)
                X = (X.fillna(X.median()) - X.mean()) / X.std().replace(0, 1)
                pred = IsolationForest(contamination=0.01, random_state=0).fit_predict(X)
                self.flag("outliers", "isolation_forest", "(row)",
                          "unusual combination of values across numeric columns (Isolation Forest)",
                          pd.Series(pred == -1, index=self.df.index),
                          values=pd.Series("row", index=self.df.index))

    @staticmethod
    def _spread_distance(v: pd.Series, groups: pd.Series | None):
        """Distance of each value beyond the middle half, in IQRs (MAD-based if IQR is 0)."""
        dist = pd.Series(0.0, index=v.index)
        parts = [v] if groups is None else [v[groups == g] for g in groups.dropna().unique()]
        checked = False
        for part in parts:
            p = part.dropna()
            if len(p) < 8:
                continue
            q1, q3 = p.quantile(0.25), p.quantile(0.75)
            iqr = q3 - q1
            if iqr > 0:
                dist.loc[p.index] = np.maximum(q1 - p, p - q3).clip(lower=0) / iqr
                checked = True
            else:
                med = p.median()
                mad = (p - med).abs().median()
                if mad > 0:
                    # modified z-score of 3.5 corresponds to roughly 2.6 IQRs for normal data
                    dist.loc[p.index] = (0.6745 * (p - med).abs() / mad) * (3.0 / 3.5)
                    checked = True
        return dist, checked

    # ---------- 10: invalid values ----------
    def invalid(self):
        for col in self.cols_of("numeric"):
            y = self.df[col].astype(float)
            v = y.dropna()
            if v.empty:
                continue
            if _NONNEG.search(col) and (v >= 0).mean() >= 0.95:
                self.flag("invalid", "negative", col, "negative value where only zero or more makes sense", y < 0)
            if _DISCOUNT.search(col):
                top = 1.0 if (v <= 1).mean() >= 0.95 else 100.0
                self.flag("invalid", "discount_range", col,
                          f"discount outside 0 to {top:g}", (y < 0) | (y > top))
            elif _PERCENT.search(col) and v.between(0, 100).mean() >= 0.95:
                self.flag("invalid", "percent_range", col, "percentage outside 0 to 100",
                          (y < 0) | (y > 100))
        for col in self.cols_of("latitude"):
            y = self.df[col].astype(float)
            self.flag("invalid", "lat_range", col, "latitude outside -90 to 90", (y < -90) | (y > 90))
        for col in self.cols_of("longitude"):
            y = self.df[col].astype(float)
            self.flag("invalid", "lon_range", col, "longitude outside -180 to 180", (y < -180) | (y > 180))
        lat, lon = self.cols_of("latitude"), self.cols_of("longitude")
        if lat and lon:
            la, lo = self.df[lat[0]].astype(float), self.df[lon[0]].astype(float)
            self.flag("invalid", "swapped_coords", lat[0], "latitude and longitude appear to be swapped",
                      (la.abs() > 90) & (la.abs() <= 180) & (lo.abs() <= 90))
            self.flag("invalid", "zero_point", lat[0], "location is exactly (0, 0), usually a placeholder",
                      (la == 0) & (lo == 0))
        for col in self.cols_of("region"):
            if _ZIP_HINT.search(col):
                s = self.df[col]
                if s.dropna().astype(str).str.fullmatch(r"\d{5}(-\d{4})?").mean() >= 0.8:
                    self.flag("invalid", "zip_format", col, "ZIP code is not five digits (or ZIP+4)",
                              s.notna() & ~s.astype(str).str.fullmatch(r"\d{5}(-\d{4})?"))
        for col in self.cols_of("datetime"):
            if _YEAR_HINT.match(col.strip()):
                fut = self.df[col].astype(float) > self.today.year
            else:
                fut = pd.to_datetime(self.df[col], errors="coerce") > self.today + timedelta(days=1)
            self.flag("invalid", "future_date", col, "date is in the future", fut)
        for col in self.df.columns:
            if _EMAIL.search(col) and self.types[col][0] in ("text", "identifier", "categorical"):
                s = self.df[col]
                self.flag("invalid", "email_format", col, "not a valid e-mail address",
                          s.notna() & ~s.astype(str).str.match(_EMAIL_RE))
        if self.ts.is_time_series:
            keys = self._ts_order()
            dup = keys.dropna(subset=["t"]).duplicated(keep=False).reindex(self.df.index, fill_value=False)
            self.flag("invalid", "duplicate_timestamp", self.ts.time_column,
                      "the same time point appears twice" + (f" for one {self.ts.group_column}"
                                                              if self.ts.group_column else ""), dup)

    # ---------- 11: cross-column ----------
    def cross_column(self):
        dates = self.cols_of("datetime")
        nums = self.cols_of("numeric")
        for pa, pb, desc in CROSS_RULES:
            for pool in (dates, nums):
                A = [c for c in pool if re.search(pa, c, re.I)]
                B = [c for c in pool if re.search(pb, c, re.I)]
                for a in A:
                    for b in B:
                        if a == b:
                            continue
                        if pool is dates:
                            va = pd.to_datetime(self.df[a], errors="coerce")
                            vb = pd.to_datetime(self.df[b], errors="coerce")
                        else:
                            va, vb = self.df[a].astype(float), self.df[b].astype(float)
                        bad = va.notna() & vb.notna() & (va > vb)
                        if pa == "profit":
                            bad &= vb > 0
                        self.flag("cross_column", f"order:{a}|{b}", b, desc.format(a=a, b=b), bad,
                                  values=self.df[b])

    # ---------- run ----------
    def run(self) -> CleanResult:
        rows_before = len(self.df)
        self.placeholders()
        self.whitespace()
        self.empty()
        self.types = detect_types(self.df, self.cfg.type_overrides, self.cfg.parallel)
        self.formats()
        self.ts = detect_time_series(self.df, self.types)
        self.duplicates()
        self.labels()
        self.missing()
        self.outliers()
        self.invalid()
        self.cross_column()

        flags = pd.DataFrame(self.flag_rows, columns=["row", "column", "category", "rule", "value", "key"])
        cols = list(self.df.columns)
        profiles = pmap(_profile_cleaned, cols, [self.df[c] for c in cols], [self.types[c][0] for c in cols],
                        [self.types[c][1] for c in cols], enabled=self.cfg.parallel, cells=self.df.size)
        quality = column_quality(self.df, self.filled, flags)
        quality["_rows_before"] = rows_before
        return CleanResult(self.df, self.steps, flags, profiles, self.types, self.ts, quality,
                           self.changed, self.filled, self.cfg)


def _profile_cleaned(col: str, s: pd.Series, semantic_type: str, reason: str):
    """Profile of one cleaned column (module level, so worker processes can run it)."""
    return profile_column(col, map_unique(s.astype(object), _fmt), semantic_type, reason)


def fmt_num(x) -> str:
    return f"{x:g}" if isinstance(x, (int, float, np.floating, np.integer)) else str(x)


def column_quality(df: pd.DataFrame, filled: dict, flags: pd.DataFrame) -> dict:
    """Per-column reliability used later by quality-aware chart selection.

    score = 1 - (filled + flagged + still missing) / rows, clipped to [0, 1].
    """
    n = max(len(df), 1)
    out = {}
    for col in df.columns:
        f = len(filled.get(col, set()) & set(df.index))
        fl = int(flags.loc[flags["column"] == col, "row"].nunique()) if len(flags) else 0
        miss = int(df[col].isna().sum())
        score = max(0.0, 1 - (f + fl + miss) / n)
        out[col] = {"filled": f, "flagged": fl, "missing": miss, "filled_pct": round(100 * f / n, 2),
                    "score": round(score, 3)}
    return out


def clean(raw: pd.DataFrame, config: dict | CleaningConfig | None = None) -> CleanResult:
    cfg = config if isinstance(config, CleaningConfig) else CleaningConfig.from_dict(config)
    return Cleaner(raw, cfg).run()


def to_export_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Typed result -> a frame that writes cleanly to CSV (whole numbers without '.0', dates as ISO)."""
    out = df.copy().reset_index(drop=True)
    for col in out.columns:
        s = out[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            has_time = ((s.dt.hour != 0) | (s.dt.minute != 0)).any()
            out[col] = s.dt.strftime("%Y-%m-%d %H:%M:%S" if has_time else "%Y-%m-%d")
        elif pd.api.types.is_float_dtype(s):
            v = s.dropna()
            if len(v) and (v % 1 == 0).all() and v.abs().max() < 1e15:
                out[col] = s.astype("Int64")
    return out


def json_safe(obj):
    """Replace NaN / infinity (not valid JSON) with None, recursively."""
    if isinstance(obj, dict):
        return {k: json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    if isinstance(obj, (float, np.floating)):
        return None if not np.isfinite(obj) else float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if obj is pd.NaT:
        return None
    return obj


def report(result: CleanResult, dataset_info: dict | None = None, preview_rows: int = 50) -> dict:
    """JSON-ready cleaning report for the API and for download."""
    flags = result.flags
    by_cat = flags.groupby("category").size().to_dict() if len(flags) else {}
    exp = to_export_frame(result.df.head(preview_rows))
    idx = list(result.df.index[:preview_rows])
    changed = {c: [idx.index(i) for i in rows if i in idx] for c, rows in result.changed.items()}
    filled = {c: [idx.index(i) for i in rows if i in idx] for c, rows in result.filled.items()}
    flagged: dict = {}
    if len(flags):
        for (c, i) in zip(flags["column"], flags["row"]):
            if i in idx:
                flagged.setdefault(c, set()).add(idx.index(i))
    preview = {
        "columns": list(exp.columns),
        "rows": [[_fmt(v) if not pd.isna(v) else None for v in r] for r in exp.astype(object).itertuples(index=False)],
        "row_numbers": [int(i) + 1 for i in idx],
        "changed": changed, "filled": filled, "flagged": {c: sorted(v) for c, v in flagged.items()},
    }
    return json_safe({
        "dataset": dataset_info or {},
        "summary": result.summary(),
        "time_series": result.time_series.to_dict(),
        "steps": [s.to_dict() for s in result.steps],
        "flags_by_category": {k: int(v) for k, v in by_cat.items()},
        "flags_sample": flags.head(200).assign(row=lambda d: d["row"] + 1).to_dict("records") if len(flags) else [],
        "profiles": [p.to_dict() for p in result.profiles],
        "quality": {k: v for k, v in result.quality.items() if not k.startswith("_")},
        "config": result.config.to_dict(),
        "preview": preview,
    })


def export_script(filename: str, config: CleaningConfig, names: list[str] | None = None) -> str:
    """A Python script that repeats the same cleaning on the original file."""
    cfg = config.to_dict()
    return f'''"""Cleaning script generated by PlotPilot.

Re-runs exactly the cleaning shown in the PlotPilot report on the original file.
Requires the plotpilot package (pip install -e backend) next to this script.
"""
from plotpilot.loaders import read_table_path
from plotpilot.cleaning import clean, to_export_frame

SOURCE = {filename!r}
CONFIG = {cfg!r}
NAMES = {names!r}

raw = read_table_path(SOURCE, names=NAMES).df
result = clean(raw, CONFIG)
to_export_frame(result.df).to_csv(SOURCE.rsplit(".", 1)[0] + "_cleaned.csv", index=False)
print(result.summary())
'''
