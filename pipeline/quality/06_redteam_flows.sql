-- Step 6 of 6 (days 1-15): how many red team steps leave a trace in flows?
--
-- Why: flows are meant to confirm single alerts, but this decides whether they can. A step "has a flow" if flows
-- contain a row between the step's source and destination machine, in either direction, within 5 minutes
-- (300 seconds) of the step. Same definition as P3 in checks/lanl_probe.py. Only days 1-15 count: flows are full
-- there, so a missing flow means "no connection seen", not "no data".
-- Input views: redteam_raw, flows_raw.

CREATE OR REPLACE TABLE redteam_flow_match AS
WITH rt AS (
    SELECT row_number() OVER () AS id, time, src_comp, dst_comp, day
    FROM redteam_raw
    WHERE day BETWEEN 1 AND 15
),
hits AS (
    SELECT e.id FROM rt e JOIN flows_raw f
      ON f.src_comp = e.src_comp AND f.dst_comp = e.dst_comp
     AND f.day BETWEEN e.day - 1 AND e.day + 1 AND abs(f.time - e.time) <= 300
    UNION
    SELECT e.id FROM rt e JOIN flows_raw f
      ON f.src_comp = e.dst_comp AND f.dst_comp = e.src_comp
     AND f.day BETWEEN e.day - 1 AND e.day + 1 AND abs(f.time - e.time) <= 300
)
SELECT '1-15' AS days,
       (SELECT count(*) FROM rt) AS steps,
       (SELECT count(*) FROM hits) AS steps_with_flow_5min;
