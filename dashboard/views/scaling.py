"""V9: measured three-engine size scaling with visible resource-limit outcomes."""
import plotly.express as px
import pandas as pd
import streamlit as st

from dashboard.style import style_figure
from dashboard import tv2_data


def comparison(data, column="wall_seconds"):
    ok = data[data.status == "ok"]
    summary = ok.groupby(["engine", "days"], as_index=False).agg(seconds=(column, "median"),
                 minimum=(column, "min"), maximum=(column, "max"), peak_rss_gib=("peak_process_tree_rss_gib", "max"),
                 input_bytes=("input_bytes", "first"), input_rows=("input_rows", "first"), successes=("repeat", "count"))
    # Keep a gap at sizes where an engine did not complete successfully.
    summary = summary.set_index(["engine", "days"]).reindex(pd.MultiIndex.from_product(
        [sorted(data.engine.unique()), sorted(data.days.unique())], names=["engine", "days"])).reset_index()
    summary["error_plus"] = summary.maximum - summary.seconds
    summary["error_minus"] = summary.seconds - summary.minimum
    fig = px.line(summary, x="days", y="seconds", color="engine", markers=True,
                  error_y="error_plus", error_y_minus="error_minus", hover_data=["input_bytes", "input_rows", "peak_rss_gib", "successes"],
                  title="Thời gian trung vị và khoảng min–max của các lượt thành công",
                  labels={"days": "Số ngày dữ liệu", "seconds": "Giây", "engine": "Engine"})
    return style_figure(fig)


def render():
    st.header("V9 · Scaling theo dung lượng")
    st.markdown("**Người dùng:** kỹ sư dữ liệu/SIEM · **Câu hỏi:** Khi log tăng, engine nào còn đáp ứng? · **Quyết định:** Chọn công cụ theo thời gian chạy và ngân sách bộ nhớ.")
    try:
        data = tv2_data.load("scaling_results.parquet")
        meta = tv2_data.metadata("scaling_metadata.json")
    except FileNotFoundError:
        st.info("Chưa có kết quả benchmark thực. View sẽ hiển thị sau khi thí nghiệm hoàn tất.")
        return
    st.caption(f"Cùng dữ liệu thực và truy vấn · {meta['repeats']} lượt cho mỗi cấu hình · giới hạn RSS cây tiến trình {meta['rss_limit_gib']:g} GiB.")
    outcomes = data.assign(completed=data.status.eq("ok")).groupby(["engine", "days"], as_index=False).agg(
        completed=("completed", "sum"), attempted=("repeat", "count"))
    if (outcomes.completed < outcomes.attempted).any():
        st.caption("Điểm trên đồ thị chỉ dùng lượt hoàn thành. Hãy đọc kèm số lượt thành công bên dưới; một lượt thành công chưa chứng minh cấu hình chạy ổn định.")
    measure = st.selectbox("Thời gian", ["Tổng từ lúc mở tiến trình", "Đọc và tổng hợp sau khởi tạo engine"])
    column = "wall_seconds" if measure.startswith("Tổng") else "query_seconds"
    ok = data[data.status == "ok"]
    if not ok.empty:
        st.plotly_chart(comparison(data, column), width="stretch")
    st.dataframe(outcomes, hide_index=True)
    failed = data[data.status != "ok"]
    if not failed.empty:
        st.warning("Một số lượt chạm giới hạn bộ nhớ/thời gian hoặc gặp lỗi. Các lượt đó được ghi riêng, không dùng thời gian dừng làm thời gian hoàn thành.")
        st.dataframe(failed[["engine", "days", "repeat", "status", "wall_seconds", "peak_process_tree_rss_gib"]], hide_index=True)
    st.dataframe(data[["engine", "days", "repeat", "status", "wall_seconds", "query_seconds", "peak_process_tree_rss_gib", "input_rows", "input_bytes"]], hide_index=True)
    st.info("Đo trên một laptop; Spark chạy local[2]. Kết quả hỗ trợ chọn engine cho cấu hình này, chưa đo lợi ích khi thêm máy vào cụm.")
    with st.expander("Điều kiện đo và phiên bản"):
        st.write({k: meta[k] for k in ["versions", "cache", "storage", "memory", "query"]})
