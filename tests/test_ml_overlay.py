"""Tests for dashboard/ml_overlay.py (V7 ML line loader), invented curves only."""
import pandas as pd
import pytest

from dashboard.ml_overlay import CURVES, DEFAULT_MODELS, LABELS, load_ml_curves


def _curves(tmp_path, methods=("if_no_ntlm", "if_no_ntlm_proc", "if_full"), drop=None):
    rows = [{"run_tag": "tv6_if", "method": m, "target_budget": b, "threshold": 0.6, "alerts_per_day_eval": float(b),
             "alerts_per_day_quiet": b / 2, "recall_user_day": b / 300, "recall_event": b / 200}
            for m in methods for b in (20, 1, 5)]
    df = pd.DataFrame(rows).drop(columns=drop or [])
    path = tmp_path / CURVES
    path.parent.mkdir(parents=True)
    df.to_parquet(path)
    return tmp_path


def test_default_pair_with_labels_sorted_by_budget(tmp_path):
    out = load_ml_curves(_curves(tmp_path))
    assert list(out) == [LABELS[m] for m in DEFAULT_MODELS]
    assert all(list(df["target_budget"]) == [1, 5, 20] for df in out.values())


def test_missing_file_or_env_gives_no_lines(tmp_path, monkeypatch):
    monkeypatch.delenv("LANL_DATA", raising=False)
    assert load_ml_curves() == {}
    assert load_ml_curves(tmp_path) == {}


def test_reads_lanl_data_and_rejects_wrong_schema(tmp_path, monkeypatch):
    monkeypatch.setenv("LANL_DATA", str(_curves(tmp_path)))
    assert len(load_ml_curves(models=("if_full", "not_a_model"))) == 1
    with pytest.raises(ValueError):
        load_ml_curves(_curves(tmp_path / "bad", drop=["recall_event"]))
