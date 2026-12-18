# TV6: proc, Isolation Forest, V6, tab tiến trình (V4), đường ML (V7)

Phần việc của TV6 theo plan: b1 nạp `proc`, b2 ghép `proc` với `auth`, b3 Isolation Forest, b4 V6 (nhóm máy),
b5 tab tiến trình trong V4, b6 đường ML trên V7, b7 báo cáo và slide. Code đặt theo bố cục chung của repo:
`pipeline/` làm sạch và tích hợp, `analysis/` mô hình và đánh giá, `dashboard/` các view, `reports/tv6/` kết quả.

## Cài đặt

```bash
python3.11 -m venv .venv-tv6
.venv-tv6/bin/pip install -r requirements.txt -r requirements-dashboard.txt pyarrow==24.0.0 scikit-learn==1.9.1 networkx==3.6.1
export LANL_OUT=<thư mục Parquet chung của nhóm>   # có auth/, proc/, redteam/, clean/ và curated/ của TV3
# export LANL_DATA=<thư mục riêng>                 # tuỳ chọn: để clean/proc/ và curated/tv6/ ngoài LANL_OUT
```

Mặc định các bảng của TV6 (`clean/proc/`, `curated/tv6/`) nằm ngay trong `$LANL_OUT`, cạnh `clean/` và `curated/`
của TV3: V4 và tab tiến trình đọc cùng một thư mục (thống nhất với TV5, 18/12). Các lệnh dưới ghi vào
`${LANL_DATA:-$LANL_OUT}`: thư mục riêng nếu có đặt `LANL_DATA`, không thì `$LANL_OUT`. Các bước chỉ xoá và ghi lại
thư mục của chính TV6 (`clean/proc/`, `curated/tv6/...`), không đụng tới dữ liệu của người khác.

Ba gói cuối (pyarrow, scikit-learn, networkx) TV6 cần nhưng chưa có trong `requirements.txt` của nhóm. Kết quả trong
`reports/tv6/` được sinh với duckdb 2.0.1, pandas 3.0.2, numpy 2.4.6, pyarrow 24.0.0, scikit-learn 1.9.1, networkx 3.6.1
(ghi trong `manifest.json` của từng bước), khác phiên bản của nhóm (duckdb 2.0.0, pandas 3.1.1); chưa chạy lại TV6
trên phiên bản của nhóm.

Tầng clean và curated của TV3 phải có sẵn trong `$LANL_OUT` (chạy `pipeline/run_clean_auth.py` và
`pipeline/run_curated.py`, xem README). Bước b3 và b6 cần code của TV4 (`analysis/feature_spec.py`,
`analysis/evaluate_q6.py`, branch `hung-dev`). Số trong `reports/tv6/isolation_forest/` và `reports/tv6/evaluate_ml/`
được sinh với commit `57d5308` của branch đó (ghi trong `manifest.json` của hai bước). Chừng nào branch chưa merge vào
main thì truyền `--src <checkout của hung-dev ở commit 57d5308>`, và chạy chuỗi lệnh của TV4 trước (xem
`docs/tv6-iteration-log.md`, mục 5). Từ commit `e14f2c8` (17/12) TV4 đổi cách đặt ngưỡng, cách tính bắt được và độ trễ,
và cả đầu vào đặc trưng, nên chạy trên bản đó sẽ ra số khác; b3 và b6 sẽ chạy lại khi code của TV4 vào main.

## Chạy, theo thứ tự (từ thư mục gốc của repo)

| Bước | Lệnh | Thời gian | Kết quả dữ liệu | Báo cáo |
|---|---|---|---|---|
| b1 | `python -I pipeline/run_clean_proc.py --raw "$LANL_OUT/proc" --ref "$LANL_OUT" --out "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~50 s | `clean/proc/`, `curated/tv6/{host_proc,proc_rarity}` | `reports/tv6/clean_proc/` |
| b2 | `python -I pipeline/run_logon_proc.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~2,5 phút | `curated/tv6/{proc_new_flags,logon_proc,host_hour_proc,user_hour_proc}`, `curated/tv6/c17693_hosts.csv` (có tên máy nên để ở thư mục dữ liệu, không commit) | `reports/tv6/logon_proc/` |
| b3 | `python -I analysis/isolation_forest.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~5 phút | `curated/tv6/b3/` | `reports/tv6/isolation_forest/` |
| b4 | `python -I analysis/machine_groups.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}" --overwrite` | ~20 s | `curated/tv6/b4/` | `reports/tv6/machine_groups/` |
| b6 | `python -I analysis/evaluate_ml.py --lanl-out "$LANL_OUT" --data "${LANL_DATA:-$LANL_OUT}"` | ~5 s | `curated/tv6/b6/eval_if_curves.parquet` | `reports/tv6/evaluate_ml/` |
| Bàn giao b1 cho TV2 | `python -I pipeline/make_proc_handoff.py --data "${LANL_DATA:-$LANL_OUT}"` | ~30 s | | `reports/tv6/handoff/` |

- Phụ thuộc: b2 cần b1; b3 cần b2 và kết quả của TV4; b6 cần b3 và kết quả đánh giá của TV4; b4 chỉ cần
  curated của TV3. Đầu vào thay đổi thì chạy lại bước đó và các bước sau nó.
- Mỗi bước tự kiểm tra (PASS/FAIL trong `checks.json`). Có kiểm tra FAIL thì kết quả cũ được giữ nguyên.
- `manifest.json` ghi đầu vào, phiên bản thư viện và sha256 của đầu ra (truy nguồn gốc). `report.md` là bản
  cho người đọc, do script sinh ra, không sửa tay.
- Không có bước nào đọc nhãn red team trước khi mô hình hay bản đồ nhóm máy đã ghi xong. Nhãn chỉ dùng để đánh
  giá (b6, phần cuối b4).

## Dashboard (b4, b5, b6)

| File | Việc |
|---|---|
| `dashboard/process_data.py`, `dashboard/views/process_tab.py` | Tab tiến trình trong V4; chỉ hiện những gì đã biết tới mốc "now" của đồng hồ chung `dashboard/clock.py` (trên main) |
| `dashboard/group_data.py`, `dashboard/views/host_groups.py` | V6: ma trận tài khoản × nhóm máy; cây lan chung `analysis/spread.py` (như V5), cắt ở đồng hồ chung `dashboard/clock.py`; cả hai nằm trên main |
| `dashboard/page_text.py` | Tiêu đề (kết luận) và phụ đề của biểu đồ, cùng kiểu với V5; dùng cho V6 và tab tiến trình |
| `dashboard/ml_overlay.py` | Đường Isolation Forest gắn vào V7 của TV4 (`render(extra_curves=load_ml_curves())`) |
| `tests/test_*.py` (5 file của TV6) | Test `unittest` trên dữ liệu giả, chạy bằng lệnh chung của nhóm `python -m unittest discover -s tests` |

Các view đọc bảng của TV6 từ thư mục V4 đọc (`$LANL_OUT`, hoặc `data/` nếu chưa đặt), trừ khi có đặt `LANL_DATA`;
V6 đọc thêm `$LANL_OUT/analysis/spread/remote_logon.parquet` như V5 (dựng một lần bằng
`python analysis/spread.py --out "$LANL_OUT"`, ~10 s). Test của V6 và của tab tiến trình tự bỏ qua khi chưa có
`analysis/spread.py`, `dashboard/spread_data.py`, `dashboard/clock.py` của main. Giao diện đã thống nhất với TV5 và hai
dòng TV5 cần thêm để gắn view vào app: `docs/tv6-dashboard-for-tv5.md`.

## Tài liệu

| File | Nội dung |
|---|---|
| `docs/tv6-data-dictionary.md` | Từ điển dữ liệu các bảng của TV6 (gửi TV3 ghép vào `docs/data_dictionary.md`) |
| `docs/tv6-iteration-log.md` | Nhật ký vòng lặp: quyết định gì, vì sao, cái gì thêm sau khi thấy kết quả, change ledger |
| `docs/tv6-handoff-tv2.md` | Bàn giao `clean.proc` cho TV2 nạp HDFS, và các dòng catalog đề xuất |
| `docs/tv6-notes-for-tv4.md` | Góp ý cho TV4 sau khi chạy lại code của TV4 |
| `docs/tv6-dashboard-for-tv5.md` | Đề xuất cách gắn tab tiến trình, V6 và đường ML vào app của TV5 |
