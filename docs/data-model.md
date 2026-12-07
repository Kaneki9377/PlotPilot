# Data model

PlotPilot keeps the original file unchanged and stores only *settings*. Every cleaned result, report and download is recomputed from (original file, settings), which is what makes undo exact and the exported script reproducible.

## Stored (SQLite, `backend/data/plotpilot.db`)

```mermaid
erDiagram
    DATASETS ||--o| CLEANING_RUNS : "has current settings"
    GOOGLE_TOKENS ||--o{ DATASETS : "same browser session"
    DATASETS {
        text id PK
        text session_id "browser session cookie"
        text name "original file name"
        text source "upload | google_drive"
        text drive_file_id "if imported from Drive"
        text created_at
        int n_rows
        int n_cols
        text file_path "original bytes on disk"
        json load_info "encoding, delimiter, header, renamed columns, supplied names"
    }
    CLEANING_RUNS {
        text dataset_id PK, FK
        json config "disabled steps, accepted suggestions, type overrides, fill methods, limits"
        text updated_at
    }
    GOOGLE_TOKENS {
        text session_id PK
        json token "OAuth access + refresh token (drive.file scope)"
        text updated_at
    }
    OAUTH_STATES {
        text state PK
        text session_id
        text code_verifier "PKCE"
        text created_at
    }
```

## Computed (in memory, cached per dataset and settings)

| Object | Fields | Used for |
|---|---|---|
| `ColumnProfile` | name, semantic type + reason, count, missing, unique, stats (min/max/mean/median/std/skew or date range), top values | profile table; choosing rules |
| `TimeSeriesInfo` | is_time_series, time column, group column, frequency, business-days-only | time-ordered filling and outlier checks |
| `Step` | key (stable, e.g. `missing:fill:GDP`), category, action (fix / flag / suggest / info), rule, column, reason, cells, enabled, params, examples | cleaning report, undo/redo |
| `Flag` | row, column, category, rule, value, step key | flags download; preview highlighting |
| `quality[column]` | filled, flagged, still missing, reliability score | quality-aware chart selection |
| `Insight` | id (e.g. `trend:Sales`), kind, columns, score 0-1, title, text, details | chart scores, titles and captions |
| chart parameters | type, x, y, color, size, parent, cols, agg, top, gran, filter, period | every chart; swapping and drilling send new parameters |
| chart spec | id, params, type, section, title, subtitle, caption, explanation, warnings, reliability, data, meta (axis titles, click and drill targets, control options), alternatives | what the browser draws |
| dashboard | template, section order, KPI cards, charts | Dashboard mode; kept in the browser while editing |

## Settings (`CleaningConfig`)

| Field | Default | Meaning |
|---|---|---|
| `disabled` | [] | step keys the user undid (or flag steps hidden) |
| `accepted` | [] | suggestions the user accepted |
| `type_overrides` | {} | column → semantic type set by the user |
| `missing_methods` | {} | column → fill method (auto, median, mean, group_median, interpolate, ffill, bfill, knn, iterative, mode, unknown, none) |
| `fill_limit` | 0.30 | never fill a column with more than this share missing |
| `max_gap` | 3 | longest run of missing time-series values that is filled |
| `iqr_k` / `hampel_k` | 3 / 3 | starting outlier fences (widened if more than 2% would be flagged) |
| `isolation_forest` | false | also flag unusual combinations of values |
