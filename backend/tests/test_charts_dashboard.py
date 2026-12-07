"""Tests for analysis (stage 4), chart selection (stage 5) and dashboard assembly (stage 6)."""
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from plotpilot import drive
from plotpilot.analysis import Context, analyze, nice, trend_numbers
from plotpilot.charts import TYPES, ChartError, build, quality_check, rank, recommend, swap, validate
from plotpilot.cleaning import clean
from plotpilot.dashboard import MAX_CHARTS, MIN_CHARTS, assemble, details
from plotpilot.geo import country_code, map_region
from plotpilot.main import create_app

TODAY = {"today": "2026-11-15"}
STATES = ["California", "Texas", "New York", "Florida", "Ohio", "Georgia", "Illinois", "Washington"]


def raw(**cols):
    """A raw table as the loader returns it: every value is text."""
    return pd.DataFrame({k: pd.Series([None if v is None else str(v) for v in vals], dtype=object)
                         for k, vals in cols.items()})


def orders(n=720, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2022-01-01", periods=n, freq="D")
    region = rng.choice(["North", "South", "East", "West"], n, p=[0.4, 0.3, 0.2, 0.1])
    cat = rng.choice(["Chairs", "Tables", "Phones", "Paper", "Binders", "Copiers"], n)
    parent = {"Chairs": "Furniture", "Tables": "Furniture", "Phones": "Technology", "Copiers": "Technology",
              "Paper": "Office", "Binders": "Office"}
    growth = np.linspace(1.0, 2.0, n)                      # sales double over the period
    sales = np.round(growth * rng.gamma(2.0, 50.0, n) * np.where(region == "West", 2.0, 1.0), 2)
    profit = np.round(sales * 0.2 - rng.normal(0, 5, n), 2)
    discount = np.round(rng.choice([0, 0.1, 0.2, 0.3], n), 2)
    state = rng.choice(STATES, n)
    return raw(**{"Order Date": dates.strftime("%Y-%m-%d"), "Region": region, "Sub-Category": cat,
                  "Category": [parent[c] for c in cat], "State": state, "Sales": sales, "Profit": profit,
                  "Discount": discount})


@pytest.fixture(scope="module")
def ctx():
    c = Context(clean(orders(), TODAY))
    analyze(c)
    return c


def ins(ctx, iid):
    return next(i for i in ctx.insights if i.id == iid)


# ---------------------------------------------------------------- analysis
def test_roles_found(ctx):
    assert ctx.time == "Order Date"
    assert {"Sales", "Profit"} <= set(ctx.measures)
    assert "Region" in ctx.dims and ("Category", "Sub-Category") in ctx.hierarchy
    assert ctx.regions["State"]["scope"] == "usa"
    assert ctx.agg_of("Sales") == "sum" and ctx.agg_of("Discount") == "mean"


def test_trend_insight_rises(ctx):
    t = ins(ctx, "trend:Sales")
    assert "rose" in t.title and t.details["pct"] > 0.25 and t.score > 0.5
    assert t.details["from"] == "2022" and t.details["to"] == "2023"   # full calendar years compared


def test_group_insight_finds_the_larger_region(ctx):
    # West sells twice as much per order, but North has four times as many orders: totals favor North
    g = ins(ctx, "group:Region|Sales")
    assert g.details["agg"] == "sum" and g.details["top"] == "North"


def test_correlation_insight(ctx):
    c = ins(ctx, "corr:Sales|Profit")
    assert c.details["r"] > 0.8 and "rise together" in c.text


def test_zero_inflated_distribution_text():
    c = Context(clean(raw(gain=[0] * 90 + list(range(100, 1100, 100)), group=["a", "b"] * 50), TODAY))
    analyze(c)
    d = next(i for i in c.insights if i.id == "dist:gain")
    assert d.title.startswith("90% of gain values are 0")


def test_category_that_fixes_the_measure_is_downweighted():
    level = ["Bachelors", "Masters", "Doctorate"] * 40
    num = {"Bachelors": 13, "Masters": 14, "Doctorate": 16}
    c = Context(clean(raw(education=level, education_num=[num[x] for x in level],
                          hours=list(range(120))), TODAY))
    analyze(c)
    g = next(i for i in c.insights if i.id == "group:education|education_num")
    assert g.score <= 0.2


def test_nice_number_format():
    assert nice(1234) == "1.23K" and nice(2_300_000) == "2.3M" and nice(0.456, pct=True) == "46%"
    assert nice(12.34) == "12.3" and nice(0.0123) == "0.012"


# ---------------------------------------------------------------- geo
def test_map_region_states_and_countries():
    assert map_region(pd.Series(STATES * 3))["scope"] == "usa"
    world = map_region(pd.Series(["United-States", "Mexico", "Germany", "Republic of Korea", "Viet Nam", "Georgia"]))
    assert world["scope"] == "world" and world["codes"]["Republic of Korea"] == "KOR"
    assert country_code("Bolivia (Plurinational State of)") == "BOL"
    assert map_region(pd.Series(["North", "South", "East", "West"])) is None


# ---------------------------------------------------------------- chart rules
def test_candidates_follow_readability_rules(ctx):
    ranked = rank(ctx)
    types = {c["params"]["type"] for c in ranked}
    assert {"line", "bar", "histogram", "scatter", "choropleth"} <= types
    assert all(t in TYPES for t in types)                        # no 3D or other types outside the library
    # harder chart types are not chosen automatically; they stay in the chart-type menu
    assert not {"treemap", "sunburst"} & types
    assert not any(c["params"]["type"] == "box" and not c["params"].get("x") for c in ranked)
    for par, child in ctx.hierarchy:                             # a hierarchy is a bar chart that drills down
        bar = next(c for c in ranked if c["params"]["type"] == "bar" and c["params"].get("x") == par)
        assert build(ctx, bar["params"])["meta"]["drill"]["child"] == child
    for c in ranked:
        p = c["params"]
        if p["type"] == "donut":
            assert ctx.nun[p["x"]] <= 5                            # five parts or fewer
        if p["type"] == "bar" and ctx.nun.get(p["x"], 0) > 15:
            assert p.get("top") == 10                              # top-N above 15 categories
    assert ranked == sorted(ranked, key=lambda c: -c["score"])


def test_multiline_limited_to_five_series():
    n = 400
    labels = [f"S{i}" for i in range(8)]
    c = Context(clean(raw(**{"Date": pd.date_range("2023-01-01", periods=n).strftime("%Y-%m-%d"),
                             "Store": [labels[i % 8] for i in range(n)], "Sales": [10 + i % 37 for i in range(n)]}), TODAY))
    analyze(c)
    spec = build(c, {"type": "multiline", "x": "Date", "y": "Sales", "color": "Store", "gran": "month"})
    assert len(spec["data"]["series"]) == 5 and "Top 5" in spec["meta"]["note"]


def test_scatter_is_sampled():
    n = 3000
    rng = np.random.default_rng(0)
    x = rng.normal(50, 10, n)
    c = Context(clean(raw(a=np.round(x, 3), b=np.round(2 * x + rng.normal(0, 3, n), 3), g=["p", "q"] * (n // 2)), TODAY))
    analyze(c)
    spec = build(c, {"type": "scatter", "x": "a", "y": "b"})
    assert len(spec["data"]["x"]) == 2000 and spec["meta"]["note"].startswith("2,000 of 3,000")
    assert spec["data"]["trend"] is not None


def test_recommend_top_ten_with_variety(ctx):
    top = recommend(ctx, rank(ctx))
    assert len(top) <= 10
    types = [c["params"]["type"] for c in top]
    assert all(types.count(t) <= 2 for t in types)


def test_explanation_names_the_rule(ctx):
    spec = build(ctx, {"type": "line", "x": "Order Date", "y": "Sales", "gran": "month"})
    assert spec["explanation"].startswith("Line chart: Order Date is a date column and Sales is numeric")
    assert spec["title"] == ins(ctx, "trend:Sales").title


def test_validate_rejects_bad_params(ctx):
    with pytest.raises(ChartError):
        validate(ctx, {"type": "pie3d", "x": "Region"})
    with pytest.raises(ChartError):
        validate(ctx, {"type": "bar", "x": "nope"})
    with pytest.raises(ChartError):
        validate(ctx, {"type": "bar", "x": "Region", "agg": "drop table"})
    assert validate(ctx, {"type": "bar", "x": "Region", "top": 999})["top"] == 50


def test_every_alternative_can_be_built(ctx):
    for c in recommend(ctx, rank(ctx)):
        spec = build(ctx, c["params"])
        for alt in spec["alternatives"]:
            build(ctx, validate(ctx, swap(ctx, c["params"], alt["type"])))


def test_drill_down_time_and_hierarchy(ctx):
    year = build(ctx, {"type": "line", "x": "Order Date", "y": "Sales", "gran": "year"})
    assert year["meta"]["drill"] == {"kind": "period", "next_gran": "month"}
    months = build(ctx, {"type": "line", "x": "Order Date", "y": "Sales", "gran": "month",
                         "period": {"start": "2022-01-01", "end": "2023-01-01", "label": "2022"}})
    assert len(months["data"]["y"]) == 12 and months["subtitle"].endswith("in 2022")
    bar = build(ctx, {"type": "bar", "x": "Category", "y": "Sales"})
    assert bar["meta"]["drill"] == {"kind": "hierarchy", "child": "Sub-Category"}
    inside = build(ctx, {"type": "bar", "x": "Sub-Category", "y": "Sales", "filter": {"Category": "Furniture"}})
    assert set(inside["data"]["labels"]) == {"Chairs", "Tables"}


def test_tooltip_context_in_bar_data(ctx):
    d = build(ctx, {"type": "bar", "x": "Region", "y": "Sales"})["data"]
    assert d["rank"] == [1, 2, 3, 4] and abs(sum(d["share"]) - 1) < 1e-9 and d["highlight"] == 0


# ---------------------------------------------------------------- quality-aware adjustment
def test_quality_adjustment_lowers_score_and_warns_when_conclusion_changes():
    months = pd.date_range("2022-01-01", periods=36, freq="MS")
    c = Context(clean(raw(Month=months.strftime("%Y-%m-%d"), Sales=[100 + i % 3 for i in range(36)],
                          Region=["A", "B", "C"] * 12), TODAY))
    analyze(c)
    # pretend cleaning filled the whole last year with high values
    c.df.loc[c.df.index[24:], "Sales"] = 200.0
    c.filled["Sales"] = c.df.index.isin(c.df.index[24:])
    c.quality["Sales"] = {**c.quality["Sales"], "filled": 12, "filled_pct": 33.3, "score": 0.667}
    analyze(c)
    t = next(i for i in c.insights if i.id == "trend:Sales")
    assert t.details["pct"] > 0.9
    q = quality_check(c, {"type": "line", "x": "Month", "y": "Sales", "gran": t.details["gran"]}, t)
    assert q["conclusion_changes"] and q["factor"] < 0.7
    assert any(w.startswith("33% of Sales was filled in automatically; treat this trend with caution") for w in q["warnings"])
    assert any("Without the filled-in values the change would be" in w for w in q["warnings"])


def test_clean_columns_get_full_reliability(ctx):
    q = quality_check(ctx, {"type": "bar", "x": "Region", "y": "Sales"}, None)
    assert q["reliability"] >= 0.99 and q["factor"] >= 0.99 and not q["warnings"]


# ---------------------------------------------------------------- dashboard
def test_dashboard_assembly(ctx):
    d = assemble(ctx, rank(ctx), {"cells_fixed": 3, "rows_removed": 1, "flags": 2})
    assert MIN_CHARTS <= len(d["charts"]) <= MAX_CHARTS
    assert d["template"] == d["auto_template"] == "time"
    assert [s["id"] for s in d["sections"]][0] == "trends"
    labels = [k["label"] for k in d["kpis"]]
    assert labels[0].startswith("Total ") and "Fixes made during cleaning" in labels
    sales = next(k for k in d["kpis"] if k["label"] == "Total Sales")
    assert sales["change"] > 0 and len(sales["sparkline"]) >= 12
    cols = [c["params"].get("y") for c in d["charts"]]
    assert all(cols.count(v) <= 3 for v in set(cols) if v)


def test_dashboard_template_switch_keeps_charts(ctx):
    d = assemble(ctx, rank(ctx), {})
    params = [c["params"] for c in d["charts"]]
    geo = assemble(ctx, rank(ctx), {}, "geo", params)
    assert geo["template"] == "geo" and len(geo["charts"]) == len(params)
    assert geo["section_order"][0] == "locations"


def test_details_for_category_period_and_row(ctx):
    d = details(ctx, [{"column": "Region", "value": "West"}])
    assert d["rows"] > 0 and d["measures"][0]["rank"] >= 1 and d["trend"]
    p = details(ctx, [{"column": "Order Date", "start": "2022-01-01", "end": "2022-02-01", "label": "Jan 2022"}])
    assert p["rows"] == 31 and p["title"] == "Jan 2022"
    r = details(ctx, [{"row": 0}])
    assert r["rows"] == 1 and r["sample"]["rows"]
    with pytest.raises(ValueError):
        details(ctx, [{"column": "nope", "value": 1}])


# ---------------------------------------------------------------- API
@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path, drive.Settings()))


def _upload(client):
    df = orders(300)
    r = client.post("/api/datasets", files={"file": ("orders.csv", df.to_csv(index=False).encode(), "text/csv")})
    assert r.status_code == 200
    return r.json()["dataset"]["id"]


def test_api_recommend_and_dashboard(client):
    ds = _upload(client)
    rec = client.post(f"/api/datasets/{ds}/run", json={"mode": "recommend"}).json()
    assert rec["mode"] == "recommend" and 1 <= len(rec["recommend"]["charts"]) <= 10
    assert rec["recommend"]["charts"][0]["rank"] == 1 and "report" in rec and "dashboard" not in rec
    dash = client.post(f"/api/datasets/{ds}/run", json={"mode": "dashboard"}).json()
    charts = dash["dashboard"]["charts"]
    assert 4 <= len(charts) <= 8 and dash["dashboard"]["kpis"]
    first = charts[0]
    r = client.post(f"/api/datasets/{ds}/chart", json={"params": first["params"], "swap_to": first["alternatives"][-1]["type"]})
    assert r.status_code == 200 and r.json()["type"] == first["alternatives"][-1]["type"]
    r = client.post(f"/api/datasets/{ds}/dashboard", json={"template": "category", "charts": [c["params"] for c in charts]})
    assert r.status_code == 200 and r.json()["template"] == "category"


def test_api_rejects_bad_chart_and_details(client):
    ds = _upload(client)
    assert client.post(f"/api/datasets/{ds}/chart", json={"params": {"type": "bar", "x": "nope"}}).status_code == 400
    assert client.post(f"/api/datasets/{ds}/details", json={"filters": []}).status_code == 400
    assert client.post(f"/api/datasets/{ds}/details", json={"filters": [{"column": "nope", "value": 1}]}).status_code == 400
    ok = client.post(f"/api/datasets/{ds}/details", json={"filters": [{"column": "Region", "value": "North"}]})
    assert ok.status_code == 200 and ok.json()["rows"] > 0


def test_api_save_dashboard_requires_sign_in_and_valid_page(client):
    ds = _upload(client)
    r = client.post(f"/api/datasets/{ds}/save-dashboard-to-drive", json={"html": "<p>x</p>"})
    assert r.status_code == 400
    r = client.post(f"/api/datasets/{ds}/save-dashboard-to-drive", json={"html": "<!DOCTYPE html><html></html>"})
    assert r.status_code == 401
