-- All flights side by side.
SELECT
    flight_id                               AS id,
    label,
    samples,
    ROUND(duration_s, 1)                    AS duration_s,
    ROUND(loss_pct, 1)                      AS loss_pct,
    ROUND(alt_avg, 1)                       AS alt_avg_m,
    ROUND(speed_avg, 1)                     AS speed_avg_ms,
    ROUND(battery_drain_pct_per_min, 2)     AS drain_pct_min,
    ROUND(distance_m, 0)                    AS distance_m
FROM v_flight_summary
ORDER BY flight_id;
