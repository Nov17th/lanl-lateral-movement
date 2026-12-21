"""V8: data quality. Which source can be trusted, on which days, and what cleaning changed.

Reads the small CSV files in reports/quality/ (counts only), written by pipeline/run_quality.py, so it needs no Parquet.
Figure design follows lecture 9: columns start at 0, one-hue scale for amounts, shape as well as colour, direct labels,
a title that states the finding, a caption under each figure, panels lettered a, b, c.
"""

import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from dashboard.quality_data import (LINEAGE_LAYER_LABELS, QualityDataMissing, build_scorecard, coverage_headline,
                                    coverage_matrix, fault_headline, fault_matrix_grid, lineage_ancestors,
                                    lineage_layout, lineage_unverified_summary, load_conclusions, load_fault_matrix,
                                    load_lineage, load_quality, redteam_days, scorecard_html, spellings)
from dashboard.style import BLUE, TEAL, AMBER, style_figure

GRAY = "#94a3b8"        # "before" and "no data"
DARK_GRAY = "#475569"
NO_DATA = "#cbd5e1"
AXIS_TITLE = {"size": 14}
SOURCE_LABELS = {"auth": "auth", "flows": "flows", "dns": "dns", "proc": "proc"}

# Colorblind-safe status encoding: hue + shape + word label (never color alone).
STATUS_STYLE = {
    "VERIFIED": (TEAL, "circle", "●"),
    "STALE": (AMBER, "triangle-up", "▲"),
    "FAILED": ("#b91c1c", "x", "✕"),
    "UNVERIFIED": ("#6d28d9", "diamond", "◆"),
    "UNKNOWN": ("#64748b", "square", "■"),
}


def _tick_days() -> list[int]:
    return [1] + list(range(5, 59, 5)) + [58]


def coverage_figure(rows_by_day) -> go.Figure:
    """Source x day heat map: colour = rows relative to a typical day; grey = no rows; diamonds = red team days."""
    z, text = coverage_matrix(rows_by_day)
    days = list(z.columns)
    labels = [SOURCE_LABELS[s] for s in z.index]
    steps = redteam_days(rows_by_day)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.2, 0.8], vertical_spacing=0.05)
    fig.add_trace(go.Scatter(
        x=steps["day"], y=["red team steps"] * len(steps), mode="markers+text", text=steps["steps"].astype(str),
        textposition="top center", textfont={"size": 11, "color": "#172033"},
        marker={"symbol": "diamond", "size": 13, "color": AMBER, "line": {"width": 1, "color": "#172033"}},
        hovertemplate="Day %{x}: %{text} red team steps<extra></extra>", showlegend=False), row=1, col=1)
    no_data = z.isna().astype(float).where(z.isna())
    fig.add_trace(go.Heatmap(
        z=no_data.to_numpy(), x=days, y=labels, colorscale=[[0, NO_DATA], [1, NO_DATA]], showscale=False,
        text=text.to_numpy(), hovertemplate="%{y} · day %{x}<br>%{text}<extra></extra>", xgap=1, ygap=1), row=2, col=1)
    fig.add_trace(go.Heatmap(
        z=z.to_numpy(), x=days, y=labels, colorscale="Blues", zmin=0, zmax=1, xgap=1, ygap=1,
        text=text.to_numpy(), hovertemplate="%{y} · day %{x}<br>%{text}<extra></extra>", hoverongaps=False,
        colorbar={"title": {"text": "rows ÷ typical day<br>(capped at 1)"}, "len": 0.75, "y": 0.4, "tickvals": [0, 0.5, 1]}),
        row=2, col=1)
    style_figure(fig)
    fig.update_layout(
        title={"text": coverage_headline(rows_by_day), "font": {"size": 15}, "x": 0},
        height=460, margin={"l": 20, "r": 20, "t": 70, "b": 70},
        xaxis2={"title": {"text": "Relative day (1–58)", "font": AXIS_TITLE}, "tickvals": _tick_days(), "tickfont": {"size": 13}},
        yaxis={"showgrid": False, "tickfont": {"size": 13}, "range": [-0.6, 0.9]},
        yaxis2={"autorange": "reversed", "tickfont": {"size": 13}, "showgrid": False})
    fig.add_annotation(x=0, y=-0.2, xref="paper", yref="paper", xanchor="left", showarrow=False,
                       text='<span style="color:#64748b">■</span> grey = no rows at all: no data, not a quiet day',
                       font={"size": 12})
    return fig


def _direct_label(fig: go.Figure, text: str, color: str, y: float) -> None:
    fig.add_annotation(x=1.01, y=y, xref="paper", yref="paper", xanchor="left", showarrow=False, text=text,
                       font={"size": 13, "color": color})


def rows_pair_figure(ba) -> go.Figure:
    """a: auth rows per day, before (raw) and after (clean). Overlaid bars from 0: clean rows are a subset of raw."""
    kept = 100 * ba["rows_clean"].sum() / ba["rows_raw"].sum()
    fig = go.Figure()
    fig.add_trace(go.Bar(x=ba["day"], y=ba["rows_raw"], marker={"color": GRAY, "pattern": {"shape": "/", "fgcolor": DARK_GRAY, "bgcolor": "#e2e8f0"}},
                         hovertemplate="Day %{x}<br>before (raw): %{y:,} rows<extra></extra>"))
    fig.add_trace(go.Bar(x=ba["day"], y=ba["rows_clean"], marker={"color": BLUE},
                         hovertemplate="Day %{x}<br>after (clean): %{y:,} rows<extra></extra>"))
    style_figure(fig)
    fig.update_layout(
        barmode="overlay", showlegend=False, height=340, margin={"l": 20, "r": 150, "t": 60, "b": 20},
        title={"text": f"a · Cleaning keeps {kept:.0f}% of auth rows: machine and service accounts and failed logons go",
               "font": {"size": 15}, "x": 0},
        xaxis={"title": {"text": "Relative day (1–58)", "font": AXIS_TITLE}, "tickvals": _tick_days()},
        yaxis={"title": {"text": "Rows per day", "font": AXIS_TITLE}, "rangemode": "tozero", "tickformat": ".2s"})
    _direct_label(fig, "▨ before (raw)", DARK_GRAY, 0.85)
    _direct_label(fig, "■ after (clean)", BLUE, 0.35)
    return fig


def gaps_pair_figure(ba) -> go.Figure:
    """b: LogOn rows with a real gap per day: bars before cleaning, diamonds after (the 'after' is 0 or close to it)."""
    raw, clean = int(ba["logon_missing_raw"].sum()), int(ba["logon_missing_clean"].sum())
    fig = go.Figure()
    fig.add_trace(go.Bar(x=ba["day"], y=ba["logon_missing_raw"], marker={"color": GRAY, "pattern": {"shape": "/", "fgcolor": DARK_GRAY, "bgcolor": "#e2e8f0"}},
                         hovertemplate="Day %{x}<br>before (raw): %{y:,} LogOn rows with “?”<extra></extra>"))
    fig.add_trace(go.Scatter(x=ba["day"], y=ba["logon_missing_clean"], mode="markers",
                             marker={"symbol": "diamond", "size": 9, "color": BLUE, "line": {"width": 1, "color": "#172033"}},
                             hovertemplate="Day %{x}<br>after (clean): %{y:,} LogOn rows with “?”<extra></extra>"))
    style_figure(fig)
    fig.update_layout(
        showlegend=False, height=300, margin={"l": 20, "r": 150, "t": 60, "b": 20},
        title={"text": f"b · Real gaps on LogOn rows: {raw:,} before cleaning, {clean:,} after", "font": {"size": 15}, "x": 0},
        xaxis={"title": {"text": "Relative day (1–58)", "font": AXIS_TITLE}, "tickvals": _tick_days()},
        yaxis={"title": {"text": "LogOn rows with “?”", "font": AXIS_TITLE}, "rangemode": "tozero"})
    _direct_label(fig, "▨ before (raw)", DARK_GRAY, 0.85)
    _direct_label(fig, "◆ after (clean)", BLUE, 0.1)
    return fig


def spellings_figure(at) -> go.Figure:
    """c: rows per spelling of auth_type, before and after. Log scale, so dots, not bars. Zero rows have no dot."""
    before, after = spellings(at)
    data = at.sort_values(["rows_raw", "rows_clean"], ascending=False)
    names = data["auth_type"].tolist()
    fig = go.Figure()
    for column, symbol, color, label in [("rows_raw", "circle", DARK_GRAY, "before (raw)"),
                                         ("rows_clean", "diamond", BLUE, "after (clean)")]:
        sub = data[data[column] > 0]
        fig.add_trace(go.Scatter(
            x=sub[column], y=sub["auth_type"], mode="markers", marker={"symbol": symbol, "size": 10, "color": color,
                                                                         "line": {"width": 1, "color": "#172033"}},
            hovertemplate="%{y}<br>" + label + ": %{x:,} rows<extra></extra>"))
    style_figure(fig)
    fig.update_layout(
        showlegend=False, height=120 + 24 * len(names), margin={"l": 20, "r": 150, "t": 60, "b": 20},
        title={"text": f"c · One authentication type appears under {before} spellings before cleaning, {after} after",
               "font": {"size": 15}, "x": 0},
        xaxis={"title": {"text": "Rows (log scale)", "font": AXIS_TITLE}, "type": "log"},
        yaxis={"autorange": "reversed", "categoryorder": "array", "categoryarray": names, "tickfont": {"size": 12}})
    _direct_label(fig, "● before (raw)", DARK_GRAY, 0.85)
    _direct_label(fig, "◆ after (clean)", BLUE, 0.78)
    return fig


def lineage_figure(lineage: dict, trace_view: str | None = None) -> go.Figure:
    """Layered left-to-right lineage graph (raw -> clean -> curated -> analysis -> views)."""
    pos = lineage_layout(lineage)
    nodes = lineage.get("nodes", [])
    edges = lineage.get("edges", [])
    active_nodes, active_edges = (
        lineage_ancestors(lineage, trace_view) if trace_view else (set(), set())
    )
    tracing = bool(trace_view and active_nodes)

    fig = go.Figure()

    # Draw dimmed edges first, then highlighted edges on top.
    for is_hi in (False, True):
        ex, ey = [], []
        for edge in edges:
            src, dst = edge["src"], edge["dst"]
            if src not in pos or dst not in pos:
                continue
            hi = (not tracing) or ((src, dst) in active_edges)
            if hi != is_hi:
                continue
            x0, y0 = pos[src]
            x1, y1 = pos[dst]
            ex.extend([x0, x1, None])
            ey.extend([y0, y1, None])
        if ex:
            fig.add_trace(go.Scatter(
                x=ex, y=ey, mode="lines", hoverinfo="skip", showlegend=False,
                line={
                    "width": 1.6 if is_hi else 0.9,
                    "color": "#64748b" if (is_hi and not tracing) else ("#0f766e" if is_hi else "#e2e8f0"),
                },
            ))

    # Draw nodes by status so each status keeps its own shape and color.
    # Place direct labels as white-backed annotations above each marker so edges never strike through text.
    label_annotations = []
    for status, (color, symbol, glyph) in STATUS_STYLE.items():
        grp = [n for n in nodes if n["status"] == status and n["id"] in pos]
        if not grp:
            continue
        for is_hi in (False, True):
            sub = [n for n in grp if ((not tracing) or (n["id"] in active_nodes)) == is_hi]
            if not sub:
                continue
            hover = []
            for n in sub:
                parts = [f"<b>{n['label']}</b> ({n['owner']})", f"Status: {n['status']}"]
                if n.get("rows") is not None:
                    parts.append(f"Rows: {n['rows']:,}")
                if n.get("checks_total") is not None:
                    parts.append(f"Checks: {n['checks_passed']}/{n['checks_total']} passed")
                if n.get("finished_utc"):
                    parts.append(f"Built: {n['finished_utc']}")
                if n.get("code_commit"):
                    parts.append(f"Commit: {n['code_commit'][:8]}")
                if n.get("status_reason"):
                    parts.append(n["status_reason"])
                hover.append("<br>".join(parts))

            fig.add_trace(go.Scatter(
                x=[pos[n["id"]][0] for n in sub],
                y=[pos[n["id"]][1] for n in sub],
                mode="markers",
                marker={
                    "symbol": symbol,
                    "size": 14 if is_hi else 10,
                    "color": color if is_hi else "#e2e8f0",
                    "line": {"width": 1.3 if is_hi else 0.7, "color": "#172033" if is_hi else "#cbd5e1"},
                },
                hovertext=hover,
                hovertemplate="%{hovertext}<extra></extra>",
                name=f"{glyph} {status}",
                showlegend=False,
            ))
            for n in sub:
                nx, ny = pos[n["id"]]
                is_view = n["layer"] == "views"
                label_annotations.append({
                    "x": nx,
                    "y": ny,
                    "xanchor": "left" if is_view else "center",
                    "xshift": 12 if is_view else 0,
                    "yanchor": "middle" if is_view else "bottom",
                    "yshift": 0 if is_view else 10,
                    "text": n["label"],
                    "showarrow": False,
                    "font": {"size": 11, "color": "#172033" if is_hi else "#94a3b8"},
                    "bgcolor": "rgba(255,255,255,0.92)" if is_hi else "rgba(255,255,255,0.72)",
                    "borderpad": 1.5,
                })

    layers = lineage.get("layers") or list(LINEAGE_LAYER_LABELS)
    for x, layer in enumerate(layers):
        fig.add_annotation(
            x=float(x), y=1.11, text=f"<b>{LINEAGE_LAYER_LABELS.get(layer, layer)}</b>",
            xanchor="left" if layer == "views" else "center",
            xshift=12 if layer == "views" else 0,
            showarrow=False, font={"size": 13, "color": "#172033"},
        )

    counts = lineage.get("status_counts") or {}
    verified_n = counts.get("VERIFIED", 0)
    total_n = len(nodes)
    title_text = (
        f"Tracing {trace_view} back to raw: {len(active_nodes)} nodes along its path"
        if tracing
        else f"{verified_n} of {total_n} pipeline nodes are VERIFIED; downstream nodes lack TV3 fingerprints"
    )
    legend_text = "     ".join(
        f'<span style="color:{color}">{glyph}</span> {status} ({counts.get(status, 0)})'
        for status, (color, _, glyph) in STATUS_STYLE.items()
        if counts.get(status, 0) > 0
    )
    style_figure(fig)
    fig.update_layout(
        title={"text": title_text, "font": {"size": 15}, "x": 0},
        height=660,
        margin={"l": 20, "r": 20, "t": 100, "b": 25},
        xaxis={"visible": False, "range": [-0.32, 4.68], "showgrid": False, "zeroline": False},
        yaxis={"visible": False, "range": [-0.07, 1.18], "showgrid": False, "zeroline": False},
    )
    for ann in label_annotations:
        fig.add_annotation(**ann)
    fig.add_annotation(
        x=0, y=1.07, xref="paper", yref="paper", xanchor="left", showarrow=False,
        text=legend_text, font={"size": 12, "color": "#172033"},
    )
    return fig


def fault_matrix_figure(df) -> go.Figure:
    """Faults x check IDs (+ verify_layer) heatmap with redundant symbol coding."""
    z, txt, hov, y_labels, new_cells = fault_matrix_grid(df, drop_all_skip=True)
    cols = list(z.columns)
    has_skip = bool((z == 1).any().any())
    colorscale = [
        [0.0, "#f8fafc"], [0.249, "#f8fafc"],   # 0: not caught
        [0.25, "#e2e8f0"], [0.499, "#e2e8f0"],  # 1: skip
        [0.50, "#dbeafe"], [0.749, "#dbeafe"],  # 2: caught (soft blue fill + ✓ ink)
        [0.75, "#fef3c7"], [1.0, "#fef3c7"],    # 3: verify STALE (soft amber fill + S ink)
    ]
    fig = go.Figure(go.Heatmap(
        z=z.to_numpy(), x=cols, y=y_labels,
        zmin=0, zmax=3, colorscale=colorscale, showscale=False,
        text=txt.to_numpy(), texttemplate="%{text}", textfont={"size": 11, "color": "#172033"},
        customdata=hov.to_numpy(),
        hovertemplate="%{customdata}<extra></extra>",
        xgap=2, ygap=2,
    ))
    # Highlight cells where a newly added check caught a previously missed fault.
    col_idx = {c: i for i, c in enumerate(cols)}
    row_idx = {y: i for i, y in enumerate(y_labels)}
    for yl, cname in new_cells:
        xi, yi = col_idx[cname], row_idx[yl]
        fig.add_shape(
            type="rect", x0=xi - 0.5, x1=xi + 0.5, y0=yi - 0.5, y1=yi + 0.5,
            line={"color": AMBER, "width": 3}, fillcolor="rgba(0,0,0,0)",
        )
    # Subtle divider before verify columns.
    if "verify_clean" in col_idx:
        xv = col_idx["verify_clean"] - 0.5
        fig.add_shape(
            type="line", x0=xv, x1=xv, y0=-0.5, y1=len(y_labels) - 0.5,
            line={"color": "#475569", "width": 1.5, "dash": "dot"},
        )
    style_figure(fig)
    fig.update_layout(
        title={"text": fault_headline(df), "font": {"size": 15}, "x": 0},
        height=560,
        margin={"l": 20, "r": 20, "t": 85, "b": 85},
        xaxis={"tickfont": {"size": 10}, "tickangle": -45, "showgrid": False, "side": "bottom"},
        yaxis={"autorange": "reversed", "tickfont": {"size": 11}, "showgrid": False},
    )
    legend_parts = [
        f'<span style="color:{BLUE}">■</span> ✓ caught by check',
        f'<span style="color:{AMBER}">■</span> S flagged STALE by verify_layer',
    ]
    if has_skip:
        legend_parts.append(f'<span style="color:{DARK_GRAY}">■</span> – skipped')
    legend_parts.extend(["blank = not caught", "★ = needed new check"])
    fig.add_annotation(
        x=0, y=1.06, xref="paper", yref="paper", xanchor="left", showarrow=False,
        text="    ".join(legend_parts),
        font={"size": 12, "color": "#172033"},
    )
    return fig


def render() -> None:
    st.header("V8 · Data quality")
    st.markdown("**User:** data engineer · **Question:** Which sources can be trusted, and on which days? · "
                "**Decision:** Which sources to use for Q1–Q6, and which limits to state.")
    try:
        tables = load_quality()
        card = build_scorecard(tables, load_conclusions())
    except QualityDataMissing as exc:
        st.error(str(exc))
        return
    except Exception as exc:
        st.error(f"Could not read the quality files: {exc}")
        return

    st.subheader("Scorecard")
    st.markdown(scorecard_html(card), unsafe_allow_html=True)
    st.caption("Real gaps: for auth, LogOn rows with “?” in auth_type or logon_type (elsewhere “?” means not applicable, "
               "before cleaning); for the other sources, NULL, “?” or empty cells. Percentages are of raw rows. "
               "Counts come from reports/quality/, produced by pipeline/run_quality.py.")

    st.subheader("Coverage by day")
    st.plotly_chart(coverage_figure(tables["rows_by_day"]), width="stretch")
    st.caption("Colour = rows of the day divided by the rows of a typical day of that source (median of the days it was "
               "fully collected: flows 1–15, dns 27–58, auth and proc 1–58), capped at 1. Grey cells have no rows, so "
               "any count for that day is unknown, not zero. Diamonds mark days with red team steps, with the number of steps.")

    st.subheader("Before and after cleaning (auth)")
    st.caption("Cleaning keeps successful logons of human accounts, so “after” has fewer rows by design.")
    st.plotly_chart(rows_pair_figure(tables["auth_before_after_by_day"]), width="stretch")
    st.plotly_chart(gaps_pair_figure(tables["auth_before_after_by_day"]), width="stretch")
    st.plotly_chart(spellings_figure(tables["auth_type_before_after"]), width="stretch")
    st.caption("c: “?” in auth_type is not applicable outside LogOn and becomes N/A; names cut short by the source log are "
               "merged back into one. A type with no dot in one state has no rows in it.")

    st.subheader("Lineage")
    lineage = load_lineage()
    if lineage is None:
        st.info("Lineage file reports/lineage/lineage.json is not available yet. Run: python pipeline/build_lineage.py --out data")
    else:
        view_ids = [n["id"] for n in lineage.get("nodes", []) if n["layer"] == "views"]
        choice = st.selectbox("Trace a view", ["All (no trace)", *view_ids], key="v8_trace_view")
        traced = None if choice == "All (no trace)" else choice
        st.plotly_chart(lineage_figure(lineage, trace_view=traced), width="stretch")
        st.caption(lineage_unverified_summary(lineage))

    st.subheader("Testing the checks")
    fault_df = load_fault_matrix()
    if fault_df is None:
        st.info("Fault matrix reports/quality/fault_matrix.csv is not available yet. Run: python pipeline/fault_injection.py --out data")
    else:
        st.plotly_chart(fault_matrix_figure(fault_df), width="stretch")
        st.caption("Day-2 sample with 16 injected faults (seed 42). Checks skipped on all faults because dns/proc were not "
                   "copied into the day-2 sample (C20–C27) are omitted. ★ marks faults that required adding a new check "
                   "(F16 led to K27); F15 was edited in place after manifest writing and is caught by verify_layer via "
                   "the Parquet footer SHA-256.")
