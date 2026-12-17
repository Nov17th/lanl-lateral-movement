"""V6 view: matrix, title, legend and table, no Streamlit server needed. The view uses the dashboard clock and the
team's spread tree from main; until this branch is merged there, these tests are skipped."""
import unittest

import numpy as np
import pandas as pd

try:
    import analysis.spread  # noqa: F401
    import dashboard.clock  # noqa: F401
    import dashboard.spread_data  # noqa: F401
except ImportError as exc:   # on this branch alone
    raise unittest.SkipTest(f"{exc.name} is on main") from exc

from dashboard.group_data import SERVERS, assemble, group_table  # noqa: E402
from dashboard.views.host_groups import (BINS, GAP, GRAY_RAMP, RAMP, TEXT_ON, _bin, _evidence_text,  # noqa: E402
                                         build_figure, finding, groups_table, legend_html, matrix_cells)

NOW = 11 * 86400     # end of day 11


def _spread():
    hg = pd.DataFrame({"host": [f"H{i}" for i in range(14)] + ["SRV"],
                       "role": ["workstation"] * 14 + ["server"],
                       "kind": ["group"] * 14 + ["server"],
                       "group_id": ["G001"] * 12 + ["G002"] * 2 + [None],
                       "group_size": [40] * 12 + [9] * 2 + [None]})
    reached = pd.DataFrame({
        "host": [f"H{i}" for i in range(14)] + ["SRV"],
        "t": [10 * 86400 + t for t in list(range(100, 114)) + [50]],   # day 11: past the proc warm-up
        "hop": [1] * 15,
        "via_user": ["u1"] * 12 + ["u2", "u2", "u3"],
        "via_host": ["S"] * 15,
        "proc_day": [1] * 15,
        "n_new": [1] + [0] * 14,
        "host_first_day": [1] * 15,
    })
    return assemble("S", 1, reached, hg)


SUMMARY = pd.DataFrame({"group_id": ["G001", "G002"], "n_hosts": [40, 9]})


class HostGroupsViewTests(unittest.TestCase):
    def test_bins_cover_counts(self):
        assert [_bin(n) for n in (1, 2, 3, 4, 9, 10, 76)] == [0, 1, 1, 2, 2, 3, 3]
        assert len(BINS) == len(RAMP) == len(GRAY_RAMP) == len(TEXT_ON)


    def test_cells_keep_order_and_put_context_columns_apart(self):
        accounts, groups, context, xpos, cells, hid_a, hid_g = matrix_cells(_spread())
        assert accounts == ["u3", "u1", "u2"]                      # first contact order (u3 reached SRV at t=50)
        assert groups == ["G001", "G002"] and context == [SERVERS]
        assert xpos == {"G001": 0.0, "G002": 1.0, SERVERS: 2 + GAP}  # a gap before the servers column
        c = cells.set_index(["account", "column"])
        assert c.loc[("u1", "G001"), "bin"] == 3 and c.loc[("u2", "G002"), "bin"] == 1
        assert (hid_a, hid_g) == (0, 0)


    def test_figure_numbers_colours_and_new_process_mark(self):
        fig, hid_a, hid_g = build_figure(_spread(), {"G001": 40, "G002": 9})
        groups_hm, servers_hm, numbers, marks = fig.data
        assert list(groups_hm.x) == [0.0, 1.0] and list(servers_hm.x) == [2 + GAP]
        assert groups_hm.colorscale[0][1] == RAMP[0] and servers_hm.colorscale[0][1] == GRAY_RAMP[0]
        z = np.array(groups_hm.z, dtype=float)
        assert z[1, 0] == 3 and z[2, 1] == 1 and np.isnan(z[0, 0])  # empty cells stay blank
        assert groups_hm.xgap == 2 and groups_hm.ygap == 2 and groups_hm.showscale is False
        assert "Hosts reached: 12 of 40" in groups_hm.customdata[1][0] and "H11" in groups_hm.customdata[1][0]
        assert list(numbers.text) == ["1", "12", "2"]                # one number per cell, rows in order
        assert list(numbers.textfont.color) == [TEXT_ON[0], TEXT_ON[3], TEXT_ON[1]]   # dark text on light bins
        assert list(marks.x) == [0.33] and "1 host" in marks.hovertext[0]   # u1's new process in G001
        assert "40 hosts" in fig.layout.xaxis.ticktext[0] and fig.layout.xaxis.side == "top"
        assert fig.layout.showlegend is False and (hid_a, hid_g) == (0, 0)


    def test_finding_states_reach_and_order_to_isolate(self):
        sp = _spread()
        title, sub = finding(sp, group_table(sp, SUMMARY), "S", NOW)
        assert title == "By end of day 11, the spread from S had reached 15 hosts: 14 in 2 machine groups, 1 shared server"
        assert sub.startswith("Isolate first <b>G001</b> (12 of 40 hosts reached), then <b>G002</b> (2 of 9 hosts "
                              "reached): 49 hosts in all; check the 1 host outside any group")
        assert "a new process started within 10 min after the logon on 1 host" in sub


    def test_legend_and_table_have_no_blanks_written_as_none(self):
        sp = _spread()
        t = groups_table(group_table(sp, SUMMARY))
        assert t["Group"].tolist() == ["G001", "G002", SERVERS]
        assert t.loc[2, "Hosts in group"] == "–" and t.loc[2, "Hosts isolated, cumulative"] == "–"
        assert t.loc[0, "New process after the logon"] == "1 of 12"
        assert "None" not in t.astype(str).to_string()
        html = legend_html(True, True)
        assert all(b[2] in html for b in BINS) and "not one unit to isolate" in html and "10 min" in html
        assert "not one unit" not in legend_html(False, False)


    def test_evidence_text_marks_current_stage(self):
        ev = pd.DataFrame([{"groups_touched": "2-3", "hit_rate": 0.37, "random": 0.032, "median_hosts_in_touched_groups": 262.0},
                           {"groups_touched": "> 10", "hit_rate": 0.71, "random": 0.31, "median_hosts_in_touched_groups": 2757.0}])
        t = _evidence_text(ev, 2)
        assert "**2-3 touched: 37% vs 3% at random, ~262 hosts**" in t and "selective" in t
        assert "barely better than random" in _evidence_text(ev, 12)
        assert _evidence_text(pd.DataFrame(), 2) is None


if __name__ == "__main__":
    unittest.main()
