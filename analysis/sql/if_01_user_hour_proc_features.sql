-- Proc features per user-hour, keyed to join features_user_hour on user_id = src_user AND hour_bin = hour.
-- Input view: logon_proc (all days); hour = (time - 1) div 3600.
--
-- Only logons whose destination has proc data that day (dst_proc_day = 1) count. If none of the user's logons in
-- the hour is covered, the features are NULL (unknown); the model fills them with 0, so missing proc data can
-- never raise a score.
--
-- proc_n_dst_new    destinations where a process new to the host (is_new_mature) started within 10 min after the logon
-- proc_share_new    share of the user's covered logons followed by such a new process
-- proc_max_rarity   0..4: how rare the rarest new process was, over the four spread cut-offs (< 500, < 100, < 50,
--                   < 10 hosts in the last 24 h); 0 = none, or only ones already on >= 500 hosts
-- n_logons_remote / n_logons_covered are kept for coverage reporting, not as model inputs.

SELECT
    src_user,
    CAST(floor((time - 1) / 3600) AS BIGINT)                          AS hour,
    count(*)                                                          AS n_logons_remote,
    sum(dst_proc_day)                                                 AS n_logons_covered,
    CASE WHEN sum(dst_proc_day) = 0 THEN NULL
         ELSE count(DISTINCT CASE WHEN n_new_mature_10m > 0 THEN dst_comp END) END AS proc_n_dst_new,
    CASE WHEN sum(dst_proc_day) = 0 THEN NULL
         ELSE CAST(sum(CASE WHEN n_new_mature_10m > 0 THEN 1 ELSE 0 END) AS DOUBLE)
              / sum(dst_proc_day) END                                 AS proc_share_new,
    max(CASE WHEN dst_proc_day = 0 THEN NULL
             ELSE (CASE WHEN n_new_lt500_10m > 0 THEN 1 ELSE 0 END)
                + (CASE WHEN n_new_lt100_10m > 0 THEN 1 ELSE 0 END)
                + (CASE WHEN n_new_lt50_10m  > 0 THEN 1 ELSE 0 END)
                + (CASE WHEN n_new_lt10_10m  > 0 THEN 1 ELSE 0 END) END) AS proc_max_rarity
FROM logon_proc
GROUP BY src_user, CAST(floor((time - 1) / 3600) AS BIGINT)
