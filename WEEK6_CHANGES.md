# Week 6 changes

## How to apply

Unzip `PlotPilot_week6.zip` and copy its `plotpilot` folder over your `PlotPilot\plotpilot` folder,
replacing files when asked. Only new and changed files are in the archive; nothing is deleted.
Then, in a terminal:

```bash
cd backend
pytest                      # should report 113 passed
```

`cleaning.py`, `parsing.py` and `profiling.py` were rebuilt from the Week 4 archive because the laptop
was offline. If you changed any of these three files yourself after Week 4, compare before replacing
(VS Code: select both files, right-click, *Compare Selected*).

## What testing found and what was fixed

Dashboard mode was run through the API on 11 datasets (the four test datasets and seven new ones in
`datasets/extra/`) and on copies with injected errors, exercising every template, chart swap,
aggregation switch, details panel and download (`scripts/dashboard_check.py`). No crashes; these
problems were found and fixed:

| Problem | Dataset | Fix |
|---|---|---|
| U.S. state codes in a column called `abbrev` were read as text, so no map | car_crashes | place values are now recognized by value, not only by column name (90% must match, at least 5 different places) |
| "Total total" and "highest total total" | taxis, car_crashes | no doubled word when the column name already says total or average |
| The same finding twice on one dashboard (histogram and box plot of one measure; bar and box plot of one measure by the same category) | penguins, car_crashes | treated as the same view, so only the better one is kept |
| "price rose 243%" was mostly a new expensive stock joining in 2004 | stocks | with one series per group, averages over time use only the series with data in most periods; a note on the chart says how many were left out (now "price rose 94%") |
| "Number of rows rose 25%" and "AAPL makes up 22% of rows" for data with one series per stock | stocks | no row-count trend or row-share chart for that kind of data |
| A dashboard with only 3 charts when a table has a single measure | stocks | the 3-charts-per-column rule may stretch to 4 to reach the minimum of 4 charts |
| Population was averaged | us-cities | population is added up like other totals |
| 8% of daily rainfall values flagged as "unusual" (every rainy day) | seattle-weather | mostly-zero columns are checked among their non-zero values instead of by the time-series spike rule |

The four original datasets give the same dashboards as before (the Census top 10 in Recommend mode
swaps two repeated box plots for two other charts), and the cleaning evaluation from Update #2 gives
identical numbers.

## Professor feedback: simple charts first

The "Office Supplies" chart on the Superstore dashboard was a treemap (the large blue rectangle), which
is harder to read than a bar chart. Box plots had the same problem. The chart rules now prefer the
simplest chart that shows the finding:

| Rule | Before | Now |
|---|---|---|
| Hierarchy (Category > Sub-Category) | treemap | sorted bar chart of Category; click a bar to see its sub-categories |
| Many categories, or a treemap of averages | treemap | sorted bar chart (top 10) |
| Box plot by category | offered for every average | only when needed: similar medians but spreads 4+ times apart, or a few extreme values make a group look highest on average while its median is in the lower half (at most 8 categories, 20+ rows each). It then replaces the bar chart, with a title and explanation that say why |
| Box plot of one column | offered next to the histogram | histogram only |
| Count heatmap of two categories | always offered | only when both have 5+ values (25+ bars would be hard to compare) |
| Map and bar of the same place column | both could appear | the map; the bar only if a dashboard would otherwise have fewer than 4 charts |
| Filled map without a measure | a map of row counts when no measure differed by place | a filled map only for a numeric measure (sales by state, a rate by country); the map's menu offers total or average, not a row count |

Treemaps, sunbursts and box plots are still in each chart's chart-type menu. On the 11 datasets, no
dashboard or top-10 list now contains a box plot or a treemap; the Superstore dashboard shows
"Office Supplies has the highest total Quantity" as a bar chart. Fewer candidate charts are generated
(Superstore 87 instead of 118, Census 80 instead of 147, WHO 56 instead of 82), because the treemaps
and duplicate views are gone.

## Speed and size (proposal: 10,000 to 1,000,000 rows)

Text handling now works once per distinct value instead of once per cell (same results, checked on
all datasets). Copies of Superstore with the 11 chart-relevant columns, so a million rows stay under the
100 MB upload limit (`scripts/scale_test.py`, on the 2-CPU cloud workspace):

| Rows | File | Total time, upload to dashboard | Peak memory |
|---|---|---|---|
| 10,000 | 0.9 MB | 1.5 s | 90 MB |
| 100,000 | 9 MB | 7.3 s | 183 MB |
| 250,000 | 22 MB | 15.4 s | 250 MB |
| 500,000 | 45 MB | 31.7 s | 414 MB |
| 1,000,000 | 90 MB | 63.3 s | 786 MB |

Time grows in a straight line with the number of rows. Cleaning is about half of it.

## Quality-aware adjustment

`scripts/evaluate_quality.py` compares the top 8 recommendations and the dashboard with and without the
adjustment. With the 5% missing values used in Update #2, no misleading chart reaches the top 8 either
way (as reported in Update #3). With 20% missing (`--missing 0.2`), one misleading chart, "measles fell
54% from 2000 to 2015" on WHO (-67% without the filled-in values), is in the top 8 without the
adjustment; with it, the chart drops to place 38.

## Deployment (prepared, not yet online)

`Dockerfile`, `render.yaml` and `DEPLOY.md`: one service on Render's free tier. Pushing to GitHub and
creating the Render service needs your accounts; the steps are in `DEPLOY.md`. The same single-server
setup was tested here (app, API, maps and Plotly all load; a file goes through to a dashboard).

## Evaluation kit (for Week 7)

`evaluation/README.md` explains each part: the column labeling sheet (blank, so you label without
seeing PlotPilot's answer), chart lists for raters and the hit-rate script, dashboard rating sheet,
usability study tasks with the SUS questionnaire, and scripts that turn the filled sheets into results.
Two datasets in `datasets/holdout/` have not been used for development; keep it that way until the
evaluation.

## New tests

`backend/tests/test_week6.py` (13 tests) covers each fix above, the box plot, treemap and map rules,
and checks that the faster parsers give the same results as before. `pytest` should report 113 passed.
