-- Step 0 of 5 (all days): how complete are the flows of each day?
--
-- Why: flows are full on days 1-15, about 1/6 on days 16-23 and almost empty later (data check report). A host with
-- "no SMB/RPC flows" on a thin day is not the same as on a full day, so every host_day row carries this label.
-- Rule: compare the rows of a day with the median rows of days 1-15 (the full days), ratio = rows / median.
--   full     ratio >= 0.5
--   partial  0.05 <= ratio < 0.5
--   sparse   0 < ratio < 0.05
--   none     no flows file for that day
-- Input view: flows_all (raw flows, all days). Days with no flows at all are listed through auth_days.

CREATE OR REPLACE TABLE flow_coverage AS
WITH per_day AS (
    SELECT day, count(*) AS flow_rows FROM flows_all GROUP BY day
),
ref AS (
    SELECT median(flow_rows) AS ref_rows FROM per_day WHERE day BETWEEN 1 AND 15
),
all_days AS (
    SELECT day FROM auth_days
)
SELECT d.day,
       coalesce(p.flow_rows, 0) AS flow_rows,
       round(coalesce(p.flow_rows, 0) / r.ref_rows, 4) AS ratio_to_full_day,
       CASE WHEN coalesce(p.flow_rows, 0) = 0           THEN 'none'
            WHEN p.flow_rows / r.ref_rows >= 0.5        THEN 'full'
            WHEN p.flow_rows / r.ref_rows >= 0.05       THEN 'partial'
            ELSE 'sparse' END AS flow_coverage
FROM all_days d
CROSS JOIN ref r
LEFT JOIN per_day p USING (day)
ORDER BY d.day;
