"""Tests for analysis/evaluate_ml.py on invented data: the IF goes through TV4's threshold and catch rule."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from analysis import evaluate_ml as em
from analysis import evaluate_q6 as ev
from analysis.alerting import causal_thresholds

DAY, HOUR = 86_400, 3_600
USERS = [f"U{i}@DOM1" for i in range(1, 31)]
HOURS = (8, 10, 12)
# red team user-days (eval days 4-30) and the hour of their two events; day 4 has no IF threshold
RT = {("U1@DOM1", 4): 10, ("U2@DOM1", 6): 10, ("U3@DOM1", 10): 10, ("U4@DOM1", 15): 12, ("U5@DOM1", 20): 10}


def _hours(first_day: int, lo: float, hi: float, seed: int) -> pd.DataFrame:
    """One row per (user, day, hour) with a score in [lo, hi); the red team hours from the first event on score hi."""
    rng = np.random.RandomState(seed)
    rows = [(u, d, h) for d in range(first_day, 41) for u in USERS for h in HOURS]
    df = pd.DataFrame(rows, columns=["user_id", "day", "hour_of_day"])
    df["s"] = rng.uniform(lo, hi, len(df))
    rt_hour = df.apply(lambda r: RT.get((r["user_id"], r["day"]), 99), axis=1)
    df.loc[df["hour_of_day"] >= rt_hour, "s"] = hi
    return df


def _day_max(hours: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    return hours.groupby(["user_id", "day"], as_index=False)[cols].max()


class ThresholdFloorTests(unittest.TestCase):
    def test_default_floor_unchanged_and_if_floor_can_go_lower(self):
        days = pd.DataFrame({"day": [4, 4, 5, 5], "s": [0.8, 0.6, 0.7, 0.5]})
        self.assertEqual(causal_thresholds(days, "s", [1]).loc[5, 1], 1.0)          # z-score floor kept
        self.assertAlmostEqual(causal_thresholds(days, "s", [1], 0.0).loc[5, 1], 0.8)  # IF: no floor

    def test_if_scores_get_no_alert_under_the_zscore_floor(self):
        h = _hours(4, 0.3, 0.9, seed=1).rename(columns={"s": "score_x"})
        d = _day_max(h, ["score_x"])
        rt_first = ev.rt_first_by(pd.DataFrame(
            [{"user_id": u, "day": dd, "time": (dd - 1) * DAY + hh * HOUR + 5} for (u, dd), hh in RT.items()]), "user_id")
        floored = ev.budget_curves(d, h, "user_id", (("x", "score_x"),), rt_first, "user_day", "t")
        free = ev.budget_curves(d, h, "user_id", (("x", "score_x"),), rt_first, "user_day", "t", min_score=0.0)
        self.assertEqual(floored["alerts_per_day_eval"].max(), 0.0)
        self.assertGreater(free["alerts_per_day_eval"].max(), 0.0)


class AlertListsTests(unittest.TestCase):
    def setUp(self):
        self.h = _hours(4, 0.3, 0.9, seed=2).rename(columns={"s": "score_x"})
        self.d = _day_max(self.h, ["score_x"])
        rt = pd.DataFrame([{"user_id": u, "day": d, "time": (d - 1) * DAY + hh * HOUR + 5 + i}
                           for (u, d), hh in RT.items() for i in range(2)])
        self.rt_first = ev.rt_first_by(rt, "user_id")

    def test_lists_match_budget_curves(self):
        lists = em.AlertLists(self.rt_first)
        lists.add("x", self.d, self.h, "score_x", 0.0)
        curves = ev.budget_curves(self.d, self.h, "user_id", (("x", "score_x"),), self.rt_first, "user_day", "t", 0.0)
        for b in (1, 5, 10):
            alerted, caught, _ = lists.at("x", b)
            row = curves[curves["target_budget"] == b].iloc[0]
            self.assertAlmostEqual(len(em.in_days(alerted, (4, 30))) / ev.N_EVAL_DAYS, row["alerts_per_day_eval"])
            self.assertEqual(len(caught), row["caught_user_day"])

    def test_hour_before_the_attack_is_not_a_catch(self):
        h = self.h.copy()
        key = (h["user_id"] == "U4@DOM1") & (h["day"] == 15)
        h.loc[key, "score_x"] = np.where(h.loc[key, "hour_of_day"] < 12, 0.9, 0.3)   # high only before the 12:00 attack
        lists = em.AlertLists(self.rt_first)
        lists.add("x", _day_max(h, ["score_x"]), h, "score_x", 0.0)
        alerted, caught, _ = lists.at("x", 5)
        self.assertIn(("U4@DOM1", 15), alerted)
        self.assertNotIn(("U4@DOM1", 15), caught)

    def test_day_without_past_scores_has_no_alert(self):
        lists = em.AlertLists(self.rt_first)
        lists.add("x", self.d, self.h, "score_x", 0.0)
        alerted, caught, x = lists.at("x", 5)
        self.assertTrue(np.isinf(x.loc[4]))
        self.assertFalse(any(d == 4 for _, d in alerted))
        self.assertNotIn(("U1@DOM1", 4), caught)

    def test_alert_delay_moves_only_the_latency(self):
        args = (self.d, self.h, "user_id", (("x", "score_x"),), self.rt_first, "user_day", "t", 0.0)
        now, late = ev.budget_curves(*args), ev.budget_curves(*args, alert_delay_s=600)
        self.assertGreater(now["caught_user_day"].max(), 0)
        caught = now["caught_user_day"] > 0
        np.testing.assert_allclose(late.loc[caught, "median_latency_min"], now.loc[caught, "median_latency_min"] + 10)
        same = [c for c in now.columns if c != "median_latency_min"]
        pd.testing.assert_frame_equal(late[same], now[same])

    def test_proc_lists_wait_for_the_process_window(self):
        self.assertEqual(em.PROC_MODELS, {"if_no_ntlm_proc", "if_full_proc", "if_no_ntlm_no_srchost_proc"})
        models = (("if_no_ntlm", "score_x"), ("if_no_ntlm_proc", "score_x"))
        c = em.if_curves(self.d, self.h, models, self.rt_first, "t")
        plain, proc = (c[c["method"] == m].reset_index(drop=True) for m, _ in models)
        caught = plain["caught_user_day"] > 0
        np.testing.assert_allclose(proc.loc[caught, "median_latency_min"],
                                   plain.loc[caught, "median_latency_min"] + em.PROC_WINDOW_S / 60)
        self.assertEqual(list(c["method"].drop_duplicates()), ["if_no_ntlm", "if_no_ntlm_proc"])

    def test_max_abs_diff(self):
        a, b = pd.Series([1.0, np.inf, np.nan, 2.0]), pd.Series([1.0, np.inf, np.nan, 2.5])
        self.assertEqual(em.max_abs_diff(a, b), 0.5)
        self.assertEqual(em.max_abs_diff(pd.Series([np.nan]), pd.Series([1.0])), np.inf)


class MainSmokeTest(unittest.TestCase):
    """main() end to end on invented inputs: catches a change in TV4's API before a real run does."""

    def test_main_runs_and_writes_v7_curves(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lanl, data, rep = tmp / "out", tmp / "data", tmp / "rep"
        for (u, d), hh in RT.items():
            p = lanl / "redteam" / f"day={d}"
            p.mkdir(parents=True, exist_ok=True)
            pd.DataFrame({"time": [(d - 1) * DAY + hh * HOUR + 5 + i for i in range(2)], "user": [u] * 2,
                          "src_comp": ["C17693"] * 2, "dst_comp": ["C1", "C2"]}).to_parquet(p / "data_0.parquet")

        if_cols = [c for _, c in em.IF_MODELS]
        uh = _hours(4, 0.3, 0.9, seed=3)[["user_id", "day", "hour_of_day"]]
        for i, c in enumerate(if_cols):
            uh[c] = _hours(4, 0.3, 0.9, seed=10 + i)["s"].astype(np.float32)
        ud = _day_max(uh, if_cols)
        ud["proc_coverage"] = 0.5
        seeds = uh[["user_id", "day", "hour_of_day"]].copy()
        for i, c in enumerate(if_cols):
            seeds[f"{c}_s0"] = uh[c]
            for s in (1, 2):
                seeds[f"{c}_s{s}"] = _hours(4, 0.3, 0.9, seed=100 * s + i)["s"].astype(np.float32)
        b3 = data / "curated" / "tv6" / "b3"
        b3.mkdir(parents=True)
        uh.to_parquet(b3 / "if_user_hour.parquet")
        ud.to_parquet(b3 / "if_user_day.parquet")
        seeds.to_parquet(b3 / "if_user_hour_seeds.parquet")

        zs_uh = _hours(1, 0.0, 4.0, seed=4)[["user_id", "day", "hour_of_day"]]
        zs_uh["score_full"] = _hours(1, 0.0, 4.0, seed=5)["s"]
        zs_uh["score_no_ntlm"] = _hours(1, 0.0, 4.0, seed=6)["s"]
        zs = _day_max(zs_uh, ["score_full", "score_no_ntlm"])
        zs["primary_src_comp"] = np.where(zs["user_id"] == "U9@DOM1", "C17693", "C1")
        tv4 = lanl / "tv4"
        tv4.mkdir(parents=True)
        zs.to_parquet(tv4 / "alerts_user_day.parquet")
        zs_uh.to_parquet(tv4 / "alerts_user_hour.parquet")
        rt_eval = ev.load_redteam(lanl)
        rt_eval = rt_eval[rt_eval["day"].between(4, 30)]
        ev.budget_curves(zs, zs_uh, "user_id", em.ZS_METHODS, ev.rt_first_by(rt_eval, "user_id"), "user_day",
                         "pre_review").to_parquet(tv4 / "eval_q6_curves.parquet")
        floor = {"label": "every new edge", "alerts_per_day_eval": 3.0, "alerts_per_day_quiet": 2.0,
                 "recall_user_day": 0.6, "recall_event": 0.7}
        (tv4 / "eval_q6_summary.json").write_text(json.dumps(
            {"denominators": {"user_days": len(RT), "events": 2 * len(RT)},
             "floor_rules_user_day": {"R0": floor, "R1": floor | {"label": "NTLM"}}}))

        argv = ["evaluate_ml.py", "--lanl-out", str(lanl), "--data", str(data), "--reports", str(rep)]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(em.main(), 0)
        checks = json.loads((rep / "checks.json").read_text())
        self.assertTrue(checks and all(c["status"] == "PASS" for c in checks), checks)
        curves = pd.read_parquet(data / "curated" / "tv6" / "b6" / "eval_if_curves.parquet")
        self.assertEqual(set(curves["method"]), {m for m, _ in em.IF_MODELS})
        self.assertTrue({"alerts_per_day_eval", "recall_user_day", "recall_event", "median_latency_min"} <= set(curves))
        self.assertGreater(curves["alerts_per_day_eval"].max(), 0.0)
        report = (rep / "report.md").read_text()
        self.assertIn("no X_d on day 4", report)


if __name__ == "__main__":
    unittest.main()
