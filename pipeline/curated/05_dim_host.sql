-- Step 5 of 5 (all days): one row per host, with a role guessed from behaviour.
--
-- Hosts come from LogOn events (as source or destination) and from flows (as source host).
-- "remote" = source host <> destination host. first_day / last_day / n_active_days count the days the host shows up
-- in the LogOn events or in the flows.
--
-- Role rule (heuristic, no host names are available in LANL):
--   server       n_users_in >= 20 : at least 20 different users logged on to it from another host.
--                (about the top 1% of hosts by that count; the busiest ones are logged on to by 9,000+ users)
--   workstation  not a server, and users start remote logons from it (n_logon_out > 0)
--   other        everything else: only local logons, only a few incoming logons, or seen in flows only
-- The role is a hint for reading alerts, not a fact. It uses all 58 days, so it should not be used as a model feature
-- for a day-by-day evaluation without care.
-- Input views: edge_day_all, host_day_all (steps 1-2).

CREATE OR REPLACE TABLE dim_host AS
WITH a_in AS (
    SELECT dst_comp AS host, sum(n_logon)::BIGINT AS n_logon_in, count(DISTINCT src_user) AS n_users_in,
           count(DISTINCT src_comp) AS n_src_hosts_in
    FROM edge_day_all WHERE NOT is_local GROUP BY dst_comp
),
a_out AS (
    SELECT src_comp AS host, sum(n_logon)::BIGINT AS n_logon_out, count(DISTINCT src_user) AS n_users_out,
           count(DISTINCT dst_comp) AS n_dst_hosts
    FROM edge_day_all WHERE NOT is_local GROUP BY src_comp
),
a_local AS (
    SELECT dst_comp AS host, sum(n_logon)::BIGINT AS n_logon_local
    FROM edge_day_all WHERE is_local GROUP BY dst_comp
),
presence AS (
    SELECT src_comp AS host, day FROM edge_day_all
    UNION SELECT dst_comp, day FROM edge_day_all
    UNION SELECT host, day FROM host_day_all
),
span AS (
    SELECT host, min(day) AS first_day, max(day) AS last_day, count(*) AS n_active_days FROM presence GROUP BY host
),
flows_seen AS (
    SELECT host, true AS in_flows FROM host_day_all WHERE n_flows_out > 0 GROUP BY host
),
joined AS (
    SELECT s.host, s.first_day, s.last_day, s.n_active_days,
           coalesce(i.n_logon_in, 0)    AS n_logon_in,
           coalesce(i.n_users_in, 0)    AS n_users_in,
           coalesce(i.n_src_hosts_in, 0) AS n_src_hosts_in,
           coalesce(o.n_logon_out, 0)   AS n_logon_out,
           coalesce(o.n_users_out, 0)   AS n_users_out,
           coalesce(o.n_dst_hosts, 0)   AS n_dst_hosts,
           coalesce(l.n_logon_local, 0) AS n_logon_local,
           (coalesce(i.n_logon_in, 0) + coalesce(o.n_logon_out, 0) + coalesce(l.n_logon_local, 0)) > 0 AS in_auth,
           coalesce(f.in_flows, false)  AS in_flows
    FROM span s
    LEFT JOIN a_in    i USING (host)
    LEFT JOIN a_out   o USING (host)
    LEFT JOIN a_local l USING (host)
    LEFT JOIN flows_seen f USING (host)
)
SELECT *,
       CASE WHEN n_users_in >= 20  THEN 'server'
            WHEN n_logon_out > 0   THEN 'workstation'
            ELSE 'other' END AS role
FROM joined;
