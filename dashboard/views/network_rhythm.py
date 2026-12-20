"""V1: descriptive network rhythm and relative periods for closer review."""
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st
from dashboard.ui import view_header

from dashboard.style import style_figure
from dashboard import clock, tv2_data
from dashboard.live_chart import live_chart
from analysis.network_rhythm import acf_rows, add_band

METRICS = {"Successful human logons": ("auth_logons", "Logons per hour"),
           "Flow count": ("flow_count", "Flows per hour"),
           "Total flow bytes": ("flow_bytes", "Flow bytes per hour")}

REVIEW_START_DAY = 15

FLOW_PERIODS = {
    "Higher coverage · days 1–15": (1, 15, "full_days_1_15"),
    "Partial coverage · days 16–23": (16, 23, "partial_days_16_23"),
}


@st.cache_data(show_spinner=False)
def weekly_reference_data(data, metric, minimum_fraction=0.30):
    """Recalculate the weekly reference when loading each data package."""
    regime = "auth_coverage" if metric == "auth_logons" else "flow_coverage"
    return add_band(data, metric, regime, minimum_fraction=minimum_fraction)


def history_status(data, metric):
    counts = data.get(metric + "_history", pd.Series(index=data.index, dtype=float))
    status = pd.Series("No history", index=data.index)
    status.loc[counts >= 3] = "Established history"
    status.loc[counts.between(1, 2)] = "Limited history"
    return status


def completed_hours(data, now):
    """Reveal each aggregate once its full hour has ended."""
    return data.loc[(data.hour_bin + 1) * clock.HOUR <= now].copy()


def above_reference(data, metric):
    """Mask observed hours above the reference upper bound."""
    upper = data[metric + "_upper"]
    value = data[metric]
    return (value > upper) & value.notna() & upper.notna()


def review_hours(data, metric, limit=5):
    """Rank the largest upper-bound exceedances, keeping one hour per day."""
    rows = elevated_hours(data, metric).copy()
    rows["gap"] = rows[metric] - rows[metric + "_upper"]
    rows["direction"] = "Above"
    return rows.sort_values(["gap", "hour_bin"], ascending=[False, True]).drop_duplicates("day").head(limit)


def elevated_hours(data, metric):
    """Select upper-bound exceedances after the two-week review warm-up."""
    eligible = data.hour_bin >= (REVIEW_START_DAY - 1) * 24
    return data.loc[above_reference(data, metric) & eligible]


def timeline(data, metric, label, highlights=None):
    figure = go.Figure()
    x = data.hour_bin / 24 + 1
    valid = data[metric + "_lower"].notna() & data[metric + "_upper"].notna()
    # Separate filled polygons: Plotly can otherwise bridge missing-history gaps.
    blocks = valid.ne(valid.shift()).cumsum()
    for n, (_, block) in enumerate(data[valid].groupby(blocks[valid])):
        bx = block.hour_bin / 24 + 1
        figure.add_trace(go.Scatter(x=bx, y=block[metric + "_lower"], mode="lines", line={"width": 0}, showlegend=False, hoverinfo="skip"))
        figure.add_trace(go.Scatter(x=bx, y=block[metric + "_upper"], mode="lines", line={"width": 0}, fill="tonexty",
                                   fillcolor="rgba(15,118,110,0.16)", name="Past variation",
                                   legendgroup="reference", showlegend=n == 0))
    figure.add_trace(go.Scatter(x=x, y=data[metric + "_median"], mode="lines", line={"color": "#2dd4bf", "dash": "dash", "width": 2}, name="Past median"))
    figure.add_trace(go.Scatter(x=x, y=data[metric], mode="lines", line={"color": "#59adff", "width": 2.5}, name="Observed",
                               customdata=data[["day", "hour"]], hovertemplate="Day %{customdata[0]}, relative hour %{customdata[1]}<br>%{y:,.0f}<extra></extra>"))
    elevated = elevated_hours(data, metric)
    if not elevated.empty:
        details = elevated[["day", "hour"]].assign(history=history_status(elevated, metric))
        figure.add_trace(go.Scatter(
            x=elevated.hour_bin / 24 + 1, y=elevated[metric], mode="markers",
            marker={"size": 5, "color": "#fbbf60", "opacity": 0.7},
            name="Above upper bound", customdata=details,
            hovertemplate="Day %{customdata[0]}, relative hour %{customdata[1]}<br>Observed: %{y:,.0f}<br>%{customdata[2]}<extra>Above upper bound</extra>"))
    if highlights is None:
        highlights = review_hours(data, metric)
    if not highlights.empty:
        details = highlights[["day", "hour", "direction"]].assign(history=history_status(highlights, metric))
        figure.add_trace(go.Scatter(
            x=highlights.hour_bin / 24 + 1, y=highlights[metric], mode="markers",
            marker={"symbol": "circle-open", "size": 13, "color": "#ffd18a", "line": {"width": 2}},
            name="Top hours for review", customdata=details,
            hovertemplate="Day %{customdata[0]}, relative hour %{customdata[1]}<br>%{customdata[2]} past range: %{y:,.0f}<br>%{customdata[3]}<extra></extra>"))
    figure.update_traces(connectgaps=False)
    style_figure(figure)
    figure.update_layout(title=f"Observed {label.lower()} vs recent history", xaxis_title="Relative day", yaxis_title=label,
                         height=410, margin={"l": 25, "r": 90, "t": 55, "b": 25})
    if not data.empty:
        start, end = float(x.iloc[0]), float(x.iloc[-1])
        figure.update_xaxes(range=[start, end + max(0.45, (end - start) * 0.08)])
        observed = data[metric].iloc[-1]
        past = data[metric + "_median"].dropna()
        near = False
        if pd.notna(observed) and not past.empty:
            plotted = pd.concat([data[metric], data[metric + "_upper"], data[metric + "_lower"]]).dropna()
            near = abs(observed - past.iloc[-1]) < 0.08 * (plotted.max() - plotted.min())
        if pd.notna(observed):
            figure.add_annotation(x=end, y=observed, text="Observed", xanchor="left", xshift=8,
                                  yshift=12 if near else 0, showarrow=False,
                                  font={"color": "#59adff", "size": 12})
        if not past.empty:
            past_end = data.loc[past.index[-1], "hour_bin"] / 24 + 1
            figure.add_annotation(x=past_end, y=past.iloc[-1], text="Past median", xanchor="left", xshift=8,
                                  yshift=-12 if near else 0, showarrow=False,
                                  font={"color": "#2dd4bf", "size": 12})
    return figure


def render():
    view_header("V1")
    now = clock.ensure()
    try:
        data = tv2_data.load("network_hourly.parquet")
        meta = tv2_data.metadata("network_metadata.json")
    except FileNotFoundError:
        st.info("The V1 aggregate data package is missing. Prepare the data before opening this view.")
        return
    st.caption("For SOC leads · Find elevated activity and prioritize periods for lateral-movement review.")
    st.caption(f"As of {clock.moment(now)} · Hourly totals appear when each hour ends.")
    controls = st.container(horizontal=True, gap="medium", key="v1_controls")
    choice = controls.selectbox("Metric", list(METRICS), key="v1_metric", width=280)
    metric, label = METRICS[choice]
    band_percent = controls.selectbox(
        "Past variation · minimum width", [10, 20, 30], index=2,
        format_func=lambda value: f"±{value}%", key="v1_band_percent", width=240,
        help="Minimum half-width as a percentage of the past median. The range expands when historical MAD is larger.")
    known = completed_hours(weekly_reference_data(data, metric, band_percent / 100), now)
    if known.empty:
        st.info("The first hourly total appears at day 1 01:00. Advance the shared clock to begin.")
        return
    end_day = int(known.day.max())
    if metric == "auth_logons":
        st.subheader("Logon activity through the shared clock")
        first, last = 1, end_day
        regime = "auth_days_1_58"
        start_key = "v1_auth_start_day"
    else:
        period = controls.radio("Flow collection coverage", list(FLOW_PERIODS),
                                key="v1_flow_period", horizontal=True, width=400)
        first, last, regime = FLOW_PERIODS[period]
        st.subheader("Flow activity through the shared clock")
        last = min(last, end_day)
        start_key = f"v1_flow_start_day_{first}"
        st.warning("Flow collection becomes partial on day 16 and sparse after day 23. "
                   "Compare activity within the chosen coverage period. Fewer recorded flows can reflect gaps in collection.")
        if first > last:
            st.info(f"This collection period begins on day {first}. Advance the shared clock to view it.")
            return
    start = min(max(int(st.session_state.get(start_key, first)), first), last)
    st.session_state[start_key] = start
    start = controls.number_input("Start day", min_value=first, max_value=last, key=start_key, width=140)
    days = (int(start), last)
    selected = known[known.day.between(*days)]
    st.caption(f"Showing completed hours in days {days[0]}–{days[1]}. "
               "The shared clock controls the latest visible hour.")
    st.caption("Blue: observed · dashed green: past median · pale green: past variation. "
               "From day 15, small dots mark hours above the upper bound. Large rings mark the hours in the table.")
    review_started = selected.hour_bin.ge((REVIEW_START_DAY - 1) * 24).any()
    if not review_started:
        st.info("Warm-up · Activity is being observed during the first two weeks. "
                "Review markers and the Top 5 table begin with completed hours on day 15.")
    st.caption("Reference · Same relative hour and position in the 7-day cycle across up to four previous weeks.")
    if selected[metric + "_upper"].isna().all():
        st.info("Collecting weekly history · Comparisons begin once a matching hour from a previous week "
                "with the same collection coverage is available. The first seven days show observed activity.")
    limited = history_status(selected, metric).eq("Limited history").sum()
    if limited:
        st.info(f"Limited history · {limited} visible hours use only 1–2 previous matching weeks. "
                f"The reference range has a minimum half-width of {band_percent}% of its median.")
    candidates = review_hours(selected, metric)
    live_chart(timeline(selected, metric, label, candidates), key="v1_timeline")
    if candidates.empty:
        if review_started:
            st.info("No eligible hour from day 15 onward exceeds the upper bound in this selection.")
    else:
        st.markdown("**Top 5 elevated hours for review** · Ranked by amount above the upper bound, "
                    "with at most one hour per day.")
        unit = {"auth_logons": "logons", "flow_count": "flows", "flow_bytes": "bytes"}[metric]
        formatted = lambda values: [f"{value:,.0f}" for value in values]
        table = pd.DataFrame({
            "Relative time": [f"Day {day}, {hour:02d}:00" for day, hour in zip(candidates.day, candidates.hour)],
            f"Observed ({unit})": formatted(candidates[metric]),
            f"Past median ({unit})": formatted(candidates[metric + "_median"]),
            f"Above upper bound by ({unit})": formatted(candidates.gap),
            "History": history_status(candidates, metric).to_numpy(),
        })
        st.dataframe(table, hide_index=True, width="stretch")
        st.caption("Review the source hosts, destinations and logon paths behind these activity increases.")
    total_label = {"auth_logons": "logons", "flow_count": "flows", "flow_bytes": "flow bytes"}[metric]
    st.caption(f"Total observed {total_label} in days {days[0]}–{days[1]}: {selected[metric].sum():,.0f}. "
               "The current day includes completed hours through the shared clock.")

    with st.container():
        st.subheader("Hourly profile")
        profile = selected.groupby("hour")[metric].median().reindex(range(24)).rename_axis("hour").reset_index()
        if profile[metric].notna().any():
            peak = int(profile.loc[profile[metric].idxmax(), "hour"])
            fig = px.line(profile, x="hour", y=metric, markers=True,
                          title=f"Highest median at relative hour {peak:02d}",
                          labels={"hour": "Relative hour 0–23", metric: f"Median {label.lower()}"})
            fig.update_traces(connectgaps=False)
            fig.update_xaxes(range=[0, 23], dtick=3)
            live_chart(style_figure(fig), key="v1_hour_profile")
            st.caption("Median activity at each relative hour across the visible completed hours.")
        else:
            st.info("Hourly observations are unavailable for this selection.")

    with st.container():
        st.subheader("Evidence for repetition (autocorrelation)")
        segment = known[known.day.between(first, last)]
        ac = pd.DataFrame(acf_rows(segment[metric].to_numpy(), metric, regime))
        if ac.empty:
            st.info("Autocorrelation needs at least four complete hourly observations with variation.")
        else:
            fig = px.line(ac, x="lag_hours", y="acf", title="Similarity after a time shift",
                          labels={"lag_hours": "Shift (hours)", "acf": "Autocorrelation"})
            for lag in (24, 168):
                if ac.lag_hours.max() >= lag:
                    fig.add_vline(x=lag, line_dash="dot", line_color="#b45309")
            live_chart(style_figure(fig), key="v1_acf")
            st.caption("24 hours = one relative day. 168 hours = seven days. "
                       "This chart uses the selected collection period through the shared clock.")
    with st.expander("Source, coverage and reference method"):
        st.write({"Source": meta["source"], "Completed hours shown": len(selected),
                  "As of": clock.moment(now)})
        st.write("The reference uses the same relative hour and position in the 7-day cycle "
                 "across up to four previous weeks with matching collection coverage. "
                 f"Its half-width is the larger of 3 × 1.4826 × MAD and {band_percent}% of the median. "
                 "The lower bound is clipped at zero. The first comparison is available from day 8. "
                 "Review markers and the Top 5 table begin on day 15 after a two-week warm-up. "
                 "Limited history marks comparisons with 1–2 previous matching weeks.")
        st.write("Flow coverage labels compare recorded daily counts with those from days 1–15.")
