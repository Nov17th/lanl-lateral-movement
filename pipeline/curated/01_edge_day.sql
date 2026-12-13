-- Step 1 of 5 (per day): one row per (user, source host, destination host) per day, from LogOn events only.
--
-- Why LogOn only: TGS/TGT/AuthMap rows can carry a ticket or a user ID in dst_comp or a machine account in dst_user
-- (see "Known traps" in docs/data_dictionary.md). LogOn is the event that says "this user logged on to that host".
-- The clean layer already holds only successful logons of human accounts.
-- Local logons (source host = destination host) stay in the table and are marked, so the totals match the clean layer.
-- Input view: auth_day (clean auth of one day).

CREATE OR REPLACE TABLE edge_day AS
SELECT day,
       src_user,
       src_comp,
       dst_comp,
       src_comp = dst_comp                    AS is_local,
       count(*)                               AS n_logon,
       count(*) FILTER (WHERE auth_type = 'NTLM') AS n_ntlm,
       min(time)                              AS first_time,
       max(time)                              AS last_time
FROM auth_day
WHERE auth_orient = 'LogOn'
GROUP BY day, src_user, src_comp, dst_comp;
