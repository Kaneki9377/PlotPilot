"""Recognize place names so a region column can be drawn on a map.

U.S. states are matched to their two-letter postal codes (Plotly's "USA-states" mode) and
countries to ISO 3166 alpha-3 codes (Plotly's "ISO-3" mode) with pycountry, plus a few
aliases for spellings found in real datasets (WHO and Census files).
"""
from __future__ import annotations

import re
from functools import lru_cache

import pandas as pd

US_STATE_CODE = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO",
    "connecticut": "CT", "delaware": "DE", "district of columbia": "DC", "florida": "FL", "georgia": "GA",
    "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD", "massachusetts": "MA",
    "michigan": "MI", "minnesota": "MN", "mississippi": "MS", "missouri": "MO", "montana": "MT",
    "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM",
    "new york": "NY", "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY", "puerto rico": "PR",
}
_CODES = set(US_STATE_CODE.values())

COUNTRY_ALIASES = {
    "democratic republic of the congo": "COD", "republic of the congo": "COG", "congo": "COG",
    "micronesia (federated states of)": "FSM", "republic of korea": "KOR", "south korea": "KOR",
    "democratic people's republic of korea": "PRK", "north korea": "PRK", "swaziland": "SWZ",
    "the former yugoslav republic of macedonia": "MKD", "macedonia": "MKD", "turkey": "TUR",
    "england": "GBR", "scotland": "GBR", "wales": "GBR", "great britain": "GBR", "uk": "GBR",
    "usa": "USA", "us": "USA", "united states": "USA", "columbia": "COL", "trinadad&tobago": "TTO",
    "holand-netherlands": "NLD", "holland": "NLD", "hong": "HKG", "hong kong": "HKG", "russia": "RUS",
    "iran": "IRN", "vietnam": "VNM", "laos": "LAO", "syria": "SYR", "bolivia": "BOL", "venezuela": "VEN",
    "tanzania": "TZA", "moldova": "MDA", "cape verde": "CPV", "ivory coast": "CIV", "czech republic": "CZE",
}


def _norm(v: str) -> str:
    return re.sub(r"\s+", " ", str(v).strip().lower())


@lru_cache(maxsize=4096)
def country_code(name: str) -> str | None:
    """ISO alpha-3 code for a country name, or None."""
    low = _norm(name)
    if low in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[low]
    try:
        import pycountry
    except ImportError:  # pragma: no cover - listed in requirements
        return None
    for cand in (name.strip(), name.replace("-", " ").strip(), name.split(" (")[0].strip()):
        try:
            return pycountry.countries.lookup(cand).alpha_3
        except LookupError:
            continue
    return COUNTRY_ALIASES.get(_norm(name.replace("-", " ")))


def state_code(name: str) -> str | None:
    low = _norm(name)
    if low.upper() in _CODES and len(low) == 2:
        return low.upper()
    return US_STATE_CODE.get(low)


def map_region(series: pd.Series, min_share: float = 0.8) -> dict | None:
    """If most values of a column are U.S. states or countries, return how to map them.

    Returns {"scope": "usa"|"world", "locationmode": ..., "codes": {label: code}, "matched": share}.
    """
    s = series.dropna().astype(str)
    if s.empty:
        return None
    labels = s.value_counts()
    for scope, fn, mode in (("usa", state_code, "USA-states"), ("world", country_code, "ISO-3")):
        codes = {lab: fn(lab) for lab in labels.index}
        matched = sum(int(n) for lab, n in labels.items() if codes[lab])
        share = matched / int(labels.sum())
        if share >= min_share and len({c for c in codes.values() if c}) >= 2:
            return {"scope": scope, "locationmode": mode, "codes": {k: v for k, v in codes.items() if v},
                    "matched": round(share, 3)}
    return None
