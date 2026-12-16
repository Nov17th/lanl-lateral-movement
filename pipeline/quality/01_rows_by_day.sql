-- Step 1 of 5 (all days): how many rows does each source have on each day, and is that a normal day for it?
--
-- Why: Q7 asks which source can be trusted on which day. A day with few rows is not the same as a quiet day:
-- flows are full on days 1-15, about 1/6 on days 16-23 and almost empty later (data check report), dns is thin
-- until day 26. A feature built on such a day must say "no data", not "zero".
-- Rule: compare the rows of a day with the median rows of the typical days of the same source (ratio), then label
-- it with the same thresholds as curated/flow_coverage (step 0 of the curated layer):
--   full     ratio >= 0.5
--   partial  0.05 <= ratio < 0.5
--   sparse   0 < ratio < 0.05
--   none     no rows that day
-- "Typical days" are the days the source was fully collected, so they differ per source (listed in ref below):
-- flows 1-15, dns 27-58, auth and proc 1-58. redteam is an answer key, not a collection: no ratio, its days are
-- labelled 'events' or 'none'.
-- Input views: auth_raw, flows_raw, dns_raw, proc_raw, redteam_raw (raw layer), auth_days (1..58).

CREATE OR REPLACE TABLE rows_by_day AS
WITH per_day AS (
    SELECT 'auth' AS source, day, count(*) AS n FROM auth_raw GROUP BY day
    UNION ALL SELECT 'flows',   day, count(*) FROM flows_raw   GROUP BY day
    UNION ALL SELECT 'dns',     day, count(*) FROM dns_raw     GROUP BY day
    UNION ALL SELECT 'proc',    day, count(*) FROM proc_raw    GROUP BY day
    UNION ALL SELECT 'redteam', day, count(*) FROM redteam_raw GROUP BY day
),
ref (source, ref_from, ref_to) AS (
    VALUES ('auth', 1, 58), ('flows', 1, 15), ('dns', 27, 58), ('proc', 1, 58), ('redteam', NULL, NULL)
),
typical AS (
    SELECT r.source, median(p.n) AS typical_rows
    FROM ref r
    JOIN per_day p ON p.source = r.source AND p.day BETWEEN r.ref_from AND r.ref_to
    GROUP BY r.source
),
grid AS (
    SELECT r.source, d.day FROM ref r CROSS JOIN auth_days d
)
SELECT g.source,
       g.day,
       coalesce(p.n, 0) AS rows,
       round(coalesce(p.n, 0) / t.typical_rows, 4) AS ratio_to_typical,
       CASE WHEN coalesce(p.n, 0) = 0                  THEN 'none'
            WHEN g.source = 'redteam'                  THEN 'events'
            WHEN p.n / t.typical_rows >= 0.5           THEN 'full'
            WHEN p.n / t.typical_rows >= 0.05          THEN 'partial'
            ELSE 'sparse' END AS coverage
FROM grid g
LEFT JOIN per_day p ON p.source = g.source AND p.day = g.day
LEFT JOIN typical t ON t.source = g.source
ORDER BY g.source, g.day;
