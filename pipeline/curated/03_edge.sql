-- Step 3 of 5 (all days): the edge table, one row per (user, source host, destination host) over the whole period.
--
-- Why: the first time a user reaches a host is the core signal for lateral movement ("new edge"). first_time is in
-- seconds from the start of the data, first_day is the day of that moment.
-- Input view: edge_day_all (all edge_day files).

CREATE OR REPLACE TABLE edge AS
SELECT src_user,
       src_comp,
       dst_comp,
       is_local,
       min(first_time)       AS first_time,
       min(day)              AS first_day,
       max(day)              AS last_day,
       count(DISTINCT day)   AS n_days,
       sum(n_logon)::BIGINT AS n_logon,
       sum(n_ntlm)::BIGINT  AS n_ntlm
FROM edge_day_all
GROUP BY src_user, src_comp, dst_comp, is_local;
