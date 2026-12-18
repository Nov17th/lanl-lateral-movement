-- Review step 2: the remote logons of the reviewed users up to the last reviewed day, and the logon time of each item.
-- Input: item0 (step 1), view clean_auth.
-- au: remote LogOn rows (source host <> destination host) of the users of item0. The clean layer holds only people and
-- successes, so a bad row here is a cleaning error.

CREATE OR REPLACE TABLE au AS
SELECT time, day, src_user, src_comp, dst_comp, auth_type, logon_type
FROM clean_auth
WHERE auth_orient = 'LogOn' AND src_comp <> dst_comp
  AND src_user IN (SELECT src_user FROM item0)
  AND day <= (SELECT max(day) FROM item0);

-- item: the logon time t. A shared alert has an hour, not a logon: take the first logon of the user from that source to
-- that destination in the hour, else the first remote logon of the user in the hour.
CREATE OR REPLACE TABLE item AS
SELECT i.kind, i.alert_id, i.src_user, i.day, i.hour, i.src_comp, i.dst_comp,
       coalesce(i.first_time,
                (SELECT min(a.time) FROM au a WHERE a.src_user = i.src_user AND a.day = i.day
                    AND ((a.time - 1) % 86400) // 3600 = i.hour AND a.src_comp = i.src_comp AND a.dst_comp = i.dst_comp),
                (SELECT min(a.time) FROM au a WHERE a.src_user = i.src_user AND a.day = i.day
                    AND ((a.time - 1) % 86400) // 3600 = i.hour)) AS t
FROM item0 i;
