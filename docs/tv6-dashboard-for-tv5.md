# TV6 views for TV5: V4 process tab, V6 machine groups, V7 ML line

Status 18/12: TV6 accepts TV5's rules (`docs/migrations.md`, README "Adding a dashboard view") for the V4 process tab
and V6, and both views follow them on TV6's branch `datdq-dev/tv6-work`. The branch merges into main without conflicts.
On main plus this branch, `python -m unittest discover -s tests` runs 187 tests, all passing, 49 of them TV6's.
Once merged, the two views need only the lines below in TV5's files.

## Wiring (TV5's files, once the branch is merged)

`dashboard/views/entity_profile.py`, in place of the placeholder expander at the end of `render()`:

```python
from dashboard.views.process_tab import render_for_entity

    with st.expander("Process activity"):
        render_for_entity(kind.lower(), entity, start_day, end_day)
```

`dashboard/app.py`: import `host_groups` from `dashboard.views` and fill V6's slot:

```python
    "V6 · Host clusters (optional)": host_groups.render,
```

Checked on the real data in a scratch copy of main with these lines added: the shell's V4 with a user (U8946@DOM1)
and a host (C9945) on day 9, the clock moved back from end of day 9 to 12:00, and V6 from a custom alert. There were no
exceptions.

## How each of TV5's rules is met

| Rule (docs/migrations.md, README) | Process tab | V6 |
|---|---|---|
| Read the shell's clock with `dashboard.clock.ensure()`; no second clock | yes; `now=` only for tests | yes |
| Data, selections and derived values at or before the clock, also after it moves back | the period ends at the clock; host counts stop there; a logon counts as followed by a new process only once its 10 min are over | the tree is cut at the clock (`spread_data.tree_at`); a host's new-process flag waits for its 10 min |
| Entity and alert from V3: `InvestigationContext(entity_type, entity_id, time_seconds)`, `time_seconds` = first second of the flagged hour | `render_for_entity` takes the same `entity_type`/`entity_id` words; `render_from_context(ctx)` for a V3 alert | `render()` uses `st.session_state["investigation_context"]` when set, as V5 does |
| Alert availability | nothing before `spread_data.raised_at` (end of the flagged hour); then "Live" or "When the alert was raised" | same, same choice as V5 |
| Another alert or account selected | the host picker starts again from that account's or alert's first host | the tree is rebuilt for the new seed |
| Missing and empty data explicit, not zero | no process data on a day = "unknown, not quiet"; missing tables = message with the build commands | missing inputs listed with their paths; no logons = message |
| Unique widget keys | all start with `key` (default `v4proc`) | all start with `v6_` |
| Plotly styled with `style_figure`, shared colours | `AMBER`, `BLUE` from `dashboard/style.py` | same |
| Labels kept to evaluation | none used | red team evidence in its own expander, marked as an evaluation |
| Tests in the team's runner | `unittest` (no pytest needed) | same |

## Interface

```python
# V4
render_for_entity(entity_type, entity_id, start_day, end_day, key="v4proc", now=None)
# entity_type "host": that host. "user": the hosts the account logged on to remotely in those days up to the clock,
# most logons followed by a new process first, the others in a host picker.

# from a V3 alert, when the V3 -> V4 hand-off is agreed (TV4, TV1, TV5)
process_tab.render_from_context(ctx, key="v4proc_ctx")   # from 24 h before the alert to the clock
host_groups.render_from_context(ctx, key="v6_ctx")       # the spread from the alerted host or account
```

- Days are inclusive relative days, as in V2/V4 (`(time - 1) // 86400 + 1`). The last day ends at the clock.
- A user alert carries an account, not a host. The tab then opens the host the account logged on to in the alert's hour
  with the most logons followed by a new process, counted as known when the alert is raised.
- The period from an alert starts 24 h before it (`spread_data.start_of`), where V5's and V6's spread starts.
- V6 uses the team's tree: `analysis/spread.py` through `dashboard/spread_data.py`, the same calls as V5.

## Data

One folder, the one V4 reads: `LANL_OUT`, or `data/` when it is unset (`process_data.tv6_root`). TV6's tables sit next
to TV3's `clean/` and `curated/`:

| Path under `LANL_OUT` | Built by | Used by |
|---|---|---|
| `clean/proc/day=N/` | `pipeline/run_clean_proc.py` | process tab |
| `curated/tv6/proc_new_flags.parquet`, `curated/tv6/logon_proc/` | `pipeline/run_logon_proc.py` (on TV3's clean auth) | process tab, V6 |
| `curated/tv6/b4/` | `analysis/machine_groups.py` | V6 |
| `curated/tv6/b6/eval_if_curves.parquet` | `analysis/evaluate_ml.py` | V7 ML line |
| `analysis/spread/remote_logon.parquet` | `python analysis/spread.py --out $LANL_OUT` (TV1) | V6, as V5 |

The commands are in `docs/tv6.md`; each one deletes and rewrites only TV6's own folders. `LANL_DATA` can point to a
separate copy of TV6's tables instead. It is optional, and nobody else needs it. The tables are read-only. A host's
query takes under 0.2 s on the full data, and listing an account's hosts over all 58 days takes about 0.2 s. Results are cached.

## What the analyst sees

**Process tab.** User: SOC analyst · Question: what did this host start after people logged on, and is any of it new
to the host? · Decision: isolate the host and check the account, or close.

1. A title that states the finding: the logon followed by the most processes new to the host and not widespread, or
   that there was none. A subtitle with the keys written in (● ○ ▼) and how many logons were followed by a new process.
   No Plotly legend.
2. A timeline of processes started for the first time on the host. Amber = new and not widespread; hollow gray =
   widespread or during the host's warm-up. A blue lane shows the last logon before each. It is zoomed to the new
   processes by default ("Around the new processes" / "Whole period"), and the flagged hour is a shaded band.
3. Tabs, not expanders, so the tab can sit inside V4's expander: the table of every new process, and "How to read this
   tab".

**V6.** User: SOC analyst · Question: after an account is taken over, which groups of machines has the attacker
reached, and did new processes start there? · Decision: isolate whole groups early, not only the hosts seen.

- A title with the finding and a subtitle with the order to isolate (V5's style).
- The account × group matrix: fixed-size cells with the count in each; a blue ordinal ramp for groups and gray for shared
  servers and ungrouped hosts; an amber dot = a new process right after the logon.
- A "groups to isolate" table, then expanders for how the view is built, a table view, and the red team evaluation.
- The machine groups are a fixed map built from all 58 days, used like the asset list a SOC already has. This is
  documented in the view. Only the spread follows the clock.

Why each design choice: `docs/tv6-viz-review.md` (a review against the course's visualization lectures, 16/12).

## Notes for TV5 (found while integrating)

- `dashboard/style.py`: TEAL `#0f766e` fails the palette validator's chroma check (it reads as gray); BLUE and AMBER
  pass. TV6 uses a local de-emphasis gray `#64748b`; a shared `GRAY` would be cleaner.
- `use_container_width` (V4, V2) is deprecated in Streamlit 1.68; `width="stretch"` replaces it. TV6 uses `width=`.
- First remote visit: V6 has no definition of its own; it takes new edges from `analysis/spread.py`, as V5 does. It
  follows whatever TV1 and TV4 agree in the comparison that `docs/migrations.md` asks of them.
