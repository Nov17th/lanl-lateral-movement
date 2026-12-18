-- Step 6: host_hour_proc, new-process features per (host, hour).
-- Input views: proc_events (step 2), logon_proc (step 5, all days).
-- hour = (time - 1) div 3600, 0-based over the whole dataset (as checks/lanl_proc_check.py C6); day = hour div 24 + 1.
-- Process columns are NULL when the host has no proc Start that day (unknown, not zero).

WITH p AS (
    SELECT comp, CAST(floor((time - 1) / 3600) AS BIGINT) AS hour,
           count(*) AS n_starts, sum(is_new) AS n_new, sum(is_new_mature) AS n_new_mature,
           sum(is_new_lt100) AS n_new_lt100
    FROM proc_events
    GROUP BY comp, CAST(floor((time - 1) / 3600) AS BIGINT)
),
cov AS (
    SELECT DISTINCT comp, day FROM proc_events
),
l AS (
    SELECT dst_comp AS comp, CAST(floor((time - 1) / 3600) AS BIGINT) AS hour,
           count(*) AS n_logons_in,
           sum(dst_proc_day) AS n_logons_in_covered,
           count(DISTINCT src_user) AS n_users_in,
           sum(CASE WHEN n_new_mature_10m > 0 THEN 1 ELSE 0 END) AS n_logons_new_mature,
           sum(CASE WHEN n_new_lt100_10m > 0 THEN 1 ELSE 0 END) AS n_logons_new_lt100
    FROM logon_proc
    GROUP BY dst_comp, CAST(floor((time - 1) / 3600) AS BIGINT)
),
hh AS (
    SELECT coalesce(p.comp, l.comp) AS comp, coalesce(p.hour, l.hour) AS hour,
           CAST(floor(coalesce(p.hour, l.hour) / 24) AS BIGINT) + 1 AS day,
           p.n_starts, p.n_new, p.n_new_mature, p.n_new_lt100,
           l.n_logons_in, l.n_logons_in_covered, l.n_users_in, l.n_logons_new_mature, l.n_logons_new_lt100
    FROM p FULL OUTER JOIN l ON p.comp = l.comp AND p.hour = l.hour
)
SELECT
    hh.comp,
    hh.hour,
    hh.day,
    CASE WHEN cov.comp IS NULL THEN 0 ELSE 1 END AS proc_day,
    CASE WHEN cov.comp IS NULL THEN NULL ELSE coalesce(hh.n_starts, 0) END     AS n_starts,
    CASE WHEN cov.comp IS NULL THEN NULL ELSE coalesce(hh.n_new, 0) END        AS n_new,
    CASE WHEN cov.comp IS NULL THEN NULL ELSE coalesce(hh.n_new_mature, 0) END AS n_new_mature,
    CASE WHEN cov.comp IS NULL THEN NULL ELSE coalesce(hh.n_new_lt100, 0) END  AS n_new_lt100,
    coalesce(hh.n_logons_in, 0)         AS n_logons_in,
    coalesce(hh.n_logons_in_covered, 0) AS n_logons_in_covered,
    coalesce(hh.n_users_in, 0)          AS n_users_in,
    coalesce(hh.n_logons_new_mature, 0) AS n_logons_new_mature,
    coalesce(hh.n_logons_new_lt100, 0)  AS n_logons_new_lt100
FROM hh
LEFT JOIN cov ON cov.comp = hh.comp AND cov.day = hh.day
