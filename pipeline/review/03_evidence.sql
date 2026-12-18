-- Review step 3: the numbers behind the 8 questions of docs/review_checklist.md, one row per item.
-- Every e_* column is a number a reviewer can check; run_review.py turns them into Yes / No / No data.
--
-- Q1 e1_bad_rows            logons in the item's hour from an account or host that should have been filtered
-- Q2 e2_service_batch_share share of Service/Batch among the user's remote logons of that hour
-- Q3 e3_quiet_days, e3_median_dst   days 31-58 with a remote logon by the user, and the median distinct hosts per such day
-- Q4 e4_median_users_day    median over days 1-58 of the distinct users logging on to the destination (0 when idle)
-- Q5 e5_new_edges           edges that start on the source host in the same clock hour for the first time ever, counting
--                           only users already seen before the item's day (a new account makes every edge new)
-- Q6 e6_ntlm_hour, e6_ntlm_hist     NTLM share of the user's remote logons in the hour, and on days before the item's day
-- Q7 e7_src_out_days_prev7  days among [d-7, d-1] on which the source host made a remote logon; e7_src_first_day
-- Q8 e8_*                   see step 4 (proc)
-- Also: e_user_days_prev7 (days among [d-7, d-1] with a remote logon of the user: 0 = account with no baseline).
-- Input: item (step 2), au (step 2), views edge, edge_day, host_day, dim_host (curated), redteam (raw).

CREATE OR REPLACE TABLE ev AS
WITH
q1 AS (
    SELECT i.alert_id,
           count(*) AS e_remote_logons,
           sum(CASE WHEN a.src_user LIKE '%$@%' OR a.src_user LIKE 'SYSTEM@%' OR a.src_user LIKE 'ANONYMOUS LOGON@%'
                      OR a.src_user LIKE 'LOCAL SERVICE@%' OR a.src_user LIKE 'NETWORK SERVICE@%' OR a.src_user LIKE '?@%'
                      OR a.src_comp = '?' OR a.dst_comp = '?'
                      OR NOT regexp_matches(a.dst_comp, '^C[0-9]+$') THEN 1 ELSE 0 END) AS e1_bad_rows,
           avg(CASE WHEN a.logon_type IN ('Service', 'Batch') THEN 1.0 ELSE 0.0 END) AS e2_service_batch_share,
           avg(CASE WHEN a.auth_type = 'NTLM' THEN 1.0 ELSE 0.0 END) AS e6_ntlm_hour
    FROM item i JOIN au a ON a.src_user = i.src_user AND a.day = i.day AND ((a.time - 1) % 86400) // 3600 = i.hour
    GROUP BY i.alert_id),
hist AS (
    SELECT i.alert_id, avg(CASE WHEN a.auth_type = 'NTLM' THEN 1.0 ELSE 0.0 END) AS e6_ntlm_hist
    FROM item i JOIN au a ON a.src_user = i.src_user AND a.day < i.day
    GROUP BY i.alert_id),
q3 AS (
    SELECT src_user, count(*) AS e3_quiet_days, median(n_dst) AS e3_median_dst
    FROM (SELECT src_user, day, count(DISTINCT dst_comp) AS n_dst FROM edge_day
          WHERE NOT is_local AND day BETWEEN 31 AND 58 AND src_user IN (SELECT src_user FROM item)
          GROUP BY src_user, day)
    GROUP BY src_user),
q4 AS (
    SELECT d.dst_comp, median(coalesce(h.n_users_in, 0)) AS e4_median_users_day
    FROM (SELECT DISTINCT dst_comp FROM item) d
    CROSS JOIN range(1, 59) AS r(day)
    LEFT JOIN host_day h ON h.host = d.dst_comp AND h.day = r.day
    GROUP BY d.dst_comp),
ufirst AS (
    SELECT src_user, min(first_day) AS user_first_day FROM edge WHERE src_user IN (SELECT src_user FROM item) GROUP BY src_user),
ufd AS (SELECT src_user, min(first_day) AS fd FROM edge GROUP BY src_user),
new_edge AS (SELECT e.src_comp, e.first_time, u.fd FROM edge e JOIN ufd u USING (src_user) WHERE NOT e.is_local),
q5 AS (
    SELECT i.alert_id, count(n.first_time) AS e5_new_edges
    FROM item i
    LEFT JOIN new_edge n ON n.src_comp = i.src_comp AND (n.first_time - 1) // 3600 = (i.t - 1) // 3600 AND n.fd < i.day
    WHERE i.t IS NOT NULL
    GROUP BY i.alert_id),
q7 AS (
    SELECT i.alert_id,
           count(DISTINCT h.day) FILTER (WHERE h.n_logon_out > 0) AS e7_src_out_days_prev7
    FROM item i LEFT JOIN host_day h ON h.host = i.src_comp AND h.day BETWEEN i.day - 7 AND i.day - 1
    GROUP BY i.alert_id),
uprev AS (
    SELECT i.alert_id, count(DISTINCT e.day) AS e_user_days_prev7
    FROM item i LEFT JOIN edge_day e ON e.src_user = i.src_user AND NOT e.is_local AND e.day BETWEEN i.day - 7 AND i.day - 1
    GROUP BY i.alert_id),
-- Not used for the label: what the red team table says about the same user and host (validation of the label, not part of it).
rtv AS (
    SELECT i.alert_id,
           count(*) FILTER (WHERE r.user = i.src_user AND r.src_comp = i.src_comp)                       AS v_rt_user_src,
           count(*) FILTER (WHERE r.user = i.src_user AND r.src_comp = i.src_comp AND r.day = i.day)     AS v_rt_user_src_day,
           count(*) FILTER (WHERE r.src_comp = i.src_comp AND r.day = i.day)                             AS v_rt_src_day_any_user,
           count(*) FILTER (WHERE r.dst_comp = i.dst_comp AND r.src_comp = i.src_comp AND r.day = i.day) AS v_rt_dst_src_day_any_user
    FROM item i LEFT JOIN redteam r ON r.src_comp = i.src_comp
    GROUP BY i.alert_id),
edge_ntlm AS (
    SELECT i.alert_id, e.n_logon AS v_edge_logons, e.n_ntlm AS v_edge_ntlm, e.n_days AS v_edge_days
    FROM item i LEFT JOIN edge e ON e.src_user = i.src_user AND e.src_comp = i.src_comp AND e.dst_comp = i.dst_comp)
SELECT i.*, u.user_first_day,
       q1.e_remote_logons, q1.e1_bad_rows, q1.e2_service_batch_share, q1.e6_ntlm_hour, hist.e6_ntlm_hist,
       q3.e3_quiet_days, q3.e3_median_dst, q4.e4_median_users_day, q5.e5_new_edges,
       q7.e7_src_out_days_prev7, dh.first_day AS e7_src_first_day, uprev.e_user_days_prev7,
       rtv.v_rt_user_src, rtv.v_rt_user_src_day, rtv.v_rt_src_day_any_user, rtv.v_rt_dst_src_day_any_user,
       en.v_edge_logons, en.v_edge_ntlm, en.v_edge_days
FROM item i
LEFT JOIN q1 USING (alert_id) LEFT JOIN hist USING (alert_id) LEFT JOIN q3 ON q3.src_user = i.src_user
LEFT JOIN q4 ON q4.dst_comp = i.dst_comp LEFT JOIN q5 USING (alert_id) LEFT JOIN q7 USING (alert_id)
LEFT JOIN uprev USING (alert_id) LEFT JOIN rtv USING (alert_id) LEFT JOIN edge_ntlm en USING (alert_id)
LEFT JOIN ufirst u ON u.src_user = i.src_user
LEFT JOIN dim_host dh ON dh.host = i.src_comp;
