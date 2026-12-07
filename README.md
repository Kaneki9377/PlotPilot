# PlotPilot

PlotPilot turns a raw table (CSV, Excel or Google Sheet) into a cleaned dataset, recommended charts, or an interactive dashboard, without writing code.

**Status (Week 7, final):** all three modes work. **Dashboard** (default) cleans and analyzes the data and builds an interactive dashboard; **Recommend charts** shows the top 10 charts with the rule that chose each one; **Clean only** returns the cleaned data and the cleaning report. Week 7 evaluated PlotPilot, fixed what the evaluation found, added weights, a switch to leave flagged values out of totals, parallel processing for large files, personal-data warnings and "Delete my data", and a version that runs entirely in the browser on GitHub Pages (see `WEEK7_CHANGES.md`).

## Start here

**Try it:** https://kaneki9377.github.io/PlotPilot/ (runs in the browser; nothing to install, nothing uploaded)

| To see | Open |
|---|---|
| How the app works, stage by stage | `backend/plotpilot/` (Python): `profiling.py` (column types), `cleaning.py`, `analysis.py`, `charts.py` (chart scoring and the quality adjustment), `dashboard.py`; `main.py` is the web API |
| The user interface | `frontend/src/` (React): `App.jsx` and `components/` |
| How it runs on GitHub Pages without a server | `backend/plotpilot/browser.py`, `frontend/public/pyworker.js`, `.github/workflows/pages.yml`, `DEPLOY.md` |
| Tests (137) | `backend/tests/` |
| How the report's numbers were produced | `backend/scripts/` (evaluation scripts) and `results/` (their output) |
| What changed in Weeks 6 and 7 | `WEEK6_CHANGES.md`, `WEEK7_CHANGES.md` |
| Data and the human-evaluation kit | `datasets/`, `evaluation/` |

About half of the files were written for the project (Python and React code, tests, scripts and notes); the
rest are public datasets, files produced by the evaluation scripts (`results/`, `evaluation/`), screenshots
(`docs/`) and map outlines (`frontend/public/topojson/`).

**Two ways to use it**

- **In the browser, no install:** the GitHub Pages site runs PlotPilot's Python code inside the page with [Pyodide](https://github.com/pyodide/pyodide) (Python compiled to WebAssembly). The file you open is never uploaded anywhere. Google Drive is not available there.
- **With the Python server:** on your computer (below) or in GitHub Codespaces (`DEPLOY.md`). Fastest, uses all processor cores for large files, and supports Google Drive.

## Project layout

```
backend/
  plotpilot/
    loaders.py      read CSV / Excel: encoding, delimiter, header detection, column names
    parsing.py      numbers written as text ("$1,200", "45%") and dates in mixed formats
    profiling.py    column profiles, semantic types, time-series and group detection
    cleaning.py     the cleaning engine: rules, step log, undo, quality scores, report, script export
    analysis.py     stage 4: column roles, insights (trends, correlations, group differences, shares, distributions)
    charts.py       stage 5: chart library, candidate charts, scoring, quality-aware adjustment, chart data
    dashboard.py    stage 6: layout templates, chart selection with a diversity rule, KPI cards, detail panels
    geo.py          recognizes U.S. states and countries so a column can be drawn on a map
    parallel.py     column-by-column work (type detection, profiling) on all processor cores for large files
    browser.py      runs the same FastAPI app inside the browser (Pyodide) for the GitHub Pages version
    evaluation.py   error injection (with answer key) and scoring
    storage.py      SQLite metadata + original files on disk
    drive.py        Google Drive: OAuth (drive.file scope), Picker support, import, save-back
    main.py         FastAPI web API
  scripts/
    inject_errors.py       corrupt a dataset with known errors and save the answer key
    evaluate_cleaning.py   score the cleaning on all test datasets
    dashboard_check.py     run Dashboard mode through the API on any files and exercise every interaction
    scale_test.py          time each stage on copies of Superstore from 10,000 to 1,000,000 rows
    make_evaluation_kit.py build the labeling sheet and chart lists in evaluation/
    evaluate_types.py      type detection accuracy against hand labels
    evaluate_charts.py     chart-selection hit rate from the raters' picks
    evaluate_quality.py    misleading charts with and without the quality-aware adjustment
    summarize_ratings.py   dashboard ratings and SUS scores
    build_browser.py       adds Pyodide and the Python code to a static build (GitHub Pages)
  requirements-browser.txt pure-Python libraries added to the browser version
  tests/            pytest suite (136 tests)
frontend/           React + Vite single-page app; charts drawn with Plotly.js
  src/figures.js    turns a chart from the server into a Plotly figure (colors, number format, tooltips)
  src/export.js     standalone HTML export of a dashboard
  src/api.js        API calls: to the server, or to the in-browser Python worker (VITE_BROWSER=1)
  public/pyworker.js  background worker that starts Pyodide and runs the Python back end in the browser
  src/components/   Dashboard, Recommend, ChartCard, DetailsPanel, KpiCards, Presentation, ...
  public/topojson/  map outlines (from sane-topojson, MIT) so maps work without the Plotly CDN
datasets/           the four test datasets, extra/ (seven more) and holdout/ (two kept for the evaluation)
evaluation/         evaluation kit: labeling sheet, chart lists for raters, rating forms, usability study
results/            evaluation output (evaluation.json, scale_test.json, quality.json, dashboard_check.json)
.github/workflows/pages.yml   builds the browser version and publishes it to GitHub Pages on every push
.devcontainer/      GitHub Codespaces set-up for the full server version
DEPLOY.md           how the GitHub Pages, Codespaces and laptop versions are set up
docs/               wireframes, data model, screenshots
```

## Run it

Requirements: Python 3.11+ and Node 18+.

```bash
# backend
cd backend
pip install -r requirements.txt
uvicorn plotpilot.main:app --reload --port 8000

# frontend (second terminal)
cd frontend
npm install
npm run dev          # open http://localhost:5173
```

For a single server, run `npm run build` in `frontend/`; the backend then serves the built app at http://localhost:8000. To put it online, see `DEPLOY.md`.

To try the browser version locally: build it with `VITE_BROWSER=1 npm run build` in `frontend/`, add the Python side with `python scripts/build_browser.py --pyodide <unpacked Pyodide release> --dist ../frontend/dist` in `backend/`, and serve `frontend/dist` with any static web server (for example `python -m http.server` inside it).

## Tests and evaluation

```bash
cd backend
pytest                                    # 136 unit and API tests
python scripts/scale_test.py --files ../datasets/big/superstore_1000000.csv --compare-cores   # one core vs all cores
python scripts/dashboard_check.py ../datasets/*.csv ../datasets/extra/*.csv   # end-to-end Dashboard mode
python scripts/scale_test.py --out ../results/scale_test.json                 # 10,000 to 1,000,000 rows
python scripts/evaluate_cleaning.py --data ../datasets --out ../results
python scripts/inject_errors.py ../datasets/superstore.csv --out ../out   # corrupted copy + answer key
```

The evaluation injects missing values, numbers stored as text, mixed date formats, misspelled labels, outliers, impossible negatives and duplicate rows into each dataset, cleans the result, and scores each error type against the answer key. It also compares the fill methods (median, mean, group median, KNN, interpolation, forward fill) by how close they get to the removed values. The Census file has no header row, so the script supplies its column names.

## How cleaning works

The engine runs these steps in order. "Fix" steps change data and can be undone; "flag" steps only mark cells; "suggestions" are applied only when the user accepts them.

| Step | What happens |
|---|---|
| Placeholders | `?`, `NA`, `N/A`, `-`, `null` become missing |
| Whitespace, empty rows | trimmed / removed |
| Types | each column becomes numeric, categorical, date/time, latitude, longitude, place, ID or text; the table is checked for a time series (regular time steps, optionally one series per group such as country or station) |
| Formats | numbers stored as text converted; mixed date formats standardized (day-first vs month-first decided from the column); ZIP codes regain lost leading zeros |
| Duplicates | exact duplicate rows removed (only when rows have 3+ columns and repeats are uncommon); duplicate IDs flagged |
| Labels | spelling variants merged ("N.Y." = "ny"); likely typos merged when rare and within 1 or 2 letters of a common label; borderline cases become suggestions; unknown U.S. states flagged |
| Missing values | method chosen from the column type (below); never more than 30% of a column; dates, IDs, text and coordinates are never invented |
| Outliers | flagged only: rolling-median (Hampel) check for time series, IQR on a log scale for skewed values, per group when a category explains the values, non-zero values only for mostly-zero columns, rare labels, far-away points; fences widen if a rule would flag more than 2% of a column |
| Invalid values | negatives where impossible, percentages outside 0 to 100, discounts above 100%, coordinates out of range / swapped / (0,0), bad ZIP codes, future dates, impossible dates, duplicate timestamps, bad e-mails |
| Cross-column | ship date before order date, end before start, high below low, min above max, profit above sales, infant deaths above under-five deaths |

Missing-value methods:

| Column | Default | Alternatives |
|---|---|---|
| Time series (values related to their neighbors) | interpolation between neighbors, or forward fill for price-like columns; short gaps only (≤ 3), within each group, in time order | backward fill, median, mean, KNN, iterative |
| Time series (neighbors unrelated, rank correlation < 0.5) | median / mean | any |
| Numeric | group median if a category explains the values, else median (skewed) or mean (symmetric) | KNN or iterative "smart fill" (scikit-learn) |
| Categorical | most frequent label (≤ 5% missing) or "Unknown"; always "Unknown" for places and personal characteristics (sex, race, country, marital status...) | none |
| Date, ID, text, coordinates | never filled, flagged | none |

Undo is implemented by re-running the pipeline from the original file with that step disabled, so every result is reproducible from (file, settings). The settings can be exported as a Python script.

## How charts and dashboards are made

All calculations run on the back end; the browser only draws what it receives.

1. **Analysis** (`analysis.py`) finds the column roles (measures, categories, a date column, places, hierarchies such as Category > Sub-Category) and turns patterns into scored insights: the overall change over time and the largest rise, rank correlations between measures, differences between groups (eta squared, or the share of the total for sums), the most common categories, and the shape of each distribution. Measures named like sales, profit, quantity or population are added up; rates, prices and averages are averaged; panel data (one series per country or stock) is always averaged, and when at least 10% of the series start or stop partway, averages over time use only the series with data in most periods, so a stock that joins later does not look like a price rise.
2. **Chart candidates** (`charts.py`) follow the chart library in the proposal: line, area and column charts over time; multi-line and stacked area by group (five lines at most); sorted bars (top 10 above 15 categories); donuts (five parts or fewer of a whole); histograms; scatter plots with a trend line (2,000 points at most); bubble charts; correlation heatmaps; grouped bars; filled maps for states and countries; point maps; waterfall charts; top-N tables. No 3D. Simple charts are preferred: a hierarchy (Category > Sub-Category) is a sorted bar chart of the parent that drills down to the children on click; a filled map is drawn only for a numeric measure by place (sales by state, a rate by country), never for a count of rows, and is not repeated as a bar chart; a count heatmap only when both categories have five or more values; treemaps, sunbursts and box plots of a single column are never chosen automatically (they stay in each chart's chart-type menu). A box plot by category replaces the bar chart only when it shows what averages hide: similar medians but spreads that differ four times or more, or skewed data where a few extreme values make a group look highest on average while its median is in the lower half (at most 8 categories with 20 rows each).
3. **Scoring:** 40% a readability prior for the chart type and 60% the strength of the insight it shows, plus a small bonus for the most important measures.
4. **Quality-aware adjustment:** the score is multiplied by 0.5 + 0.5 x the lowest reliability of the chart's columns (from the cleaning step). A chart gets a data note when 5% or more of a column was filled in, 10% or more is missing, or 2% or more was flagged; and PlotPilot recomputes the finding without the filled-in values. If a trend changes direction or by a fifth or more of its size (and at least 5 points), or the top category changes, the note says so ("Without the filled-in values the change would be +7.9% instead of -31%") and the score drops a further 20%.
5. **Recommend mode** shows the top 10 with at most two charts of one type and three per column, and never two views of the same finding (a histogram and a box plot of one measure, or a bar and a box plot of one measure by the same category).
6. **Dashboard mode** picks a layout template from the data (time-focused, geographic, category-focused or general overview), takes the best chart of each section, then fills to 4-8 charts with the same variety rules, and adds KPI cards (totals or averages with the change over time and a sparkline, the highest and lowest category, and the number of cleaning fixes).

Each chart is interactive on its own (charts are not linked): tooltips with the share of the total, rank and change from the previous period; click for a details panel (computed on the server); drill-down from year to month and from a parent category to its children, with a Back button; switching the chart type, the aggregation, the time level and the number of categories. The dashboard can be rearranged, presented full screen one chart at a time, downloaded as a standalone HTML page, and saved to Google Drive.

## Google Drive setup

PlotPilot asks only for the `drive.file` scope: it can open files the user picks in the Google Picker and files it creates itself, never the whole Drive. Tokens are stored on the server.

1. In the Google Cloud Console, create a project and enable the **Google Drive API** and **Google Picker API**.
2. Configure the **OAuth consent screen** (External, testing mode) and add your test users.
3. Create an **OAuth client ID** (Web application) with redirect URI `http://localhost:8000/api/auth/google/callback`, and an **API key**.
4. Set environment variables before starting the backend:

```bash
export GOOGLE_CLIENT_ID=...  GOOGLE_CLIENT_SECRET=...  GOOGLE_API_KEY=...
export GOOGLE_APP_ID=<project number>
export FRONTEND_URL=http://localhost:5173
```

Without these, everything except Google Drive works, and the Drive panel says it is not set up.

## API overview

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/datasets` | upload a file (optional `names` for headerless files) |
| GET | `/api/datasets/{id}` | profile and type detection |
| POST | `/api/datasets/{id}/run` | run a mode: `dashboard`, `recommend` or `clean` |
| POST | `/api/datasets/{id}/chart` | build one chart from parameters (swap type, drill down, change aggregation or top-N) |
| POST | `/api/datasets/{id}/details` | details for a clicked category, period, region, value range or row |
| POST | `/api/datasets/{id}/dashboard` | change the layout template or rebuild from the charts kept |
| PATCH | `/api/datasets/{id}/steps` | undo/redo a fix, accept/reject a suggestion, hide/show flags |
| PATCH | `/api/datasets/{id}/config` | change settings (fill method per column, max gap, fill limit, Isolation Forest, `weight` column, `exclude_flagged`, `parallel`) |
| DELETE | `/api/datasets/{id}` | delete my data: the file, its settings and cached results |
| POST | `/api/datasets/{id}/reset` | clear all changes |
| GET | `/api/datasets/{id}/download/{cleaned.csv,report.json,flags.csv,cleaning_script.py}` | downloads |
| GET | `/api/auth/google/login`, `/callback` | Google sign-in |
| GET | `/api/drive/picker-token` | short-lived token for the Picker |
| POST | `/api/drive/import` | import the picked file (Sheets exported as CSV) |
| POST | `/api/datasets/{id}/save-to-drive` | save cleaned CSV and report to a PlotPilot folder |
| POST | `/api/datasets/{id}/save-dashboard-to-drive` | save the exported dashboard page and the cleaned CSV to Drive |

## Responsible use of data

- **Delete my data** removes an uploaded file and everything stored about it at once; the server also deletes uploads after 24 hours (`PLOTPILOT_RETENTION_HOURS`). The browser version keeps files only in the open tab.
- Columns that look like **personal data** (names, e-mail addresses, phone numbers, street addresses, dates of birth, government IDs) get a "Personal" badge and a notice, and are never charted.
- Places and personal characteristics are never filled in with the most common label; they become "Unknown".
- A rare label is flagged as a possible typo only when it is one or two letters away from a common label, so real but small groups (a small country) are not treated as errors; headlines about a group with under 1% of the rows say how many rows it has ("Taiwan (65 rows)").
- Flagged values are kept by default (a flag is a question, not a verdict); KPI cards say when they change a total by 5% or more, and one switch leaves them out of chart totals and averages.
- A **weight column** (survey weights, or rows that stand for several records) can be chosen so totals, averages and counts describe the population rather than the sample.

## AI assistance

AI coding assistants were used as development helpers (routine code, tests, debugging, documentation), as described in the proposal. All code was reviewed and is covered by the test suite.
