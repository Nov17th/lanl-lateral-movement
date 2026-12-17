-- Q5 step 2: compare the fan-out rank of the hosts that matter with the rest, days 1-23.
--
-- Groups (a row of group_member is one host on one day):
--   all_hosts            every host-day with a rank (step 1)
--   redteam_main_host    the red team source host with the most steps, on days it attacked
--   redteam_other_hosts  the other red team source hosts, on days they attacked
--   redteam_main_host_off    the main host on the days 1-23 it had no red team step ("its own normal days")
--   redteam_other_hosts_off  the same for the other red team hosts
--   alert_top20          source host of the 20 highest scoring non-red-team user alerts per day, days 4-23
--                        (day 1-3 is the warm-up of TV4; ranking inside the day is only for this description)
-- The main host is split from the others because it has 94% of the steps: a result with all red team hosts together
-- would mostly be one host. Host names are not written to the report, only the group name.
-- Input views: host_day_rank (step 1), redteam (raw), alerts (optional: TV4 alerts_user_day, empty table if absent).

CREATE OR REPLACE TABLE rt_host_day AS
SELECT day::INTEGER AS day, src_comp AS host, count(*) AS steps
FROM redteam
WHERE day BETWEEN 1 AND 23
GROUP BY day, src_comp;

CREATE OR REPLACE TABLE rt_main AS
SELECT src_comp AS host FROM redteam GROUP BY src_comp ORDER BY count(*) DESC, src_comp LIMIT 1;  -- over all 58 days

CREATE OR REPLACE TABLE group_member AS
SELECT 'all_hosts' AS grp, day, host FROM host_day_rank
UNION ALL
SELECT 'redteam_main_host', r.day, r.host FROM rt_host_day r JOIN rt_main m USING (host)
UNION ALL
SELECT 'redteam_other_hosts', r.day, r.host FROM rt_host_day r WHERE r.host NOT IN (SELECT host FROM rt_main)
UNION ALL
SELECT CASE WHEN h.host IN (SELECT host FROM rt_main) THEN 'redteam_main_host_off' ELSE 'redteam_other_hosts_off' END,
       h.day, h.host
FROM host_day_rank h
WHERE h.host IN (SELECT host FROM rt_host_day)
  AND NOT EXISTS (SELECT 1 FROM rt_host_day r WHERE r.host = h.host AND r.day = h.day)
UNION ALL
SELECT DISTINCT 'alert_top20', day, primary_src_comp
FROM (SELECT day::INTEGER AS day, primary_src_comp,
             row_number() OVER (PARTITION BY day ORDER BY score_full DESC, user_id) AS pos
      FROM alerts WHERE NOT is_redteam AND day BETWEEN 4 AND 23)
WHERE pos <= 20;

-- One row per group and coverage (full, partial, and 'all' for both together). A member without a rank (host not in host_day_rank that day) is counted in
-- member_days but not in ranked_days.
CREATE OR REPLACE TABLE group_summary AS
WITH joined AS (
    SELECT g.grp, g.day, g.host, coalesce(h.flow_coverage, 'no_rank') AS flow_coverage,
           h.n_flows_out, h.fanout_smb_rpc, h.rank_all, h.rank_active
    FROM group_member g LEFT JOIN host_day_rank h USING (day, host)
),
joined_all AS (
    SELECT * FROM joined
    UNION ALL
    SELECT grp, day, host, 'all', n_flows_out, fanout_smb_rpc, rank_all, rank_active FROM joined
)
SELECT grp,
       flow_coverage,
       count(*)                                                             AS member_days,
       count(DISTINCT host)                                                 AS hosts,
       count(rank_all)                                                      AS ranked_days,
       count(*) FILTER (WHERE n_flows_out > 0)                              AS days_with_flows,
       count(*) FILTER (WHERE fanout_smb_rpc > 0)                           AS days_fanout_pos,
       quantile_cont(fanout_smb_rpc, 0.5)                                   AS median_fanout,
       quantile_cont(fanout_smb_rpc, 0.9)                                   AS p90_fanout,
       max(fanout_smb_rpc)                                                  AS max_fanout,
       round(avg(rank_all), 4)                                              AS mean_rank_all,
       round(avg((rank_all >= 0.95)::INT), 4)                               AS share_rank_all_ge_95,
       round(avg((rank_all >= 0.99)::INT), 4)                               AS share_rank_all_ge_99,
       count(rank_active)                                                   AS active_days,
       round(avg(rank_active), 4)                                           AS mean_rank_active,
       round(avg((rank_active >= 0.95)::INT), 4)                            AS share_rank_active_ge_95
FROM joined_all
GROUP BY grp, flow_coverage;
