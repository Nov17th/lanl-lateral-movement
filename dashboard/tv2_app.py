"""Local V1/V9 preview, sharing TV5's style and render() contract."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import streamlit as st
from dashboard.views import network_rhythm, scaling

st.set_page_config(page_title="LANL · TV2 V1/V9", layout="wide")
st.title("LANL · Nhịp mạng và khả năng xử lý")
selected = st.sidebar.radio("View", ["V1 · Nhịp mạng", "V9 · Scaling"])
st.sidebar.caption("LANL thực · dữ liệu đã tổng hợp")
(network_rhythm.render if selected.startswith("V1") else scaling.render)()
