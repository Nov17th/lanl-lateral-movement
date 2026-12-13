-- Step 4 of 5 (all days): one row per user, built from LogOn events of the clean layer.
--
-- Labels from the red team log are NOT stored here, so a feature table built on dim_user cannot learn the answer.
-- "remote" = source host <> destination host. Counts of hosts use remote logons for destinations.
-- Input view: edge_day_all.

CREATE OR REPLACE TABLE dim_user AS
SELECT src_user,
       regexp_extract(src_user, '@(.*)$', 1)                         AS domain,
       min(day)                                                      AS first_day,
       max(day)                                                      AS last_day,
       count(DISTINCT day)                                           AS n_active_days,
       sum(n_logon)::BIGINT                                          AS n_logon,
       coalesce(sum(n_logon) FILTER (WHERE NOT is_local), 0)::BIGINT AS n_logon_remote,
       count(DISTINCT src_comp)                                      AS n_src_hosts,
       count(DISTINCT dst_comp) FILTER (WHERE NOT is_local)          AS n_dst_hosts,
       sum(n_ntlm)::BIGINT                                           AS n_ntlm
FROM edge_day_all
GROUP BY src_user;
