"""Local dashboard shell; individual project views will be added by their owners."""

import streamlit as st

from dashboard import clock
from dashboard.views import activity_heatmap, entity_profile, example, integration_rehearsal, spread_graph


VIEWS = {
    "Example view": example.render,
    "Integration rehearsal (synthetic)": integration_rehearsal.render,
    "V1 · Network rhythm": None,
    "V2 · Activity heatmap": activity_heatmap.render,
    "V3 · Alert queue": None,
    "V4 · Entity profile": entity_profile.render,
    "V5 · Spread graph": spread_graph.render,
    "V6 · Host clusters (optional)": None,
    "V7 · Threshold selection": None,
    "V8 · Data quality": None,
    "V9 · Scaling": None,
}


def main() -> None:
    st.set_page_config(page_title="LANL investigation dashboard", layout="wide")
    st.title("LANL investigation dashboard")
    clock.sidebar()
    st.info("V2 and V4 read local LANL Parquet data. The example and integration rehearsal use synthetic data; other views are pending.")
    selected = st.sidebar.radio("View", list(VIEWS))
    st.sidebar.caption("Local prototype · synthetic example data")
    render = VIEWS[selected]
    if render is None:
        st.header(selected)
        st.info("This view has not been integrated yet.")
    else:
        render()


if __name__ == "__main__":
    main()
