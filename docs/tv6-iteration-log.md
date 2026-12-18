# TV6 iteration log (b1-b6)

Merged on 13/12 from the per-step files (oldest step first). Until 13/12 the code lived in a local `tv6/` folder
outside the repo; file paths below are rewritten to repo paths. Paths that still start with `tv6/` (`tv6/.deps`,
`tv6/.teamenv`, `tv6/local/preview_tv6.sh`, `tv6/local/render_v7_preview.py`, `tv6/local/`) are TV6's local tools, not in the repo.

---

## Nhật ký vòng lặp – dòng của TV6 b1 (chép vào nhật ký chung; số vòng do nhóm đánh lại)

| Vòng | Câu hỏi cần | Kiểm tra | Thấy gì | Xử lý | Kiểm tra lại |
|---|---|---|---|---|---|
| 11 (TV6 b1, 08/12) | Q4 (phần TV6): proc đã đủ sạch để ghép vào auth (b2) chưa; "tiến trình mới trên máy" có đo được không | `pipeline/run_clean_proc.py` trên cả 58 ngày: null, "?", dòng trùng, định dạng tên, thời gian lệch ngày; số dòng so với `report_proc.md` và `proc_coverage_by_day.csv`; tỷ lệ cặp (máy, tiến trình) mới theo tuổi máy | Không có null, "?", dòng trùng; 335.842.571 Start khớp từng ngày. 86,6% Start chạy dưới tài khoản máy. 34 tài khoản máy chạy trên máy khác tên (2% Start của tài khoản máy, phần lớn là C3552$ trên C15888). Tuổi máy 0 ngày thì 100% cặp là mới, 1 ngày 19%, 2 ngày 11%, sau tuần đầu vẫn 1–12%/ngày (22% ở tuổi 14 ngày do rollout). 51,7% cặp mới trên máy hơn 7 ngày tuổi đến từ rollout (một tiến trình mới trên ≥100 máy cùng ngày; lớn nhất ngày 15) | Chỉ giữ Start; giữ mọi loại tài khoản và thêm cột `acct_kind`; không bỏ dòng nào khác; xếp theo (comp, time). Thêm bảng `host_proc` (bảng tiến trình theo máy) và `proc_rarity`. Ghi cảnh báo warm-up và rollout cho b2 | 24/24 kiểm tra PASS (`reports/tv6/clean_proc/report.md`); chạy lại cho file giống hệt từng byte. b2 chọn cửa sổ warm-up và cách xử lý rollout từ `b1_warmup_by_host_age.csv`, `b1_new_pairs_by_day.csv` |

---

## Nhật ký vòng lặp – dòng của TV6 b2 (chép vào nhật ký chung; số vòng do nhóm đánh lại)

| Vòng | Câu hỏi cần | Kiểm tra | Thấy gì | Xử lý | Kiểm tra lại |
|---|---|---|---|---|---|
| 12 (TV6 b2, 10/12) | Q4 (phần TV6): máy bị đăng nhập chạy gì; tín hiệu "tiến trình mới" có giữ trên toàn bộ đăng nhập không, và có thấy ở máy ngoài nhãn không | `pipeline/run_logon_proc.py`: ghép 100,9 triệu đăng nhập từ xa với proc trong 10 phút sau; so với vòng 10 của TV1; thử warm-up theo máy và ngưỡng lan 24 giờ; soát 534 máy C17693 chạm | Tái lập đúng số của TV1 (724 lần; 82,3 / 9,8 / 36,0%); trên toàn bộ đăng nhập thường: 47,1 / 0,2 / 0,7%. Warm-up theo máy gần như không đổi kết quả (34,3% so với 0,645%). Lọc rollout (lan < 100 máy/24 giờ): red team 31,8%, thường 0,389% (gấp 82 lần). Đứng một mình vẫn đánh dấu ~5.000 đăng nhập/ngày. 61/220 máy ngoài nhãn có tín hiệu (15,1% số lần C17693 đăng nhập vào, thường 0,65%), chỉ vào ngày 9, 13–16; 56/61 máy có chung tiến trình mới với máy trong nhãn. P8920, P14583, P14582, P8881 gần như chỉ mới ở máy C17693 chạm (P14583: 73/73 máy) | Ghép theo thời gian, không cắt ở nửa đêm (0,49% đăng nhập); counts = NULL khi máy đích không có proc trong ngày; giữ 4 ngưỡng lan để so, chưa chốt; dùng tiến trình mới làm đặc trưng/ngữ cảnh, không làm cảnh báo riêng; gửi TV1 danh sách 61 máy và các tiến trình nghi là công cụ của kẻ tấn công để soát tay (câu 8 checklist) | 12 PASS, 0 FAIL (`reports/tv6/logon_proc/report.md`); đếm bằng tổng tích luỹ khớp ghép trực tiếp trên 18.268 đăng nhập mẫu. Lần đầu chạy trên bản tạm (lọc HUMAN_OK trên auth thô); chạy lại trên tầng clean của TV3 (commit 0abb087): cùng 100.879.723 đăng nhập, mọi file đầu ra giống hệt từng byte. Chốt ngưỡng lan ở b6 trên V7 |

---

## Iteration log: TV6 b3 (Isolation Forest) and b6 (ML line on V7), 11/12

## 0. Inputs from teammates

TV4 pushed branch `hung-dev` (commit `2cd9c7e`, not merged into main). TV4's three scripts were run locally
with the team's pinned versions (duckdb 2.0.0, pandas 3.1.1, numpy 2.4.6; pyarrow 26.0.1, needed by
pandas but missing from the team's requirements). Logs are in `tv6/local/tv4_runs/2cd9c7e/`:

- `analysis/run_features.py --source-mode clean`: 100,879,723 logons, an exact match with TV3's
  `curated/edge_day`. `features_user_hour` has 6,384,239 rows; red team user-hours aligned 282/282.
- `analysis/score_anomalies.py`, then `analysis/evaluate_q6.py` (pre-review). At 20/day, Full catches
  15.4% of red team user-days and 47.0% of events; No-NTLM catches 14.3% and 45.2%.
- The only messages were pandas `inplace` deprecation warnings.

TV4's code is kept as `tv6/.deps/tv4_2cd9c7e` (a `git archive` of the commit, git-ignored), so TV6's
scripts import TV4's registry and evaluation code without checking out their branch.

## 1. Decided before any result was seen

| Choice | Value | Why |
|---|---|---|
| Model | scikit-learn `IsolationForest`, defaults (100 trees, 256 rows per tree, all features, no bootstrap) | Plan: unsupervised second opinion. Defaults, so nothing is tuned on the labels |
| Training | refit per day on days d-7..d-1, score day d; days 1-3 not scored | Same causal window as TV4. The plan rules out using later days |
| Feature sets | TV4 registry `no_ntlm` and `full`, each with and without proc | Plan: "có và không có đặc trưng tiến trình mới". D7 requires reporting without NTLM |
| Proc features | `proc_n_dst_new`, `proc_share_new`, `proc_max_rarity` | b2's "new on host after warm-up" plus rarity over all four b2 spread cut-offs, so no cut-off is picked from the labels |
| Missing proc | fill 0 | Missing data must never raise a score |
| Transform | log1p on counts | Heavy tails. TV4 does the same before its z-scores |
| Unit | user-day = max over hours | V7's unit (TV4) |
| Seeds | 0 (main), 1, 2 | Report the spread, not one lucky seed |
| Join | `(user_id, hour_bin)` with b2 logons, not TV4's suggested `(top_dst_comp, day, hour)` | Counts only processes after this account's own logons |
| Yardstick | TV4's `evaluate_q6.py` functions, unchanged | Lines comparable with TV4's on V7 |

## 2. First results and what was added after seeing them

First b6 run (4 models): the Isolation Forest was far above TV4's score. At 20/day, IF without NTLM caught
44.6% of red team user-days and 67.7% of events; TV4 No-NTLM caught 14.3% and 45.2%. A gap this large
needed explaining before it is reported, so two checks were added. Both are labelled as added after the
first results:

1. **Source-host control** (b3 models `if_no_ntlm_no_srchost[_proc]`). TV4's `max_src_distinct_users`
   counts users on the source host over the whole day, so it sees later hours. It can also single out
   C17693, which holds 701/749 events. Without it, IF still catches 37.1% of user-days and 62.2% of
   events at 20/day; with proc, 41.7% and 67.4%. The gap to TV4 is not that feature.
2. **How the budget is spent over days** (b6 diagnostic, TV4's yardstick unchanged). TV4's threshold is
   set on days 4-30 as a whole, and at 20/day TV4 No-NTLM spends 328 of its 540 alerts on day 6. With a
   fixed N per day, the gap narrows but stays: at 20/day TV4 No-NTLM catches 13.7% of user-days and 40.1%
   of events; IF + proc catches 27.4% and 54.8%.

Nothing in §1 was changed after the results.

## 3. Results (main seed; the range over 3 seeds is in brackets, from `reports/tv6/evaluate_ml/report.md`)

| At 20 alerts/day (days 4-30) | User-days | Events | Alerts/day on quiet days 31-58 |
|---|---|---|---|
| TV4 No-NTLM | 14.3% | 45.2% | 1.6 |
| IF, no NTLM | 44.6% (41.7-44.6) | 67.7% (65.9-67.7) | 13.2 |
| IF + new processes, no NTLM | 49.7% (44.6-49.7) | 71.8% (68.5-72.0) | 18.7 |

- **New-process features:** +4.1 points of events at 20/day, and the seed ranges don't overlap.
  User-days gain 5.1 points, but those ranges touch. The cost is +5.5 alerts/day on quiet days at the same
  budget. In the source-host control pair the gain is similar (+5.2 events, +4.6 user-days). With NTLM
  included it is mixed (+1.2 events, -3.4 user-days at 20/day), because NTLM already carries most of
  the signal.
- **What the ML adds next to TV4:** at 20/day, the IF + proc list catches 64 red team user-days that
  TV4's No-NTLM list misses, and misses only 2 of TV4's. It costs 18.2 extra alerts/day, of which 0.26/day
  are unlabelled alerts from C17693, so most extra alerts are not the known attacker. Both lists together
  are 38 alerts/day and catch 50.9% of user-days and 73.3% of events.
- **A different view:** the Spearman correlation between TV4's score and IF + proc on eval user-days is
  0.50.
- **The price:** with one fixed threshold, IF raises about 10x more alerts on the quiet days than TV4
  (TV4 front-loads its alerts onto days 4-30). V7's x-axis counts only days 4-30, so read the quiet-day
  column next to it.

## 4. Change ledger

- New: `analysis/sql/if_01_user_hour_proc_features.sql`, `analysis/isolation_forest.py`, `analysis/evaluate_ml.py`,
  `dashboard/ml_overlay.py`, `tv6/local/render_v7_preview.py`, and tests `tests/test_ml_overlay.py` plus
  two new tests in `test_process_data.py`.
- b5: `ProcessStore.user_destinations`, `resolve_context` and `process_tab.render_from_context` handle
  the V3 -> V4 hand-off. A user alert opens the host the account reached that hour with the most logons
  followed by a new process.
- Not changed: b1/b2 outputs, TV4's code and outputs, red team data, TV4's evaluation definitions.
- Verified by running: b3 (10/10 PASS, 990 fits, 289 s), b6 (5/5 PASS; it reproduces TV4's own curves
  with max abs diff 0), dashboard tests 25 pass, V7 rendered and looked at
  (screenshots kept outside the repo since 18/12: the reports hold counts only).

## 5. Update 13/12: TV4 pushed `00b2cbc` and `57d5308` (b5 review, R1 comparison)

- TV4's pipeline code (`run_features`, `score_anomalies`, `evaluate_q6`, `feature_spec`) is unchanged; the new
  commits add the b5 review (`review_evidence.py`, cold-start rule applied by `apply_exclusions.py`) and make V3/V7
  read post-review scores. TV4's code is now kept as `tv6/.deps/tv4_57d5308`; the team env was rebuilt as
  `tv6/.teamenv` (duckdb 2.0.0, pandas 3.1.1, numpy 2.4.6, pyarrow 26.0.1, + scikit-learn 1.9.1 that
  `apply_exclusions.py` imports). Logs: `tv6/local/tv4_runs/57d5308/`.
- **Rerunning TV4's features is not bit-exact.** Two runs with the same code and input differ in
  `sum_new_dst_rarity` on 1,305 of 6,384,239 user-hours, in the last floating-point digit (parallel SUM order).
  Scores move by up to 0.047 and 5 thresholds move; caught user-days and events are equal at every budget and
  `eval_q6_summary.json` is byte-identical. Reported to TV4.
- **b3 rerun on the regenerated features** (`--tv4-src tv6/.deps/tv4_57d5308`): all three outputs have identical
  content to the 11/12 run (0 rows differ in 6,096,663 user-hours); 10/10 PASS. The noise does not reach the IF.
- TV4's b5 chain was reproduced (export -> `review_evidence.py` -> `apply_exclusions.py --apply-rules` ->
  `evaluate_q6.py --suffix _post_review`): 48 (a) / 2 (c) labels; the cold-start rule down-weights 13,541
  user-days (3,563 on days 4-30, 19 of them red team). `review_evidence.py` only finds `clean/` and `curated/` next
  to `--out`, not inside it (the team layout), so it was run through a scratch folder of symlinks; reported to TV4.
- **b6 additions** (TV4's yardstick unchanged; `eval_if_curves.parquet` byte-identical):
  1. TV4's post-review curves, now V7's main line, next to the IF (check K4b: recomputed = TV4's file).
  2. Same-budget comparison with the floor rules (the plan's "mức sàn phải vượt"), `reports/tv6/evaluate_ml/floor.csv`.
  3. Diagnostic: share of each list's 20/day alerts that are cold-start accounts, `b6_cold_start.csv`.
- Results at 20/day: TV4 post-review No-NTLM 25.7% user-days / 57.2% events (quiet 7.7/day); IF + new processes
  (no NTLM) 49.7% / 71.8% (quiet 18.7/day). Next to TV4's post-review list, the IF + proc list adds 49 red team
  user-days, misses 7 of TV4's, at +12.2 alerts/day. At R1's own 159/day: TV4 Full 59.4% user-days (R1 66.3%);
  IF full 77.1%, IF full + proc 82.9%, at 111 and 173 quiet alerts/day against R1's 65. Before TV4's review,
  89% of its 20/day alerts were cold-start accounts (the day-6 flood); the IF lists 5-12%.

---

## Iteration log: TV6 b4 (machine groups, V6), 13/12

## 0. Inputs from teammates

- TV3's curated layer (`edge_day`, `dim_host` with `role`, commit `0abb087`), run locally on 10/12.
- TV1's spread tree: `spread()` in `checks/lanl_spread_check.py` (main). V6 imports it instead of copying it, so
  V5 and V6 build the same tree. On b2's `logon_proc` it reproduces TV1's report exactly (2 hops, 24 h, 9 h
  look-back from C17693: 395 + 122 = 517 hosts). Replaced on 16/12 by the team's tree `analysis/spread.py` (§8).
- TV5's shell (`minhvh-dev`): `style_figure`, `InvestigationContext`; V6 slot "V6 · Host clusters (optional)".

## 1. Decided before any red team number was looked at

| Choice | Value | Why |
|---|---|---|
| What a group is | Hosts that the same accounts work on (source or destination of their logons) | No host names, subnets or asset list in LANL. "Isolate the group" only makes sense if a group is how people use machines |
| Left out of grouping | TV3's servers (156); accounts on > 55 hosts (99th percentile, from the data) | Everyone uses the servers, and admin-like accounts touch everything, so either would glue all groups into one. Servers get their own column in V6 |
| Pair weight | each account on k hosts adds 1/(k-1) per pair; `ROUND(.., 9)` | A personal account links its few hosts strongly; a busy one adds little. Rounding keeps the parallel SUM order-independent (TV4's features show the problem; noted to TV4) |
| Algorithm | Louvain, NetworkX 3.6.1, seed 0 | Standard community method for weighted graphs (lecture 10); fast (1-2 s) |
| Resolution rule | smallest of {1, 2, 3, 5, 8} with largest group <= 500 hosts and pairwise seed ARI >= 0.7 | A group must be small enough to isolate as one action, and must not depend on the seed. Labels play no part |
| Minimum group | 5 hosts | Smaller ones are "ungrouped" in V6 |
| Period | main map days 1-58 (as TV3's role); robustness map days 31-58 | Days 31-58 have no labelled red team, so the attacker's own logons cannot shape that map |
| Evaluation | in time order, is each new grouped red team target in a group already touched? Baseline = share of grouped hosts inside the touched groups | Answers the V6 decision ("isolate the whole group?") against isolating the same number of hosts at random |

Scan (label-free): resolutions 1 and 2 give a largest group of 2,029 and 1,179 hosts; **3** is the first that
passes (largest 472, median 76.5, 114 groups, min seed ARI 0.78).

## 2. First results and what was added after seeing them

- Labelled targets: 215/301 in groups, 51 on shared servers, 35 ungrouped (main map).
- Same day: the next new target was in an already-touched group 69% of the time (days 31-58 map: 63%) vs 19% (18%)
  at random: lift 3.7 (3.4). Over all earlier days: 80% vs 41% (77% vs 38%): lift 1.9-2.0.
- But the median cost was about 1,500 hosts inside the touched groups. **Added after these results**, as a
  labelled diagnostic: the same-day walk split by how many groups were touched at that moment. Conservative map:
  2-3 groups touched -> 37% vs 3% at random (~262 hosts); 4-10 -> 67% vs 10% (~972); > 10 -> 71% vs 31% (~2,757).
  So whole-group isolation is selective early in an incident and stops paying off after about 10 groups.
  V6 quotes this table and marks the row that applies to the spread on screen.
- Robustness: the two maps agree only moderately (ARI 0.38), so the map is a snapshot. Results are given under
  both; the days 31-58 one is the headline.

Nothing in §1 was changed after the results.

## 3. V6 view

- Rows: accounts the spread moved through (TV1's `via_user`), in order of first contact. Columns: groups in order
  of first contact, then shared servers and ungrouped hosts (dotted divider). Cell: hosts reached, binned 1 /
  2-3 / 4-9 / 10+ on an ordinal blue ramp (dataviz reference steps 250-700). Hover: hosts, new processes, first
  contact.
- "Groups to isolate" table: hosts in group, reached, share reached, reached hosts with a new process within
  10 min (b2's `n_new_mature_10m`), cumulative hosts if isolated in this order.
- Default horizon 24 h after the seed, the setting the evidence above covers. From a V3 alert: a host alert
  seeds at that host; a user alert seeds at the host the account logged on from most in that hour (TV4's
  `primary_src_comp` rule). Replaced on 16/12 by the dashboard clock and an account start (§8).
- Fixed after the first look at the page: on days 1-3 every host is in b2's proc warm-up, where
  `n_new_mature_10m` is 0, not NULL. V6 first showed "0 hosts with a new process"; it now treats warm-up hosts as
  unknown and shows "0 of 0 known".

## 4. Change ledger

- New: `analysis/sql/groups_01_user_host.sql`, `analysis/sql/groups_02_host_pairs.sql`, `analysis/machine_groups.py`, `dashboard/group_data.py`,
  `dashboard/views/host_groups.py`, `tests/test_group_data.py`, `tests/test_host_groups.py`,
  `tv6/local/preview_tv6.sh` (the alias `preview_b5.sh` was removed on 13/12).
- Environment: `networkx==3.6.1` added to `tv6/.venv` and `tv6/requirements.txt` (now `requirements-tv6.txt`).
- Not changed: b1-b3 outputs, TV1's and TV3's code and outputs, TV4's code, red team data.
- Verified by running: b4 8/8 PASS (20 s); 35 dashboard tests pass in the assembled tree; V6 rendered and looked
  at (24 h and whole campaign); Streamlit AppTest of V6 standalone and from a V3 user context: no exception.

---

## 6. Move into the repo (13/12, branch `datdq-dev/tv6-work`)

TV6's work moved from the local `tv6/` folder into the repo layout (`pipeline/`, `analysis/`, `dashboard/`, `tests/`,
`docs/`, `reports/tv6/`); run guide `docs/tv6.md`. Code renamed by what it does, not by plan step:

| Step | Before | Now |
|---|---|---|
| b1 | `tv6/run_b1.py`, `tv6/sql/b1_*` | `pipeline/run_clean_proc.py`, `pipeline/clean/proc_01_start_only.sql`, `pipeline/curated/proc_0[12]_*.sql` |
| b2 | `tv6/run_b2.py`, `tv6/sql/b2_*` | `pipeline/run_logon_proc.py`, `pipeline/curated/logon_proc_0[0-7]_*.sql` |
| b3 | `tv6/run_b3.py`, `tv6/sql/b3_01_*` | `analysis/isolation_forest.py`, `analysis/sql/if_01_user_hour_proc_features.sql` |
| b4 | `tv6/run_b4.py`, `tv6/sql/b4_*` | `analysis/machine_groups.py`, `analysis/sql/groups_0[12]_*.sql` |
| b6 | `tv6/run_b6.py` | `analysis/evaluate_ml.py` |
| hand-off | `tv6/handoff/*.py`, `tv6/handoff/out/` | `pipeline/make_proc_handoff.py`, `pipeline/validate_clean_proc.py`, `reports/tv6/handoff/` |
| reports | `tv6/reports/bN_<name>` | `reports/tv6/<step>/<name>` |

- Code changes are paths only: SQL and report folders, report file names without the `bN_` prefix, `--reports`
  defaults, `--repo` (b2) and `--tv4-src` (b3, b6) defaulting to the repo root; b3/b6 stop with a clear message
  while TV4's `analysis/` is not in the checkout yet. No query, parameter, threshold or check changed.
- Data paths unchanged (`<LANL_DATA>/clean/proc`, `<LANL_DATA>/curated/tv6/...`), so the dashboard and the notes
  sent to teammates still hold.
- Verified by running every step from the repo on the real data: all 128 TV6 data files are byte-identical to the
  snapshot taken before the move (b1 60, b2 61, b3 3, b4 3, b6 1); every check list has the same ids and statuses;
  regenerated reports differ only in paths, timestamps and fit times. 35 dashboard tests pass; V6 runs in Streamlit
  (AppTest) standalone and from a V3 context.
- Also fixed while moving: the catalog rows proposed to TV2 (in the hand-off note for TV2) had unquoted commas in the
  grain column ("One (host, process)"), which broke them as CSV; they are now valid 13-column rows.

## 7. Code cleanup (14/12)

- Docstrings, comments, check names, report text and dashboard text no longer name team members or plan steps;
  each file says only what it does. The rule-based anomaly score (`analysis/score_anomalies.py`) is called "the
  z-score" in this code and its reports.
- Renamed: `--tv4-src` -> `--src` (`isolation_forest.py`, `evaluate_ml.py`); `compare.csv` columns `tv4_*` ->
  `zscore_*` and `rt_ud_only_tv4` -> `rt_ud_only_zscore`; SQL parameter tables `b2_params` -> `logon_params`,
  `b4_params` -> `group_params`; manifests carry `"script"` instead of `"step"`.
- Kept: data paths (`curated/tv6/b3`, `b4`, `b6`, `b4_summary.json`), the run tag `tv6_if` inside
  `eval_if_curves.parquet`, and the ownership fields of the hand-off manifest (`prepared_by`, `storage_owner`).
- No query, parameter, threshold or check changed. Verified by rerunning every step: 127 of 128 data files are
  byte-identical; `b4_summary.json` differs only in the renamed key (with the old key put back it has the old
  sha256). Check ids, statuses and values are unchanged (two value strings reworded); report CSVs are unchanged
  apart from fit times, the renamed headers and one label. 35 tests pass.
- Reports rendered from data: each script has a `write_report()` and a small `md_table()`; table layouts are
  column maps at the top of the file. The method text that every report repeated (why Isolation Forest, the
  training and resolution rules, metric definitions) is no longer printed by code: it is in sections 1 of this
  log. `pipeline/run_clean_proc.py` now writes paths relative to the data root (its manifest and report held
  absolute local paths) and records `params` (threads, memory) instead of every argument. Rerun of every step:
  all 128 data files identical to the run above; check ids, statuses and values unchanged.

## 8. V6 after the dashboard review of 15/12 (16/12)

The team's review (`README_1512.md`, issues 1-3) named four things in V6. Fixed as follows; nothing else changed.

| Review point | Before | Now | Why |
|---|---|---|---|
| Issue 1: investigation views see only up to "now" | horizon 24 h / 3 days / 7 days / until day 58 after the seed | the dashboard clock (`dashboard/clock.py`): no spread before the alert is raised (end of its scored hour); then "Live" (up to the clock) or "When the alert was raised", as in V5 | an analyst on shift has only what happened so far |
| Issue 1: groups built from all 58 days | not stated | stated in V6 (caption), `analysis/machine_groups.py` (comment at `MAIN_DAYS`) and `dashboard/group_data.py`: the map is a fixed host inventory, like a SOC's asset list; only the spread follows the clock. The days 31-58 map (§1) checks it does not hinge on the attacker | the review accepts it if written down |
| Issue 2: look-back from the labels | 9 h (C17693 moved 8 h 45 before its first label) | 24 h, `analysis.spread.LOOK_BACK_H` = the spread window: if the alerted host was itself reached in a spread, it was reached at most one window before the flagged step | parameters from reasoning, labels only to measure |
| Issue 3: one spread tree | TV1's prototype `spread()` ("2 hops, 24 h": every logon at hop 2), seed = the account's busiest source host in that hour for a user alert | the team's tree, `analysis/spread.py` via `dashboard/spread_data.py` (V5's): hop 1 every remote logon from the host or by the account; hop 2+ only new edges within 24 h; each host at its earliest time; all hops. A user alert starts from the account itself | same hosts and times as V5 |

- V6 now also reads `$LANL_OUT/analysis/spread/remote_logon.parquet` (`python analysis/spread.py --out $LANL_OUT`,
  ~10 s; built locally on 16/12 with main's script: 100,879,723 remote logons, the same count as `logon_proc`,
  138,909 new edges). The process columns still come from `logon_proc` (joined on the logon that reached the host).
- `analysis/spread.py`, `dashboard/spread_data.py` and `dashboard/clock.py` are on main, not on this branch: the V6
  tests skip themselves until the branch is merged.
- Check on the review's example (alert on C17693, day 2 hour 17): 3 hosts when the alert is raised (18:00), 19 by the
  end of day 2 through 3 relay hosts, as the review states; 34 by the end of day 3. An alert on account U620@DOM1
  starts from the account (2 hosts by the end of day 2).
- The red team evidence V6 quotes (§2) is unchanged: it is computed from the labels in `machine_groups.py`, not from
  V6's tree.

Change ledger
- `dashboard/group_data.py`: tree from `analysis/spread.py` instead of `checks/lanl_spread_check.py`; `LOOKBACK_S`
  (9 h), `DEPTH` (2), own `WINDOW_H` and `seed_for_user` removed; cut at `now`; needs `LANL_OUT` too.
- `dashboard/views/host_groups.py`: clock instead of the horizon choice; account or host start; text updated.
- `analysis/machine_groups.py`: comment only (the manifest hashes SQL and outputs, not the script; b4 not rerun).
- `tests/test_group_data.py` rewritten on a synthetic `remote_logon` (includes a check that V6's hosts, hops and
  times equal `analysis.spread.spread_tree`'s); `tests/test_host_groups.py` skip guard.
- Not changed: every data output of b1-b6, the machine groups, the process tab, the ML evaluation.
- Verified by running, in a scratch copy of main plus these files: 93 tests pass (29 of them TV6's); V6 rendered with
  Streamlit AppTest before the alert, live, at the alert, and from a V3 account alert: no exception.

## 9. The process tab and the rest of V6 under the review's rules (16/12)

§8 fixed what the review named. The same four rules were then applied to the rest of TV6's investigation views: the
V4 process tab (not named in the review, but V4 is one of the views that must stop at "now") and the parts of V6 that
§8 left as they were.

| Rule | Where | Before | Now | Why |
|---|---|---|---|---|
| 1: only up to "now" | process tab from a V3 alert | the alert's whole day, hours after the alert included | nothing before the alert is raised; then from 24 h before the alert (`analysis.spread.LOOK_BACK_H`, where V5's and V6's spread starts) to the clock, "Live" or "When the alert was raised", as in V5 and V6 | an analyst on shift has only what happened so far; the three views cover the same time |
| 1 | process tab inside V4 | V4's days, all of them | V4's days cut at the clock; a day that has not started shows a message | same |
| 1 | process tab, "hosts that ever ran it" | `proc_rarity.n_hosts`, counted over all 58 days | hosts that ran it up to the clock, from `proc_new_flags` (one row per host's first start; at the end of day 58 it equals `n_hosts` for all 62,938 processes) | for C1215 (alert day 9 12:00) every one of its 5 new processes showed more hosts than were known at the alert |
| 1 | process tab: logons followed by a new process, and the host order for a user alert | `n_new_mature_10m` read as soon as the logon is known, so up to 10 min ahead of the clock | a logon counts once its 10-min window has ended by the clock (for the host order: by the end of the alert's hour, when the alert is raised) | a count is known once its window is over, as the review says of the hourly score |
| 1 | V6, a reached host's "new process" flag | the same 10-min look-ahead | unknown until that window has ended by the clock | same |
| 1, 2 | V6, red team evidence | an info box under the matrix | its own expander, marked as an evaluation with the labels of the whole period | labels only measure; they are not something the analyst has at the clock |
| 2: parameters from reasoning | process tab | sources written only in the reports | `dashboard/process_data.py` names the source of each: 10 min = question 8 of the team's alert review checklist; 3-day warm-up = the label-free warm-up curve (b1: 100% / 19% / 11% / 6% of pairs new on a host's days 1-4); 100 hosts = the rollout cut-off set when cleaning proc, which reads no labels (b1 K30) | the labels compared 10/50/100/500 only later (b2) and did not move it; the tab still calls it a display default |
| 3: one definition | V6 and the process tab | each had its own `WARMUP_DAYS` | V6 imports `WINDOW_S` and `WARMUP_DAYS` from `dashboard/process_data.py` | one definition in one place |
| 3, 4 | process tab | | no change: its logons are remote logons only (`src_comp <> dst_comp`), the population the review's "new edge" uses; it uses neither new edges nor the tree; it reports no evaluation | |

- Not in scope here: rule 4 for the V7 ML line. `analysis/evaluate_ml.py` uses TV4's `evaluate_q6` helpers, so it
  has the latency and catch rules the review names for TV4; it will be rerun once TV4 changes them.
- Example after the change (alert on host C1215, day 9 12:00, shown at 13:00): from day 8 12:00 to day 9 13:00, 391
  process starts, 5 processes new to the host (1 not widespread), no logon followed by a new process.

Change ledger
- `dashboard/process_data.py`: periods in seconds (`t_lo`, `t_hi` <= `now`) instead of whole days;
  `hosts_by_now` from `proc_new_flags` replaces `hosts_ever` from `proc_rarity` (no longer read by the tab); logons
  count once their window has ended; `HostActivity` gains `t_lo`, `t_hi`, `now`, `n_logons_done`; parameter sources.
- `dashboard/views/process_tab.py`: clock (`dashboard.clock.ensure()`), alert timing (`dashboard.spread_data.raised_at`,
  `start_of`), Live / When raised; `render_process_tab` keeps its arguments and adds `now=`; texts.
- `dashboard/group_data.py`, `dashboard/views/host_groups.py`: shared `WINDOW_S` / `WARMUP_DAYS`; flag waits for its
  window; evidence moved to an expander.
- Tests: the process tab view's tests skip until main's modules are there, like V6's; new tests that nothing after the
  clock shows (period, host counts, logon windows, axis, V6 flag).
- Docs: the integration note for TV5, `docs/tv6.md`, `docs/tv6-data-dictionary.md`.
- Not changed: every data output of b1-b6, the machine groups, the ML evaluation.
- Verified: on main plus TV6's files, 97 tests pass (33 of them TV6's); on TV5's branch plus TV6's files (the preview),
  42 pass; on this branch alone, 15 pass and 3 files skip. On the full data, no process start, logon or host count after
  the clock for three alerts. Both views rendered with Streamlit AppTest before the alert, when raised, for a user
  alert, and inside V4 with days before and after the clock: no exception.

## 10. V6 and the process tab against the visualization lectures (16/12)

The leader asked everyone to review their AI-written charts against the lecture slides (6, 7, 8, 10, 11, 14, 17):
whether the analyst can answer the plan's question at once, and whether an audience sees the point of each plot on a
slide. Review, principle by principle, with before/after screenshots and advice for the slides:
`docs/tv6-viz-review.md`, `reports/tv6/dashboard/`.

| Lecture point | View | Before | Now |
|---|---|---|---|
| Title states the message (17, 11) | both | the chart's topic or a question | the finding as known at the clock, and a subtitle that says what to do |
| Visual hierarchy, eliminate clutter (17) | both | controls, long captions and number tiles before the chart | question, controls on one row, finding, chart; details in expanders (V6) or tabs (process tab, which V4 shows inside an expander) |
| Effective encoding (7, 14) | V6 | cells stretched to ~170×19 px bars, rotated labels, clipped axis title, continuous colourbar for 4 bins | fixed matrix cells with the count in each, horizontal labels with group sizes, the bins written out |
| Colour by job (7, 11, 17) | V6 | one blue ramp for groups and for servers and ungrouped hosts | blue for groups, gray for context (validated ordinal ramps), amber dot for a new process (the same amber as in the process tab) |
| Signal detection, balance data and context (8, 11) | process tab | a 6-minute burst squeezed into one column of a 26 h axis | zoomed to the new processes by default, whole period one click away |
| Direct labelling, enclosure (11, 8) | process tab | legend over the toolbar, alert line with a colliding label | keys in the subtitle; flagged hour as a band, or a note when it would fill the chart |
| Table rules (11) | V6 | "None" in cells, all-zero columns | "–", right-aligned numbers, "k of n" for new processes, share reached as a 0–100% bar |

- Not changed: data, tree, groups, parameters, what is known at the clock (§8-§9); TV5's and the leader's files.
- New: `dashboard/page_text.py` (title and subtitle in V5's look, keys in sentences); `tv6/local/preview_tv6.sh`
  copies it too.

Change ledger
- `dashboard/views/host_groups.py`: `finding()`, `matrix_cells()`, `legend_html()`, `groups_table()`; new
  `build_figure()` (numeric axes, two heatmaps, number and mark overlays); page order; `MAX_GROUPS` 20 → 11 for the
  matrix only (the table keeps every group).
- `dashboard/views/process_tab.py`: `finding()`, `focus_range()`; `build_figure()` without legend, with band or
  note and day-aware ticks; tiles removed; tabs for table and definitions.
- Tests: `tests/test_host_groups.py` rewritten for the new matrix and text; `tests/test_process_tab.py` gains title,
  zoom and band tests.
- Verified: on main plus TV6's files 102 tests pass (38 TV6); preview on TV5's branch 47; branch alone 15 pass and
  3 files skip. Rendered in headless Chrome (screenshots above) and with Streamlit AppTest in 10 states, the process
  tab inside an expander as V4 shows it: no exception.

## 11. The process tab and V6 on TV5's integration rules (18/12)

On 17/12 the leader merged TV5's PR #4 into main. That PR moved the clock into the page header
(`clock.header()`, `ensure()` unchanged) and added `docs/migrations.md`, which asks TV6 to agree the V4 process-tab
interface and V6's selection, time cutoff and spread contract. The user agreed to TV5's rules; both views now follow
them. The rule-by-rule table and the two lines that wire the views into the app went to TV5 and the leader as a note
(the leader adds the two lines when merging).

| TV5's rule | Before | Now |
|---|---|---|
| One data folder, the one V4 reads (`LANL_OUT`, or `data/`) | TV6's views needed a second variable, `LANL_DATA` | `process_data.tv6_root()`: `LANL_OUT` (or `data/`); `LANL_DATA` only overrides it for a separate copy |
| V4 passes its entity (user or host) and days | V4 had to find a user's hosts itself (`host_options` from its own 5,000-row table) | `render_for_entity(entity_type, entity_id, start_day, end_day)`: one call; a user's hosts come from `logon_proc` over V4's days, cut at the clock |
| Another selection starts afresh | the host picker kept the last host when it was among the new options | the picker's key belongs to the account or alert |
| V6 selection as V5 | its own labels and layout | V5's toggle "Start from the alert selected in the alert queue", V5's row of custom inputs and `LAST_DAY`, the flagged hour in V5's words |
| Tests in the team's runner (`python -m unittest discover -s tests`) | pytest only, and pytest is not in `requirements.txt`: the 5 TV6 files would fail to import there, or be skipped without a word | `unittest.TestCase` (pytest still runs them) |

- Not changed: what either view shows, its parameters, or its rules on the clock (§8–§10). TV5's and the leader's files
  are not changed; their two lines are in that note.
- Data paths unchanged. Locally `LANL_DATA` still points to the TV6 copy; in the team's folder no variable is needed.

Change ledger
- `dashboard/process_data.py`: `tv6_root()` replaces `data_root_from_env()`. `user_destinations(user, t_lo, t_hi,
  now=None)` takes any period, not one hour; `resolve_context` passes the alert's hour, so V3 hand-offs are unchanged.
- `dashboard/views/process_tab.py`: `render_for_entity()`; `render_process_tab(..., account=)`; the host picker's key is
  scoped to the account or alert; the "data not available" message gives the folder and the build commands; `render()`
  previews V4's choices (Host / User).
- `dashboard/group_data.py`, `dashboard/views/host_groups.py`: `tv6_root()` and V5's `spread_data.data_root()`
  replace the two env helpers; missing inputs are listed with their paths; V5's labels and layout for the alert choice.
- `dashboard/ml_overlay.py`: same folder rule (`tv6_root()`), so the V7 line needs no variable either.
- Usage lines in the 6 TV6 scripts, `docs/tv6.md`, `docs/tv6-data-dictionary.md`: `--data "${LANL_DATA:-$LANL_OUT}"`.
- Tests: the 5 TV6 files rewritten as `unittest`. New: `user_destinations` over V4's days and its clock check; the
  folder rule; the tab run as V4 runs it (AppTest: host, user, another account, unknown kind); V6 opened from an
  `InvestigationContext` (AppTest: before the alert, Live forward and back, "When the alert was raised", an account
  alert, no `LANL_OUT`).
- Verified: on main plus TV6's files, `python -m unittest discover -s tests` runs 187 tests and all pass (49 TV6); pytest
  runs the same 187. On the branch alone, 20 pass and 3 files skip. On the real data, the shell (`dashboard/app.py`)
  ran with TV5's two lines added in a scratch copy, through AppTest: V4 user U8946@DOM1 day 9 (23 hosts, C9945 first:
  "8 processes never run on C9945 before started within 3 min after U8946@DOM1 logged on from C17693 (day 9 10:11)"), V4
  host C9945, the clock moved back to day 9 12:00, V6 for C17693 at day 2 17:00 and day 9 11:00 (21 hosts, 9 groups),
  and both views without TV6's tables. There were no exceptions.

## 12. Before merging PR #6: team versions, counts-only reports, English docs (18/12)

The leader's review of PR #6 asked for these before the merge. The changes that depend on TV4's last commit
(`e14f2c8`) wait until TV4 is on main.

- Team versions. b1, b2 and b4 were rerun with the team's `requirements.txt` and `requirements-dashboard.txt` plus
  scikit-learn 1.9.1 and networkx 3.6.1 (duckdb 2.0.0, pandas 3.1.1, pyarrow 26.0.1, streamlit 1.68.0), into a separate
  data folder first and compared with the earlier run (duckdb 2.0.1, pandas 3.0.2) before replacing it. Every table has
  the same rows (each compared both ways, per day for the day folders: `clean/proc` 335,842,571, `logon_proc`
  100,879,723, `host_proc`, `proc_rarity`, `proc_new_flags`, `host_hour_proc`, `user_hour_proc`, `host_group`,
  `group_summary`, `c17693_hosts.csv`); every `checks.json` and report CSV is byte-identical; `b4_summary.json` is
  equal apart from timings. Only the Parquet bytes differ, so the sha256 in the three manifests and in the hand-off to
  TV2 changed; TV2's validator passes 58/58 days on the new files. b2 took 2,312 s with duckdb 2.0.0 against 134 s with
  2.0.1.
- b3 and b6 were not rerun: they still come from the earlier environment and TV4's `57d5308`. b3's manifest points to
  the sha256 of b2's manifest, which no longer matches (b2's manifest changed on 18/12, first when the per-host table
  moved, then with this rerun); the b3 and b6 rerun after TV4's merge restores the link.
- Counts only in `reports/`, as the rest of the team: `c17693_hosts.csv` (534 hosts with their red team label) is
  written to `curated/tv6/` in the data folder; the 8 screenshots (6 of V6 and the process tab, 2 of V7) are kept with
  the slides, outside the repo, because they show host and account IDs and the V7 ones go stale with the b6 rerun.
- `requirements.txt` is main's again; the run guide lists the extra packages and the versions behind each report, and
  pins TV4's `57d5308` for b3 and b6.
- Docs in English: `docs/tv6.md` and `docs/tv6-data-dictionary.md` translated (numbers checked line by line against
  the Vietnamese text). The notes for TV4, the hand-off for TV2 and the integration note for TV5 left the repo: they
  are messages to one person each, sent directly.

Change ledger
- `pipeline/run_logon_proc.py`: the per-host C17693 table goes to `<data>/curated/tv6/` (and into the manifest and the
  report's output table) instead of `reports/`. Nothing it computes changed.
- `reports/tv6/{clean_proc,logon_proc,machine_groups}/`: regenerated by the scripts (versions, timings, sha256 and the
  run's repo commit differ; every count is unchanged). `reports/tv6/handoff/`: regenerated, new sha256 only.
- Not changed: any parameter, SQL, model or evaluation code; b3 and b6 outputs and reports.
- Verified: on main (`868408a`) plus TV6's files, `python -m unittest discover -s tests` runs 199 tests in the team
  environment and all pass.
