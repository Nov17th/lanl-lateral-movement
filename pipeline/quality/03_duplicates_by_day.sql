-- Step 3 of 5 (one day at a time): rows that repeat another row of the same source and day in every column.
--
-- Why: a repeated record would be counted twice in every later count. Two real events in the same second can look
-- identical, so "duplicate" means identical rows, not proven double logging (same wording as the clean layer).
-- Rule: dup_rows = rows - distinct rows, over all columns. Done per day to keep memory low (a day of auth is
-- about 20 million rows). The runner points the views d_auth, d_flows, d_dns, d_proc, d_redteam at the current day
-- and appends the result to the table duplicates_by_day.

INSERT INTO duplicates_by_day
SELECT 'auth' AS source, (SELECT day FROM cur_day) AS day, count(*) AS rows,
       count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM d_auth)) AS dup_rows FROM d_auth
UNION ALL
SELECT 'flows', (SELECT day FROM cur_day), count(*), count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM d_flows)) FROM d_flows
UNION ALL
SELECT 'dns', (SELECT day FROM cur_day), count(*), count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM d_dns)) FROM d_dns
UNION ALL
SELECT 'proc', (SELECT day FROM cur_day), count(*), count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM d_proc)) FROM d_proc
UNION ALL
SELECT 'redteam', (SELECT day FROM cur_day), count(*), count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM d_redteam)) FROM d_redteam;
