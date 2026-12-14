"""V1: descriptive real-data network rhythm for SOC staffing/context."""
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

from dashboard.style import style_figure
from dashboard import tv2_data

METRICS = {"Đăng nhập thành công của người dùng": ("auth_logons", "Lượt đăng nhập"),
           "Số flow": ("flow_count", "Flow"), "Tổng byte của flow": ("flow_bytes", "Byte")}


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
                                   fillcolor="rgba(15,118,110,0.16)", name="Dải tham chiếu từ lịch sử",
                                   legendgroup="reference", showlegend=n == 0))
    figure.add_trace(go.Scatter(x=x, y=data[metric + "_median"], mode="lines", line={"color": "#0f766e", "dash": "dash"}, name="Trung vị lịch sử"))
    figure.add_trace(go.Scatter(x=x, y=data[metric], mode="lines", line={"color": "#2563eb"}, name=label,
                               customdata=data[["day", "hour"]], hovertemplate="Ngày %{customdata[0]}, giờ tương đối %{customdata[1]}<br>%{y:,.0f}<extra></extra>"))
    figure.update_traces(connectgaps=False)
    figure.update_layout(title="Nhịp hoạt động theo giờ", xaxis_title="Ngày tương đối (giờ được chia trong ngày)", yaxis_title=label)
    if metric.startswith("flow") and data.day.min() <= 16 <= data.day.max():
        figure.add_vline(x=16, line_dash="dot", line_color="#b45309", annotation_text="Ngày 16: giảm độ phủ thu thập")
    return style_figure(figure)


def render():
    st.header("V1 · Nhịp mạng theo giờ")
    st.markdown("**Người dùng:** trưởng nhóm SOC · **Câu hỏi:** Nhịp bình thường và khoảng lệch ở đâu? · **Quyết định:** Chọn thời điểm cần theo dõi hoặc bố trí người trực.")
    try:
        data = tv2_data.load("network_hourly.parquet")
        correlations = tv2_data.load("network_acf.parquet")
        meta = tv2_data.metadata("network_metadata.json")
    except FileNotFoundError:
        st.info("Chưa có gói dữ liệu tổng hợp V1. Hãy chuẩn bị dữ liệu trước khi mở view.")
        return
    st.caption("Dữ liệu LANL thực · clean auth LogOn và raw flows · thời gian tương đối, không phải ngày/giờ lịch.")
    choice = st.selectbox("Chỉ số", list(METRICS))
    metric, label = METRICS[choice]
    maximum = 58 if metric == "auth_logons" else 23
    days = st.slider("Khoảng ngày", 1, maximum, (1, maximum))
    selected = data[data.day.between(*days)]
    st.metric("Tổng trong khoảng chọn", f"{selected[metric].sum():,.0f}")
    if metric.startswith("flow"):
        st.warning("Flows giảm mạnh do thu thập từ ngày 16. Ngày 16–23 chỉ có độ phủ một phần; không diễn giải mức giảm này thành sự cố mạng.")
    st.plotly_chart(timeline(selected, metric, label), width="stretch")
    st.caption("Dải tham chiếu: trung vị ± 3 × 1,4826 × MAD của tối đa 7 ngày trước, cùng giờ tương đối và cùng mức độ phủ; cần ít nhất 3 giá trị lịch sử. Đây là dải mô tả, không phải khoảng tin cậy hay điểm tấn công.")
    left, right = st.columns(2)
    with left:
        profile = selected.groupby("hour", as_index=False)[metric].median()
        fig = px.line(profile, x="hour", y=metric, markers=True, title="Trung vị theo giờ trong ngày",
                      labels={"hour": "Giờ tương đối 0–23", metric: label})
        st.plotly_chart(style_figure(fig), width="stretch")
        st.caption("Giờ cao điểm chỉ được suy ra từ nhịp dữ liệu; mốc lịch và múi giờ gốc đã được ẩn danh.")
    with right:
        subset = correlations[correlations.metric == metric]
        regime = st.selectbox("Chuỗi dùng tính tự tương quan", subset.regime.unique().tolist())
        ac = subset[subset.regime == regime]
        fig = px.line(ac, x="lag_hours", y="acf", title="Tự tương quan theo độ trễ",
                      labels={"lag_hours": "Độ trễ (giờ)", "acf": "Hệ số tự tương quan"})
        for lag in (24, 168):
            if ac.lag_hours.max() >= lag: fig.add_vline(x=lag, line_dash="dot")
        st.plotly_chart(style_figure(fig), width="stretch")
        st.caption("ACF được tính trên chuỗi đầy đủ của chế độ đã chọn, không thay đổi theo bộ lọc hiển thị; 24 giờ là một ngày, 168 giờ là bảy ngày tương đối.")
    with st.expander("Nguồn và phạm vi"):
        st.write({"Nguồn": meta["source"], "Giờ tổng hợp": meta["relative_hours"],
                  "LogOn": meta["clean_logons"], "Flow dùng cho V1": meta["flow_rows_days_1_23"]})
