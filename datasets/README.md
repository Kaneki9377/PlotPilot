# Test datasets

| File | Rows × columns | Source | What it tests |
|---|---|---|---|
| `epa.csv` | 71 × 18 | U.S. EPA AirData daily PM2.5 download for Fairbanks, AK (copy in the GitHub repository leonawicz/AirQual) | time series sampled every 6 days, coordinates, numeric codes, IDs with leading zeros |
| `superstore.csv` | 9,994 × 21 | Tableau "Sample - Superstore" (copy in the GitHub repository eyowhite/Data-Analysis) | Windows (cp1252) encoding, order and ship dates, categories, U.S. states, ZIP codes, sales/profit |

`superstore.csv` is **not in the public repository**: Tableau shares it as sample data without an open license.
Download "Sample - Superstore" from Tableau's sample-data page (https://public.tableau.com/app/learn/sample-data)
or the GitHub repository above and save it here as `superstore.csv` to run the evaluation scripts and `make_big_files.py`.
| `who.csv` | 2,938 × 22 | WHO Life Expectancy data, Kaggle (copy in the GitHub repository msa455/WHOLifeExpectancy) | yearly time series per country, 2,563 blank cells, column names with extra spaces |
| `adult.csv` | 48,842 × 15 | UCI Census Income ("Adult") data (copy in the GitHub repository jbrownlee/Datasets) | no header row, 6,465 "?" placeholders, many categories, mostly-zero columns |

The EPA file is a small single-site sample; a full-size EPA AirData file should be added for the Week 7 evaluation.

## extra/ (Week 6 testing)

Used in Week 6 to find and fix problems, so they count as development data.

| File | Rows × columns | Source | What it tests |
|---|---|---|---|
| `car_crashes.csv` | 51 × 8 | seaborn-data (github.com/mwaskom/seaborn-data) | U.S. state codes in a column without a place-like name |
| `diamonds.csv` | 53,940 × 10 | seaborn-data | many rows, ordered categories, 146 duplicate rows |
| `penguins.csv` | 344 × 7 | seaborn-data | missing values, categories that explain measures |
| `taxis.csv` | 6,433 × 14 | seaborn-data | date-times of records (not a series), zones, a column named "total" |
| `seattle-weather.csv` | 1,461 × 6 | vega-datasets (github.com/vega/vega-datasets) | daily series, mostly-zero rainfall |
| `stocks.csv` | 560 × 3 | vega-datasets | one series per stock; one stock starts partway |
| `us-cities-top-1k.csv` | 1,000 × 5 | plotly datasets (github.com/plotly/datasets) | coordinates, states, population |

## Week 7 development data (Kaggle, not in the repository)

Used in Week 7 to find problems, so they count as development data. Keep them in sub-folders of `extra/`
(ignored by git) and run `backend/scripts/dashboard_check.py` on them.

| File | Rows × columns | Source | What it tests |
|---|---|---|---|
| `vgsales.csv` | 16,598 × 11 | Kaggle: gregorut/videogamesales | a rank column, sparse first and last years |
| `WA_Fn-UseC_-Telco-Customer-Churn.csv` | 7,043 × 21 | Kaggle: blastchar/telco-customer-churn | yes/no and 0/1 coded columns, numbers stored as text |
| `hotel_bookings.csv` | 119,390 × 32 | Kaggle: jessemostipak/hotel-booking-demand | year, week and day numbers of a date, numeric codes |

## holdout/ (Week 7 evaluation only)

Not used while developing or tuning PlotPilot; run once after the code was frozen on December 5, 2026
(results in `results/holdout_*.json` and `results/evaluation_holdout.json`). See `evaluation/README.md`.

| File | Rows × columns | Source |
|---|---|---|
| `birdstrikes.csv` | 10,000 × 14 | vega-datasets (FAA wildlife strike records) |
| `mpg.csv` | 398 × 9 | seaborn-data (UCI Auto MPG) |

## big/ (speed test, not in the repository)

Larger copies of `superstore.csv` (10,000 to 1,000,000 rows, 11 columns, about 170 MB in all), made by
`make_big_files.py` in this folder; the same files as Table II of Update #4. Time them with
`backend/scripts/scale_test.py --files` (add `--compare-cores` to compare one core with all cores).
