r"""Make the larger Superstore copies used in the speed test (Table II of Update #4), for demos.

Run from the plotpilot folder (any folder works):
    backend\.venv\Scripts\python datasets\make_big_files.py                 (10k, 100k, 250k, 500k and 1M rows)
    backend\.venv\Scripts\python datasets\make_big_files.py 20000 50000     (other sizes)

The files go to datasets/big/ (about 170 MB in all), next to this script. They are built the same
way as in backend/scripts/scale_test.py: rows sampled from superstore.csv with the same 11 columns and random seed,
and Sales and Profit varied slightly so the copies are not removed as duplicates. One million rows
stay under the 100 MB upload limit.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent          # the datasets folder
SRC = HERE / "superstore.csv"
OUT = HERE / "big"
NARROW = ["Order Date", "Ship Mode", "Segment", "State", "Region", "Category", "Sub-Category",
          "Sales", "Quantity", "Discount", "Profit"]
SIZES = [10_000, 100_000, 250_000, 500_000, 1_000_000]


def main():
    sizes = [int(s) for s in sys.argv[1:]] or SIZES
    OUT.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(SRC, encoding="latin-1")
    df = df[[c for c in NARROW if c in df.columns]]
    for n in sizes:
        rng = np.random.default_rng(0)
        big = df.sample(n, replace=True, random_state=0).reset_index(drop=True)
        for col in ("Sales", "Profit"):
            big[col] = (big[col] * rng.uniform(0.9, 1.1, n)).round(2)
        path = OUT / f"superstore_{n}.csv"
        big.to_csv(path, index=False)
        print(f"{path}  ({path.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
