# TV6 data dictionary (proc, proc x auth, Isolation Forest, machine groups)

Merged on 13/12 from the per-step files (oldest step first). Paths are the repo paths.

---

## Data dictionary – proc (phần của TV6, gửi TV3 ghép vào data dictionary chung)

- **Owner/steward:** TV6
- **Sinh bởi:** `pipeline/run_clean_proc.py` + `pipeline/clean/proc_01_start_only.sql`, `proc_01_host_proc.sql`, `proc_02_proc_rarity.sql`
- **Nguồn:** `data/processed/out/proc` (Parquet từ `convert --only proc` của trưởng nhóm, 426.045.096 dòng, 58 ngày)
- **Kết quả kiểm tra:** `reports/tv6/clean_proc/report.md` (24 PASS, 0 FAIL); lineage và sha256 trong `reports/tv6/clean_proc/manifest.json`
- **Thời gian:** giây tương đối như mọi file LANL; ngày `d = (time - 1) div 86400 + 1` (ngày 1 = giây 1..86400)
- **Chạy lại:** cho ra file giống hệt từng byte (đã thử 2 lần)

## 1. proc_clean (tầng clean, nạp lên HDFS)

`data/clean/proc/day=N/data_0.parquet`, 58 file, 335.842.571 dòng, 685 MB (zstd). Mỗi file xếp theo `(comp, time)`.

| Cột | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `time` | int64 | Lúc tiến trình bắt đầu (giây tương đối) | 5402 |
| `comp` | string | Máy chạy tiến trình | C1 |
| `user` | string | Tài khoản chạy tiến trình, dạng `tên@miền`, giữ nguyên như raw | `C1$@DOM1`, `U66@DOM1`, `LOCAL SERVICE@C1` |
| `proc` | string | Tên tiến trình đã ẩn danh (P + số), 62.938 tên | P10 |
| `acct_kind` | string | `machine` (C…$), `user` (U…), `service` (LOCAL SERVICE, NETWORK SERVICE, SYSTEM) | machine |
| `day` | int | Cột hive lấy từ tên thư mục `day=N`, không nằm trong file | 9 |

Quy tắc làm sạch:

| Quy tắc | Số dòng | Lý do |
|---|---|---|
| Chỉ giữ `Start`, bỏ cột `start_end` | bỏ 90.202.525 End | End chỉ có 90 triệu so với 336 triệu Start, không tính được thời lượng (vòng 10) |
| Giữ mọi loại tài khoản | không bỏ dòng nào | Kế hoạch vòng 10: không lọc tiến trình theo tài khoản đăng nhập; chỉ khoảng 10% tiến trình sau đăng nhập của red team chạy dưới đúng tài khoản đó |
| Null, "?", dòng trùng, định dạng tên, thời gian lệch ngày | 0 dòng mỗi loại | Đã kiểm trên cả 58 ngày (K12–K18), không có gì phải sửa |

**Khác tầng clean của auth (TV3 b1):** auth bỏ tài khoản máy và SYSTEM, proc thì giữ. Ai ghép proc với auth cần biết điều này: lọc `acct_kind = 'user'` sẽ chỉ còn 10,4% số Start.

Phân bố `acct_kind`: machine 86,60% (290.842.155), user 10,42% (34.986.891), service 2,98% (10.013.525). SYSTEM chỉ có trên 6 dòng End nên không còn trong clean.

## 2. host_proc (tầng curated): bảng tiến trình theo máy

`data/curated/tv6/host_proc.parquet`, 1.806.662 dòng, mỗi dòng một cặp (máy, tiến trình), 11.959 máy.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `comp`, `proc` | string | Khoá |
| `first_time`, `last_time` | int64 | Lần Start đầu và cuối của tiến trình này trên máy này |
| `first_day`, `last_day` | int64 | Ngày của hai thời điểm trên |
| `n_starts` | int64 | Số lần Start |
| `n_days` | int64 | Số ngày có Start |
| `n_users` | int64 | Số tài khoản khác nhau đã chạy nó trên máy này |
| `host_first_day` | int64 | Ngày đầu tiên máy có bất kỳ Start nào |

Dùng cho b2: một Start là "tiến trình mới trên máy" khi `time = first_time` của cặp đó.

## 3. proc_rarity (tầng curated)

`data/curated/tv6/proc_rarity.parquet`, 62.938 dòng, mỗi dòng một tiến trình.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `proc` | string | Khoá |
| `n_hosts` | int64 | Số máy từng chạy tiến trình này |
| `n_starts`, `n_days`, `n_users` | int64 | Số lần Start, số ngày, số tài khoản |
| `first_time`, `first_day` | int64 | Lần đầu xuất hiện trong toàn mạng |

Phân bố: 39.590 tiến trình (63%) chỉ chạy trên 1 máy nhưng chỉ chiếm 0,37% số Start; 373 tiến trình chạy trên hơn 500 máy chiếm 84,7% số Start.

Bảng này đếm trên cả 58 ngày, nên từ 16/12 tab tiến trình của V4 không đọc nó nữa: số máy đã chạy một tiến trình được
đếm tới mốc "now" từ `proc_new_flags` (mỗi dòng là lần Start đầu tiên của một tiến trình trên một máy; tới cuối
ngày 58 thì đúng bằng `n_hosts` ở đây, đã kiểm cả 62.938 tiến trình).

## 4. Giới hạn đã biết

1. **Không có thời lượng tiến trình** (thiếu End).
2. **Tên tiến trình ẩn danh:** chỉ đánh giá được qua độ hiếm hoặc độ mới, không biết đó là chương trình gì.
3. **34 tài khoản máy chạy trên máy khác tên** (5.764.266 Start, 1,98% Start của tài khoản máy). Mỗi tài khoản chỉ ở đúng 1 máy; 98% là `C3552$` trên `C15888` (ngày 28–58), mà `C15888` không có Start nào dưới tài khoản `C15888$` của chính nó. Có vẻ máy có tên khác với tài khoản máy của nó. Giữ nguyên, không sửa; đừng nối "tài khoản máy" sang "tên máy" bằng cách bỏ dấu `$`.
4. **Warm-up của "tiến trình mới":** ngày đầu một máy xuất hiện thì 100% cặp là mới, ngày thứ 2 là 19%, ngày thứ 3 là 11%. Sau tuần đầu vẫn còn khoảng 1–12% mỗi ngày, riêng tuổi 14 ngày lên 22% vì rollout ngày 15 (`reports/tv6/clean_proc/warmup_by_host_age.csv`). b2 phải bỏ cửa sổ warm-up của từng máy, không chỉ bỏ ngày 1–3 của cả tập.
5. **Rollout:** có ngày một tiến trình mới xuất hiện trên hàng nghìn máy cùng lúc (ngày 15: khoảng 134 nghìn cặp mới). Trên máy đã hơn 7 ngày tuổi, 51,7% số cặp mới thuộc kiểu này (K30). Đặc trưng "tiến trình mới" ở b2 nên tách "mới trên máy nhưng phổ biến trong mạng hôm đó" ra khỏi "mới và hiếm".
6. **1 máy chỉ có End:** có trong raw (11.960 máy) nhưng không có trong clean (11.959 máy).

---

## Data dictionary – TV6 b2 (ghép proc với auth; gửi TV3 ghép vào data dictionary chung)

- **Owner/steward:** TV6
- **Sinh bởi:** `pipeline/run_logon_proc.py` + `pipeline/curated/logon_proc_00_logons.sql` … `logon_proc_07_user_hour_proc.sql`
- **Kiểm tra:** `reports/tv6/logon_proc/report.md` (11 PASS, 0 FAIL); lineage và sha256 trong `reports/tv6/logon_proc/manifest.json`
- **Auth:** tầng clean của TV3 (`<LANL_OUT>/clean/auth`, `pipeline/run_clean_auth.py`, commit `0abb087`), chỉ LogOn, máy nguồn khác máy đích (`logon_proc_00_logons.sql`). Trước 10/12 dùng bản tạm (lọc HUMAN_OK trên auth thô); đổi sang tầng clean cho kết quả giống hệt từng byte.
- **Tham số:** cửa sổ 600 giây sau đăng nhập (như TV1), warm-up 3 ngày tính theo từng máy.
- **Không có nhãn** trong các bảng này; đánh giá thì tự ghép với `redteam`.

## 1. proc_new_flags (curated): mở rộng host_proc của b1

`data/curated/tv6/proc_new_flags.parquet`, 1.806.662 dòng, mỗi dòng một cặp (máy, tiến trình). Mọi cột chỉ dùng thông tin đã biết tại `first_time` (không nhìn tương lai).

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `comp`, `proc`, `first_time`, `first_day`, `host_first_day` | | Như `host_proc` |
| `host_age_days` | int64 | Số ngày từ ngày đầu máy có proc tới ngày tiến trình này lần đầu xuất hiện trên máy |
| `n_hosts_new_24h` | int64 | Số máy mà tiến trình này lần đầu xuất hiện trong 24 giờ tính tới `first_time` (gồm cả máy này). Lớn = rollout phần mềm |

## 2. logon_proc (curated): bảng sự kiện ghép

`data/curated/tv6/logon_proc/day=N/data_0.parquet`, 58 file, 100.879.723 dòng, 536 MB. Mỗi dòng một lần đăng nhập; các cột `n_*_10m` đếm số lần Start trên **máy đích** trong [time, time + 600 giây], tính cả hai đầu, kể cả khi cửa sổ vắt qua nửa đêm.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `time`, `src_user`, `src_comp`, `dst_comp`, `auth_type`, `logon_type` | | Từ tầng clean của auth (TV3) |
| `day` | int | Cột hive từ thư mục |
| `dst_proc_day` | int | 1 nếu máy đích có ít nhất một Start trong ngày; 0 thì mọi cột đếm là NULL (không biết, không phải 0). 9,66% số đăng nhập |
| `n_proc_10m` | int64 | Mọi tiến trình bắt đầu |
| `n_new_10m` | int64 | Tiến trình lần đầu xuất hiện trên máy (định nghĩa của TV1) |
| `n_new_mature_10m` | int64 | Như trên, và máy đã có ≥ 3 ngày dữ liệu proc |
| `n_new_lt10_10m`, `_lt50_`, `_lt100_`, `_lt500_` | int64 | Như trên, và tiến trình xuất hiện mới trên < 10 / 50 / 100 / 500 máy trong 24 giờ (không phải rollout). Giữ cả 4 để so; chưa chốt ngưỡng |
| `n_same_user_10m` | int64 | Tiến trình chạy dưới đúng tài khoản vừa đăng nhập |

## 3. host_hour_proc (curated): đặc trưng tiến trình mới theo máy-giờ (đầu ra b2 trong plan)

`data/curated/tv6/host_hour_proc.parquet`, 7.989.634 dòng. `hour = (time - 1) div 3600` tính từ đầu tập dữ liệu, `day = hour div 24 + 1`.

| Cột | Ý nghĩa |
|---|---|
| `comp`, `hour`, `day` | Khoá |
| `proc_day` | 1 nếu máy có Start trong ngày; 0 thì 4 cột tiến trình là NULL |
| `n_starts`, `n_new`, `n_new_mature`, `n_new_lt100` | Số Start trong giờ, số tiến trình mới (các mức như trên) |
| `n_logons_in`, `n_logons_in_covered`, `n_users_in` | Số đăng nhập từ xa vào máy, số có dữ liệu proc, số user khác nhau |
| `n_logons_new_mature`, `n_logons_new_lt100` | Số đăng nhập vào máy mà trong 10 phút sau có tiến trình mới |

## 4. user_hour_proc (curated): ĐỀ XUẤT cho bảng user-giờ của TV4 (đầu vào b3)

`data/curated/tv6/user_hour_proc.parquet`, 6.384.239 dòng, khoá (`src_user`, `hour`). Chỉ gồm đăng nhập từ xa; TV4 left-join và tự quyết cách điền dòng thiếu. Khoá và cột cần chốt với TV4.

| Cột | Ý nghĩa |
|---|---|
| `n_logons_remote`, `n_logons_covered` | Số đăng nhập từ xa trong giờ, số có dữ liệu proc ở máy đích |
| `n_logons_new_mature`, `n_logons_new_lt100` | Số đăng nhập mà máy đích chạy tiến trình mới trong 10 phút sau |
| `n_dst_new_mature` | Số máy đích khác nhau có tiến trình mới |
| `n_logons_same_user` | Số đăng nhập có tiến trình chạy dưới đúng tài khoản đó |

## 5. Giới hạn đã biết

1. Phụ thuộc tầng clean của TV3: nếu TV3 đổi luật làm sạch thì chạy lại b2 (kiểm tra K1–K2 sẽ báo nếu số dòng đổi).
2. Tín hiệu đứng một mình quá ồn: khoảng 5.000 đăng nhập/ngày bị đánh dấu (ngưỡng lan < 100), so với 158 cảnh báo/ngày của luật sàn. Dùng làm đặc trưng hoặc ngữ cảnh, không làm cảnh báo riêng.
3. Ngưỡng "lan < K máy" chưa chốt: K = 100 cho tỉ lệ red team/thường cao nhất nhưng chọn ngưỡng bằng nhãn là dò trên nhãn; chốt ở b6 bằng đường cong của TV4.
4. 14 sự kiện red team không có trong auth (D2) nên không bao giờ có trong bảng này.

---

## Data dictionary: TV6 b3 (Isolation Forest) and b6 (V7 ML line)

Produced by `analysis/isolation_forest.py` and `analysis/evaluate_ml.py`. Paths are relative to the TV6 data root (`--data`):
the team's `LANL_OUT`, next to the team layers, unless `LANL_DATA` points to a separate copy. Time is LANL relative seconds;
`day = (time - 1) div 86400 + 1`, `hour_bin = (time - 1) div 3600`, `hour_of_day = hour_bin mod 24`.

Inputs: TV4's `<LANL_OUT>/tv4/features_user_hour.parquet` (branch `hung-dev`, commit `2cd9c7e`,
`analysis/run_features.py`) and TV6 b2's `curated/tv6/logon_proc`. Labels are not in any b3 table; b6
joins them at evaluation time with TV4's `attach_redteam_labels`.

## Models

| Model | Inputs (TV4 registry set + TV6 proc features) |
|---|---|
| `if_no_ntlm` | TV4 `no_ntlm` (12 features) |
| `if_no_ntlm_proc` | TV4 `no_ntlm` + 3 proc features. **Main model, the ML line on V7** |
| `if_full` | TV4 `full` (14) |
| `if_full_proc` | TV4 `full` + 3 proc features |
| `if_no_ntlm_no_srchost` | TV4 tags in both `no_ntlm` and `no_srchost` (11): control for the attacker's single source host |
| `if_no_ntlm_no_srchost_proc` | the same + 3 proc features |

Each model is refitted for every day d = 4..58 on days d-7..d-1 only (scikit-learn `IsolationForest`,
100 trees, 256 rows per tree, seeds 0, 1, 2; seed 0 is the main run). TV4 INTEGER counts and
`proc_n_dst_new` are log1p-transformed before fitting.

## `curated/tv6/b3/if_user_hour.parquet`

One row per (account, hour) on days 4..58 that has at least one remote human logon: 6,096,663 rows,
exactly TV4's `features_user_hour` rows on those days.

| Column | Type | Meaning |
|---|---|---|
| `user_id`, `day`, `hour_of_day`, `hour_bin` | key | as TV4 |
| `primary_src_comp`, `top_dst_comp` | context | TV4's context columns (never model inputs) |
| `n_logons_remote` | int | remote logons by the account in the hour (equals TV4 `n_logon_success`, check K3) |
| `n_logons_covered` | int | of those, logons whose destination has proc data that day |
| `proc_n_dst_new` | int, NULL | destinations where a process new to the host (host has >= 3 days of proc history) started within 10 min after the logon. NULL when `n_logons_covered` = 0 |
| `proc_share_new` | double, NULL | share of covered logons followed by such a new process |
| `proc_max_rarity` | int 0..4, NULL | how rare the rarest such process was: +1 for each b2 spread cut-off it is under (first run on < 500, < 100, < 50, < 10 hosts in the last 24 h). 0 = no new process, or only processes already new on >= 500 hosts |
| `score_<model>` | float (0, 1] | Isolation Forest anomaly score `-score_samples`, main seed; higher = more isolated |

The model fills NULL proc features with 0, so missing proc data never raises a score. The stored columns
keep the NULLs.

## `curated/tv6/b3/if_user_day.parquet`

One row per (account, day) on days 4..58: 366,512 rows, the same user-days as TV4's `alerts_user_day`
(check b6 K2).

| Column | Meaning |
|---|---|
| `user_id`, `day` | key |
| `n_hours` | hours with remote logons that day |
| `n_logons_remote`, `n_logons_covered`, `proc_coverage` | logons that day, how many reached a host with proc data, and the share |
| `score_<model>` | maximum hourly score of that model that day (V7's unit: one alert per account per day) |
| `peak_hour`, `peak_time_seconds` | hour of the main model's maximum; `peak_time_seconds = (day-1)*86400 + peak_hour*3600 + 1`, as TV4, for the V3 -> V4 hand-off |
| `primary_src_comp`, `top_dst_comp`, `proc_*` | context and proc features of that peak hour |

## `curated/tv6/b3/if_user_day_seeds.parquet`

Long table (`user_id`, `day`, `model`, `seed`, `score`): the user-day maximum of every model for every
seed, for the seed sensitivity in b6. 6,597,216 rows.

## `curated/tv6/b6/eval_if_curves.parquet`

TV4's curve schema (`analysis/evaluate_q6.py: budget_curves`), `run_tag = 'tv6_if'`, one row per
(`method` = model, `target_budget`): `threshold`, `alerts_per_day_eval`, `alerts_per_day_quiet`,
`caught_/total_/recall_user_day`, `caught_/total_/recall_event`, `median_latency_hours`,
`iqr_latency_hours`. This is what `dashboard/ml_overlay.load_ml_curves()` hands to V7's
`extra_curves`.

Denominators are TV4's: 175 red team user-days and 724 red team rows on days 4..30. 34 of the 724 rows are
exact duplicates in the red team file (690 distinct events). TV4 counts them, and b6 keeps their count so
the lines stay comparable.

---

## Data dictionary – TV6 b4 (nhóm máy cho V6; gửi TV3 ghép vào data dictionary chung)

- **Owner/steward:** TV6
- **Sinh bởi:** `analysis/machine_groups.py` + `analysis/sql/groups_01_user_host.sql`, `groups_02_host_pairs.sql`
- **Kiểm tra:** `reports/tv6/machine_groups/report.md` (8 PASS); lineage và sha256 trong `reports/tv6/machine_groups/manifest.json`
- **Đầu vào:** `curated/edge_day` và `curated/dim_host` của TV3 (`<LANL_OUT>/curated`, commit `0abb087`).
- **Ý nghĩa:** nhóm máy được **đoán từ hành vi**: hai máy cùng nhóm khi cùng những tài khoản làm việc trên cả
  hai. LANL không có tên máy, subnet hay danh mục tài sản, nên đây là gợi ý để đọc đường lan, không phải sự thật.
  Giống `dim_host.role` của TV3: dùng cả 58 ngày, nên **không dùng làm đặc trưng cho mô hình**. V6 coi bản đồ này
  là danh mục máy có sẵn (như danh sách tài sản của SOC), không phải thứ biết được ở mốc "now"; chỉ cây lan của V6
  đi theo đồng hồ chung.
- **Nhãn:** không bảng nào có nhãn. Phần đánh giá với red team chỉ chạy sau khi bản đồ đã ghi xong, và chỉ nằm
  trong báo cáo.

## Cách dựng (cố định trước khi xem kết quả red team)

1. Tài khoản → các máy nó dùng, là máy nguồn hoặc máy đích của đăng nhập (`analysis/sql/groups_01_user_host.sql`).
2. Cặp máy có trọng số theo số tài khoản dùng chung: mỗi tài khoản dùng k máy góp 1/(k−1) cho mỗi cặp. Bỏ máy
   server (role của TV3) và tài khoản "rộng", tức dùng nhiều máy hơn phân vị 99 (55 máy), vì hai loại này nối
   mọi nhóm lại với nhau (`analysis/sql/groups_02_host_pairs.sql`).
3. Louvain (NetworkX 3.6.1, seed 0). Resolution là giá trị nhỏ nhất trong {1, 2, 3, 5, 8} thỏa hai điều kiện:
   nhóm lớn nhất ≤ 500 máy (đủ nhỏ để cô lập trong một lần) và ba seed 0/1/2 khớp nhau (ARI từng cặp ≥ 0,7).
   Kết quả: **3**. Nhóm dưới 5 máy tính là "chưa có nhóm".
4. Bản đồ phụ chỉ dùng ngày 31–58 (không có red team trong nhãn), để kiểm tra độ bền.

## `curated/tv6/b4/host_group.parquet`: mỗi máy trong `dim_host` một dòng (15.574)

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| `host` | varchar | Máy (khóa) |
| `role` | varchar | `server` / `workstation` / `other`, chép từ `dim_host` của TV3 |
| `kind` | varchar | `group` (thuộc nhóm ≥ 5 máy; 11.497 máy), `server` (156), `small` (nhóm 2–4 máy; 867), `single` (không chung tài khoản với máy nào; 2.714), `no_logons` (không có đăng nhập thành công của người; 340) |
| `group_id` | varchar | `G001`…`G114`, đánh số theo kích thước giảm dần; NULL nếu `kind` khác `group` |
| `group_size` | int | Số máy trong nhóm |
| `kind_q31_58`, `group_id_q31_58` | varchar | Như trên, cho bản đồ chỉ dùng ngày 31–58 (mã `Q…`). ARI so với bản đồ chính: 0,38 |

## `curated/tv6/b4/group_summary.parquet`: mỗi nhóm một dòng (114)

| Cột | Ý nghĩa |
|---|---|
| `group_id` | Khóa |
| `n_hosts`, `n_workstation`, `n_other` | Số máy, chia theo role của TV3 (nhóm không chứa server) |
| `n_accounts` | Số tài khoản (không tính tài khoản rộng) dùng ít nhất một máy trong nhóm |

## `curated/tv6/b4/b4_summary.json`

Gồm tham số, thống kê của bản đồ, số máy đích red team theo `kind`, và kết quả đánh giá. V6 trích phần
`evaluation_by_groups_touched` của bản đồ ngày 31–58 (bản thận trọng).

## V6 đọc thêm

- `$LANL_OUT/analysis/spread/remote_logon.parquet` (`analysis/spread.py` của nhóm, cùng cây với V5): bước 1 là mọi
  đăng nhập từ xa từ máy bị báo (hoặc bằng tài khoản bị báo), từ 24 giờ trước cảnh báo; từ bước 2 chỉ theo cạnh mới
  trong 24 giờ sau khi máy nguồn bị chạm; mỗi máy lấy lần bị chạm sớm nhất; cắt ở mốc "now" của đồng hồ chung.
- `curated/tv6/logon_proc` (b2): cột tiến trình mới của lần đăng nhập đã chạm tới mỗi máy. Bảng có đúng
  100.879.723 đăng nhập từ xa của người, bằng số dòng của `remote_logon.parquet`.
- `curated/tv6/proc_new_flags.parquet` (b2): ngày đầu có dữ liệu proc của mỗi máy. Máy còn trong 3 ngày
  warm-up, hoặc không có proc hôm đó, hoặc lần đăng nhập chạm tới máy chưa qua đủ 10 phút tính tới mốc "now", thì
  cột "tiến trình mới" là *không biết*, không phải *không*.
