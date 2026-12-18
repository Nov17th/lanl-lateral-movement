-- Review step 5: how big is the C17693 case, counted from the edge table (counts only, no IDs).
-- Input: view edge (curated), view redteam (raw), rt_main (step 1).
-- edges_unlabelled is the number of items of kind c17693; run_review.py stops if the two differ.
-- The "534 hosts, 291 labelled" of the glossary count raw logons, failures and machine accounts included; the clean layer
-- keeps people and successes only, so its numbers are smaller.

CREATE OR REPLACE TABLE c17693_scope AS
WITH e AS (
    SELECT src_user, dst_comp,
           EXISTS (SELECT 1 FROM redteam r WHERE r.src_comp = x.src_comp AND r.user = x.src_user AND r.dst_comp = x.dst_comp) AS labelled
    FROM edge x WHERE x.src_comp = (SELECT host FROM rt_main) AND NOT x.is_local),
labelled_dst AS (SELECT DISTINCT dst_comp FROM redteam WHERE src_comp = (SELECT host FROM rt_main)),
labelled_user AS (SELECT DISTINCT user AS src_user FROM redteam WHERE src_comp = (SELECT host FROM rt_main))
SELECT 'edges_total' AS metric, count(*) AS value FROM e
UNION ALL SELECT 'edges_labelled', count(*) FROM e WHERE labelled
UNION ALL SELECT 'edges_unlabelled', count(*) FROM e WHERE NOT labelled
UNION ALL SELECT 'users_total', count(DISTINCT src_user) FROM e
UNION ALL SELECT 'users_with_a_labelled_step_from_this_host', count(DISTINCT src_user) FROM e WHERE src_user IN (SELECT src_user FROM labelled_user)
UNION ALL SELECT 'users_of_unlabelled_edges', count(DISTINCT src_user) FROM e WHERE NOT labelled
UNION ALL SELECT 'hosts_reached', count(DISTINCT dst_comp) FROM e
UNION ALL SELECT 'hosts_with_a_labelled_step', count(DISTINCT dst_comp) FROM e WHERE dst_comp IN (SELECT dst_comp FROM labelled_dst)
UNION ALL SELECT 'hosts_without_any_labelled_step', count(DISTINCT dst_comp) FROM e WHERE dst_comp NOT IN (SELECT dst_comp FROM labelled_dst);
