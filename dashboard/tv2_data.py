"""Small real-data products read by TV2 views; no raw event scans in the UI."""
import json
import os
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def directory():
    explicit = os.environ.get("LANL_CURATED")
    if explicit:
        return Path(explicit).expanduser() / "tv2"
    out = Path(os.environ.get("LANL_OUT") or ROOT.parent / "lanl-data").expanduser()
    return out / "curated" / "tv2"


def load(name):
    return pd.read_parquet(directory() / name)


def metadata(name):
    return json.loads((directory() / name).read_text())
