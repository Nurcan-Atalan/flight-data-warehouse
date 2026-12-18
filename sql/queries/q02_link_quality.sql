-- Link quality per flight, worst link first.
SELECT
    s.flight_id                       AS id,
    s.label,
    s.lost_packets,
    ROUND(s.loss_pct, 1)              AS loss_pct,
    s.sender_restarts                 AS restarts,
    ROUND(s.max_gap_s, 1)             AS max_gap_s,
    ROUND(l.latency_mean_ms, 2)       AS lat_mean_ms,
    ROUND(l.latency_p95_ms, 2)        AS lat_p95_ms,
    ROUND(l.latency_max_ms, 2)        AS lat_max_ms
FROM v_flight_summary AS s
JOIN v_latency        AS l ON l.flight_id = s.flight_id
ORDER BY s.loss_pct DESC;
