-- Step 5 of 5 (all days): do the other sources use the same machine IDs as auth?
--
-- Why: the five files share one anonymised ID system (C123 = a machine), which is what lets them be joined.
-- If a source used IDs that never appear in auth, joins would silently lose rows. auth is the reference, so the
-- measure is: of the distinct machine IDs a source mentions, how many also appear in auth (as source or destination)?
-- Input views: auth_raw, flows_raw, dns_raw, proc_raw, redteam_raw.

CREATE OR REPLACE TABLE ids_in_auth AS
WITH auth_hosts AS (
    SELECT src_comp AS host FROM auth_raw
    UNION
    SELECT dst_comp FROM auth_raw
),
src_hosts AS (
    SELECT 'flows' AS source, host FROM (SELECT src_comp AS host FROM flows_raw UNION SELECT dst_comp FROM flows_raw)
    UNION ALL
    SELECT 'dns', host FROM (SELECT src_comp AS host FROM dns_raw UNION SELECT resolved_comp FROM dns_raw)
    UNION ALL
    SELECT 'proc', host FROM (SELECT DISTINCT comp AS host FROM proc_raw)
    UNION ALL
    SELECT 'redteam', host FROM (SELECT src_comp AS host FROM redteam_raw UNION SELECT dst_comp FROM redteam_raw)
)
SELECT s.source,
       count(*) AS hosts,
       count(a.host) AS hosts_in_auth
FROM src_hosts s
LEFT JOIN auth_hosts a ON a.host = s.host
GROUP BY s.source
ORDER BY s.source;
