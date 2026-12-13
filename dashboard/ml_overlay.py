"""Isolation Forest curves as extra lines on V7 (dashboard/views/threshold_selection.py):

    render(extra_curves=load_ml_curves())   or   build_v7_figure(..., extra_curves=load_ml_curves())

The curves (<LANL_DATA>/curated/tv6/b6/eval_if_curves.parquet, from analysis/evaluate_ml.py) have V7's columns
and budget grid, so they share its axes.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from dashboard.process_data import data_root_from_env

CURVES = Path("curated") / "tv6" / "b6" / "eval_if_curves.parquet"
# Default lines: the no-NTLM pair, which shows what the new-process features add. NTLM alone separates the red
# team, so the full pair stays in reports/tv6/evaluate_ml.
DEFAULT_MODELS = ("if_no_ntlm", "if_no_ntlm_proc")
LABELS = {  # short enough for V7's end-of-line labels; "IF" is introduced by the first line
    "if_no_ntlm": "Isolation Forest (no NTLM)",
    "if_no_ntlm_proc": "IF + new processes (no NTLM)",
    "if_full": "Isolation Forest (full)",
    "if_full_proc": "IF + new processes (full)",
    "if_no_ntlm_no_srchost": "Isolation Forest (no NTLM, no source host)",
    "if_no_ntlm_no_srchost_proc": "IF + new processes (no NTLM, no source host)",
}
REQUIRED_COLS = ("method", "target_budget", "alerts_per_day_eval", "recall_user_day", "recall_event")


def curves_path(root: Path | str | None = None) -> Path | None:
    base = Path(root) if root is not None else data_root_from_env()
    return None if base is None else base / CURVES


def load_ml_curves(root: Path | str | None = None, models: tuple[str, ...] = DEFAULT_MODELS) -> dict[str, pd.DataFrame]:
    """{line label: curve DataFrame} for V7's extra_curves; {} when the curves file is missing."""
    path = curves_path(root)
    if path is None or not path.is_file():
        return {}
    df = pd.read_parquet(path)
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"{path} lacks columns {missing}")
    out = {}
    for m in models:
        sub = df[df["method"] == m].sort_values("target_budget").reset_index(drop=True)
        if not sub.empty:
            out[LABELS.get(m, m)] = sub
    return out
