import numpy as np
import pandas as pd
import pytest

from plotpilot.cleaning import clean, export_script, report, to_export_frame

TODAY = {"today": "2026-11-15"}


def frame(**cols):
    return pd.DataFrame({k: pd.Series(v, dtype=object) for k, v in cols.items()})


def steps(result, category=None, action=None):
    return [s for s in result.steps if (category is None or s.category == category)
            and (action is None or s.action == action)]


def flagged(result, category, column):
    f = result.flags
    return set(f[(f["category"] == category) & (f["column"] == column)]["row"])


# ---------- placeholders, whitespace, formats ----------
def test_placeholders_become_missing():
    r = clean(frame(occupation=["Sales", "?", "Tech", " NA ", "Sales", "-"] * 10), TODAY)
    s = steps(r, "placeholders", "fix")[0]
    assert s.cells == 30 and "'?'" in s.reason


def test_whitespace_trimmed():
    r = clean(frame(name=["  Ann", "Bob  ", "Cy   Lee"] * 10), TODAY)
    assert r.df["name"].iloc[0] == "Ann" and r.df["name"].iloc[2] == "Cy Lee"


def test_numbers_stored_as_text_converted():
    r = clean(frame(Sales=["$1,200.50", "300", "45", "1,000"] * 10), TODAY)
    assert r.df["Sales"].iloc[0] == 1200.5 and r.df["Sales"].iloc[3] == 1000
    assert steps(r, "formats")[0].cells == 20


def test_unreadable_number_flagged_and_set_missing():
    r = clean(frame(price=[str(i) for i in range(1, 40)] + ["abc"]), TODAY)
    assert 39 in flagged(r, "invalid", "price")
    assert 39 in r.filled["price"]  # became missing, then filled like any other gap


def test_mixed_date_formats_standardized():
    dates = ["11/08/2016"] * 30 + ["2016-11-09", "Nov 10, 2016"]
    r = clean(frame(**{"Order Date": dates}), TODAY)
    s = [x for x in steps(r, "formats") if x.rule == "date_format"][0]
    assert s.cells == 2
    assert r.df["Order Date"].iloc[31] == pd.Timestamp("2016-11-10")


def test_impossible_date_flagged():
    r = clean(frame(when=["02/28/2024"] * 20 + ["02/30/2024"]), TODAY)
    assert 20 in flagged(r, "invalid", "when")


def test_zip_codes_get_leading_zero_back():
    r = clean(frame(**{"Postal Code": ["2139", "10001", "60601"] * 10}), TODAY)
    assert r.df["Postal Code"].iloc[0] == "02139"


# ---------- duplicates and labels ----------
def test_exact_duplicate_rows_removed_and_undo_restores_them():
    df = frame(a=[str(i) for i in range(20)] + ["3"], b=[str(i * 2) for i in range(20)] + ["6"],
               c=["x", "y"] * 10 + ["y"])
    r = clean(df, TODAY)
    assert len(r.df) == 20
    key = steps(r, "duplicates", "fix")[0].key
    r2 = clean(df, {**TODAY, "disabled": [key]})
    assert len(r2.df) == 21 and not steps(r2, "duplicates", "fix")[0].enabled


def test_duplicate_ids_with_different_data_flagged():
    ids = [f"ID-{i:03d}" for i in range(50)] + ["ID-001"]
    r = clean(frame(**{"Order ID": ids, "amount": [str(i) for i in range(51)]}), TODAY)
    assert flagged(r, "duplicates", "Order ID") == {1, 50}


def test_label_variants_merged_but_different_classes_kept():
    labels = ["New York"] * 30 + ["new york", "NEW-YORK", "N.Y."] + ["<=50K"] * 20 + [">50K"] * 20
    r = clean(frame(city=labels[:33] + ["Boston"] * 40, income=["<=50K"] * 37 + [">50K"] * 36), TODAY)
    assert set(r.df["city"]) == {"New York", "Boston", "N.Y."} or set(r.df["city"]) == {"New York", "Boston", "NY"} \
        or "new york" not in set(r.df["city"])
    assert set(r.df["income"]) == {"<=50K", ">50K"}


def test_typo_merged_only_when_close_and_rare():
    vals = ["New York"] * 60 + ["New Yrok"] + ["Austria"] * 30 + ["Australia"] * 30
    r = clean(frame(country=vals), TODAY)
    assert "New Yrok" not in set(r.df["country"])
    assert {"Austria", "Australia"} <= set(r.df["country"])


def test_swapped_letters_merged_but_swapped_digits_and_short_labels_kept():
    vals = (["HS-grad"] * 80 + ["HS-rgad"] * 2 + ["Grade 1"] * 2 + ["Grade 2"] * 80
            + ["Route 12"] * 60 + ["Route 21"] * 2)
    r = clean(frame(level=vals), TODAY)
    out = set(r.df["level"])
    assert "HS-rgad" not in out                  # neighboring letters swapped: a typo
    assert {"Grade 1", "Route 21"} <= out          # one different digit or swapped digits: a real label


def test_west_virginia_is_not_a_typo_of_virginia():
    vals = ["Virginia"] * 200 + ["West Virginia"] * 4 + ["Texas"] * 100
    r = clean(frame(State=vals), TODAY)
    assert not [s for s in steps(r, "labels") if "West Virginia" in s.reason]


def test_unknown_us_state_flagged():
    vals = ["Texas", "Ohio", "Iowa", "Utah"] * 10 + ["Narnia"]
    r = clean(frame(State=vals), TODAY)
    assert 40 in flagged(r, "invalid", "State")


# ---------- missing values by type ----------
def series_frame(values, group=None, start=2000):
    n = len(values)
    return frame(country=[group or "A"] * n, year=[str(start + i) for i in range(n)],
                 value=["" if v is None else str(v) for v in values])


def test_time_series_short_gap_interpolated_long_gap_left():
    vals = [10, 11, None, 13, 14, 15, None, None, None, None] + list(range(20, 40))
    r = clean(series_frame(vals), TODAY)
    assert r.time_series.is_time_series
    assert r.df["value"].iloc[2] == pytest.approx(12)
    assert r.df["value"].iloc[6:10].isna().all()
    assert {6, 7, 8, 9} <= flagged(r, "missing", "value")


def test_time_series_filled_within_each_group_only():
    a = series_frame([1, 2, 3, 4, 5, None, 7, 8], "A")
    b = series_frame([None, 100, 100, 100, 100, 100, 100, 100], "B")
    df = pd.concat([a, b], ignore_index=True)
    r = clean(df, TODAY)
    assert r.time_series.group_column == "country"
    assert r.df["value"].iloc[5] == pytest.approx(6, rel=1e-3)
    assert r.df["value"].iloc[8] == pytest.approx(100)   # start of B filled from B, not from A


def test_price_columns_use_forward_fill():
    df = frame(Date=[d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-01-01", periods=12)],
               Close=["10", "11", "", "15", "16", "17", "18", "19", "20", "21", "22", "23"])
    r = clean(df, TODAY)
    assert r.df["Close"].iloc[2] == 11
    assert r.time_series.business_days_only


def test_fill_method_can_be_overridden():
    vals = [10, 11, None, 13, 14, 15, 16, 17, 18, 19]
    r = clean(series_frame(vals), {**TODAY, "missing_methods": {"value": "ffill"}})
    assert r.df["value"].iloc[2] == 11


def test_numeric_skewed_uses_median_symmetric_uses_mean():
    skewed = [1, 1, 2, 2, 3, 3, 4, 100, 200, 500] * 4 + [None, 7]
    sym = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19] * 4 + [12, None]
    r = clean(frame(income=[("" if v is None else str(v)) for v in skewed],
                    temp=[("" if v is None else str(v)) for v in sym]), TODAY)
    methods = {s.column: s.rule for s in steps(r, "missing", "fix")}
    assert methods == {"income": "median", "temp": "mean"}


def test_group_median_when_a_category_explains_the_measure():
    rng = np.random.default_rng(0)
    region = ["North"] * 40 + ["South"] * 40
    price = list(rng.normal(100, 5, 40).round(1)) + list(rng.normal(300, 5, 40).round(1))
    price[45] = None
    r = clean(frame(region=region, price=["" if v is None else str(v) for v in price]), TODAY)
    s = steps(r, "missing", "fix")[0]
    assert s.rule == "group_median" and r.df["price"].iloc[45] > 250


def test_categorical_mode_or_unknown():
    few = ["a", "b", "a"] * 33 + [""]
    many = ["x", "y"] * 40 + [""] * 10
    r = clean(frame(c1=few, c2=many + ["x"] * 10), TODAY)
    assert r.df["c1"].iloc[99] == "a"
    assert (r.df["c2"] == "Unknown").sum() == 10


def test_columns_over_fill_limit_are_flagged_not_filled():
    vals = [str(i) for i in range(10)] + [""] * 10
    r = clean(frame(v=vals, other=[str(i) for i in range(20)]), TODAY)
    assert r.df["v"].isna().sum() == 10 and steps(r, "missing", "flag")[0].rule == "too_many_missing"


def test_dates_ids_and_coordinates_are_never_invented():
    n = 40
    r = clean(frame(**{"Order ID": [f"O-{i}" for i in range(n)],
                       "Ship Date": ["2024-01-02"] * (n - 1) + [""],
                       "Latitude": ["40.1"] * (n - 1) + [""]}), TODAY)
    assert r.df.isna().sum().sum() == 2
    assert {s.column for s in steps(r, "missing", "flag")} == {"Ship Date", "Latitude"}


def test_smart_fill_knn():
    rng = np.random.default_rng(1)
    x = rng.normal(50, 10, 60)
    y = 2 * x + rng.normal(0, 1, 60)
    ys = [f"{v:.2f}" for v in y]
    ys[10] = ""
    r = clean(frame(x=[f"{v:.2f}" for v in x], y=ys), {**TODAY, "missing_methods": {"y": "knn"}})
    assert abs(r.df["y"].iloc[10] - 2 * x[10]) < 10


# ---------- outliers ----------
def test_time_series_spike_flagged_but_trend_is_not():
    vals = [10 + i for i in range(30)]
    vals[15] = 400
    r = clean(series_frame(vals), TODAY)
    assert flagged(r, "outliers", "value") == {15}


def test_numeric_outlier_on_log_scale():
    rng = np.random.default_rng(2)
    v = list(np.exp(rng.normal(3, 0.5, 200)).round(2)) + [50000]
    r = clean(frame(sales=[str(x) for x in v]), TODAY)
    assert 200 in flagged(r, "outliers", "sales")


def test_mostly_zero_column_checked_among_nonzero_values():
    rng = np.random.default_rng(3)
    nonzero = list(np.exp(rng.normal(8, 0.4, 60)).round()) + [9_000_000]
    v = ["0"] * 400 + [str(int(x)) for x in nonzero]
    r = clean(frame(**{"capital-gain": v}), TODAY)
    assert 460 in flagged(r, "outliers", "capital-gain")
    assert not flagged(r, "outliers", "capital-gain") & set(range(400))  # zeros are never outliers


def test_mostly_identical_with_too_few_others_not_checked():
    v = ["0"] * 90 + ["1000", "2000", "5000", "70", "99999"] * 2
    r = clean(frame(**{"capital-gain": v}), TODAY)
    assert any(s.rule == "not_checked" for s in r.steps)


def test_fence_widens_instead_of_flagging_many_values():
    v = ["40"] * 600 + [str(x) for x in range(1, 100)] * 4
    r = clean(frame(hours=v), TODAY)
    assert len(flagged(r, "outliers", "hours")) <= 0.02 * len(v)


def test_rare_label_flagged():
    # close to a common label but not a clear typo: flagged for the user to check
    vals = ["Private"] * 300 + ["Self-emp"] * 200 + ["Gov"] * 100 + ["Gox"]
    r = clean(frame(workclass=vals), TODAY)
    assert 600 in flagged(r, "outliers", "workclass")


def test_rare_but_real_label_not_flagged():
    # far from every common label: a real but rare value (a small country) is not called an error (Week 7)
    vals = ["Private"] * 300 + ["Self-emp"] * 200 + ["Gov"] * 100 + ["Zq-other"]
    r = clean(frame(workclass=vals), TODAY)
    assert 600 not in flagged(r, "outliers", "workclass")


def test_obvious_typo_merged_before_rare_label_check():
    vals = ["Private"] * 300 + ["Self-emp"] * 200 + ["Gov"] * 100 + ["Privat3"]
    r = clean(frame(workclass=vals), TODAY)
    assert "Privat3" not in set(r.df["workclass"])


# ---------- invalid and cross-column ----------
def test_invalid_values_by_type():
    n = 50
    df = frame(Quantity=[str(i + 1) for i in range(n - 1)] + ["-3"],
               Discount=["0.2"] * (n - 1) + ["1.5"],
               PERCENT_COMPLETE=["100"] * (n - 1) + ["140"],
               Latitude=["40.0"] * (n - 2) + ["95.0", "0"],
               Longitude=["-70.0"] * (n - 2) + ["-70.0", "0"],
               **{"Order Date": ["2024-01-01"] * (n - 1) + ["2031-01-01"],
                  "Ship Date": ["2024-01-03"] * (n - 2) + ["2023-12-25", "2031-01-02"]})
    r = clean(df, TODAY)
    assert 49 in flagged(r, "invalid", "Quantity")
    assert 49 in flagged(r, "invalid", "Discount")
    assert 49 in flagged(r, "invalid", "PERCENT_COMPLETE")
    assert 48 in flagged(r, "invalid", "Latitude")
    assert 49 in flagged(r, "invalid", "Latitude")      # (0, 0) point
    assert 49 in flagged(r, "invalid", "Order Date")    # in the future
    assert 48 in flagged(r, "cross_column", "Ship Date")  # shipped before ordered


def test_percentage_rule_skipped_when_column_is_not_really_a_percentage():
    r = clean(frame(percentageExpenditure=[str(x) for x in [5, 500, 12000, 80, 3000] * 10]), TODAY)
    assert not flagged(r, "invalid", "percentageExpenditure")


def test_high_below_low_and_profit_above_sales():
    n = 30
    df = frame(Date=[d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-01-01", periods=n)],
               High=["12"] * (n - 1) + ["8"], Low=["9"] * n)
    r = clean(df, TODAY)
    assert n - 1 in flagged(r, "cross_column", "High")
    r2 = clean(frame(Sales=["100", "50"] * 10, Profit=["20", "80"] * 10), TODAY)
    assert flagged(r2, "cross_column", "Sales") == set(range(1, 20, 2))


def test_duplicate_timestamp_in_series_flagged():
    df = series_frame(list(range(10)))
    df.loc[10] = ["A", "2005", "99"]
    r = clean(df, TODAY)
    assert {5, 10} <= flagged(r, "invalid", "year")


# ---------- log, undo, report, export ----------
def test_undo_a_fill_and_accept_a_suggestion():
    vals = [10, 11, None, 13, 14, 15, 16, 17, 18, 19]
    df = series_frame(vals)
    r = clean(df, TODAY)
    key = steps(r, "missing", "fix")[0].key
    r2 = clean(df, {**TODAY, "disabled": [key]})
    assert pd.isna(r2.df["value"].iloc[2])
    labels = frame(status=["Married-civ-spouse"] * 50 + ["Married-AF-spouse"] * 2)
    r3 = clean(labels, TODAY)
    sug = [s for s in r3.steps if s.action == "suggest"][0]
    assert not sug.enabled
    r4 = clean(labels, {**TODAY, "accepted": [sug.key]})
    assert set(r4.df["status"]) == {"Married-civ-spouse"}


def test_quality_scores_reflect_filled_and_flagged_cells():
    vals = [10, 11, None, 13, 14, 15, 16, 17, 18, 19]
    r = clean(series_frame(vals), TODAY)
    q = r.quality["value"]
    assert q["filled"] == 1 and q["score"] < 1


def test_report_and_export(tmp_path):
    df = frame(Sales=["$1,200", "300", "", "50"] * 10, Region=["East", "west", "East", "West"] * 10)
    r = clean(df, TODAY)
    rep = report(r, {"name": "x.csv"})
    assert rep["summary"]["cells_filled"] == 10
    assert rep["preview"]["columns"] == ["Sales", "Region"]
    assert 2 in rep["preview"]["filled"]["Sales"]
    out = to_export_frame(r.df)
    assert str(out["Sales"].dtype) == "Int64"
    script = export_script("x.csv", r.config)
    compile(script, "script.py", "exec")


def test_noisy_series_uses_median_instead_of_neighbors():
    rng = np.random.default_rng(4)
    vals = list(rng.normal(20, 6, 40).round(1))
    vals[10] = None
    r = clean(series_frame(vals), TODAY)
    s = steps(r, "missing", "fix")[0]
    assert s.rule in ("median", "mean") and "lag-1 correlation" in s.reason
