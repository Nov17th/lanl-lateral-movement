-- Review step 4 (Q8): within 10 minutes after a logon, does the destination start a process never seen on it before?
-- The logons are every remote logon of the user to the destination in the item's hour (the checklist does not say which
-- logon to take when an alert covers several; one of them is enough). A process is "seen before" if the destination
-- started it earlier in proc (any day up to the last reviewed day).
-- Q8 has no data when proc has no row of the destination before the item's day: then every process is new.
-- Input: ev (step 3), au (step 2), view proc (raw, Start/End rows).

CREATE OR REPLACE TABLE e8 AS
WITH pr AS (
    SELECT comp, proc, time, day, start_end FROM proc
    WHERE comp IN (SELECT dst_comp FROM ev) AND day <= (SELECT max(day) FROM ev)),
firsts AS (SELECT comp, proc, min(time) AS t0 FROM pr WHERE start_end = 'Start' GROUP BY comp, proc),
seen AS (SELECT comp, min(day) AS proc_first_day FROM pr GROUP BY comp),
logons AS (
    SELECT e.alert_id, a.time
    FROM ev e JOIN au a ON a.src_user = e.src_user AND a.day = e.day AND a.dst_comp = e.dst_comp
                       AND ((a.time - 1) % 86400) // 3600 = e.hour),
new_proc AS (
    SELECT l.alert_id, count(DISTINCT (f.comp, f.proc)) AS n
    FROM logons l JOIN ev e USING (alert_id) JOIN firsts f ON f.comp = e.dst_comp AND f.t0 BETWEEN l.time AND l.time + 600
    GROUP BY l.alert_id)
SELECT e.alert_id,
       (s.proc_first_day IS NOT NULL AND s.proc_first_day < e.day) AS e8_dst_has_proc_before,
       coalesce(n.n, 0) AS e8_new_procs_10min
FROM ev e
LEFT JOIN seen s ON s.comp = e.dst_comp
LEFT JOIN new_proc n USING (alert_id);
