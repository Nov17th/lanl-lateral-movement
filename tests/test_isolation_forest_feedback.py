"""analysis/isolation_forest_feedback.py on invented inputs: which rows leave which fit (only after their verdict, the
proc lists 10 min later), that only those days are refitted and the others keep b3's scores, and that the replay and
the scores reach a fixed point. Run from the repo root: python -m unittest tests.test_isolation_forest_feedback"""
import unittest

import numpy as np
import pandas as pd

from analysis import isolation_forest as iforest
from analysis import isolation_forest_feedback as fb
from dashboard import soc_state as soc

DAY, HOUR = 86_400, 3_600
USERS = [f"U{i}" for i in range(8)]
PARAMS = {"n_estimators": 10, "max_samples": 32, "train_days": 7, "first_day": 4}
PLAIN, PROC = "if_no_ntlm", "if_no_ntlm_proc"


def _inputs(days=12, seed=0):
    rows = [(u, d, h, (d - 1) * 24 + h) for d in range(1, days + 1) for h in range(24) for u in USERS]
    keys = pd.DataFrame(rows, columns=["user_id", "day", "hour_of_day", "hour_bin"])
    X = np.random.RandomState(seed).normal(size=(len(keys), 3)).astype(np.float32)
    return {PLAIN: X, PROC: X.copy()}, keys


def _plain_causal(X, keys, seed):
    """b3's loop, written out: day d scored by a forest fitted on days d-7..d-1."""
    days = keys["day"].to_numpy()
    out = []
    for d in range(PARAMS["first_day"], int(days.max()) + 1):
        tr = (days >= max(1, d - 7)) & (days <= d - 1)
        f = iforest.forest(seed, PARAMS["n_estimators"], PARAMS["max_samples"], 1).fit(X[tr])
        out.append(-f.score_samples(X[days == d]))
    return np.concatenate(out)


def _confirmed(keys, rows, at):
    """One logon in each of these input rows, confirmed at `at` (one time or one per row)."""
    k = keys.loc[list(rows)]
    at = np.broadcast_to(np.asarray(at, dtype=np.int64), (len(k),))
    return pd.DataFrame({"time": k["hour_bin"].to_numpy() * HOUR + 1, "src_user": k["user_id"].to_numpy(),
                         "src_comp": "S", "dst_comp": "D", "alert_id": "A", "confirmed_at": at})


def _row(keys, user, day, hour):
    return int(keys.index[(keys["user_id"] == user) & (keys["day"] == day) & (keys["hour_of_day"] == hour)][0])


class CausalForestTests(unittest.TestCase):
    def setUp(self):
        self.X, self.keys = _inputs()

    def test_without_confirmations_it_is_b3s_loop(self):
        f = fb.CausalForest(self.X, self.keys, PARAMS, threads=1)
        np.testing.assert_array_equal(f.scores(PLAIN, 0), _plain_causal(self.X[PLAIN], self.keys, 0).astype(np.float32))
        with_base = fb.CausalForest(self.X, self.keys, PARAMS, 1, {(PLAIN, 0): np.arange(10.0)})
        np.testing.assert_array_equal(with_base.scores(PLAIN, 0, fb.confirmed_rows(self.keys, None)), np.arange(10.0))
        assert with_base.n_fits == 0                                    # nothing touched: no refit

    def test_a_row_leaves_the_fits_after_its_verdict_only(self):
        r = _row(self.keys, "U3", 5, 10)
        rows = fb.confirmed_rows(self.keys, _confirmed(self.keys, [r], (4 * DAY) + 12 * HOUR))   # verdict day 5 12:00
        assert rows[["row", "day"]].values.tolist() == [[r, 5]]
        f = fb.CausalForest(self.X, self.keys, PARAMS, threads=1)
        assert sorted(f.left_out(rows, PLAIN)) == [6, 7, 8, 9, 10, 11, 12]   # the windows of days 6..12 hold day 5
        assert all(v == (r,) for v in f.left_out(rows, PLAIN).values())
        late = fb.confirmed_rows(self.keys, _confirmed(self.keys, [r], 7 * DAY + 300))      # verdict day 8 00:05
        assert sorted(f.left_out(late, PLAIN)) == [9, 10, 11, 12]            # day 8's forest was fitted at 00:00
        assert sorted(f.left_out(late, PROC)) == [8, 9, 10, 11, 12]          # the proc list's at 00:10: after it

    def test_only_the_touched_days_are_refitted(self):
        base = _plain_causal(self.X[PLAIN], self.keys, 0)
        f = fb.CausalForest(self.X, self.keys, PARAMS, 1, {(PLAIN, 0): base})
        r = _row(self.keys, "U1", 9, 3)
        rows = fb.confirmed_rows(self.keys, _confirmed(self.keys, [r], 8 * DAY + 5 * HOUR))
        out = f.scores(PLAIN, 0, rows)
        assert f.n_fits == 3                                            # days 10, 11, 12
        days = self.keys.loc[self.keys["day"] >= 4, "day"].to_numpy()
        np.testing.assert_array_equal(out[days < 10], base[days < 10])
        lo, hi = f.window(11)                                           # a refitted day: the window less the row
        train = np.delete(self.X[PLAIN][lo:hi], r - lo, axis=0)
        direct = iforest.forest(0, PARAMS["n_estimators"], PARAMS["max_samples"], 1).fit(train)
        want = (-direct.score_samples(self.X[PLAIN][self.keys["day"] == 11])).astype(np.float32)   # stored as b3 does
        np.testing.assert_array_equal(out[days == 11], want)
        f.scores(PLAIN, 0, rows)
        assert f.n_fits == 3                                            # kept for the next call

    def test_confirmed_rows_keep_the_first_verdict_and_skip_unknown_hours(self):
        r = _row(self.keys, "U2", 6, 0)
        c = pd.concat([_confirmed(self.keys, [r, r], [6 * DAY, 5 * DAY + 7200]),
                       _confirmed(self.keys, [r], 6 * DAY).assign(src_user="NOBODY")])
        rows = fb.confirmed_rows(self.keys, c)
        assert rows.values.tolist() == [[r, 6, 5 * DAY + 7200]]


class _Scorer:
    """FeedbackScorer's interface over a CausalForest, without the files."""

    def __init__(self, X, keys):
        self.f = fb.CausalForest(X, keys, PARAMS, threads=1)
        self.keys = keys

    def hour_scores(self, confirmed):
        k = self.keys[self.keys["day"] >= PARAMS["first_day"]].reset_index(drop=True)
        return k.assign(score=self.f.scores(PLAIN, 0, fb.confirmed_rows(self.keys, confirmed)))


class UntilStableTests(unittest.TestCase):
    def setUp(self):
        self.X, self.keys = _inputs(days=14, seed=1)
        self.index = self.keys.reset_index(names="row").set_index(["user_id", "day", "hour_of_day"])["row"]

    def _replay(self, hours):
        """A toy SOC: from day 5, the two highest hours of each day are found malicious an hour after they end."""
        top = hours[hours["day"] >= 5].sort_values("score", ascending=False).groupby("day").head(2)
        rows = self.index.loc[list(zip(top["user_id"], top["day"], top["hour_of_day"]))].to_numpy()
        hb = self.keys.loc[rows, "hour_bin"].to_numpy()
        c = _confirmed(self.keys, rows, (hb + 2) * HOUR)
        empty = pd.DataFrame(columns=soc.COLUMNS["alerts"])
        return soc.SocRun("toy", empty, pd.DataFrame(columns=soc.COLUMNS["actions"]),
                          pd.DataFrame(columns=soc.COLUMNS["eradicated"]), c[soc.COLUMNS["confirmed"]])

    def test_it_reaches_a_fixed_point(self):
        scorer = _Scorer(self.X, self.keys)
        run, hours, rounds = fb.until_stable(self._replay, scorer)
        assert rounds >= 2                                              # the first scores had nothing left out
        assert fb.same_confirmed(self._replay(scorer.hour_scores(run.confirmed)).confirmed, run.confirmed)
        assert rounds <= 14

    def test_it_fails_when_there_is_none(self):
        flip = iter(range(100))

        def replay(hours):   # a replay that is not a function of its scores: confirms, then nothing, then again...
            run = self._replay(hours)
            return run if next(flip) % 2 == 0 else soc.SocRun("toy", run.alerts, run.actions, run.eradicated,
                                                              run.confirmed.iloc[0:0])
        with self.assertRaises(RuntimeError):
            fb.until_stable(replay, _Scorer(self.X, self.keys), max_rounds=6)


if __name__ == "__main__":
    unittest.main()
