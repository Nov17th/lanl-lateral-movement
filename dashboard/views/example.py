"""Illustrate the view contract with synthetic data, not the final V1 view."""

import plotly.express as px
import streamlit as st

from dashboard.mock_data import hourly_activity
from dashboard.style import style_figure


def render() -> None:
    st.header("Example: hourly activity")
    st.caption("Synthetic data · example only · relative hours, not calendar time")
    st.markdown(
        "**User:** SOC analyst  ·  **Question:** When did activity change?  ·  "
        "**Decision:** Which period should be investigated?"
    )
    data = hourly_activity()
    bounds = st.slider("Relative hour range", 0, 11, (0, 11))
    filtered = data[data["relative_hour"].between(*bounds)]
    if filtered.empty or filtered["logins"].isna().all():
        st.info("No observations are available for this range.")
        return
    figure = px.line(
        filtered, x="relative_hour", y="logins", markers=True,
        labels={"relative_hour": "Relative hour", "logins": "Login count"},
        title="Synthetic logins by relative hour",
    )
    figure.update_traces(connectgaps=False)
    st.plotly_chart(style_figure(figure), use_container_width=True)
    st.caption("The gap at hour 8 represents missing coverage, not zero activity.")
