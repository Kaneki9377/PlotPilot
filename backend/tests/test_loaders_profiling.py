import io

import pandas as pd
import pytest

from plotpilot.loaders import LoadError, clean_column_names, read_table
from plotpilot.parsing import parse_dates, parse_number
from plotpilot.profiling import detect_time_series, detect_types


def csv_bytes(text: str, enc="utf-8") -> bytes:
    return text.encode(enc)


# ---------- loaders ----------
def test_reads_windows_encoding_and_semicolons():
    data = csv_bytes("Name;Café;Amount\nA;Crème;1\nB;Brûlée;2\n", "cp1252")
    r = read_table(data, "x.csv")
    assert r.info["delimiter"] == ";"
    assert r.info["encoding"] == "cp1252"
    assert list(r.df.columns) == ["Name", "Café", "Amount"]
    assert r.df.at[1, "Café"] == "Brûlée"


def test_detects_missing_header_row():
    r = read_table(csv_bytes("39,State-gov,77516\n50,Private,83311\n"), "adult.csv")
    assert r.info["header"] is False
    assert list(r.df.columns) == ["column_1", "column_2", "column_3"]
    assert len(r.df) == 2


def test_names_supplied_for_headerless_file():
    r = read_table(csv_bytes("1,a\n2,b\n"), "x.csv", names=["id", "label"])
    assert list(r.df.columns) == ["id", "label"]


def test_keeps_values_as_text_including_leading_zeros():
    r = read_table(csv_bytes("site,zip\n020900010,02139\n"), "x.csv")
    assert r.df.at[0, "site"] == "020900010" and r.df.at[0, "zip"] == "02139"


def test_column_names_trimmed_and_deduplicated():
    cols, renamed = clean_column_names([" BMI ", "Sales", "sales", "", "Unnamed: 4"])
    assert cols == ["BMI", "Sales", "sales_2", "column_4", "column_5"]
    assert renamed[" BMI "] == "BMI"


def test_reads_excel():
    buf = io.BytesIO()
    pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}).to_excel(buf, index=False)
    r = read_table(buf.getvalue(), "x.xlsx")
    assert r.df.shape == (2, 2) and r.info["format"] == "excel"


def test_rejects_unsupported_files():
    with pytest.raises(LoadError):
        read_table(b"%PDF-1.4", "x.pdf")


# ---------- parsing ----------
@pytest.mark.parametrize("text,value", [("1,200", 1200), ("$3.50", 3.5), ("45%", 45), ("(12)", -12),
                                        ("-$4", -4), ("1e3", 1000), ("abc", None), ("1,2", None)])
def test_parse_number(text, value):
    v = parse_number(text)
    assert (pd.isna(v) if value is None else v == value)


def test_dates_day_first_detected_from_values_above_12():
    s = pd.Series(["03/04/2025", "25/04/2025", "01/12/2025"])
    d, ok, det = parse_dates(s)
    assert ok == 1 and det["day_first"]
    assert d[0] == pd.Timestamp("2025-04-03")


def test_dates_ambiguous_assume_month_first():
    d, ok, det = parse_dates(pd.Series(["03/04/2025", "05/06/2025"]))
    assert det["ambiguous"] and d[0] == pd.Timestamp("2025-03-04")


def test_mixed_date_formats_parsed():
    d, ok, _ = parse_dates(pd.Series(["11/08/2016", "2016-11-09", "Nov 10, 2016"]))
    assert ok == 1 and list(d.dt.day) == [8, 9, 10]


def test_impossible_date_not_parsed():
    d, ok, _ = parse_dates(pd.Series(["02/30/2024", "02/28/2024", "03/01/2024"]))
    assert pd.isna(d[0]) and ok == pytest.approx(2 / 3)


# ---------- type detection ----------
def frame(**cols):
    return pd.DataFrame({k: pd.Series(v, dtype=object) for k, v in cols.items()})


def test_semantic_types():
    n = 60
    df = frame(**{
        "Row ID": [str(i) for i in range(1, n + 1)],
        "Order Date": [f"0{1 + i % 9}/1{i % 9}/2024" for i in range(n)],
        "Sales": [f"${i * 10:,}" for i in range(n)],
        "Region": ["East", "West", "South"] * 20,
        "Postal Code": ["02139"] * n,
        "Latitude": [str(40 + i / 100) for i in range(n)],
        "Longitude": [str(-70 - i / 100) for i in range(n)],
        "STATE_CODE": ["6", "36"] * 30,
        "Comment": [f"free text comment number {i} about this order" for i in range(n)],
    })
    t = {c: v[0] for c, v in detect_types(df).items()}
    assert t == {"Row ID": "identifier", "Order Date": "datetime", "Sales": "numeric", "Region": "region",
                 "Postal Code": "region", "Latitude": "latitude", "Longitude": "longitude",
                 "STATE_CODE": "categorical", "Comment": "text"}


def test_year_column_is_time():
    df = frame(year=[str(2000 + i) for i in range(10)], value=[str(i) for i in range(10)])
    assert detect_types(df)["year"][0] == "datetime"


def test_panel_time_series_with_group():
    rows = [(c, str(y), str(y * 1.5)) for c in ["A", "B", "C"] for y in range(2000, 2016)]
    df = frame(country=[r[0] for r in rows], year=[r[1] for r in rows], gdp=[r[2] for r in rows])
    ts = detect_time_series(df, detect_types(df))
    assert ts.is_time_series and ts.group_column == "country" and ts.frequency == "yearly"


def test_transactions_are_not_a_time_series():
    import random
    rng = random.Random(1)
    dates = sorted(pd.Timestamp("2024-01-01") + pd.Timedelta(days=rng.randint(0, 300)) for _ in range(200))
    df = frame(**{"Order Date": [d.strftime("%Y-%m-%d") for d in dates],
                  "Product ID": [f"P-{rng.randint(1, 60)}" for _ in range(200)],
                  "Sales": [str(rng.randint(1, 500)) for _ in range(200)]})
    assert not detect_time_series(df, detect_types(df)).is_time_series


def test_irregular_sampling_every_6_days_is_a_series():
    dates = pd.date_range("2024-01-01", periods=40, freq="6D")
    df = frame(Date=[d.strftime("%m/%d/%Y") for d in dates], pm25=[str(5 + i % 7) for i in range(40)])
    ts = detect_time_series(df, detect_types(df))
    assert ts.is_time_series and ts.frequency == "every 6 days"
