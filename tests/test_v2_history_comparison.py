"""V2 keeps earlier-day evidence separate from the selected investigation window."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from dashboard.lanl_data import hourly_counts
from dashboard.views.activity_heatmap import _matrix

class HistoryComparisonTests(unittest.TestCase):
    def _root(self, base: Path, *, omit_day: int | None = None) -> Path:
        rows = {
            1: [("U1723", 8, 4), ("U748", 8, 3)],
            2: [("U748", 8, 2)],
            3: [("U1723", hour, count) for hour, count in zip(range(12, 18), [20, 20, 20, 20, 20, 19])]
               + [("U748", 8, 2)],
            4: [("U1723", 8, 79)],
        }
        for day, groups in rows.items():
            if day == omit_day:
                continue
            events = [
                ((day - 1) * 86400 + hour * 3600 + 1, user, "LogOn", "Success")
                for user, hour, count in groups for _ in range(count)
            ]
            folder = base / "clean" / "auth" / f"day={day}"
            folder.mkdir(parents=True)
            pd.DataFrame(events, columns=["time", "src_user", "auth_orient", "outcome"]).to_parquet(
                folder / "events.parquet", index=False
            )
        return base

    def test_day_four_nine_oclock_keeps_history_and_recent_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._root(Path(directory))
            selected = ["U1723", "U748"]
            now = 3 * 86400 + 9 * 3600
            history = _matrix(hourly_counts(root, "user", selected, 1, 2, now=now), selected)
            recent = _matrix(hourly_counts(root, "user", selected, 3, 4, now=now), selected)
            novel = history.eq(0) & recent.gt(0)

            self.assertEqual(history.loc["U1723", 8], 4)
            self.assertEqual(recent.loc["U1723", 8], 79)
            self.assertEqual(recent.loc["U1723", 12:17].sum(), 119)
            self.assertTrue(novel.loc["U1723", 12:17].all())
            self.assertFalse(novel.loc["U1723", 8])
            self.assertFalse(novel.loc["U748"].any())

            earlier = _matrix(hourly_counts(root, "user", selected, 3, 4,
                                             now=3 * 86400 + 8 * 3600), selected)
            self.assertEqual(earlier.loc["U1723", 8], 0)

    def test_missing_history_never_becomes_known_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._root(Path(directory), omit_day=2)
            selected = ["U1723"]
            history = _matrix(hourly_counts(root, "user", selected, 1, 2, now=4 * 86400), selected)
            recent = _matrix(hourly_counts(root, "user", selected, 3, 4, now=4 * 86400), selected)
            self.assertTrue(history.isna().all().all())
            self.assertFalse((history.eq(0) & recent.gt(0)).any().any())


if __name__ == "__main__":
    unittest.main()
