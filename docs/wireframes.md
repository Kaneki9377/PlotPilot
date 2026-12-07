# Wireframes

Screenshots of the working build are in `docs/screenshots/`. All four screens below are built (Recommend and Dashboard since Weeks 5 and 6).

## 1. Load, review, choose mode (built)

```
┌──────────────────────────────────────────────────────────────────────┐
│ ◆ PlotPilot                    (1 Load)(2 Review)(3 Mode)(4 Results) │
├──────────────────────────────────────────────────────────────────────┤
│ 1. Load your data                                    file · rows · cols│
│ ┌───────────────────────────────────┐ ┌────────────────────────────┐ │
│ │  Drop a CSV or Excel file here     │ │ Google Drive               │ │
│ │  or click to choose (≤ 100 MB)     │ │ [Connect] / [Choose file]  │ │
│ └───────────────────────────────────┘ └────────────────────────────┘ │
│ File has no header row? → column names                                │
├──────────────────────────────────────────────────────────────────────┤
│ 2. What PlotPilot found                                               │
│ "This is a time series: one row per country and year …"               │
│ Column | Type (badge) | Missing | Distinct | Summary                  │
├──────────────────────────────────────────────────────────────────────┤
│ 3. Choose what PlotPilot should do                                    │
│ [Dashboard (default)]  [Recommend charts]  [Clean only]   [Run]       │
└──────────────────────────────────────────────────────────────────────┘
```

## 2. Clean-only results (built)

```
┌──────────────────────────────────────────────────────────────────────┐
│ 4. Cleaning report      [Cleaned CSV][Report][Flags][Script][Drive]   │
│ ┌Rows┐┌Fixes┐┌Cells fixed┐┌Cells filled┐┌Flagged┐┌Suggestions┐       │
│ ▸ Settings: max gap · fill limit · Isolation Forest · Reset           │
│ (Steps) (Data preview) (Column quality)                               │
│ ▾ MISSING VALUES   [3 fixed] [12 flagged]                             │
│   [Fixed] alcohol  short gaps filled … within each country   177 cells│
│           row 8: (missing) → 0.03 …            Method [Automatic ▾] Undo│
│   [Flagged] GDP  gaps longer than 3 left empty             446 cells  │
│ ▸ OUTLIERS          [19 flagged]                                      │
│ Data preview: cells colored changed / filled / flagged                │
│ Column quality: filled · flagged · missing · reliability bar          │
└──────────────────────────────────────────────────────────────────────┘
```

## 3. Recommend mode (built in Week 5)

```
┌──────────────────────────────────────────────────────────────────────┐
│ Recommended charts (ranked)                     [Add to dashboard]    │
│ 1 ┌──────────┐ Line chart: GDP by year         reliability ●●●○       │
│   │  chart   │ "GDP grew 12% from 2000 to 2015"                       │
│   └──────────┘ Why: year is a date, GDP is numeric · ⚠ 15% filled     │
│ 2 ┌──────────┐ Bar chart: life expectancy by status …                 │
└──────────────────────────────────────────────────────────────────────┘
```

## 4. Dashboard mode (built in Week 6)

```
┌──────────────────────────────────────────────────────────────────────┐
│ [KPI: rows] [KPI: avg life expectancy ▲2%] [KPI: top country] [fixed]│
│ ┌───────────── Trends ─────────────┐┌──────── Comparisons ─────────┐ │
│ │ line chart (drill year→month)    ││ sorted bar (click → details) │ │
│ └──────────────────────────────────┘└──────────────────────────────┘ │
│ ┌──────────── Locations ───────────┐┌──────── Distribution ────────┐ │
│ │ map (click region → panel)       ││ histogram / box plot         │ │
│ └──────────────────────────────────┘└──────────────────────────────┘ │
│ caption + quality warning under each chart · [Present] [Swap chart]   │
└──────────────────────────────────────────────────────────────────────┘
```
