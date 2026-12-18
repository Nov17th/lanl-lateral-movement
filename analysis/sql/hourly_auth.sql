SELECT CAST(FLOOR((time - 1) / 3600.0) AS BIGINT) AS hour_bin,
       COUNT(*) AS auth_logons
FROM auth
WHERE auth_orient = 'LogOn'
GROUP BY CAST(FLOOR((time - 1) / 3600.0) AS BIGINT)
