-- Q5 step 1: rank of the SMB/RPC fan-out of every source host, per day, for days 1-23 (flows are usable there).
--
-- fanout_smb_rpc (curated host_day) = distinct destination hosts a host reached on port 135, 139 or 445 the same day.
-- Only days whose flow_coverage is 'full' (days 1-15) or 'partial' (days 16-23, about 1/6 of the flows) are ranked.
-- Day 24 onward is 'sparse' or 'none': the fan-out there is NULL or a thin-log 0, so it gets no rank, not rank 0.
--
-- rank_all    : percent_rank of the fan-out among ALL hosts of the day (hosts with no flow count as fan-out 0).
--               This is the definition analysis/score_anomalies.py uses for src_fanout_rank_pct.
-- rank_active : percent_rank among the hosts that started at least one flow that day (n_flows_out > 0).
--               Hosts without flows get NULL. Most hosts have fan-out 0, so rank_all of a host with fan-out 1 is
--               already high; rank_active is the stricter view.
-- percent_rank = (number of hosts with a smaller fan-out) / (hosts - 1), so ties share the lowest rank.
-- Input view: host_day (curated layer).

CREATE OR REPLACE TABLE host_day_rank AS
SELECT day::INTEGER                                                    AS day,
       host,
       flow_coverage,
       n_flows_out,
       fanout_smb_rpc,
       percent_rank() OVER (PARTITION BY day ORDER BY fanout_smb_rpc)  AS rank_all,
       CASE WHEN n_flows_out > 0
            THEN percent_rank() OVER (PARTITION BY day, (n_flows_out > 0) ORDER BY fanout_smb_rpc)
       END                                                             AS rank_active
FROM host_day
WHERE day BETWEEN 1 AND 23
  AND flow_coverage IN ('full', 'partial')
  AND fanout_smb_rpc IS NOT NULL;
