"""V6 view: figure and evidence text, no Streamlit server needed."""
import numpy as np
import pandas as pd

from dashboard.group_data import SERVERS, assemble
from dashboard.views.host_groups import BINS, RAMP, _bin, _evidence_text, build_figure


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


def test_bins_cover_counts():
    assert [_bin(n) for n in (1, 2, 3, 4, 9, 10, 76)] == [0, 1, 1, 2, 2, 3, 3]
    assert len(BINS) == len(RAMP)


def test_figure_matrix_and_hover():
    sp = _spread()
    fig, hid_a, hid_g = build_figure(sp, {"G001": 40, "G002": 9})
    hm = fig.data[0]
    assert list(hm.x) == ["G001 (40)", "G002 (9)", SERVERS]          # servers after the groups
    assert list(hm.y) == ["u3", "u1", "u2"]                           # first contact order (u3 reached SRV at t=50)
    z = np.array(hm.z, dtype=float)
    assert z[1, 0] == 3                                               # u1 reached 12 hosts of G001 -> "10+"
    assert z[2, 1] == 1 and np.isnan(z[0, 0])                         # 2 hosts -> "2-3"; empty cells stay blank
    assert hm.xgap == 2 and hm.ygap == 2
    assert "Hosts reached: 12 of 40" in hm.customdata[1][0] and "H11" in hm.customdata[1][0]   # 12 listed in full
    assert "With a new process ≤10 min after the logon: 1" in hm.customdata[1][0]
    assert hid_a == 0 and hid_g == 0


def test_evidence_text_marks_current_stage():
    ev = pd.DataFrame([{"groups_touched": "2-3", "hit_rate": 0.37, "random": 0.032, "median_hosts_in_touched_groups": 262.0},
                       {"groups_touched": "> 10", "hit_rate": 0.71, "random": 0.31, "median_hosts_in_touched_groups": 2757.0}])
    t = _evidence_text(ev, 2)
    assert "**2-3 touched: 37% vs 3% at random, ~262 hosts**" in t and "selective" in t
    assert "barely better than random" in _evidence_text(ev, 12)
    assert _evidence_text(pd.DataFrame(), 2) is None
