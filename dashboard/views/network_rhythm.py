"""V1: descriptive network rhythm and relative periods for closer review."""
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

from dashboard.style import style_figure
from dashboard import tv2_data

METRICS = {"Successful human logons": ("auth_logons", "Logons per hour"),
           "Flow count": ("flow_count", "Flows per hour"),
           "Total flow bytes": ("flow_bytes", "Flow bytes per hour")}

FLOW_PERIODS = {
    "Higher coverage · days 1–15": (1, 15, "full_days_1_15"),
    "Partial coverage · days 16–23": (16, 23, "partial_days_16_23"),
}


def outside_reference(data, metric):
    """Mask hours with an observation outside a complete reference range."""
    upper = data[metric + "_upper"]
    lower = data[metric + "_lower"]
    value = data[metric]
    return ((value > upper) | (value < lower)) & value.notna() & upper.notna() & lower.notna()


def review_hours(data, metric, limit=5):
    """Rank the largest departures, keeping one hour per day."""
    rows = data.loc[outside_reference(data, metric)].copy()
    above = rows[metric] > rows[metric + "_upper"]
    rows["gap"] = (rows[metric] - rows[metric + "_upper"]).where(above, rows[metric + "_lower"] - rows[metric])
    rows["direction"] = above.map({True: "Above", False: "Below"})
    return rows.sort_values(["gap", "hour_bin"], ascending=[False, True]).drop_duplicates("day").head(limit)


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
    figure.add_trace(go.Scatter(x=x, y=data[metric + "_median"], mode="lines", line={"color": "#0f766e", "dash": "dash", "width": 2}, name="Past median"))
    figure.add_trace(go.Scatter(x=x, y=data[metric], mode="lines", line={"color": "#2563eb", "width": 2.5}, name="Observed",
                               customdata=data[["day", "hour"]], hovertemplate="Day %{customdata[0]}, relative hour %{customdata[1]}<br>%{y:,.0f}<extra></extra>"))
    outside = data.loc[outside_reference(data, metric)]
    if not outside.empty:
        figure.add_trace(go.Scatter(
            x=outside.hour_bin / 24 + 1, y=outside[metric], mode="markers",
            marker={"size": 5, "color": "#b45309", "opacity": 0.7},
            name="Outside reference range", customdata=outside[["day", "hour"]],
            hovertemplate="Day %{customdata[0]}, relative hour %{customdata[1]}<br>Observed: %{y:,.0f}<extra>Outside range</extra>"))
    if highlights is None:
        highlights = review_hours(data, metric)
    if not highlights.empty:
        figure.add_trace(go.Scatter(
            x=highlights.hour_bin / 24 + 1, y=highlights[metric], mode="markers",
            marker={"symbol": "circle-open", "size": 13, "color": "#92400e", "line": {"width": 2}},
            name="Top hours for review", customdata=highlights[["day", "hour", "direction"]],
            hovertemplate="Day %{customdata[0]}, relative hour %{customdata[1]}<br>%{customdata[2]} past range: %{y:,.0f}<extra></extra>"))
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
                                  font={"color": "#2563eb", "size": 12})
        if not past.empty:
            past_end = data.loc[past.index[-1], "hour_bin"] / 24 + 1
            figure.add_annotation(x=past_end, y=past.iloc[-1], text="Past median", xanchor="left", xshift=8,
                                  yshift=-12 if near else 0, showarrow=False,
                                  font={"color": "#0f766e", "size": 12})
    return figure


def render():
    st.header("V1 · Hourly network rhythm")
    try:
        data = tv2_data.load("network_hourly.parquet")
        correlations = tv2_data.load("network_acf.parquet")
        meta = tv2_data.metadata("network_metadata.json")
    except FileNotFoundError:
        st.info("The V1 aggregate data package is missing. Prepare the data before opening this view.")
        return
    st.caption("For SOC leads · Find recurring activity and choose relative periods for closer review.")
    st.sidebar.subheader("V1 controls")
    choice = st.sidebar.selectbox("Metric", list(METRICS))
    metric, label = METRICS[choice]
    if metric == "auth_logons":
        st.subheader("Logons follow a recurring daily pattern")
        days = st.sidebar.slider("Day range", 1, 58, (8, 21), key="v1_auth_days")
        regime = "auth_days_1_58"
    else:
        period = st.sidebar.radio("Flow collection coverage", list(FLOW_PERIODS),
                                  key="v1_flow_period")
        first, last, regime = FLOW_PERIODS[period]
        if first == 1:
            st.subheader("Flow activity during higher collection coverage")
            days = st.sidebar.slider("Day range", first, last, (4, 15), key="v1_flow_full_days")
        else:
            st.subheader("Flow measurements reflect partial collection coverage")
            days = st.sidebar.slider("Day range", first, last, (first, last), key="v1_flow_partial_days")
        st.warning("Flow collection becomes partial on day 16 and sparse after day 23. "
                   "Compare activity within the chosen coverage period. Fewer recorded flows can reflect gaps in collection.")
    selected = data[data.day.between(*days)]
    st.caption("Blue: observed · dashed green: past median · pale green: past variation. "
               "Small dots mark every hour outside the reference range. Large rings mark the hours in the table.")
    candidates = review_hours(selected, metric)
    st.plotly_chart(timeline(selected, metric, label, candidates), width="stretch")
    if candidates.empty:
        st.info("No measured hour outside its past reference range in this selection, or too little prior history to compare.")
    else:
        st.markdown("**Top 5 hours for review** · Ranked by distance beyond the reference range, "
                    "with at most one hour per day.")
        unit = {"auth_logons": "logons", "flow_count": "flows", "flow_bytes": "bytes"}[metric]
        formatted = lambda values: [f"{value:,.0f}" for value in values]
        table = pd.DataFrame({
            "Relative time": [f"Day {day}, {hour:02d}:00" for day, hour in zip(candidates.day, candidates.hour)],
            "Direction": candidates.direction.to_numpy(),
            f"Observed ({unit})": formatted(candidates[metric]),
            f"Past median ({unit})": formatted(candidates[metric + "_median"]),
            f"Outside range by ({unit})": formatted(candidates.gap),
        })
        st.dataframe(table, hide_index=True, width="stretch")
    total_label = {"auth_logons": "logons", "flow_count": "flows", "flow_bytes": "flow bytes"}[metric]
    st.caption(f"Total observed {total_label} in days {days[0]}–{days[1]}: {selected[metric].sum():,.0f}. "
               "Hours are relative to the start of the anonymized dataset.")

    profile = selected.groupby("hour", as_index=False)[metric].median()
    peak = int(profile.loc[profile[metric].idxmax(), "hour"])
    fig = px.line(profile, x="hour", y=metric, markers=True,
                  title=f"Highest median at relative hour {peak:02d}",
                  labels={"hour": "Relative hour 0–23", metric: label})
    st.plotly_chart(style_figure(fig), width="stretch")
    st.caption("Median activity at each relative hour across the selected days.")

    with st.expander("Evidence for repetition (autocorrelation)"):
        ac = correlations[(correlations.metric == metric) & (correlations.regime == regime)]
        if ac.empty:
            st.info("Autocorrelation is unavailable for this collection period.")
        else:
            fig = px.line(ac, x="lag_hours", y="acf", title="Similarity after a time shift",
                          labels={"lag_hours": "Shift (hours)", "acf": "Autocorrelation"})
            for lag in (24, 168):
                if ac.lag_hours.max() >= lag:
                    fig.add_vline(x=lag, line_dash="dot", line_color="#b45309")
            st.plotly_chart(style_figure(fig), width="stretch")
            st.caption("24 hours = one relative day. 168 hours = seven days. "
                       "This chart always uses the full collection period for the selected metric.")
    with st.expander("Source, coverage and reference method"):
        st.write({"Source": meta["source"], "Aggregated hours": meta["relative_hours"],
                  "LogOn": meta["clean_logons"], "Flows included in V1": meta["flow_rows_days_1_23"]})
        st.write("The past variation range is the median ± 3 × 1.4826 × MAD from up to seven previous days "
                 "at the same relative hour and coverage level. It summarizes past variation and needs "
                 "at least three observations.")
        st.write("Flow coverage labels compare recorded daily counts with those from days 1–15.")
