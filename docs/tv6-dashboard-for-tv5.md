# TV6 views for TV5: V4 process tab (b5), V6 machine groups (b4), V7 ML line (b6)

Status: on TV6's branch `datdq-dev/tv6-work`, built and tested against TV5's branch `minhvh-dev` and against main.
Since 16/12 both views show only what is known at the dashboard clock (`dashboard/clock.py`, on main). Everything below is a proposal to agree with TV5, not a fixed API.

## Files (on TV6's branch)

| File | What |
|---|---|
| `dashboard/process_data.py` | Data access, no Streamlit (DuckDB over TV6's Parquet) |
| `dashboard/views/process_tab.py` | `render_process_tab(...)` for V4, `render()` standalone preview |
| `dashboard/page_text.py` | Title and subtitle as page text (V5's look) and colour keys in sentences, for both views |
| `dashboard/ml_overlay.py` | `load_ml_curves()`: the ML line for TV4's V7 (`render(extra_curves=load_ml_curves())`) |
| `tests/test_process_data.py`, `tests/test_process_tab.py`, `tests/test_ml_overlay.py` | Tests on invented data, including that nothing after the clock shows |
| `dashboard/group_data.py` | V6 data access, no Streamlit; the team's spread tree (`analysis/spread.py` via `dashboard/spread_data.py`) |
| `dashboard/views/host_groups.py` | V6: `render()` page, `render_from_context(ctx)` from a V3 alert |
| `tests/test_group_data.py`, `tests/test_host_groups.py` | Tests on invented data, checked against `analysis/spread.py`'s tree |

## Call it from V4

```python
from dashboard.views.process_tab import render_process_tab

with st.expander("Process activity"):          # or a st.tabs(...) tab
    if kind == "Host":
        render_process_tab(host=entity, start_day=days[0], end_day=days[1], key="v4proc")
    else:  # user profile: let the analyst pick one of the user's destination hosts
        render_process_tab(host=None, start_day=days[0], end_day=days[1],
                           host_options=sorted(visible["dest_host"].unique()), key="v4proc")
```

The tab shows only what is known at the dashboard clock: the days V4 passes are cut at the clock, and days that have
not started yet show a message (with a button that moves the clock there). It reads the clock with
`dashboard.clock.ensure()`; pass `now=` to use another clock value.

From a V3 alert (TV4's alert queue puts TV5's `InvestigationContext` in
`st.session_state["investigation_context"]`):

```python
from dashboard.views.process_tab import render_from_context

ctx = st.session_state.get("investigation_context")
if ctx is not None:
    render_from_context(ctx, key="v4proc_ctx")   # 24 h before the alert up to the clock, alert time marked
```

As in V5 and V6, nothing shows before the alert is raised (the end of the hour it flags); then "Live" follows the
clock and "When the alert was raised" keeps that moment. The period starts 24 h before the alert
(`analysis.spread.LOOK_BACK_H`), where V5's and V6's spread starts, so the three views cover the same time.

A host alert opens that host. A user alert carries an account, not a host, so it opens the host the account
logged on to in the alert's hour with the most logons followed by a new process, as known when the alert is raised
(a logon counts once its 10-min window has ended within that hour); the other hosts from that hour are in the host
picker. Added 11/12; tests `test_user_destinations_*`, `test_resolve_context_*`.

- `focus_time` (optional): `InvestigationContext.time_seconds` of the selected alert; drawn as a
  "Selected alert" line when it falls inside the period shown.
- Days are inclusive relative days, same convention as V2/V4 (`(time - 1) // 86400 + 1`).
- Widget keys start with the `key` argument, so they don't clash with `v4_*`.

## Data

- Environment variable **`LANL_DATA`** (proposal) = folder holding `clean/proc/` and `curated/tv6/`
  (TV6 b1–b2 outputs, about 1.3 GB). Unset or incomplete → the tab shows an explanatory message, no error.
- Read-only; one query per host and period, under 0.2 s on the full data; results are cached.
- Logons come from TV6 b2's `logon_proc`, built on TV3's clean auth layer (`clean/auth`).

## What it shows

User: SOC analyst · Question: what did this host start after people logged on, and is any of it new to
the host? · Decision: isolate the host and check the account, or close.

1. A title that states the finding (the logon followed by the most processes new to the host and not
   widespread, or that there was none) and a subtitle with the keys written in (● ○ ▼) and how many logons were
   followed by a new process (only logons whose 10-min window has ended by the clock). No Plotly legend.
2. Timeline: processes started for the first time on the host (amber = new and not widespread, hollow
   gray = widespread or during the host's warm-up) and, in a blue lane, the last logon before each. Zoomed to the
   new processes by default ("Around the new processes" / "Whole period"); the flagged hour is a shaded band.
3. Tabs (not expanders, so the tab can sit in your expander): the table of every new process (account, spread,
   hosts that ran it up to the clock, logon user/source, seconds after the logon, logons in the 10 min before), and
   "How to read this tab" (definitions and limits).
Why each choice: `docs/tv6-viz-review.md` (review against the course's visualization lectures, 16/12).

Checked: chart colours (`AMBER`, `BLUE` from `dashboard/style.py`) pass the colour-blind validator;
categories are also coded by fill and shape; the x axis always spans the selected days; rendered and
inspected for 4 hosts (normal, unlabelled, busy server, warm-up).

## Notes for TV5 (found while integrating)

- `dashboard/style.py`: TEAL `#0f766e` fails the palette validator's chroma check (reads as gray);
  BLUE and AMBER pass. The tab uses a local de-emphasis gray `#64748b`; a shared `GRAY` would be cleaner.
- Streamlit 1.68 deprecates `use_container_width`; `width="stretch"` replaces it (used here).
- The app banner says V4 uses invented data; the process tab uses real data.
- `docs/tv5_plan.md` and `docs/migration_docs/dashboard_usage.md` link to `stage2_assumptions.md`,
  but the file is `assumptions.md`.

## V6 · Machine groups (added 13/12)

User: SOC analyst · Question: after an account is taken over, which groups of machines has the attacker
reached, and did new processes start there? · Decision: isolate whole groups early, not only the hosts seen.

```python
from dashboard.views import host_groups
VIEWS["V6 · Machine groups"] = host_groups.render          # your slot "V6 · Host clusters (optional)"
# from a V3 alert, inside another page:
host_groups.render_from_context(st.session_state["investigation_context"], key="v6_ctx")
```

- `render()` uses the V3 alert when `investigation_context` is set (a toggle lets the analyst switch to a
  manual host or account and alert time). The spread starts at the alerted host or account itself.
- The spread is the team's tree (`analysis/spread.py`, through `dashboard/spread_data.py`), as known at the
  dashboard clock (`dashboard/clock.py`): nothing before the alert is raised, then "Live" or "When the alert was
  raised", as in V5. All three files are on main; V6 needs them next to `dashboard/`.
- Data: `LANL_DATA` as for the process tab, plus `curated/tv6/b4/` (`analysis/machine_groups.py`, 20 s), and
  `LANL_OUT/analysis/spread/remote_logon.parquet` (`python analysis/spread.py --out $LANL_OUT`, ~10 s). A tree takes
  about 0.2 s on the full data and is cached.
- Shows: a title with the finding and a subtitle with the order to isolate (V5's style), the account x group
  matrix (fixed-size cells with the count in each; blue ordinal ramp for groups, gray for shared servers and
  ungrouped hosts; amber dot = a new process right after the logon; at most 11 group columns, the rest in the
  table), a "groups to isolate" table, and expanders for how the view is built and a table view. The red team evidence for the current stage sits in its own
  expander, marked as an evaluation with the labels of the whole period, not something the analyst has at the clock.
- A reached host's "new process" flag stays unknown until the 10-min window after the logon that reached it has
  ended by the clock.

## Preview without touching the repo

TV6 keeps a local preview script (outside the repo) that exports your branch to a temp folder, adds
`analysis/spread.py`, `dashboard/spread_data.py` and `dashboard/clock.py` from main, TV4's V3/V7 views from `hung-dev` and TV6's files, wires preview pages (V3 alert queue, V4 process tab,
V6, V7 with the ML lines) and runs Streamlit; all tests (yours included) pass in that tree. Once the branches
are merged, the same pages need only the `VIEWS` lines above in `dashboard/app.py`.
