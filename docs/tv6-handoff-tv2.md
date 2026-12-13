# Bàn giao TV6 b1 cho TV2: clean proc lên HDFS

`docs/tv2-handoff.md` (branch `manh/tv2-hdfs`) ghi: *"Nếu TV6 tạo phiên bản proc đã xử lý khác raw, cần bàn
giao đầu ra và script chạy lại để TV2 nạp thành phiên bản riêng sau này."* Clean proc của TV6 khác raw, nên
TV6 bàn giao như dưới đây. Catalog hiện ghi `clean.proc` là bí danh của raw (`clean_alias`); dòng đó cần sửa
(mục 4).

## 1. Dữ liệu

| | |
|---|---|
| Bảng | `clean.proc`: mỗi dòng là một sự kiện Start của tiến trình |
| Quy tắc | Chỉ giữ dòng Start, bỏ 90.202.525 dòng End (plan, vòng 10: End thiếu nhiều nên không tính thời lượng); thêm `acct_kind` (`user`/`machine`/`service`); bỏ cột `start_end`. Ngày lấy từ tên thư mục `day=N`, file không có cột `day` |
| Schema | `time BIGINT, comp VARCHAR, user VARCHAR, proc VARCHAR, acct_kind VARCHAR` |
| Kích thước | 58 file, 335.842.571 dòng, 717.279.756 byte (~684 MiB; 2 bản sao trên HDFS ~1,4 GB) |
| Nguồn | `raw.proc` (TV1 `convert --only proc`) |
| Script chạy lại | `pipeline/run_clean_proc.py` + `pipeline/clean/proc_01_start_only.sql` (khoảng 50 giây) |
| Kiểm tra của TV6 | `reports/tv6/clean_proc/report.md`: 24 PASS; sha256 từng file trong `reports/tv6/clean_proc/manifest.json` |

## 2. TV6 gửi

- 58 file `data/clean/proc/day=N/data_0.parquet` (giữ nguyên cấu trúc `proc/day=N/`).
- `reports/tv6/handoff/clean-proc-manifest.json`: mỗi ngày có `path`, `size`, `sha256`, `rows`, `hosts`, cùng dạng
  inventory của TV2. File này do `pipeline/make_proc_handoff.py` sinh ra, và sha256 đã được đối chiếu với
  `reports/tv6/clean_proc/manifest.json`.
- `reports/tv6/handoff/clean_proc_by_day.csv`: số dòng và số máy theo ngày.
- `pipeline/validate_clean_proc.py`: script kiểm tra cho TV2, chỉ cần `duckdb`.

## 3. TV2 nạp

```bash
# 1) Đặt file vào vùng đệm clean, ngoài Git:  ../lanl-data/clean/proc/day=N/data_0.parquet
# 2) Kiểm tra trước khi nạp, so với raw proc của TV2 (../lanl-data/raw/proc/day=N/):
python validate_clean_proc.py --manifest clean-proc-manifest.json \
    --clean-root ../lanl-data/clean --raw-root ../lanl-data/raw
#    Kết quả phải là "58/58 days PASS, 335,842,571 rows checked" (khoảng 3 phút; mỗi ngày dùng tối đa 1 GB RAM và 2 luồng)
# 3) Nạp, hệ số nhân bản 2 như raw/clean auth (vùng đệm clean được mount chỉ đọc tại /input/clean):
./infra/hdfs exec -T namenode hdfs dfs -mkdir -p /lanl/clean/proc
for d in $(seq 1 58); do
  ./infra/hdfs exec -T namenode hdfs dfs -D dfs.replication=2 -put /input/clean/proc/day=$d /lanl/clean/proc/
done
# 4) Đọc lại từ HDFS và so sha256 với manifest (hàm hdfs_hash trong pipeline/load_raw.py), rồi:
./infra/hdfs exec -T namenode hdfs dfs -count /lanl/clean/proc        # 58 file, 717.279.756 byte
./infra/hdfs exec -T namenode hdfs fsck /lanl/clean/proc -files -blocks -locations
./infra/hdfs exec -T namenode hdfs dfs -chmod -R a-w /lanl/clean/proc
```

TV6 đã chạy bước 2 trên máy mình (13/12): 58/58 ngày PASS. Có thử thêm ca hỏng: bỏ một dòng ở ngày 3 thì
script báo FAIL ở C1 (sha256), C5 (số dòng) và C6 (thiếu 1 dòng Start), exit code 1.

## 4. Đề xuất sửa catalog (`docs/data_catalog.csv`)

Thay dòng `clean.proc` hiện tại bằng:

```
clean.proc,clean,Process Start event (End dropped),,335842571,1-58,TV6,TV2,<LANL_DATA>/clean/proc/day=*/data_0.parquet,/lanl/clean/proc/,raw.proc,pipeline/run_clean_proc.py;pipeline/clean/proc_01_start_only.sql,pipeline/validate_clean_proc.py 58/58 PASS vs raw Start rows; reports/tv6/clean_proc/report.md
```

Theo quy ước của nhóm, tầng curated của TV6 không lên HDFS (curated tính lại được từ clean, nên để cạnh
dashboard). Đề xuất thêm các dòng sau để catalog đủ bảng:

```
curated.tv6_host_proc,curated,One host-process pair,comp;proc,1806662,1-58,TV6,Each consumer,<LANL_DATA>/curated/tv6/host_proc.parquet,,clean.proc,pipeline/run_clean_proc.py;pipeline/curated/proc_01_host_proc.sql,reports/tv6/clean_proc/report.md
curated.tv6_proc_rarity,curated,One process,proc,62938,1-58,TV6,Each consumer,<LANL_DATA>/curated/tv6/proc_rarity.parquet,,clean.proc,pipeline/run_clean_proc.py;pipeline/curated/proc_02_proc_rarity.sql,reports/tv6/clean_proc/report.md
curated.tv6_proc_new_flags,curated,One host-process pair with first-seen flags,comp;proc,1806662,1-58,TV6,Each consumer,<LANL_DATA>/curated/tv6/proc_new_flags.parquet,,clean.proc,pipeline/run_logon_proc.py;pipeline/curated/logon_proc_01_proc_new_flags.sql,reports/tv6/logon_proc/report.md
curated.tv6_logon_proc,curated,One remote human logon with processes in the next 10 min,,100879723,1-58,TV6,Each consumer,<LANL_DATA>/curated/tv6/logon_proc/day=*/,,clean.auth;clean.proc,pipeline/run_logon_proc.py;pipeline/curated/logon_proc_00..05,reports/tv6/logon_proc/report.md
curated.tv6_host_hour_proc,curated,One host-hour,comp;hour,7989634,1-58,TV6,Each consumer,<LANL_DATA>/curated/tv6/host_hour_proc.parquet,,curated.tv6_logon_proc,pipeline/run_logon_proc.py;pipeline/curated/logon_proc_06_host_hour_proc.sql,reports/tv6/logon_proc/report.md
curated.tv6_user_hour_proc,curated,One account-hour,src_user;hour,6384239,1-58,TV6,Each consumer,<LANL_DATA>/curated/tv6/user_hour_proc.parquet,,curated.tv6_logon_proc,pipeline/run_logon_proc.py;pipeline/curated/logon_proc_07_user_hour_proc.sql,reports/tv6/logon_proc/report.md
curated.tv6_host_group,curated,One host with its machine group (V6),host,15574,1-58,TV6,Each consumer,<LANL_DATA>/curated/tv6/b4/host_group.parquet,,curated.edge_day;curated.dim_host,analysis/machine_groups.py;analysis/sql/groups_01..02,reports/tv6/machine_groups/report.md
```

Điểm Isolation Forest (`curated/tv6/b3/`) và đường cong V7 (`curated/tv6/b6/`) là kết quả phân tích, không phải
bảng dữ liệu dùng chung, nên không đưa vào catalog.
