-- Step 1: which hosts each account uses, as the source or the destination of its logons.
-- Input view: edge_day (curated/edge_day, human LogOn), limited by the runner to the days of the map.
-- Both sides: an account's own workstation shows up as the source of its remote logons (or the host of its
-- local ones); the servers it uses show up as destinations. Both say "this account works here".
-- Output: one row per (account, host).

SELECT src_user AS user_id, host
FROM (
    SELECT src_user, src_comp AS host FROM edge_day
    UNION ALL
    SELECT src_user, dst_comp AS host FROM edge_day
) AS sides
GROUP BY src_user, host
