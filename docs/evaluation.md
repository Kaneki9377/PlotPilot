# Evaluation results

PlotPilot was evaluated on four development datasets, ten more public datasets used to find and fix problems, and
two held-out datasets that were not looked at until the rules were final. `datasets/README.md` describes the
files, and the logs and JSON files are in `results/`. All results come from automated checks, run from `backend/`:

```bash
python scripts/evaluate_cleaning.py --data ../datasets --out ../results        # cleaning accuracy
python scripts/evaluate_quality.py --out ../results/quality.json               # quality-aware adjustment
python scripts/dashboard_check.py ../datasets/*.csv ../datasets/extra/*.csv    # end-to-end dashboard check
python scripts/scale_test.py --out ../results/scale_test.json                  # speed up to 1,000,000 rows
```

## Cleaning accuracy on injected errors (development datasets)

| Error type | EPA | Superstore | WHO | Census | All |
|---|---|---|---|---|---|
| Numbers stored as text repaired | 4/4 | 600/600 | 1,062/1,062 | 5,858/5,862 | 99.9% |
| Mixed date formats repaired | 2/2 | 600/600 | - | - | 100% |
| Misspelled labels repaired | 5/5 | 1,400/1,400 | - | 8,792/8,793 | 99.99% |
| Missing values recognized | 16/16 | 2,000/2,000 | 2,793/2,793 | 14,636/14,652 | 99.9% |
| Outliers flagged (recall) | 2/2 | 200/200 | 257/285 | 1,064/1,464 | 78.1% |
| Impossible negatives flagged | - | 90/90 | 45/45 | 147/147 | 100% |
| Duplicate rows removed | 1/1 | 100/100 | 29/29 | 488/488 | 100% |

## Held-out datasets (run once, after the rules were final)

| | Bird strikes (10,000 rows) | MPG (398 rows) |
|---|---|---|
| Numbers stored as text repaired | 638/638 | 56/56 |
| Misspelled labels repaired | 1,395/1,400 | - |
| Missing values recognized | 2,000/2,000 (1,500 filled; dates, IDs and text are never filled) | 140/140 |
| Outliers flagged (recall / precision) | 50/52 (96.2% / 56.2%) | 11/14 (78.6% / 91.7%) |
| Duplicate rows removed (caught / removed) | 100 caught, 115 removed | 4/4 |
| Dashboard check | time-focused, 7 charts, 0 problems | category-focused, 6 charts, 0 problems |
| Misleading charts in the top 8 (corrupted copy, without / with adjustment) | 0 / 0 | 0 / 0 |

## End-to-end dashboard check

0 problems on all 14 development datasets (`results/dashboard_check.json`,
`results/dashboard_check_kaggle.json`) and on both held-out datasets.

## Quality awareness

With 20% of the numeric values removed, one misleading chart reached the top 8 without the adjustment (WHO)
and none with it; with 5% removed, none either way (`results/quality.json`, `results/quality_missing20.json`).

## Speed: one core against all cores, and the browser version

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

On a laptop (Intel Core Ultra 7 155U, 14 logical processors, so 8 worker processes; plugged in),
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

## Known limitations

- Numeric codes whose names do not look like codes, such as the travel-agent number `agent` in hotel bookings,
  are read as measures.
- On badly damaged files almost every chart carries a data note.
