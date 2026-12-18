"""V8: data quality. Which source can be trusted, on which days, and what cleaning changed.

Reads the small CSV files in reports/quality/ (counts only), written by pipeline/run_quality.py, so it needs no Parquet.
Figure design follows lecture 9: columns start at 0, one-hue scale for amounts, shape as well as colour, direct labels,
a title that states the finding, a caption under each figure, panels lettered a, b, c.
"""

import plotly.graph_objects as go
import streamlit as st
from dashboard.ui import view_header
from plotly.subplots import make_subplots

from dashboard.quality_data import (QualityDataMissing, build_scorecard, coverage_headline, coverage_matrix,
                                    load_conclusions, load_quality, redteam_days, scorecard_html, spellings)
from dashboard.style import BLUE, AMBER, HEATMAP, style_figure

GRAY = "#94a3b8"        # "before" and "no data"
DARK_GRAY = "#a4b5cc"
NO_DATA = "#30435b"
AXIS_TITLE = {"size": 14}
SOURCE_LABELS = {"auth": "auth", "flows": "flows", "dns": "dns", "proc": "proc"}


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
        textposition="top center", textfont={"size": 11, "color": "#e6edf7"},
        marker={"symbol": "diamond", "size": 13, "color": AMBER, "line": {"width": 1, "color": "#e6edf7"}},
        hovertemplate="Day %{x}: %{text} red team steps<extra></extra>", showlegend=False), row=1, col=1)
    no_data = z.isna().astype(float).where(z.isna())
    fig.add_trace(go.Heatmap(
        z=no_data.to_numpy(), x=days, y=labels, colorscale=[[0, NO_DATA], [1, NO_DATA]], showscale=False,
        text=text.to_numpy(), hovertemplate="%{y} · day %{x}<br>%{text}<extra></extra>", xgap=1, ygap=1), row=2, col=1)
    fig.add_trace(go.Heatmap(
        z=z.to_numpy(), x=days, y=labels, colorscale=HEATMAP, zmin=0, zmax=1, xgap=2, ygap=4,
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
    fig.add_trace(go.Bar(x=ba["day"], y=ba["rows_raw"], marker={"color": GRAY, "pattern": {"shape": "/", "fgcolor": DARK_GRAY, "bgcolor": "#26394f"}},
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
    fig.add_trace(go.Bar(x=ba["day"], y=ba["logon_missing_raw"], marker={"color": GRAY, "pattern": {"shape": "/", "fgcolor": DARK_GRAY, "bgcolor": "#26394f"}},
                         hovertemplate="Day %{x}<br>before (raw): %{y:,} LogOn rows with “?”<extra></extra>"))
    fig.add_trace(go.Scatter(x=ba["day"], y=ba["logon_missing_clean"], mode="markers",
                             marker={"symbol": "diamond", "size": 9, "color": BLUE, "line": {"width": 1, "color": "#e6edf7"}},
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
                                                                         "line": {"width": 1, "color": "#e6edf7"}},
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


def render() -> None:
    view_header("V8")
    try:
        tables = load_quality()
        card = build_scorecard(tables, load_conclusions())
    except QualityDataMissing as exc:
        st.error(str(exc))
        return
    except Exception as exc:
        st.error(f"Could not read the quality files: {exc}")
        return

    coverage_tab, scorecard_tab, cleaning_tab = st.tabs(["Collection coverage", "Source scorecard", "Cleaning impact"])
    with scorecard_tab:
        st.subheader("Scorecard")
        st.markdown(scorecard_html(card), unsafe_allow_html=True)
        st.caption("Real gaps: for auth, LogOn rows with “?” in auth_type or logon_type (elsewhere “?” means not applicable, "
                   "before cleaning); for the other sources, NULL, “?” or empty cells. Percentages are of raw rows. "
                   "Counts come from reports/quality/, produced by pipeline/run_quality.py.")

    with coverage_tab:
        st.subheader("Coverage by day")
        st.plotly_chart(coverage_figure(tables["rows_by_day"]), width="stretch")
        st.caption("Colour = rows of the day divided by the rows of a typical day of that source (median of the days it was "
                   "fully collected: flows 1–15, dns 27–58, auth and proc 1–58), capped at 1. Grey cells have no rows, so "
                   "any count for that day is unknown, not zero. Diamonds mark days with red team steps, with the number of steps.")

    with cleaning_tab:
        st.subheader("Before and after cleaning (auth)")
        st.caption("Cleaning keeps successful logons of human accounts, so “after” has fewer rows by design.")
        st.plotly_chart(rows_pair_figure(tables["auth_before_after_by_day"]), width="stretch")
        st.plotly_chart(gaps_pair_figure(tables["auth_before_after_by_day"]), width="stretch")
        st.plotly_chart(spellings_figure(tables["auth_type_before_after"]), width="stretch")
        st.caption("c: “?” in auth_type is not applicable outside LogOn and becomes N/A; names cut short by the source log are "
                   "merged back into one. A type with no dot in one state has no rows in it.")
