"""Regressions found by testing on more datasets, chart-choice rules, and the faster text handling."""
import numpy as np
import pandas as pd
import pytest

from plotpilot.analysis import Context, analyze, with_agg
from plotpilot.charts import _same_view, rank
from plotpilot.cleaning import clean
from plotpilot.parsing import map_unique, parse_dates, parse_numbers, strip_text
from plotpilot.profiling import detect_type

TODAY = {"today": "2026-11-15"}
STATES = ["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID"]


def test_state_codes_detected_by_value():
    t, reason = detect_type("abbrev", pd.Series(STATES), len(STATES))
    assert t == "region" and "U.S. states" in reason


def test_short_code_lists_are_not_places():
    # a few codes that happen to look like states or countries are still categories
    s = pd.Series(["IN", "OR", "ME", "IN", "OR"] * 10)
    assert detect_type("flag", s, len(s))[0] == "categorical"


def test_no_doubled_aggregation_words():
    assert with_agg("total", "sum") == "total"
    assert with_agg("Total Sales", "sum", capital=True) == "Total Sales"
    assert with_agg("Sales", "sum") == "total Sales"
    assert with_agg("avg_price", "mean") == "avg_price"
    assert with_agg("price", "mean", capital=True) == "Average price"


def test_histogram_and_box_of_one_measure_are_the_same_view():
    assert _same_view({"type": "histogram", "x": "fare"}, {"type": "box", "y": "fare"})
    assert _same_view({"type": "bar", "x": "species", "y": "mass"}, {"type": "box", "x": "species", "y": "mass"})
    assert not _same_view({"type": "bar", "x": "species", "y": "mass"}, {"type": "box", "y": "mass"})


def _stocks():
    dates = pd.date_range("2000-01-01", periods=40, freq="QS")
    rows = []
    for sym, base in (("A", 10), ("B", 20), ("C", 30), ("D", 40)):
        rows += [(sym, d.strftime("%Y-%m-%d"), str(base + i * 0.1)) for i, d in enumerate(dates)]
    # E starts halfway through and is very expensive: alone it would make the average jump
    rows += [("E", d.strftime("%Y-%m-%d"), "500") for d in dates[24:]]
    return pd.DataFrame(rows, columns=["symbol", "date", "price"])


def test_groups_that_start_partway_do_not_move_the_average():
    ctx = Context(clean(_stocks(), TODAY))
    insights = analyze(ctx)
    assert ctx.panel
    steady = ctx.steady_groups("year", "price")
    assert steady and steady["kept"] == 4 and steady["total"] == 5
    trend = next(i for i in insights if i.id == "trend:price")
    assert trend.details["pct"] < 0.2          # about +15%, not the +400% the new stock would cause
    assert not any(i.id == "trend:Number of rows" for i in insights)
    params = [c["params"] for c in rank(ctx)]
    assert {"type": "bar", "x": "symbol"} not in params   # rows per stock say nothing


def test_mostly_zero_series_is_not_flagged_as_spikes():
    rng = np.random.default_rng(0)
    rain = np.where(rng.random(400) < 0.6, 0.0, rng.gamma(1.5, 4.0, 400)).round(1)
    df = pd.DataFrame({"date": pd.date_range("2020-01-01", periods=400).strftime("%Y-%m-%d"),
                       "precipitation": rain.astype(str)})
    r = clean(df, TODAY)
    assert r.time_series.is_time_series
    flags = r.flags[r.flags["column"] == "precipitation"]
    assert len(flags) <= 0.02 * len(df)


@pytest.mark.parametrize("values", [
    ["1", " 2 ", None, "1", "x", "", "$3.50", "1,200"],
    ["2024-01-05", " 2024-01-06", None, "05/01/2024", "", "2024-01-05", "not a date"],
])
def test_fast_parsers_match_cell_by_cell_results(values):
    s = pd.Series(values, dtype=object)
    nums, ok = parse_numbers(s)
    from plotpilot.parsing import parse_number
    expected = [parse_number(v) if v is not None else np.nan for v in values]
    assert np.allclose(nums.to_numpy(), np.array(expected, dtype=float), equal_nan=True)
    d, ok_d, _ = parse_dates(s)
    assert len(d) == len(s) and d.isna().iloc[2]
    assert list(strip_text(pd.Series(["a ", " b", "a "]))) == ["a", "b", "a"]
    assert list(map_unique(pd.Series(["a", None, "a"]), str.upper)) == ["A", None, "A"]


# simple charts first: bar charts instead of box plots and treemaps unless a box plot is needed

def _ctx(df):
    c = Context(clean(df, TODAY))
    analyze(c)
    return c


def test_box_plot_only_when_spreads_differ_but_centres_do_not():
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"plant": ["A"] * 200 + ["B"] * 200 + ["C"] * 200,
                       "weight": np.r_[rng.normal(100, 1, 200), rng.normal(100, 6, 200),
                                       rng.normal(100, 2, 200)].round(2).astype(str)}, dtype=object)
    c = _ctx(df)
    from plotpilot.analysis import box_reason
    from plotpilot.charts import build, recommend
    assert box_reason(c, "plant", "weight")
    top = recommend(c, rank(c))
    box = next(x for x in top if x["params"]["type"] == "box")
    assert not any(x["params"]["type"] == "bar" and x["params"].get("x") == "plant" and x["params"].get("y") == "weight"
                   for x in top)                                 # the box plot replaces the bar chart
    spec = build(c, box["params"])
    assert "times as much" in spec["title"] and "instead of a bar chart" in spec["explanation"]


def test_box_plot_when_extreme_values_decide_the_highest_average():
    rng = np.random.default_rng(1)
    v = np.r_[rng.lognormal(3, 0.4, 300), np.r_[rng.lognormal(2.2, 0.4, 295), [5000] * 5], rng.lognormal(2.9, 0.4, 300)]
    c = _ctx(pd.DataFrame({"store": ["P"] * 300 + ["X"] * 300 + ["Q"] * 300, "basket_price": v.round(2).astype(str)},
                          dtype=object))
    from plotpilot.analysis import box_reason
    r = box_reason(c, "store", "basket_price")
    assert r and r["title"].startswith("store = P has the highest typical")  # one-letter codes name their column


def test_ordinary_group_differences_use_a_bar_chart():
    rng = np.random.default_rng(2)
    df = pd.DataFrame({"species": ["a"] * 150 + ["b"] * 150 + ["c"] * 150,
                       "mass": np.r_[rng.normal(40, 4, 150), rng.normal(50, 5, 150),
                                     rng.normal(45, 4, 150)].round(1).astype(str)}, dtype=object)
    c = _ctx(df)
    types = {x["params"]["type"] for x in rank(c)}
    assert "bar" in types and "box" not in types and "treemap" not in types


def test_map_and_bar_of_one_place_column_are_not_both_used():
    states = ["CA", "TX", "NY", "FL", "IL", "PA", "OH", "GA", "NC", "MI"]
    rng = np.random.default_rng(3)
    df = pd.DataFrame({"state": [states[i % 10] for i in range(500)],
                       "sales": rng.gamma(2, 50, 500).round(2).astype(str),
                       "units": rng.integers(1, 9, 500).astype(str)}, dtype=object)
    c = _ctx(df)
    ranked = rank(c)
    from plotpilot.charts import recommend
    from plotpilot.dashboard import select
    m = next(x for x in ranked if x["params"]["type"] == "choropleth")["params"]["y"]
    same_bar = lambda x: x["params"]["type"] == "bar" and x["params"].get("x") == "state" and x["params"].get("y") == m
    assert not any(same_bar(x) for x in recommend(c, ranked))
    assert not any(same_bar(x) for x in select(c, ranked, "geo", k=8))


def test_filled_map_only_for_a_measure():
    states = ["CA", "TX", "NY", "FL", "IL", "PA", "OH", "GA", "NC", "MI"]
    # places and a category but no numeric measure: no filled map of row counts
    c = _ctx(pd.DataFrame({"state": [states[i % 10] for i in range(300)],
                           "segment": [["Consumer", "Corporate", "Home"][i % 3] for i in range(300)]}, dtype=object))
    assert not any(x["params"]["type"] == "choropleth" for x in rank(c))
    from plotpilot.charts import alternatives
    assert "choropleth" not in [a["type"] for a in alternatives(c, {"type": "bar", "x": "state"})]
    # with a measure the map is used, and its menu offers total or average, not a row count
    rng = np.random.default_rng(4)
    c = _ctx(pd.DataFrame({"state": [states[i % 10] for i in range(300)],
                           "sales": rng.gamma(2, 50, 300).round(2).astype(str)}, dtype=object))
    m = next(x for x in rank(c) if x["params"]["type"] == "choropleth")
    from plotpilot.charts import build
    assert m["params"]["y"] == "sales" and build(c, m["params"])["meta"]["agg_options"] == ["sum", "mean"]
