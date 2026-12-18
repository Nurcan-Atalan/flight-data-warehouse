-- Time spent outside each limit (only conditions that were violated at least once).
SELECT
    v.flight_id        AS id,
    f.label,
    v.condition,
    v.limit_value,
    v.samples,
    ROUND(v.seconds, 1) AS seconds
FROM v_limit_violations AS v
JOIN flights            AS f ON f.id = v.flight_id
WHERE v.samples > 0
ORDER BY v.flight_id, v.seconds DESC;
