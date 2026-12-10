-- Step 4 of 4: drop rows that are identical in every column.
--
-- Why: a repeated record would be counted twice in every later count (events per day, first-seen edges).
-- Rule: exact duplicates over all 10 columns. On all 58 days this step removes 0 rows
-- (reports/clean/auth_clean_by_day.csv); it stays as a guard. Open point: two real events in the same second
-- can look identical, so "duplicate" here means identical rows, not proven double logging.

CREATE OR REPLACE VIEW auth_04_dedupe AS
SELECT DISTINCT *
FROM auth_03_merge_auth_type;
