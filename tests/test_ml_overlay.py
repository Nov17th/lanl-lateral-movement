"""Tests for dashboard/ml_overlay.py (V7 ML line loader), invented curves only."""
import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from dashboard.ml_overlay import CURVES, DEFAULT_MODELS, LABELS, load_ml_curves


def _curves(root, methods=("if_no_ntlm", "if_no_ntlm_proc", "if_full"), drop=None):
    rows = [{"run_tag": "tv6_if", "method": m, "target_budget": b, "threshold": 0.6, "alerts_per_day_eval": float(b),
             "alerts_per_day_quiet": b / 2, "recall_user_day": b / 300, "recall_event": b / 200}
            for m in methods for b in (20, 1, 5)]
    df = pd.DataFrame(rows).drop(columns=drop or [])
    path = root / CURVES
    path.parent.mkdir(parents=True)
    df.to_parquet(path)
    return root


class MlOverlayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ))          # every change to the environment is undone

    def test_default_pair_with_labels_sorted_by_budget(self):
        out = load_ml_curves(_curves(self.tmp))
        assert list(out) == [LABELS[m] for m in DEFAULT_MODELS]
        assert all(list(df["target_budget"]) == [1, 5, 20] for df in out.values())

    def test_missing_file_or_env_gives_no_lines(self):
        os.environ.pop("LANL_DATA", None)
        os.environ.pop("LANL_OUT", None)
        self.enterContext(contextlib.chdir(self.tmp))           # no data/ folder here
        assert load_ml_curves() == {}
        os.environ["LANL_OUT"] = str(_curves(self.tmp / "team"))  # the team's folder when LANL_DATA is unset
        assert len(load_ml_curves()) == 2
        assert load_ml_curves(self.tmp) == {}

    def test_reads_lanl_data_and_rejects_wrong_schema(self):
        os.environ["LANL_DATA"] = str(_curves(self.tmp))
        assert len(load_ml_curves(models=("if_full", "not_a_model"))) == 1
        with self.assertRaises(ValueError):
            load_ml_curves(_curves(self.tmp / "bad", drop=["recall_event"]))


if __name__ == "__main__":
    unittest.main()
