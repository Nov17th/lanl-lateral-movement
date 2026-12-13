# TV6 views for TV5: V4 process tab (b5), V6 machine groups (b4), V7 ML line (b6)

Status: on TV6's branch `datdq-dev/tv6-work` (13/12, not pushed yet), built and tested against TV5's branch
`minhvh-dev`. Everything below is a proposal to agree with TV5, not a fixed API.

## Files (on TV6's branch)

| File | What |
|---|---|
| `dashboard/process_data.py` | Data access, no Streamlit (DuckDB over TV6's Parquet) |
| `dashboard/views/process_tab.py` | `render_process_tab(...)` for V4, `render()` standalone preview |
| `dashboard/ml_overlay.py` | `load_ml_curves()`: the ML line for TV4's V7 (`render(extra_curves=load_ml_curves())`) |
| `tests/test_process_data.py`, `tests/test_process_tab.py`, `tests/test_ml_overlay.py` | 17 tests on invented data (TV5's 8 still pass) |
| `dashboard/group_data.py` | V6 data access, no Streamlit; builds the spread with TV1's `spread()` from `checks/` |
| `dashboard/views/host_groups.py` | V6: `render()` page, `render_from_context(ctx)` from a V3 alert |
| `tests/test_group_data.py`, `tests/test_host_groups.py` | 10 tests on invented data, using TV1's real `spread()` |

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

From a V3 alert (TV4's alert queue puts TV5's `InvestigationContext` in
`st.session_state["investigation_context"]`):

```python
from dashboard.views.process_tab import render_from_context

ctx = st.session_state.get("investigation_context")
if ctx is not None:
    render_from_context(ctx, key="v4proc_ctx")   # alert's day, alert time marked
```

A host alert opens that host. A user alert carries an account, not a host, so it opens the host the account
logged on to in the alert's hour with the most logons followed by a new process; the other hosts from that
hour are in the host picker. Added 11/12; tests `test_user_destinations_*`, `test_resolve_context_*`.

- `focus_time` (optional): `InvestigationContext.time_seconds` of the selected alert; drawn as a
  "Selected alert" line when it falls inside the day range.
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

1. Four numbers: process starts; new here and not widespread; new here but widespread/warm-up; logons
   followed by a new process.
2. Timeline: processes started for the first time on the host (amber = new and not widespread, hollow
   gray = widespread or during the host's warm-up) and, in a blue lane, the last logon before each.
3. Table view with every row of the chart and more columns (account, spread, hosts that ever ran it,
   logon user/source, seconds after the logon, logons in the 10 min before).
4. Caption with definitions and limits (anonymised names, warm-up, rollout cut-off is a display default).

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
  manual seed host and time). A host alert seeds the spread at that host; a user alert at the host the
  account logged on from most in that hour.
- Needs `checks/lanl_spread_check.py` and `checks/lanl_check.py` from main (TV1) next to `dashboard/`: V5 and
  V6 then draw the same tree. Your branch predates them; merging main brings them in.
- Data: `LANL_DATA` as for the process tab, plus `curated/tv6/b4/` (`analysis/machine_groups.py`, 20 s). One spread takes
  under 0.5 s on the full data and is cached.
- Shows: four numbers, the account x group matrix (ordinal blue ramp, binned 1 / 2-3 / 4-9 / 10+, hover per
  cell), the red team evidence for the current stage, a "groups to isolate" table, and a table view.

## Preview without touching the repo

TV6 keeps a local preview script (outside the repo) that exports your branch to a temp folder, adds `checks/`
from main, TV4's V3/V7 views from `hung-dev` and TV6's files, wires preview pages (V3 alert queue, V4 process tab,
V6, V7 with the ML lines) and runs Streamlit; all 35 tests (yours included) pass in that tree. Once the branches
are merged, the same pages need only the `VIEWS` lines above in `dashboard/app.py`.
