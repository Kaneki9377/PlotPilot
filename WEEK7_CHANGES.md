# Week 7 changes: evaluation, fixes, data ethics, parallel processing and the browser version

## Summary

- The **evaluation** was run on the four development datasets, the seven Week 6 datasets, three new public
  datasets (video game sales, telecom customers, hotel bookings) and, once the code was frozen, on the two
  held-out datasets. Results are in `results/` (Week 6 results are kept in `results/week6/` for comparison).
- Problems the evaluation found were **fixed** and each fix is covered by a test (136 tests, up from 113).
- The **data-ethics** measures planned in the report were implemented.
- Large files use **all processor cores** for the column-by-column steps, with identical results.
- PlotPilot now also runs **entirely in the browser** and is published with **GitHub Pages**; GitHub
  Codespaces runs the full server version (`DEPLOY.md`).

## What the evaluation found and what was fixed

Found by running Dashboard mode on `vgsales.csv`, `telco.csv` and `hotel_bookings.csv` (Kaggle; development
data, not in the repository) and by reading the Week 6 results again.

| Problem | Dataset | Fix |
|---|---|---|
| A ranking column was charted as a measure: "Rank rose 80% from 1980 to 2020" | video game sales | numeric columns named rank, ranking or position, mostly unique whole numbers, are identifiers |
| Parts of a date were treated as measures (a scatter plot of year against week number) | hotel bookings | whole numbers named like a year, quarter, month, week, day or hour of a date, within the valid range, are categories |
| Coded labels made unreadable titles: "Yes has the highest total TotalCharges", "status 1 has..." | telco, WHO | one-letter, yes/no and numeric labels name their column: "PhoneService = Yes", "status = 1" |
| First and last years with a handful of records decided the trend: "Other_Sales fell 83% from 1980 to 2020" (2020 has one game) | video game sales | periods at either end with under a tenth of the typical number of rows are left out of trends and named in the text ("now: rose 2322% from 1981 to 2016") |
| A headline about a tiny group: "Taiwan has the highest average education-num" (65 of 48,842 people) | Census | groups with under 1% of the rows show their size: "Taiwan (65 rows)" |
| Flagged values silently changed KPI totals (corrupted Superstore: 390K instead of 286K) | Superstore | KPI cards say when flagged values change a total or average by 5% or more, and a setting leaves them out of chart totals and averages |
| Missing sex, race or country filled with the most common label (biases towards the majority) | Census | places and personal characteristics are filled with "Unknown" |
| Real but rare labels (a small country) flagged as possible typos | Census | a rare label is flagged only when it is one or two letters from a common label |

Not fixed (limitations): numeric codes whose names do not look like codes, such as the travel-agent number
`agent` in hotel bookings, are still read as measures; on badly damaged files almost every chart carries a
data note.

## New features

| Feature | Where |
|---|---|
| **Weight column** (survey weights, or rows standing for several records): totals, averages and counts are weighted, KPI labels and chart notes say so, counts are called "Weighted count" | Cleaning report > Settings; `analysis.py` (`wagg`), `charts.py` |
| **Leave flagged values out** of chart totals and averages (the cleaned file keeps them) | Cleaning report > Settings; `analysis.py` (`_exclude_flagged`) |
| KPI **notes** when flagged values matter | `dashboard.py` (`flag_effect`) |
| **Delete my data** (file, settings and cached results) and automatic deletion of uploads after 24 hours (`PLOTPILOT_RETENTION_HOURS`) | Load panel; `DELETE /api/datasets/{id}`; `storage.py` |
| **Personal data** detection (names, e-mail addresses, phone numbers, street addresses, dates of birth, government IDs): badge and notice; such columns are never charted or listed in details panels | `profiling.py` (`personal_data`), `ProfileTable.jsx` |
| **Parallel processing**: type detection and column profiling run on all cores for tables of a million cells or more; switch in the settings, or `PLOTPILOT_PARALLEL=0` | `parallel.py` |
| **Browser version**: the same FastAPI app runs inside the page with Pyodide; files never leave the computer | `browser.py`, `frontend/public/pyworker.js`, `frontend/src/api.js`, `scripts/build_browser.py` |
| **GitHub Pages** workflow and **Codespaces** configuration | `.github/workflows/pages.yml`, `.devcontainer/devcontainer.json` |

## Evaluation results (automated)

Run from `backend/` (commands in `evaluation/README.md`); logs and JSON files in `results/`.

### Cleaning accuracy on injected errors (development datasets, unchanged from Week 6)

| Error type | EPA | Superstore | WHO | Census | All |
|---|---|---|---|---|---|
| Numbers stored as text repaired | 4/4 | 600/600 | 1,062/1,062 | 5,858/5,862 | 99.9% |
| Mixed date formats repaired | 2/2 | 600/600 | - | - | 100% |
| Misspelled labels repaired | 5/5 | 1,400/1,400 | - | 8,792/8,793 | 99.99% |
| Missing values recognized | 16/16 | 2,000/2,000 | 2,793/2,793 | 14,636/14,652 | 99.9% |
| Outliers flagged (recall) | 2/2 | 200/200 | 257/285 | 1,064/1,464 | 78.1% |
| Impossible negatives flagged | - | 90/90 | 45/45 | 147/147 | 100% |
| Duplicate rows removed | 1/1 | 100/100 | 29/29 | 488/488 | 100% |

### Held-out datasets (run once, after the code was frozen)

| | Bird strikes (10,000 rows) | MPG (398 rows) |
|---|---|---|
| Numbers stored as text repaired | 638/638 | 56/56 |
| Misspelled labels repaired | 1,395/1,400 | - |
| Missing values recognized | 2,000/2,000 (1,500 filled; dates, IDs and text are never filled) | 140/140 |
| Outliers flagged (recall / precision) | 50/52 (96.2% / 56.2%) | 11/14 (78.6% / 91.7%) |
| Duplicate rows removed (caught / removed) | 100 caught, 115 removed | 4/4 |
| Dashboard check | time-focused, 7 charts, 0 problems | category-focused, 6 charts, 0 problems |
| Misleading charts in the top 8 (corrupted copy, without / with adjustment) | 0 / 0 | 0 / 0 |

### End-to-end dashboard check

0 problems on all 14 development datasets (`results/dashboard_check.json`,
`results/dashboard_check_week7_new.json`) and on both held-out datasets.

### Quality awareness

With 20% of the numeric values removed, one misleading chart reached the top 8 without the adjustment (WHO)
and none with it; with 5% removed, none either way (`results/quality.json`, `results/quality_missing20.json`).

### Speed: one core against all cores, and the browser version

Measured on the 2-core cloud test machine (`results/scale_cores.json`, `results/browser_speed.json`); seconds from
upload to finished dashboard on copies of Superstore. Below one million cells (rows x columns) PlotPilot stays on one
core, so the 10,000-row row shows the same work twice. In every run the one-core and all-core cleaning reports were
identical.

| Rows | One core | All cores (2) | Speed-up | Browser version | Peak memory (server / browser) |
|---|---|---|---|---|---|
| 10,000 | 1.1 s | 1.2 s | 0.85x | 2.9 s | 89 MB / 136 MB |
| 100,000 | 5.4 s | 5.1 s | 1.06x | 12.9 s | 184 MB / 235 MB |
| 250,000 | 12.3 s | 10.6 s | 1.16x | 27.3 s | 251 MB / 363 MB |
| 500,000 | 24.3 s | 22.4 s | 1.09x | 53.4 s | 416 MB / 482 MB |
| 1,000,000 | 49.5 s | 41.6 s | 1.19x | 103.5 s | 787 MB / 939 MB |

On the laptop (Intel Core Ultra 7 155U, 14 logical processors, so 8 worker processes; plugged in),
`results/scale_cores_laptop.json`:

| Rows | One core | 8 workers | Speed-up | Profiling | Cleaning | Same report |
|---|---|---|---|---|---|---|
| 100,000 | 7.0 s | 6.0 s | 1.16x | 2.0 s to 1.9 s | 3.4 s to 2.6 s | yes |
| 1,000,000 | 53.6 s | 39.6 s | 1.35x | 11.6 s to 6.6 s (1.76x) | 29.6 s to 20.6 s (1.44x) | yes |

Analysis, chart ranking and dashboard assembly stay on one core and took the same time in both runs, which is
why the total gain is smaller than the gain in the parallel steps (Amdahl's law).

To repeat it, from the `plotpilot` folder:

```
backend\.venv\Scripts\python backend\scripts\scale_test.py --files datasets\big\superstore_100000.csv datasets\big\superstore_1000000.csv --compare-cores --out results\scale_cores_laptop.json
```

## Human evaluation

Not done by any AI tool. The kit in `evaluation/` (column labels, chart lists, rating forms, SUS
questionnaire) is unchanged: the Week 7 fixes changed the order of the shuffled chart lists only because
`Customer Name` is no longer charted, and `scripts/evaluate_charts.py` compares the raters' picks by chart
view, so the existing lists stay valid. Fill in the CSV files in `evaluation/` and run the scripts listed in
`evaluation/README.md`; the results go in the final report.

## Files

New: `backend/plotpilot/parallel.py`, `backend/plotpilot/browser.py`, `backend/scripts/build_browser.py`,
`backend/requirements-browser.txt`, `backend/tests/test_week7.py`, `frontend/public/pyworker.js`,
`.github/workflows/pages.yml`, `.devcontainer/devcontainer.json`, `WEEK7_CHANGES.md`.

Changed: `profiling.py`, `cleaning.py`, `analysis.py`, `charts.py`, `dashboard.py`, `storage.py`, `main.py`,
`scripts/scale_test.py`, `scripts/evaluate_cleaning.py`, `tests/test_week6.py`, `tests/test_cleaning.py`;
frontend `api.js`, `App.jsx`, `plotly.js`, `export.js`, `styles.css`, `index.html`, `vite.config.js` and the
components `CleaningReport`, `Dashboard`, `KpiCards`, `LoadPanel`, `ProfileTable`; `README.md`, `DEPLOY.md`,
`.gitignore`.

Removed: `Dockerfile`, `.dockerignore` and `render.yaml`, the Week 6 set-up for Render's free tier, which
GitHub Pages replaced.
