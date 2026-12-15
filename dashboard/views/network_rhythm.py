"""V1: descriptive real-data network rhythm for SOC staffing/context."""
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

from dashboard.style import style_figure
from dashboard import tv2_data

METRICS = {"Successful human logons": ("auth_logons", "Logons"),
           "Flow count": ("flow_count", "Flow"), "Total flow bytes": ("flow_bytes", "Byte")}


def timeline(data, metric, label):
    figure = go.Figure()
    x = data.hour_bin / 24 + 1
    valid = data[metric + "_lower"].notna() & data[metric + "_upper"].notna()
    # Separate filled polygons: Plotly can otherwise bridge missing-history gaps.
    blocks = valid.ne(valid.shift()).cumsum()
    for n, (_, block) in enumerate(data[valid].groupby(blocks[valid])):
        bx = block.hour_bin / 24 + 1
        figure.add_trace(go.Scatter(x=bx, y=block[metric + "_lower"], mode="lines", line={"width": 0}, showlegend=False, hoverinfo="skip"))
        figure.add_trace(go.Scatter(x=bx, y=block[metric + "_upper"], mode="lines", line={"width": 0}, fill="tonexty",
                                   fillcolor="rgba(15,118,110,0.16)", name="Historical reference band",
                                   legendgroup="reference", showlegend=n == 0))
    figure.add_trace(go.Scatter(x=x, y=data[metric + "_median"], mode="lines", line={"color": "#0f766e", "dash": "dash"}, name="Historical median"))
    figure.add_trace(go.Scatter(x=x, y=data[metric], mode="lines", line={"color": "#2563eb"}, name=label,
                               customdata=data[["day", "hour"]], hovertemplate="Day %{customdata[0]}, relative hour %{customdata[1]}<br>%{y:,.0f}<extra></extra>"))
    figure.update_traces(connectgaps=False)
    figure.update_layout(title="Hourly activity", xaxis_title="Relative day (fractional hours)", yaxis_title=label)
    if metric.startswith("flow") and data.day.min() <= 16 <= data.day.max():
        figure.add_vline(x=16, line_dash="dot", line_color="#b45309", annotation_text="Day 16: collection coverage drops")
    return style_figure(figure)


def render():
    st.header("V1 · Hourly network rhythm")
    st.markdown("**User:** SOC lead · **Question:** What is the recurring activity pattern and where does it vary? · **Decision:** Choose periods for closer monitoring or staffing.")
    try:
        data = tv2_data.load("network_hourly.parquet")
        correlations = tv2_data.load("network_acf.parquet")
        meta = tv2_data.metadata("network_metadata.json")
    except FileNotFoundError:
        st.info("The V1 aggregate data package is missing. Prepare the data before opening this view.")
        return
    st.caption("Real LANL data · clean auth LogOn and raw flows · anonymized relative time, not calendar dates or clock time.")
    choice = st.selectbox("Metric", list(METRICS))
    metric, label = METRICS[choice]
    maximum = 58 if metric == "auth_logons" else 23
    days = st.slider("Day range", 1, maximum, (1, maximum))
    selected = data[data.day.between(*days)]
    st.metric("Total in selected range", f"{selected[metric].sum():,.0f}")
    if metric.startswith("flow"):
        st.warning("Flow collection drops sharply from day 16. Days 16–23 have partial coverage; do not interpret this drop as a network incident.")
    st.plotly_chart(timeline(selected, metric, label), width="stretch")
    st.caption("Reference band: median ± 3 × 1.4826 × MAD from up to 7 previous days at the same relative hour and coverage level; at least 3 historical values are required. This is descriptive, not a confidence interval or an attack score.")
    left, right = st.columns(2)
    with left:
        profile = selected.groupby("hour", as_index=False)[metric].median()
        fig = px.line(profile, x="hour", y=metric, markers=True, title="Median activity by hour of day",
                      labels={"hour": "Relative hour 0–23", metric: label})
        st.plotly_chart(style_figure(fig), width="stretch")
        st.caption("Peak hours describe the observed rhythm; original calendar dates and timezone have been anonymized.")
    with right:
        subset = correlations[correlations.metric == metric]
        regime = st.selectbox("Autocorrelation series", subset.regime.unique().tolist())
        ac = subset[subset.regime == regime]
        fig = px.line(ac, x="lag_hours", y="acf", title="Autocorrelation by lag",
                      labels={"lag_hours": "Lag (hours)", "acf": "Autocorrelation"})
        for lag in (24, 168):
            if ac.lag_hours.max() >= lag: fig.add_vline(x=lag, line_dash="dot")
        st.plotly_chart(style_figure(fig), width="stretch")
        st.caption("ACF uses the complete selected collection segment, independently of the display filter; 24 hours is one relative day and 168 hours is seven relative days.")
    with st.expander("Source and scope"):
        st.write({"Source": meta["source"], "Aggregated hours": meta["relative_hours"],
                  "LogOn": meta["clean_logons"], "Flows included in V1": meta["flow_rows_days_1_23"]})
