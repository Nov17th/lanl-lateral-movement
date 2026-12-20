"""Check V8 data: label thresholds, missing days stay 'none', the CSV files of the quality run, the conclusions, the app."""

import unittest
from pathlib import Path

import pandas as pd

from dashboard import quality_data as q


def make_rows(source: str, counts: dict[int, int]) -> pd.DataFrame:
    return pd.DataFrame([(source, d, counts.get(d, 0)) for d in q.DAYS], columns=["source", "day", "rows"])


class CoverageLabelTests(unittest.TestCase):
    def test_thresholds(self):
        typical = 1000
        self.assertEqual(q.coverage_label(1000, typical), "full")
        self.assertEqual(q.coverage_label(500, typical), "full")      # ratio 0.5 is full
        self.assertEqual(q.coverage_label(499, typical), "partial")
        self.assertEqual(q.coverage_label(50, typical), "partial")    # ratio 0.05 is partial
        self.assertEqual(q.coverage_label(49, typical), "sparse")
        self.assertEqual(q.coverage_label(1, typical), "sparse")

    def test_no_rows_is_none_not_zero_ratio(self):
        self.assertEqual(q.coverage_label(0, 1000), "none")

    def test_recompute_uses_the_reference_days_of_each_source(self):
        flows = {d: 1000 for d in range(1, 16)}      # typical day 1000 (median of days 1-15)
        flows.update({16: 200, 24: 10})              # partial, sparse; the rest of the days have no rows
        frame = pd.concat([make_rows("auth", {d: 5 for d in q.DAYS}), make_rows("flows", flows),
                           make_rows("dns", {d: 7 for d in range(27, 59)}), make_rows("proc", {d: 5 for d in q.DAYS})])
        labels = q.recompute_coverage(frame).set_index(["source", "day"])["coverage"]
        self.assertEqual(labels["flows", 1], "full")
        self.assertEqual(labels["flows", 16], "partial")
        self.assertEqual(labels["flows", 24], "sparse")
        self.assertEqual(labels["flows", 25], "none")
        self.assertEqual(labels["dns", 26], "none")
        self.assertEqual(labels["dns", 27], "full")


class HelperTests(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(q.day_ranges([5, 1, 2, 3]), [(1, 3), (5, 5)])
        self.assertEqual(q.format_ranges([1, 2, 3, 5, 7, 8]), "1–3, 5, 7–8")
        self.assertEqual(q.format_ranges([]), "no day")

    def test_matrix_keeps_missing_days_empty(self):
        rows = pd.concat([
            pd.DataFrame({"source": "flows", "day": list(q.DAYS), "rows": [100] * 2 + [0] * 56,
                          "ratio_to_typical": [1.0] * 2 + [0.0] * 56, "coverage": ["full"] * 2 + ["none"] * 56}),
            pd.DataFrame({"source": "auth", "day": list(q.DAYS), "rows": 10, "ratio_to_typical": 2.5, "coverage": "full"})])
        z, text = q.coverage_matrix(rows, sources=("auth", "flows"))
        self.assertTrue(z.loc["flows", 3:].isna().all())              # a day without rows is NaN, never 0
        self.assertEqual(z.loc["flows", 1], 1.0)
        self.assertEqual(z.loc["auth", 1], 1.0)                       # ratio 2.5 is capped at 1
        self.assertEqual(text.loc["flows", 3], "no rows")
        self.assertIn("full", text.loc["flows", 1])

    def test_scorecard_html_follows_table_rules(self):
        card = pd.DataFrame([["a<b", 1234, 0.5, "text"]], columns=["Source", "Rows", "Real gaps (%)", "Use for"])
        out = q.scorecard_html(card)
        self.assertIn("a&lt;b", out)                    # text is escaped
        self.assertIn('<td class="num">1,234</td>', out)
        self.assertIn('<td class="num">0.500</td>', out)
        self.assertNotIn("border-left", out)            # no vertical rules


class QualityFilesTests(unittest.TestCase):
    """The CSV files written by pipeline/run_quality.py (committed in reports/quality/)."""

    @classmethod
    def setUpClass(cls):
        cls.tables = q.load_quality()

    def test_rows_by_day_is_complete(self):
        r = self.tables["rows_by_day"]
        self.assertEqual(list(r.columns), ["source", "day", "rows", "ratio_to_typical", "coverage"])
        self.assertEqual(len(r), 58 * 5)
        self.assertEqual(set(r["source"]), set(q.SOURCES))
        self.assertEqual(len(r.drop_duplicates(["source", "day"])), 58 * 5)
        self.assertEqual(set(r["day"]), set(q.DAYS))

    def test_no_negative_numbers(self):
        for name, frame in self.tables.items():
            numbers = frame.select_dtypes("number")
            self.assertFalse((numbers < 0).any().any(), name)

    def test_labels_agree_with_python_recomputation(self):
        r = self.tables["rows_by_day"]
        mine = q.recompute_coverage(r).merge(r, on=["source", "day"], suffixes=("_py", "_sql"))
        self.assertTrue((mine["coverage_py"] == mine["coverage_sql"]).all())

    def test_none_days_have_no_rows_and_vice_versa(self):
        r = self.tables["rows_by_day"]
        self.assertTrue(((r["coverage"] == "none") == (r["rows"] == 0)).all())

    def test_other_tables_have_their_columns(self):
        t = self.tables
        self.assertEqual(len(t["missing_by_column"]), 30)
        self.assertEqual(set(t["time_vs_day"]["source"]), set(q.SOURCES))
        self.assertEqual(len(t["duplicates_by_day"]), 58 * 5)
        self.assertEqual(len(t["auth_before_after_by_day"]), 58)
        self.assertEqual(set(t["ids_in_auth"]["source"]), {"flows", "dns", "proc", "redteam"})
        self.assertTrue((t["ids_in_auth"]["hosts_in_auth"] <= t["ids_in_auth"]["hosts"]).all())
        self.assertTrue((t["duplicates_by_day"]["dup_rows"] <= t["duplicates_by_day"]["rows"]).all())

    def test_na_is_a_value_not_a_missing_cell(self):
        at = self.tables["auth_type_before_after"]
        self.assertTrue(at["auth_type"].notna().all())
        self.assertEqual(int(at[at["auth_type"] == "N/A"]["rows_clean"].sum()), 207_451_748)
        self.assertEqual(self.tables["rows_by_day"].query("source == 'redteam'")["ratio_to_typical"].isna().all(), True)

    def test_clean_is_a_subset_of_raw(self):
        ba = self.tables["auth_before_after_by_day"]
        self.assertTrue((ba["rows_clean"] <= ba["rows_raw"]).all())
        self.assertTrue((ba["logon_clean"] <= ba["logon_raw"]).all())


class ConclusionTests(unittest.TestCase):
    """The hand-written conclusions make claims about the data. Fail when the data stops agreeing."""

    @classmethod
    def setUpClass(cls):
        cls.tables = q.load_quality()
        cls.conclusions = q.load_conclusions()

    def test_every_source_has_use_and_limits(self):
        self.assertEqual(set(self.conclusions), set(q.SOURCES))
        for source, c in self.conclusions.items():
            self.assertTrue(c["use"].strip() and c["limits"].strip(), source)

    def test_scorecard_has_one_row_per_source_with_filled_placeholders(self):
        card = q.build_scorecard(self.tables, self.conclusions)
        self.assertEqual(card["Source"].tolist(), list(q.SOURCES))
        self.assertEqual(list(card.columns), q.SCORECARD_COLUMNS)
        for text in list(card["Use for"]) + list(card["Limits"]):
            self.assertNotIn("{", text)

    def test_flows_claims(self):
        r = self.tables["rows_by_day"]
        self.assertEqual(q.full_days(r, "flows"), list(range(1, 16)))
        flows_days = set(r[(r["source"] == "flows") & (r["rows"] > 0)]["day"])
        self.assertFalse(flows_days & {25, 26})
        self.assertIn("days 1-23", self.conclusions["flows"]["use"])
        match = self.tables["redteam_flow_match"].iloc[0]
        self.assertLess(match["steps_with_flow_5min"] / match["steps"], 0.02)    # "about 1%"

    def test_dns_and_proc_claims(self):
        r = self.tables["rows_by_day"]
        dns_none = r[(r["source"] == "dns") & (r["coverage"] == "none")]["day"].tolist()
        self.assertEqual(dns_none, [25, 26])
        proc = r[(r["source"] == "proc") & (r["ratio_to_typical"] > 1.5)]["day"].tolist()
        self.assertEqual(proc, [15, 51])
        self.assertEqual(self.tables["duplicates_by_day"].query("source == 'proc'")["dup_rows"].sum(), 0)

    def test_redteam_claims(self):
        r = self.tables["rows_by_day"]
        self.assertEqual(r[r["source"] == "redteam"]["rows"].sum(), 749)
        self.assertEqual(int((r[r["source"] == "redteam"]["rows"] > 0).sum()), 18)
        self.assertEqual(q.derived_numbers(self.tables)["redteam_dups"], "34")

    def test_cleaning_figures_match_the_clean_log(self):
        ba = self.tables["auth_before_after_by_day"]
        self.assertEqual(ba["rows_raw"].sum(), 1_051_430_459)
        self.assertEqual(ba["rows_clean"].sum(), 331_860_902)
        self.assertEqual(ba["logon_missing_raw"].sum(), 90_616)
        self.assertEqual(q.spellings(self.tables["auth_type_before_after"]), (18, 1))


class ViewAndAppTests(unittest.TestCase):
    def test_v8_is_registered_in_the_app(self):
        from dashboard.app import VIEWS
        self.assertIsNotNone(VIEWS["V8 · Data quality"])

    def test_figures_build_and_columns_start_at_zero(self):
        from dashboard.views import data_quality as view
        t = q.load_quality()
        ba = t["auth_before_after_by_day"]
        figures = [view.coverage_figure(t["rows_by_day"]), view.rows_pair_figure(ba), view.gaps_pair_figure(ba),
                   view.spellings_figure(t["auth_type_before_after"])]
        for fig in figures:
            self.assertTrue(fig.layout.title.text)
        self.assertEqual(figures[1].layout.yaxis.rangemode, "tozero")     # bars start at 0
        self.assertEqual(figures[2].layout.yaxis.rangemode, "tozero")
        self.assertIn("N/A", list(figures[3].layout.yaxis.categoryarray))  # the biggest value after cleaning is drawn
        self.assertEqual(figures[3].layout.xaxis.type, "log")             # log scale, so dots and not bars
        self.assertTrue(all(trace.type == "scatter" for trace in figures[3].data))

    def test_missing_files_give_a_clear_message_and_the_page_opens(self):
        from streamlit.testing.v1 import AppTest
        with self.assertRaises(q.QualityDataMissing) as ctx:
            q.load_quality(q.QUALITY_DIR / "nowhere")
        self.assertIn("run_quality.py", str(ctx.exception))
        # the real app page opens without an exception
        at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py"), default_timeout=60).run()
        at.segmented_control(key="dashboard_view").set_value("V8").run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.error), 0)


class LineageAndFaultTests(unittest.TestCase):
    """Pure functions and figures added for V8 Lineage and Testing the checks."""

    def _tiny_lineage(self) -> dict:
        return {
            "layers": ["raw", "clean", "curated", "analysis", "views"],
            "status_counts": {"VERIFIED": 3, "UNKNOWN": 2},
            "nodes": [
                {"id": "raw.auth", "label": "raw.auth", "layer": "raw", "owner": "TV1", "status": "VERIFIED", "status_reason": "ok"},
                {"id": "clean.auth", "label": "clean.auth", "layer": "clean", "owner": "TV3", "status": "VERIFIED", "status_reason": "ok"},
                {"id": "curated.edge", "label": "edge", "layer": "curated", "owner": "TV3", "status": "VERIFIED", "status_reason": "ok"},
                {"id": "tv4.alerts", "label": "TV4 alerts", "layer": "analysis", "owner": "TV4", "status": "UNKNOWN", "status_reason": "no fp"},
                {"id": "V3", "label": "V3", "layer": "views", "owner": "TV4", "status": "UNKNOWN", "status_reason": "upstream"},
            ],
            "edges": [
                {"src": "raw.auth", "dst": "clean.auth"},
                {"src": "clean.auth", "dst": "curated.edge"},
                {"src": "clean.auth", "dst": "tv4.alerts"},
                {"src": "tv4.alerts", "dst": "V3"},
            ],
        }

    def _tiny_fault_df(self) -> pd.DataFrame:
        return pd.DataFrame([
            {"fault_id": "F01", "fault": "dup", "layer": "clean", "C01": "not caught", "C14": "caught",
             "C20": "skip", "K27": "not caught", "verify_clean": "STALE", "verify_curated": "STALE", "needed_new_check": ""},
            {"fault_id": "F16", "fault": "flip", "layer": "curated", "C01": "not caught", "C14": "not caught",
             "C20": "skip", "K27": "caught", "verify_clean": "VERIFIED", "verify_curated": "STALE", "needed_new_check": "K27"},
        ])

    def test_lineage_ancestors_layout_and_summary(self):
        lin = self._tiny_lineage()
        nodes, edges = q.lineage_ancestors(lin, "V3")
        self.assertEqual(nodes, {"raw.auth", "clean.auth", "tv4.alerts", "V3"})
        self.assertNotIn("curated.edge", nodes)
        self.assertIn(("clean.auth", "tv4.alerts"), edges)
        self.assertEqual(q.lineage_ancestors(lin, "missing"), (set(), set()))

        pos = q.lineage_layout(lin)
        self.assertEqual(pos["raw.auth"][0], 0.0)
        self.assertEqual(pos["V3"][0], 4.0)

        msg = q.lineage_unverified_summary(lin)
        self.assertIn("2 of 5", msg)
        self.assertIn("UNKNOWN", msg)

    def test_fault_matrix_grid_and_headline(self):
        df = self._tiny_fault_df()
        z, txt, hov, y_labels, new_cells = q.fault_matrix_grid(df, drop_all_skip=True)
        self.assertNotIn("C20", z.columns)
        self.assertIn("K27", z.columns)
        self.assertIn("verify_curated", z.columns)
        self.assertTrue(y_labels[1].startswith("★ F16"))
        self.assertEqual(new_cells, [(y_labels[1], "K27")])
        self.assertEqual(txt.loc[y_labels[0], "C14"], "✓")
        self.assertEqual(txt.loc[y_labels[1], "verify_curated"], "S")
        self.assertIn("All 2 injected faults are caught", q.fault_headline(df))
        self.assertIn("K27", q.fault_headline(df))

    def test_missing_lineage_and_fault_files_return_none(self):
        self.assertIsNone(q.load_lineage(q.QUALITY_DIR / "does_not_exist.json"))
        self.assertIsNone(q.load_fault_matrix(q.QUALITY_DIR / "does_not_exist.csv"))

    def test_lineage_and_fault_figures_build(self):
        from dashboard.views import data_quality as view
        lin = self._tiny_lineage()
        fig_default = view.lineage_figure(lin)
        fig_traced = view.lineage_figure(lin, trace_view="V3")
        self.assertIn("3 of 5", fig_default.layout.title.text)
        self.assertIn("Tracing V3", fig_traced.layout.title.text)

        fig_fault = view.fault_matrix_figure(self._tiny_fault_df())
        self.assertIn("All 2 injected faults are caught", fig_fault.layout.title.text)
        self.assertEqual(fig_fault.data[0].type, "heatmap")


if __name__ == "__main__":
    unittest.main()
