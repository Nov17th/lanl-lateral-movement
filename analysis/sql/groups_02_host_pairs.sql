-- Step 2: how strongly two hosts belong together = how many accounts use both.
-- Input views: user_host (step 1), server_hosts (dim_host role 'server'), group_params (max_hosts_per_user).
-- Left out before pairing, so they do not glue every group into one:
--   - shared servers: nearly everyone logs on to them; V6 shows them as their own column;
--   - broad accounts (admin/service-like) on more hosts than max_hosts_per_user (99th percentile, from the data).
-- Weight: each account adds 1 / (k - 1) to every pair of the k hosts it uses (resource allocation), so an
-- account on 2 hosts links them with weight 1 and an account on 40 hosts adds only 1/39 per pair.
-- ROUND keeps the sum independent of the order a parallel engine adds the terms in.
-- Output: one row per host pair (host_a < host_b).

WITH user_size AS (
    SELECT user_id, COUNT(*) AS n_hosts FROM user_host GROUP BY user_id
),
kept AS (
    SELECT uh.user_id, uh.host
    FROM user_host AS uh
    JOIN user_size AS us ON us.user_id = uh.user_id
    CROSS JOIN group_params AS p
    WHERE us.n_hosts <= p.max_hosts_per_user
      AND uh.host NOT IN (SELECT host FROM server_hosts)
),
kept_size AS (
    SELECT user_id, COUNT(*) AS k FROM kept GROUP BY user_id HAVING COUNT(*) >= 2
)
SELECT a.host AS host_a,
       b.host AS host_b,
       ROUND(SUM(1.0 / (ks.k - 1)), 9) AS weight,
       COUNT(*) AS n_shared_users
FROM kept AS a
JOIN kept AS b ON a.user_id = b.user_id AND a.host < b.host
JOIN kept_size AS ks ON ks.user_id = a.user_id
GROUP BY a.host, b.host
