-- Views for flight analysis. They are dropped and re-created on every init,
-- so changing a view here and running "init" again updates it.

DROP VIEW IF EXISTS v_flight_summary;
DROP VIEW IF EXISTS v_latency;
DROP VIEW IF EXISTS v_limit_violations;
DROP VIEW IF EXISTS v_vertical_speed;
DROP VIEW IF EXISTS v_sample_steps;

-- Every sample together with the previous / next sample of the same flight.
-- Window functions (LAG / LEAD) look at neighbouring rows without a self join.
CREATE VIEW v_sample_steps AS
SELECT
    t.*,
    LAG(t.seq)        OVER w AS prev_seq,
    LAG(t.ts)         OVER w AS prev_ts,
    LAG(t.altitude_m) OVER w AS prev_altitude_m,
    LAG(t.lat)        OVER w AS prev_lat,
    LAG(t.lon)        OVER w AS prev_lon,
    LEAD(t.ts)        OVER w AS next_ts
FROM telemetry AS t
WINDOW w AS (PARTITION BY t.flight_id ORDER BY t.ts);

-- One row per flight: duration, link quality, altitude / speed / battery statistics, distance.
-- Packet loss rules (same as the Java analyzer and the Python ground station):
--   seq goes up by more than 1  -> the difference minus 1 packets were lost
--   seq drops by more than 50   -> the sender restarted (not counted as loss)
CREATE VIEW v_flight_summary AS
WITH per_flight AS (
    SELECT
        flight_id,
        COUNT(*)                                   AS samples,
        MIN(ts)                                    AS started_at,
        MAX(ts)                                    AS ended_at,
        MIN(altitude_m)                            AS alt_min,
        AVG(altitude_m)                            AS alt_avg,
        MAX(altitude_m)                            AS alt_max,
        MIN(speed_ms)                              AS speed_min,
        AVG(speed_ms)                              AS speed_avg,
        MAX(speed_ms)                              AS speed_max,
        SUM(CASE WHEN seq > prev_seq THEN seq - prev_seq - 1 ELSE 0 END)   AS lost_packets,
        SUM(CASE WHEN prev_seq - seq > 50 THEN 1 ELSE 0 END)               AS sender_restarts,
        MAX(ts - prev_ts)                          AS max_gap_s,
        SUM(haversine(prev_lat, prev_lon, lat, lon)) AS distance_m
    FROM v_sample_steps
    GROUP BY flight_id
)
SELECT
    f.id                                           AS flight_id,
    f.label                                        AS label,
    p.samples,
    p.started_at,
    p.ended_at,
    p.ended_at - p.started_at                      AS duration_s,
    p.lost_packets,
    100.0 * p.lost_packets / (p.samples + p.lost_packets) AS loss_pct,
    p.sender_restarts,
    p.max_gap_s,
    p.alt_min, p.alt_avg, p.alt_max,
    p.speed_min, p.speed_avg, p.speed_max,
    (SELECT battery_pct FROM telemetry WHERE flight_id = f.id ORDER BY ts ASC  LIMIT 1) AS battery_start_pct,
    (SELECT battery_pct FROM telemetry WHERE flight_id = f.id ORDER BY ts DESC LIMIT 1) AS battery_end_pct,
    ((SELECT battery_pct FROM telemetry WHERE flight_id = f.id ORDER BY ts ASC  LIMIT 1)
   - (SELECT battery_pct FROM telemetry WHERE flight_id = f.id ORDER BY ts DESC LIMIT 1))
        / NULLIF((p.ended_at - p.started_at) / 60.0, 0)                                AS battery_drain_pct_per_min,
    p.distance_m,
    p.distance_m / NULLIF(p.ended_at - p.started_at, 0)                                AS mean_ground_speed_ms
FROM per_flight AS p
JOIN flights    AS f ON f.id = p.flight_id;

-- Latency per flight. The 95th percentile uses the nearest-rank method:
-- the sample at position ceil(0.95 * n), written with integer arithmetic as (95 * n + 99) / 100.
CREATE VIEW v_latency AS
WITH ranked AS (
    SELECT
        flight_id,
        latency_ms,
        ROW_NUMBER() OVER (PARTITION BY flight_id ORDER BY latency_ms) AS rn,
        COUNT(*)     OVER (PARTITION BY flight_id)                      AS n
    FROM telemetry
)
SELECT
    flight_id,
    AVG(latency_ms)                                                AS latency_mean_ms,
    MAX(CASE WHEN rn = (95 * n + 99) / 100 THEN latency_ms END)    AS latency_p95_ms,
    MAX(latency_ms)                                                AS latency_max_ms
FROM ranked
GROUP BY flight_id;

-- Vertical speed over a 5 second window. Single steps are too noisy
-- (the altitude sensor has about 1 m of noise per sample), so each sample is
-- compared with the first sample of the last 5 seconds.
CREATE VIEW v_vertical_speed AS
WITH windowed AS (
    SELECT
        flight_id,
        ts,
        altitude_m,
        FIRST_VALUE(ts)         OVER win AS window_start_ts,
        FIRST_VALUE(altitude_m) OVER win AS window_start_altitude_m
    FROM telemetry
    WINDOW win AS (PARTITION BY flight_id ORDER BY ts RANGE BETWEEN 5.0 PRECEDING AND CURRENT ROW)
)
SELECT
    flight_id,
    ts,
    altitude_m,
    (altitude_m - window_start_altitude_m) / (ts - window_start_ts) AS vertical_speed_ms
FROM windowed
WHERE ts - window_start_ts >= 4.0;

-- Time spent outside the limits (limits come from the single-row "limits" table).
-- A sample counts for the time until the next sample; steps longer than 1 second
-- (link gaps) are ignored, exactly like the Java analyzer does.
CREATE VIEW v_limit_violations AS
WITH steps AS (
    SELECT
        flight_id, altitude_m, speed_ms, battery_pct,
        CASE WHEN next_ts - ts <= 1.0 THEN next_ts - ts ELSE 0 END AS step_s
    FROM v_sample_steps
)
SELECT s.flight_id, 'altitude_above' AS condition, l.altitude_max_m AS limit_value,
       SUM(s.altitude_m > l.altitude_max_m) AS samples,
       SUM(CASE WHEN s.altitude_m > l.altitude_max_m THEN s.step_s ELSE 0 END) AS seconds
FROM steps AS s CROSS JOIN limits AS l GROUP BY s.flight_id
UNION ALL
SELECT s.flight_id, 'altitude_below', l.altitude_min_m,
       SUM(s.altitude_m < l.altitude_min_m),
       SUM(CASE WHEN s.altitude_m < l.altitude_min_m THEN s.step_s ELSE 0 END)
FROM steps AS s CROSS JOIN limits AS l GROUP BY s.flight_id
UNION ALL
SELECT s.flight_id, 'speed_above', l.speed_max_ms,
       SUM(s.speed_ms > l.speed_max_ms),
       SUM(CASE WHEN s.speed_ms > l.speed_max_ms THEN s.step_s ELSE 0 END)
FROM steps AS s CROSS JOIN limits AS l GROUP BY s.flight_id
UNION ALL
SELECT s.flight_id, 'battery_below', l.battery_warning_pct,
       SUM(s.battery_pct < l.battery_warning_pct),
       SUM(CASE WHEN s.battery_pct < l.battery_warning_pct THEN s.step_s ELSE 0 END)
FROM steps AS s CROSS JOIN limits AS l GROUP BY s.flight_id;
