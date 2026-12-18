-- Review step 1: the things to review, one row each (item0 has no logon time yet).
--
--   shared  the first 20 alerts of the TV4 top-50 table: both reviewers label the same ones (docs/review_checklist.md).
--   c17693  the case of the red team host with the most steps: every (user, destination) edge that starts on that host
--           in the curated edge table (remote LogOn only) and has NO red team step with the same user, source and
--           destination. The red team labels miss part of the attack, so these are the logons nobody has judged.
-- An edge is reviewed through its first logon (the one that makes it new), in the hour of that logon.
-- Input: view edge (curated), view redteam (raw), table shared (alert_id, user_id, day, peak_hour, primary_src_comp,
-- top_dst_comp).

CREATE OR REPLACE TABLE rt_main AS
SELECT src_comp AS host FROM redteam GROUP BY src_comp ORDER BY count(*) DESC, src_comp LIMIT 1;

CREATE OR REPLACE TABLE item0 AS
SELECT 'shared' AS kind, alert_id, user_id AS src_user, day::BIGINT AS day, peak_hour::BIGINT AS hour,
       primary_src_comp AS src_comp, top_dst_comp AS dst_comp, NULL::BIGINT AS first_time
FROM shared
UNION ALL
SELECT 'c17693',
       e.src_user || '>' || e.dst_comp || '|d' || e.first_day || '|h' || (((e.first_time - 1) % 86400) // 3600),
       e.src_user, e.first_day, ((e.first_time - 1) % 86400) // 3600, e.src_comp, e.dst_comp, e.first_time
FROM edge e
WHERE e.src_comp = (SELECT host FROM rt_main)
  AND NOT e.is_local
  AND NOT EXISTS (SELECT 1 FROM redteam r
                  WHERE r.src_comp = e.src_comp AND r.user = e.src_user AND r.dst_comp = e.dst_comp);
