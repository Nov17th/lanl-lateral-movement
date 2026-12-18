SELECT CAST(FLOOR((time - 1) / 3600.0) AS BIGINT) AS hour_bin,
       COUNT(*) AS flow_count,
       SUM(bytes) AS flow_bytes
FROM flows
GROUP BY CAST(FLOOR((time - 1) / 3600.0) AS BIGINT)
