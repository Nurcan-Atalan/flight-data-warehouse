-- Average altitude, speed and battery for every 15 second block of every flight (GROUP BY on a computed value).
SELECT
    t.flight_id                                              AS id,
    f.label,
    CAST((t.ts - f.started_at) / 15 AS INTEGER) * 15         AS from_s,
    COUNT(*)                                                 AS samples,
    ROUND(AVG(t.altitude_m), 1)                              AS alt_avg_m,
    ROUND(AVG(t.speed_ms), 1)                                AS speed_avg_ms,
    ROUND(MIN(t.battery_pct), 1)                             AS battery_min_pct
FROM telemetry AS t
JOIN flights   AS f ON f.id = t.flight_id
GROUP BY t.flight_id, from_s
ORDER BY t.flight_id, from_s;
