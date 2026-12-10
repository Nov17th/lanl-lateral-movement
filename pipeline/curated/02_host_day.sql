-- Step 2 of 5 (per day): one row per host per day, auth behaviour plus network behaviour from flows.
--
-- Auth side (always measured, auth has all 58 days): remote logons only (source host <> destination host).
--   n_logon_out / n_dst_hosts / n_users_out : logons that start on this host
--   n_logon_in  / n_src_hosts_in / n_users_in : logons that arrive on this host
-- Flow side: n_flows_out = flows that start on this host; fanout_smb_rpc = distinct destination hosts reached
--   on port 135 (RPC), 139 or 445 (SMB) the same day. Same definition as checks/lanl_probe.py and docs/glossary.md.
-- NULL means "not measured": when flow_coverage = 'none' the day has no flows, so the flow columns are NULL, not 0.
-- On 'partial' and 'sparse' days a 0 only means "none seen in the thin log"; read it together with flow_coverage.
-- Input views: edge_day (step 1), flows_day (raw flows of one day, possibly empty), table flow_coverage (step 0).

CREATE OR REPLACE TABLE host_day AS
WITH a_out AS (
    SELECT src_comp AS host, sum(n_logon)::BIGINT AS n_logon_out, count(DISTINCT dst_comp) AS n_dst_hosts,
           count(DISTINCT src_user) AS n_users_out
    FROM edge_day WHERE NOT is_local GROUP BY src_comp
),
a_in AS (
    SELECT dst_comp AS host, sum(n_logon)::BIGINT AS n_logon_in, count(DISTINCT src_comp) AS n_src_hosts_in,
           count(DISTINCT src_user) AS n_users_in
    FROM edge_day WHERE NOT is_local GROUP BY dst_comp
),
f_out AS (
    SELECT src_comp AS host, count(*) AS n_flows_out,
           count(DISTINCT dst_comp) FILTER (WHERE dst_port IN ('135', '139', '445')) AS fanout_smb_rpc
    FROM flows_day GROUP BY src_comp
),
hosts AS (
    SELECT host FROM a_out UNION SELECT host FROM a_in UNION SELECT host FROM f_out
),
cov AS (
    SELECT day, flow_coverage FROM flow_coverage WHERE day = (SELECT day FROM cur_day)
)
SELECT (SELECT day FROM cur_day)                        AS day,
       h.host,
       coalesce(o.n_logon_out, 0)                       AS n_logon_out,
       coalesce(o.n_dst_hosts, 0)                       AS n_dst_hosts,
       coalesce(o.n_users_out, 0)                       AS n_users_out,
       coalesce(i.n_logon_in, 0)                        AS n_logon_in,
       coalesce(i.n_src_hosts_in, 0)                    AS n_src_hosts_in,
       coalesce(i.n_users_in, 0)                        AS n_users_in,
       CASE WHEN c.flow_coverage = 'none' THEN NULL ELSE coalesce(f.n_flows_out, 0) END       AS n_flows_out,
       CASE WHEN c.flow_coverage = 'none' THEN NULL ELSE coalesce(f.fanout_smb_rpc, 0) END    AS fanout_smb_rpc,
       c.flow_coverage
FROM hosts h
CROSS JOIN cov c
LEFT JOIN a_out o USING (host)
LEFT JOIN a_in  i USING (host)
LEFT JOIN f_out f USING (host);
