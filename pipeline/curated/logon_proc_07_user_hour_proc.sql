-- Step 7: user_hour_proc, new-process features per (account, hour), to left-join a user-hour feature table.
-- Input view: logon_proc (step 5, all days). Key (src_user, hour) with hour = (time - 1) div 3600.
-- Only remote logons are here; the joining side decides how to fill user-hours without one.

SELECT
    src_user,
    CAST(floor((time - 1) / 3600) AS BIGINT) AS hour,
    count(*)                                                     AS n_logons_remote,
    sum(dst_proc_day)                                            AS n_logons_covered,
    sum(CASE WHEN n_new_mature_10m > 0 THEN 1 ELSE 0 END)        AS n_logons_new_mature,
    sum(CASE WHEN n_new_lt100_10m > 0 THEN 1 ELSE 0 END)         AS n_logons_new_lt100,
    count(DISTINCT CASE WHEN n_new_mature_10m > 0 THEN dst_comp END) AS n_dst_new_mature,
    sum(CASE WHEN n_same_user_10m > 0 THEN 1 ELSE 0 END)         AS n_logons_same_user
FROM logon_proc
GROUP BY src_user, CAST(floor((time - 1) / 3600) AS BIGINT)
