# Evaluation kit (Week 7)

Everything needed to answer the six evaluation questions of the proposal (Sec. III.L). Scripts are run
from `backend/` and write their results to `results/`.

| Question | What to do | Files | Script |
|---|---|---|---|
| Cleaning accuracy | already automated | `datasets/*.csv` | `python scripts/evaluate_cleaning.py --data ../datasets --out ../results` |
| Type detection | label columns by hand | `column_labels.csv` | `python scripts/evaluate_types.py --out ../results/types.json` |
| Chart selection (hit rate) | 3 to 5 raters each pick 8 charts per dataset | `chart_choice_*.md`, `rater_choices.csv` | `python scripts/evaluate_charts.py --out ../results/charts.json` |
| Dashboard quality | the same raters score each dashboard 1 to 5 | `dashboard_ratings.csv` | `python scripts/summarize_ratings.py --out ../results/ratings.json` |
| Effect of quality awareness | automated | corrupted copies made on the fly | `python scripts/evaluate_quality.py --out ../results/quality.json` |
| Performance | automated | copies of Superstore up to 1,000,000 rows | `python scripts/scale_test.py --out ../results/scale_test.json` |
| Usability (SUS) | 5 to 8 participants | `usability_study.md`, `sus_responses.csv` | `python scripts/summarize_ratings.py` |

## Held-out datasets

`datasets/holdout/birdstrikes.csv` (vega-datasets) and `datasets/holdout/mpg.csv` (seaborn-data) were not
used while developing or tuning PlotPilot. Report their results separately from the four development
datasets: they show how PlotPilot does on data its rules were not adjusted to. Do not change PlotPilot's
rules after looking at their results, or they stop being held out.

`datasets/extra/` holds seven more public datasets that were used in Week 6 to find and fix problems,
so they count as development data.

## 1. Type detection

Open `column_labels.csv` in Excel. For each row, write one of these in `label` (do not look at what
PlotPilot detected first):

| label | meaning |
|---|---|
| numeric | a quantity you could add up or average (sales, age, temperature) |
| categorical | a limited set of labels (segment, sex, weather) |
| datetime | dates or times, including a year column |
| region | a place name or code: country, state, city, ZIP code |
| latitude / longitude | coordinates |
| identifier | an ID or code that names a row or entity (order ID, site ID) |
| text | free text or labels with too many different values to chart |

The proposal asks for 30 to 50 columns; the sheet lists all 99 columns of the six datasets, so you may
label all of them or a subset (blank rows are skipped). Leave a note when a column could reasonably have
two labels.

## 2. Chart selection (hit rate)

Give each rater the `chart_choice_<dataset>.md` lists (and the dataset files). Each rater picks the 8
charts they would find most useful, without seeing PlotPilot's results first, and you enter one row per
pick in `rater_choices.csv`: `rater,dataset,item` (for example `R1,Superstore,S12`). Dataset names must
match the list titles: `EPA`, `Superstore`, `WHO`, `Census`, `Birdstrikes (held out)`, `MPG (held out)`.

The hit rate is the share of the raters' picks that are in PlotPilot's top 8 recommendations. The script
also prints the random baseline (what picking 8 charts at random would score). EPA has only 6 possible
charts, so almost any pick lands in PlotPilot's top charts: leave it out of the hit-rate results.

## 3. Dashboard quality

After choosing charts, each rater opens the dashboard for each dataset in PlotPilot and scores it from
1 (poor) to 5 (excellent) on: usefulness, readability, chart_types (are the chart types suitable),
coverage (does it cover the important parts of the data) and kpi_readiness (could you present the KPI
cards as they are). One row per rater and dataset in `dashboard_ratings.csv`.

## 4. Usability study

See `usability_study.md` for the tasks and the SUS questionnaire.

## Regenerating the kit

`python scripts/make_evaluation_kit.py --out ../evaluation` rebuilds `column_labels.csv` and the chart
lists (overwriting them, so do it before anyone fills them in). The chart list order is random but fixed
by `--seed`.

Data sources for the citation list: vega-datasets (github.com/vega/vega-datasets), seaborn-data
(github.com/mwaskom/seaborn-data), plotly datasets (github.com/plotly/datasets).
