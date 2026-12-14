"""Small real-data products read by TV2 views; no raw event scans in the UI."""
import json
import os
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def directory():
    return Path(os.environ.get("LANL_CURATED", str(ROOT.parent / "lanl-data/curated"))) / "tv2"


def load(name):
    return pd.read_parquet(directory() / name)


def metadata(name):
    return json.loads((directory() / name).read_text())
