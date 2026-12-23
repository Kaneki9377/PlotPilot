"""Column types, wording, weights, leaving flagged values out, personal data, deletion and parallel processing."""
import numpy as np
import pandas as pd

from plotpilot.analysis import Context, analyze, lab, small_note, trim_sparse, wagg
from plotpilot.charts import rank
from plotpilot.cleaning import clean
from plotpilot.dashboard import assemble
from plotpilot.profiling import detect_type, personal_data

TODAY = {"today": "2026-11-15"}


# column types

def test_rank_is_an_identifier_not_a_measure():
    s = pd.Series([str(i) for i in [3, 1, 2, 7, 5, 4, 9, 8, 6] + list(range(10, 60)) + [12, 30]])   # mostly unique, a few ties
    assert detect_type("Rank", s, len(s))[0] == "identifier"
    assert detect_type("league_position", s, len(s))[0] == "identifier"


def test_date_part_numbers_are_categories():
    weeks = pd.Series([str(i) for i in range(1, 54)] * 4)
    days = pd.Series([str(i) for i in range(1, 32)] * 4)
    months = pd.Series([str(i) for i in range(1, 13)] * 10)
    assert detect_type("arrival_date_week_number", weeks, len(weeks))[0] == "categorical"
    assert detect_type("arrival_date_day_of_month", days, len(days))[0] == "categorical"
    assert detect_type("month", months, len(months))[0] == "categorical"


def test_per_month_measures_stay_numeric():
    s = pd.Series([f"{v:.2f}" for v in np.random.default_rng(0).uniform(10, 100, 200)])
    assert detect_type("charges_per_month", s, len(s))[0] == "numeric"
    assert detect_type("MonthlyCharges", s, len(s))[0] == "numeric"


def test_personal_data_found_by_name_and_by_value():
    emails = pd.Series([f"user{i}@example.com" for i in range(20)])
    assert personal_data("contact", emails) == "e-mail address"
    assert personal_data("customer_name", pd.Series(["A B"] * 10)) == "personal name"
    assert personal_data("phone", pd.Series(["(815) 555-0101"] * 10)) == "phone number"
    assert personal_data("PhoneService", pd.Series(["Yes", "No"] * 10)) is None
    assert personal_data("Adobe_sales", pd.Series(["1", "2"] * 10)) is None
    assert personal_data("Category", pd.Series(["Furniture", "Technology"] * 10)) is None


# wording

def test_coded_labels_name_their_column():
    assert lab("status", 1) == "status = 1"
    assert lab("PhoneService", "Yes") == "PhoneService = Yes"
    assert lab("store", "P") == "store = P"
    assert lab("region", "West") == "West"


def test_small_groups_say_how_many_rows():
    assert small_note(65, 48842) == " (65 rows)"
    assert small_note(5000, 48842) == ""
    assert small_note(1, 100) == ""          # small tables do not get the note


def test_sparse_first_and_last_periods_are_left_out():
    n = [2] + [300] * 13 + [1]
    s = pd.DataFrame({"period": list(range(1980, 1995)), "value": [v * 1.5 for v in n], "n": n})
    trimmed, dropped = trim_sparse(s)
    assert list(trimmed["period"]) == list(range(1981, 1994))
    assert dropped == [1980, 1994]


# cleaning

def test_demographic_and_place_columns_are_never_filled_with_the_most_common_label():
    df = pd.DataFrame({"sex": ["Male"] * 90 + [None] * 3 + ["Female"] * 7,
                       "native-country": ["United-States"] * 95 + [None] * 5,
                       "shape": ["round"] * 96 + [None] * 4})
    res = clean(df, TODAY)
    assert res.df["sex"].isna().sum() == 0 and (res.df["sex"] == "Unknown").sum() == 3
    assert (res.df["native-country"] == "Unknown").sum() == 5
    assert (res.df["shape"] == "round").sum() == 100           # an ordinary category may use the most common label


# weights and flagged values

def _ctx(df, cfg=None):
    res = clean(df, {**TODAY, **(cfg or {})})
    ctx = Context(res)
    analyze(ctx)
    return res, ctx


def test_weighted_sum_mean_and_count():
    f = pd.DataFrame({"g": ["a", "a", "b"], "v": [1.0, 3.0, 5.0], "w": [1.0, 3.0, 2.0]})
    out = wagg(f, ["g"], "sum")
    assert out.loc["a", "value"] == 10.0 and out.loc["b", "value"] == 10.0
    out = wagg(f, ["g"], "mean")
    assert out.loc["a", "value"] == 2.5
    out = wagg(f, ["g"], "count")
    assert out.loc["a", "value"] == 4.0 and out.loc["a", "n"] == 2


def test_weight_column_is_used_and_not_charted():
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"group": rng.choice(["x", "y", "z"], 300), "income": rng.uniform(10, 50, 300),
                       "fnlwgt": rng.uniform(100, 1000, 300)})
    res, ctx = _ctx(df, {"weight": "fnlwgt"})
    assert ctx.weight == "fnlwgt"
    assert "fnlwgt" not in ctx.measures
    charts = [c["params"] for c in rank(ctx)]
    assert not any("fnlwgt" in (c.get("y"), c.get("x")) for c in charts)
    d = assemble(ctx, rank(ctx), res.summary())
    assert d["settings"]["weight"] == "fnlwgt"
    assert any("weighted by fnlwgt" in k["label"] for k in d["kpis"] if k["kind"] == "measure")


def test_unknown_weight_column_is_ignored():
    df = pd.DataFrame({"g": ["a", "b"] * 50, "v": range(100)})
    _, ctx = _ctx(df, {"weight": "nope"})
    assert ctx.weight is None


def _with_outliers():
    rng = np.random.default_rng(2)
    v = rng.normal(100, 5, 400)
    v[:6] = 5000                                    # six huge values the cleaning flags as outliers
    return pd.DataFrame({"region": rng.choice(["North", "South"], 400), "sales": v})


def test_flagged_values_are_kept_by_default_and_the_kpi_says_how_much_they_matter():
    res, ctx = _ctx(_with_outliers())
    assert ctx.excluded == 0
    d = assemble(ctx, rank(ctx), res.summary())
    card = next(k for k in d["kpis"] if k.get("column") == "sales")
    assert "flagged values raise this" in card["note"]


def test_flagged_values_can_be_left_out_of_totals():
    df = _with_outliers()
    _, kept = _ctx(df)
    res, out = _ctx(df, {"exclude_flagged": True})
    assert out.excluded >= 6
    assert out.df["sales"].max() < 1000 < kept.df["sales"].max()
    assert res.df["sales"].max() > 1000              # the cleaned file itself still has them
    d = assemble(out, rank(out), res.summary())
    assert d["settings"]["excluded_flagged"] == out.excluded
    assert "note" not in next(k for k in d["kpis"] if k.get("column") == "sales")


# delete my data, retention and the new settings through the API

def _api(tmp_path):
    from fastapi.testclient import TestClient
    from plotpilot import drive
    from plotpilot.main import create_app
    client = TestClient(create_app(tmp_path, drive.Settings()))
    csv = "region,sales,w\n" + "\n".join(f"{'NS'[i % 2]},{i},{1 + i % 3}" for i in range(60))
    ds = client.post("/api/datasets", files={"file": ("t.csv", csv.encode(), "text/csv")}).json()["dataset"]["id"]
    return client, ds


def test_delete_my_data_removes_the_file(tmp_path):
    client, ds = _api(tmp_path)
    files = list((tmp_path / "files").iterdir())
    assert len(files) == 1
    assert client.delete(f"/api/datasets/{ds}").status_code == 200
    assert not any((tmp_path / "files").iterdir())
    assert client.get(f"/api/datasets/{ds}").status_code == 404


def test_other_sessions_cannot_delete(tmp_path):
    from fastapi.testclient import TestClient
    client, ds = _api(tmp_path)
    assert TestClient(client.app).delete(f"/api/datasets/{ds}").status_code == 404
    assert any((tmp_path / "files").iterdir())


def test_old_uploads_are_purged(tmp_path):
    from plotpilot.storage import Store
    client, ds = _api(tmp_path)
    store = Store(tmp_path)
    with store.conn() as c:
        c.execute("UPDATE datasets SET created_at = '2020-01-01T00:00:00+00:00'")
    assert store.purge_older_than(24) == 1
    assert not any((tmp_path / "files").iterdir())


def test_weight_and_exclude_settings_are_accepted(tmp_path):
    client, ds = _api(tmp_path)
    r = client.patch(f"/api/datasets/{ds}/config", json={"weight": "w", "exclude_flagged": True})
    assert r.status_code == 200
    assert r.json()["config"]["weight"] == "w" and r.json()["config"]["exclude_flagged"] is True
    assert client.patch(f"/api/datasets/{ds}/config", json={"weight": "nope"}).status_code == 400
    r = client.patch(f"/api/datasets/{ds}/config", json={"weight": ""})
    assert r.json()["config"]["weight"] is None


def test_personal_data_columns_are_never_charted():
    rng = np.random.default_rng(3)
    names = [f"Person {i % 12}" for i in range(240)]          # few distinct names: would otherwise be a category
    df = pd.DataFrame({"customer_name": names, "segment": rng.choice(["A1", "B2", "C3"], 240),
                       "sales": rng.uniform(10, 100, 240)})
    res, ctx = _ctx(df)
    assert "customer_name" in ctx.pii
    assert "customer_name" not in ctx.dims + ctx.wide_dims
    assert not any("customer_name" in json_params(c) for c in rank(ctx))


def json_params(c):
    import json
    return json.dumps(c["params"])


def test_iso_dates_are_not_phone_numbers():
    s = pd.Series(["2024-01-02", "2024-01-03", "2024-02-11"] * 5)
    assert personal_data("Order Date", s, by_value=False) is None


# parallel processing

def test_parallel_and_one_core_give_identical_results(monkeypatch):
    import json
    from plotpilot import parallel
    from plotpilot.cleaning import json_safe, report
    rng = np.random.default_rng(4)
    n = 3000
    df = pd.DataFrame({"date": pd.date_range("2020-01-01", periods=n, freq="h").strftime("%m/%d/%Y %H:%M"),
                       "region": rng.choice(["East", "West", "east ", "N/A"], n),
                       "sales": [f"${v:,.2f}" if i % 50 == 0 else f"{v:.2f}" for i, v in enumerate(rng.gamma(2, 50, n))],
                       "units": rng.integers(0, 20, n).astype(str)})
    monkeypatch.setattr(parallel, "MIN_CELLS", 0)
    out = []
    for par in (False, True):
        rep = report(clean(df, {**TODAY, "parallel": par}))
        rep.pop("config")
        out.append(json.dumps(json_safe(rep), sort_keys=True, default=str))
    assert out[0] == out[1]


def test_parallel_falls_back_to_one_core(monkeypatch):
    from plotpilot import parallel
    monkeypatch.setattr(parallel, "available", lambda: False)
    assert parallel.pmap(pow, [2, 3], [2, 2], cells=10**9) == [4, 9]
    assert not parallel.use_parallel(True, 10, 10**9)


def test_weighted_counts_are_not_called_rows():
    rng = np.random.default_rng(5)
    df = pd.DataFrame({"sex": rng.choice(["F", "M"], 400), "group": rng.choice(["a", "b", "c"], 400),
                       "w": rng.uniform(1, 9, 400), "v": rng.normal(10, 2, 400)})
    from plotpilot.charts import build
    _, ctx = _ctx(df, {"weight": "w"})
    spec = build(ctx, {"type": "grouped_bar", "x": "group", "color": "sex"})
    assert "Number of rows" not in spec["title"] + spec["subtitle"] + spec["meta"]["y_title"]
    assert "weighted by w" in spec["meta"]["note"]


def test_details_panel_never_lists_personal_data():
    from plotpilot.dashboard import details
    rng = np.random.default_rng(6)
    df = pd.DataFrame({"customer_name": [f"Person {i}" for i in range(300)], "region": rng.choice(["N", "S"], 300),
                       "sales": rng.uniform(1, 9, 300)})
    _, ctx = _ctx(df)
    d = details(ctx, [{"column": "region", "value": "N"}])
    assert "customer_name" not in d["sample"]["columns"] and d["sample"]["rows"]
