-- Step 5 (per day): logon_proc, one row per logon with what started on the destination in the next window_s.
-- Input views: lg (one day of step 0), win_counts (step 3), su_counts (step 4),
--              covered (comp): hosts with at least one process Start that day.
--
-- dst_proc_day = 0: the destination has no proc data that day, so the counts are NULL (unknown), not 0.
-- No labels in this table; evaluation joins redteam.

SELECT
    l.time,
    l.src_user,
    l.src_comp,
    l.dst_comp,
    l.auth_type,
    l.logon_type,
    CASE WHEN v.comp IS NULL THEN 0 ELSE 1 END AS dst_proc_day,
    CASE WHEN v.comp IS NULL THEN NULL ELSE coalesce(c.n_proc, 0) END       AS n_proc_10m,
    CASE WHEN v.comp IS NULL THEN NULL ELSE coalesce(c.n_new, 0) END        AS n_new_10m,
    CASE WHEN v.comp IS NULL THEN NULL ELSE coalesce(c.n_new_mature, 0) END AS n_new_mature_10m,
    CASE WHEN v.comp IS NULL THEN NULL ELSE coalesce(c.n_new_lt10, 0) END   AS n_new_lt10_10m,
    CASE WHEN v.comp IS NULL THEN NULL ELSE coalesce(c.n_new_lt50, 0) END   AS n_new_lt50_10m,
    CASE WHEN v.comp IS NULL THEN NULL ELSE coalesce(c.n_new_lt100, 0) END  AS n_new_lt100_10m,
    CASE WHEN v.comp IS NULL THEN NULL ELSE coalesce(c.n_new_lt500, 0) END  AS n_new_lt500_10m,
    CASE WHEN v.comp IS NULL THEN NULL ELSE coalesce(s.n_same_user, 0) END  AS n_same_user_10m
FROM lg l
LEFT JOIN covered v    ON v.comp = l.dst_comp
LEFT JOIN win_counts c ON c.comp = l.dst_comp AND c.time = l.time
LEFT JOIN su_counts s  ON s.comp = l.dst_comp AND s."user" = l.src_user AND s.time = l.time
