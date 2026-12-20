"""Supervisor command center: replay-aware operations and explicit retrospective reports."""
import plotly.graph_objects as go
import streamlit as st

from dashboard import clock, monitor_data, overview_data as data, tv2_data
from dashboard.quality_data import QUALITY_DIR
from dashboard.style import HEATMAP, style_figure
from dashboard.ui import WORKSPACES, metric, note, open_view, workspace_name
from dashboard.views import alert_queue


def _alerts(now, hours, budget):
    root = alert_queue._resolve_tv4_dir()
    result, status = {}, {}
    for kind, score in (("user", "score_full"), ("host", "score_host_q3")):
        prefix = f"alerts_{kind}"
        required = [root / f"{prefix}_{grain}.parquet" for grain in ("day", "hour")] if root else []
        if not required or not all(p.is_file() for p in required):
            missing = ", ".join(p.name for p in required if not p.is_file())
            result[kind] = None
            status[kind] = f"Missing tv4/ inputs: {missing}" if required else "tv4/ is unavailable in the data root"
            continue
        try:
            if kind == "user":
                queue = alert_queue.queue(str(root), score, budget)
            else:
                day = alert_queue._read(root, "alerts_host_day")
                hour = alert_queue._read(root, "alerts_host_hour")
                queue = monitor_data.host_queue(day, hour, budget)
            result[kind] = data.visible_alerts(queue, now, hours)
            status[kind] = "Loaded"
        except Exception as exc:
            result[kind], status[kind] = None, f"Could not read {kind} alerts: {type(exc).__name__}"
    return result, status


def coverage_chart(rows, last_day=58):
    sources = ["auth", "flows", "dns", "proc"]
    selected = rows[rows.source.isin(sources)]
    matrix = (selected.pivot(index="source", columns="day", values="ratio_to_typical")
              .reindex(index=sources, columns=range(1, max(1, last_day) + 1)))
    counts = (selected.pivot(index="source", columns="day", values="rows")
              .reindex(index=matrix.index, columns=matrix.columns))
    matrix = matrix.where(counts > 0).clip(upper=1)
    fig = go.Figure(go.Heatmap(z=matrix.to_numpy(), x=list(matrix.columns), y=sources,
        colorscale=HEATMAP, zmin=0, zmax=1, xgap=3, ygap=7, showscale=False,
        customdata=counts.to_numpy(), hoverongaps=False,
        hovertemplate="%{y} · day %{x}<br>%{customdata:,.0f} rows<br>%{z:.2f} × typical day (capped)<extra></extra>"))
    style_figure(fig)
    fig.update_layout(height=215, margin=dict(l=10, r=10, t=10, b=30), xaxis_title="Relative day",
                      yaxis=dict(autorange="reversed"))
    return fig


def render():
    from dashboard.views import master_monitor

    now = clock.ensure()
    with st.container(key="master_workspace", gap="xsmall"):
        title, window, mode, settings = st.columns([1.5, 1.25, 2.6, 1.35], vertical_alignment="center", gap="small")
        title.subheader("Master dashboard", anchor=False)
        section = mode.segmented_control("Master dashboard section",
            ["Monitor", "Dataset intelligence", "All workspaces"], default="Monitor",
            required=True, key="master_section", label_visibility="collapsed")
        if section == "Monitor":
            master_monitor.render(_alerts, window, settings)
        elif section == "Dataset intelligence":
            st.info("Retrospective reports cover the stored dataset, independently of the replay clock.")
            coverage, coverage_status = data.read_table(QUALITY_DIR / "rows_by_day.csv")
            if coverage is not None:
                st.subheader("58-day collection landscape")
                st.plotly_chart(coverage_chart(coverage), width="stretch", theme=None,
                    alt="Collection volume by source and day relative to each source's typical day")
                st.caption("Blank cells mean unavailable or no recorded rows; they do not establish no activity.")
                open_view("V8", "Inspect source quality and cleaning", "master_quality")
            else:
                st.warning(coverage_status)
            _retrospective()
            _investigation_focus(now, data.prerequisites())
        else:
            readiness = data.prerequisites()
            st.caption("Input status checks required files only. Each workspace validates its data when opened.")
            codes = list(WORKSPACES)
            for offset in range(0, len(codes), 3):
                for col, code in zip(st.columns(3), codes[offset:offset + 3]):
                    _, category, _, description, icon = WORKSPACES[code]
                    name = workspace_name(code)
                    with col, st.container(border=True):
                        status = "INPUTS FOUND" if readiness[code] else "INPUTS NEEDED"
                        css = "ready" if readiness[code] else ""
                        st.html(f'<div class="module-card"><span class="module-state {css}">{status}</span>'
                                f'<div class="eyebrow">{code} / {category}</div><h3>{name}</h3><p>{description}</p></div>')
                        open_view(code, "Open workspace", f"master_card_{code}")


def _investigation_focus(now, readiness):
    """Summarize the selected case using the same time-bounded tree as V5/V6."""
    from dashboard import spread_data
    from dashboard.views import spread_graph, host_groups
    from dashboard.process_data import tv6_root

    st.subheader("Investigation focus")
    ctx = st.session_state.get("investigation_context")
    if ctx is None:
        st.caption("Select an alert to connect its entity profile, spread tree, and host communities here.")
        return
    if now < spread_data.raised_at(ctx.time_seconds):
        st.info("The selected investigation is ahead of the replay clock. Advance to its alert hour to view its reach.")
        return
    st.caption(f"{ctx.entity_type.title()} {ctx.entity_id} · tree through {clock.moment(now)} · up to 3 hops")
    if readiness["V5"]:
        try:
            root = str(spread_data.data_root())
            nodes, beyond, _, _ = spread_graph._drawn(root, ctx.entity_type, ctx.entity_id,
                                                       spread_data.start_of(ctx.time_seconds), 3, now)
            a, b, c = st.columns(3)
            a.metric("Hosts within 3 hops", len(nodes))
            b.metric("Accounts in those paths", nodes.src_user.nunique())
            c.metric("Hosts beyond 3 hops", beyond)
            if readiness["V6"]:
                sp = host_groups._spread(str(tv6_root()), root, ctx.entity_type, ctx.entity_id, ctx.time_seconds, now)
                gt = host_groups._store(str(tv6_root()), root).group_table(sp)
                st.caption(f"Full spread reaches {int(gt.is_group.sum())} machine groups. Inspect communities to scope the affected assets.")
        except Exception as exc:
            st.warning(f"Investigation summary unavailable ({type(exc).__name__}). Open the workspace to inspect its inputs.")
    else:
        st.info("The spread input is unavailable for this investigation.")
    for col, target, label in zip(st.columns(3), ("V4", "V5", "V6"), ("Entity profile →", "Spread tree →", "Host communities →")):
        col.button(label, key=f"master_focus_{target}", width="stretch", on_click=alert_queue._open_investigation,
                   args=(ctx.entity_type, ctx.entity_id, ctx.time_seconds, target))


def _retrospective():
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Detection effectiveness")
        root = alert_queue._resolve_tv4_dir()
        curves, _ = data.read_table(root / "eval_q6_curves.parquet") if root else (None, "Unavailable")
        if curves is not None and not curves.empty:
            from dashboard.views.threshold_selection import main_tag, pick_tag
            curves = pick_tag(curves, main_tag(curves))
            rows = curves[(curves.method == "full") & (curves.target_budget == 20)]
            if not rows.empty:
                row = rows.iloc[0]
                metric("Red team event recall", f"{row.recall_event:.1%}", "Stored Full evaluation · target budget 20/day", "amber")
            else:
                st.info("No Full evaluation at budget 20/day in the stored results.")
        else:
            note("V7 / EVALUATION", "Detection results unavailable", "Prepare the threshold evaluation to compare recall, latency, and analyst workload.", "amber")
        open_view("V7", "Explore detection tradeoffs →", "master_thresholds")
    with right:
        st.subheader("Refresh performance")
        runs, _ = data.read_table(tv2_data.directory() / "scaling_results.parquet")
        if runs is not None and not runs.empty:
            ok = runs[(runs.status == "ok") & (runs.days == 58)]
            summary = ok.groupby("engine").wall_seconds.median().sort_values()
            if not summary.empty:
                metric("Lowest measured median runtime", f"{summary.iloc[0]:.2f} s", f"{summary.index[0]} · 58-day stored benchmark", "violet")
            else:
                st.info("No successful 58-day benchmark run is available.")
        else:
            note("V9 / CAPACITY", "Benchmark results unavailable", "Load measured scaling results to compare engines and plan refresh capacity.")
        open_view("V9", "Compare compute performance →", "master_scaling")
